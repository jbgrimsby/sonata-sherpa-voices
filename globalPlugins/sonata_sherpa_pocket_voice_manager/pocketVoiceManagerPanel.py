import os
import sys
import wx
import threading
import hashlib
import json
import shutil
import tempfile
import urllib.request
import winsound
import gc
import getpass
import wave
import time
import gui
import config
import globalVars
import addonHandler
from nvwave import WavePlayer
from logHandler import log
from gui.settingsDialogs import SettingsPanel
from . import restorationHelper
from .pocketVoiceCatalog import load_installed_catalog, sources, languages, network, parameters as pocketParameters

# Locate Sonata's bundled dependencies relative to this file.  Keep this
# module lightweight: NVDA must be able to import and register the settings
# panel without loading NumPy, ONNX Runtime, or the Pocket engine.
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.dirname(os.path.dirname(CURRENT_DIR))
SYNTH_DIR = os.path.join(ADDON_DIR, "synthDrivers")
LIBS_DIR = os.path.join(ADDON_DIR, "libs")
AUDIO_LIB_DIR = os.path.join(SYNTH_DIR, "sonata_sherpa", "lib")

np = None
PocketTTSCpp = None
removePocketSizeCompanions = None
pocketFilesystemPath = None
miniaudio = None
auditionSupport = None

def _loadPocketEngine():
    global np, PocketTTSCpp, removePocketSizeCompanions, pocketFilesystemPath
    if np is not None and PocketTTSCpp is not None:
        return True
    for _dir in (SYNTH_DIR, LIBS_DIR):
        if _dir not in sys.path:
            sys.path.insert(0, _dir)
    try:
        import numpy as _np
        from sonata_sherpa.pocket_clone_factory import create_pocket_engine as _PocketTTSCpp
        from sonata_sherpa.pocket_variants import remove_companions, filesystem_path
        np = _np
        PocketTTSCpp = _PocketTTSCpp
        removePocketSizeCompanions = remove_companions
        pocketFilesystemPath = filesystem_path
        log.info("Sonata Pocket Voice Manager: C++ engine loaded on demand.")
        return True
    except Exception:
        log.exception("Sonata Pocket Voice Manager: could not load cloning engine.")
        return False


def _loadRecordingSupport():
    global miniaudio
    if miniaudio is not None:
        return True
    # Recording previews must also work before cloning has initialized its
    # paths: miniaudio needs our CFFI backend, and explicitly normalized source
    # previews need our NumPy/soundfile. Still import nothing at panel startup.
    for directory in (AUDIO_LIB_DIR, LIBS_DIR):
        if directory not in sys.path:
            sys.path.insert(0, directory)
    try:
        import miniaudio as _miniaudio
        miniaudio = _miniaudio
        return True
    except Exception:
        log.exception("Pocket TTS: could not load microphone recording support")
        return False


def _catalogRecordingItem(item):
    """Audible Get Voices references, without changing catalog/original files."""
    if item.get('kind', 'recording') != 'recording':
        return item
    # One fixed gain preserves the performance; leave louder references alone.
    # Use the existing bounded normalizer for both Preview and direct Install.
    return dict(item, normalize_peak=.95,
        reference_duration_seconds=min(30, item.get('reference_duration_seconds', 30)))


def _catalogVoiceDestination(target, item):
    kind = item.get('kind', 'recording')
    suffix = '.safetensors' if kind == 'state' else (os.path.splitext(item['file'])[1] if kind == 'bundled' else '.npy')
    return os.path.join(target['root'], 'voices', sources.safe_name(item)+suffix)


def _confirmPocketVoiceReplacement(destination, voice_name):
    """Use the existing clone confirmation for catalog and local voices alike."""
    try:state = languages.voice_bank_state(destination)
    except OSError as error:
        gui.messageBox(_("The voice operation failed.\n\n{error}").format(error=error),_("Error"))
        return None
    if any(value is not None for path, value in state.items()
            if os.path.splitext(path)[1] in ('.npy', '.safetensors')):
        if gui.messageBox(
                _("A voice named '{name}' already exists. Replace it?").format(name=voice_name),
                _("Replace voice"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION) != wx.YES:
            return None
    return state


def _commitPocketVoice(candidate, destination, engine, expected=None, cancel_check=None, *, retain_backup=False):
    """Shared validated clone/catalog save, followed by exact-bank cache cleanup."""
    state = languages.voice_bank_state(destination) if expected is None else expected
    old_banks = [path for path, value in state.items() if value is not None
        and os.path.splitext(path)[1] in ('.npy', '.safetensors')]
    old_caches = []
    if engine is not None:
        for path in old_banks:
            try:old_caches.append(engine.cache_path_for_voice(path))
            except Exception:log.debugWarning('Pocket old voice cache could not be inspected',exc_info=True)
    result = languages.commit_voice_bank(candidate, destination, expected, cancel_check,
        retain_backup=retain_backup)
    for path in set(old_banks+[str(destination)]):
        try:removePocketSizeCompanions(path)
        except OSError:log.debugWarning('Pocket generated companion cleanup deferred',exc_info=True)
    for path in old_caches:
        try:path.unlink()
        except FileNotFoundError:pass
        except OSError:log.debugWarning('Pocket old voice-cache cleanup deferred',exc_info=True)
    return result


def _newAuditionSession(target, item, source=None, restore=None, cancel_check=None):
    """Shared recording/import/catalog audition; no installed-bank side effects."""
    global auditionSupport
    if not _loadRecordingSupport():
        raise RuntimeError('Audio decoding support could not be loaded')
    if auditionSupport is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_sonata_pocket_audition',
            os.path.join(LIBS_DIR, 'sonata_pocket_audition.py'))
        auditionSupport = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(auditionSupport)
    chosen = dict(target)
    parameters = _loadPocketParameters(chosen['bundle'], _parameterMetadata(chosen))
    def engine():
        if not _loadPocketEngine():
            raise RuntimeError('The Pocket cloning engine could not be loaded')
        return PocketTTSCpp(models_dir=chosen['models_dir'], tokenizer_path=chosen['tokenizer'],
            language=chosen['bundle'], precision='int8', **parameters)
    return auditionSupport.Session(chosen, item, languages, engine, source=source,
        opener=network.urlopen, restore=restore, cancel_check=cancel_check)


def _announcePocketCue(message, finished, cancelled):
    """Main-thread cue with an NVDA completion marker; never block the GUI."""
    if cancelled():
        finished.set()
        return
    try:
        import speech
        from speech.commands import CallbackCommand
        if speech.getState().speechMode == speech.SpeechMode.talk:
            speech.speak([message, CallbackCommand(finished.set, name='Sonata preview cue')],
                priority=speech.Spri.NOW)
        else:
            # Respect silent/beep/on-demand modes; don't wait for a callback
            # which NVDA deliberately will not send in these modes.
            import ui
            ui.message(message)
            finished.set()
    except Exception:
        log.debugWarning('Pocket preview announcement could not be queued',exc_info=True)
        finished.set()


def _waitPocketCue(session, finished):
    """Worker-only wait; a cancelled NVDA announcement cannot wedge preview."""
    deadline = time.monotonic() + 10
    while not finished.wait(.05):
        session.check()
        if time.monotonic() >= deadline:
            log.debugWarning('Pocket cue completion unavailable; continuing preview')
            break
    session.check()

addonHandler.initTranslation()

_POCKET_PARAMETER_DEFAULTS = {
    "temperature": 0.1,
    "lsd_steps": 4,
    "eos_threshold": -2.0,
}
_POCKET_PARAMETER_DIR = os.path.join(globalVars.appArgs.configPath, "sonataSherpaVoices")
_POCKET_PARAMETER_FILE = os.path.join(_POCKET_PARAMETER_DIR, "pocketParameters.json")

def _parameterMetadata(target):
    rows = pocketParameters.profiles(target)
    if not rows:
        raise ValueError('Pocket parameter model is unavailable')
    return rows[0]['metadata']  # Same primary model used by the cloning target.

def _loadPocketParameters(bundle=None, metadata=None):
    return pocketParameters.load(_POCKET_PARAMETER_FILE, metadata or dict(engine='pocket_native', pocket_bundle=bundle))

def _savePocketParameters(changes):
    pocketParameters.save_many(_POCKET_PARAMETER_FILE, changes)


def _speakerNameFromFilename(filename):
    return os.path.splitext(os.path.basename(filename))[0].replace("_", " ").title()


def _detectedUserName():
    """Prefer the Windows display name, with the account name as a safe fallback."""
    try:
        import ctypes
        from ctypes import wintypes
        size = wintypes.ULONG(0)
        ctypes.windll.secur32.GetUserNameExW(3, None, ctypes.byref(size))
        if size.value:
            buffer = ctypes.create_unicode_buffer(size.value)
            if ctypes.windll.secur32.GetUserNameExW(3, buffer, ctypes.byref(size)):
                name = buffer.value.strip()
                if name:
                    return name
    except Exception:
        log.debugWarning("Pocket TTS: could not read the Windows display name", exc_info=True)
    return getpass.getuser().replace("_", " ").strip() or _("My voice")


def _refreshActivePocketDriver(
    voices_dir,
    preferredFilename=None,
    excludedFilenames=(),
    renamedFromFilename=None,
    renamedToFilename=None,
):
    """Refresh the live Sonata Pocket speaker list when it is currently active."""
    import synthDriverHandler
    synth = synthDriverHandler.getSynth()
    refresh = getattr(synth, "refreshPocketVoices", None)
    if not callable(refresh):
        return False
    preferred = _speakerNameFromFilename(preferredFilename) if preferredFilename else None
    excluded = [os.path.join(voices_dir, filename) for filename in excludedFilenames]
    renamed_from = _speakerNameFromFilename(renamedFromFilename) if renamedFromFilename else None
    renamed_to = _speakerNameFromFilename(renamedToFilename) if renamedToFilename else None
    return bool(refresh(
        preferredSpeaker=preferred,
        excludedPaths=excluded,
        renamedFromSpeaker=renamed_from,
        renamedToSpeaker=renamed_to,
    ))


class _NumericEdit(wx.TextCtrl):
    """A labeled numeric edit that can also be adjusted with Up and Down."""

    def __init__(self, parent, value, minimum, maximum, increment=0.1, digits=1):
        self._minimum = float(minimum)
        self._maximum = float(maximum)
        self._increment = float(increment)
        self._digits = int(digits)
        super().__init__(parent, value=self._format(value), style=wx.TE_PROCESS_ENTER)
        self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)

    def _format(self, value):
        return f"{float(value):.{self._digits}f}"

    def _numericValue(self):
        try:
            value = float(super().GetValue().strip())
        except (TypeError, ValueError):
            value = self._minimum
        return max(self._minimum, min(self._maximum, value))

    def _onCharHook(self, evt):
        key = evt.GetKeyCode()
        if key in (wx.WXK_UP, wx.WXK_DOWN):
            delta = self._increment if key == wx.WXK_UP else -self._increment
            self.SetValue(self._numericValue() + delta)
            self.SetSelection(-1, -1)
            return
        evt.Skip()

    def GetValue(self):
        return self._numericValue()

    def SetValue(self, value):
        super().SetValue(self._format(max(self._minimum, min(self._maximum, float(value)))))


class PocketParametersDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=_("Pocket parameters"))
        self._models = pocketParameters.profiles(parent.target)
        if not self._models:
            raise ValueError('No installed Pocket parameter model')
        self._drafts = {};selected = 0
        try:
            import synthDriverHandler
            active = pocketParameters.context(synthDriverHandler.getSynth().tts.speech_options.voice.metadata)['key']
            selected = next((i for i,r in enumerate(self._models) if r['context']['key']==active), 0)
        except (AttributeError, ValueError):pass
        self._selected = selected
        row = self._models[selected]
        self._defaults = pocketParameters.defaults(row['context']['identity']['bundle'],row['metadata'])
        values = _loadPocketParameters(metadata=row['metadata'])
        main = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, hgap=10, vgap=8)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(self, label=_('&Variant:')), 0, wx.ALIGN_CENTER_VERTICAL)
        self.modelChoice = wx.Choice(self, choices=[r['label'] for r in self._models])
        self.modelChoice.SetName(_('Variant'))
        self.modelChoice.SetSelection(selected)
        self.modelChoice.Bind(wx.EVT_CHOICE, self.onModelChanged)
        grid.Add(self.modelChoice, 1, wx.EXPAND)

        temperatureLabel = wx.StaticText(self, label=_("&Temperature:"))
        self.temperature = _NumericEdit(self, values["temperature"], 0.0, 2.0, increment=0.1, digits=1)
        self.temperature.SetName(_("Temperature"))
        self.temperature.SetToolTip(_("Lower values are more deterministic. Default: {value}.").format(value=self._defaults['temperature']))
        grid.Add(temperatureLabel, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.temperature, 1, wx.EXPAND)

        eosLabel = wx.StaticText(self, label=_("&End-of-speech threshold:"))
        self.eosThreshold = _NumericEdit(self, values["eos_threshold"], -10.0, 0.0, increment=0.1, digits=1)
        self.eosThreshold.SetName(_("End-of-speech threshold"))
        self.eosThreshold.SetToolTip(_("Controls when Pocket detects the end of speech. Default: {value}.").format(value=self._defaults['eos_threshold']))
        grid.Add(eosLabel, 0, wx.ALIGN_CENTER_VERTICAL)
        grid.Add(self.eosThreshold, 1, wx.EXPAND)

        main.Add(grid, 0, wx.EXPAND | wx.ALL, 12)
        self.reset = wx.Button(self, label=_("&Restore defaults"))
        self.reset.Bind(wx.EVT_BUTTON, self.onRestoreDefaults)
        main.Add(self.reset, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        main.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(main)
        self.modelChoice.SetFocus()
        self.CentreOnParent()

    def _rememberDraft(self):
        key = self._models[self._selected]['context']['key']
        self._drafts[key] = self.getValues()

    def onModelChanged(self, evt):
        self._rememberDraft()
        self._selected = self.modelChoice.GetSelection()
        row = self._models[self._selected];key = row['context']['key']
        self._defaults = pocketParameters.defaults(row['context']['identity']['bundle'],row['metadata'])
        values = self._drafts.get(key) or _loadPocketParameters(metadata=row['metadata'])
        self.temperature.SetValue(values['temperature'])
        self.eosThreshold.SetValue(values['eos_threshold'])
        self.temperature.SetToolTip(_("Lower values are more deterministic. Default: {value}.").format(value=self._defaults['temperature']))
        self.eosThreshold.SetToolTip(_("Controls when Pocket detects the end of speech. Default: {value}.").format(value=self._defaults['eos_threshold']))

    def onRestoreDefaults(self, evt):
        self.temperature.SetValue(self._defaults["temperature"])
        self.eosThreshold.SetValue(self._defaults["eos_threshold"])

    def getValues(self):
        return {
            "temperature": round(float(self.temperature.GetValue()), 1),
            "eos_threshold": round(float(self.eosThreshold.GetValue()), 1),
        }

    def getChanges(self):
        self._rememberDraft()
        return [(row['metadata'], self._drafts[row['context']['key']]) for row in self._models
                if row['context']['key'] in self._drafts]


class PocketVoiceAudition:
    """One Preview action; no modal naming/restoration UI or adoption."""
    def __init__(self, target, item, source, changed, finished, cleanupSource=False):
        self.target = dict(target)
        self._source = source
        self._item = dict(item)
        self._changed, self._finished = changed, finished
        self._session = None
        self._busy = False
        self._restartPending = False
        self._idleCallback = None
        self._closing = False
        self._cancel = threading.Event()
        self._player = None
        self._cleanupSource = cleanupSource

    def _setAuditionStatus(self, message):
        if not self._closing:
            self._changed(self._busy, message)

    @property
    def playing(self):
        # Ownership stays busy until generation has joined. The toggle reflects
        # the user's playback request, not that background cleanup state.
        return self._busy and (not self._cancel.is_set() or self._restartPending)

    def _setPlaybackStatus(self, message):
        if not self._cancel.is_set():
            self._setAuditionStatus(message)

    def start(self):
        if self._closing or self._idleCallback is not None:
            return
        if self._busy:
            if self._cancel.is_set() and not self._restartPending:
                # Do not clear cancellation or reuse the encoder while the old
                # worker still owns it. Honor Start once its final join completes.
                self._restartPending = True
                self._setAuditionStatus(_("Playing source, then Pocket preview..."))
            else:
                self.stop()
            return
        self._restartPending = False
        self._cancel.clear()
        self._busy=True
        self._setAuditionStatus(_("Playing source, then Pocket preview..."))
        try:
            if self._session is None:
                self._session = _newAuditionSession(self.target,self._item,self._source,
                    cancel_check=self._cancel.is_set)
            chunks=ManagePocketVoicesDialog._splitPreviewText(languages.preview_text(self.target['bundle'],self.target['language']))
            self._sourceAnnounced = threading.Event()
            _announcePocketCue(_("Source recording"),self._sourceAnnounced,self._cancel.is_set)
        except Exception as error:
            self._auditionFinished(error)
            return
        threading.Thread(target=self._auditionWorker,args=(self._session,chunks),
            daemon=True,name='PocketVoiceAudition').start()

    def _auditionWorker(self, session, chunks):
        player = None
        audio = None
        error = None
        try:
            session.check()
            source = session.source_pcm(miniaudio)
            session.check()
            player=WavePlayer(channels=2,samplesPerSec=24000,bitsPerSample=16,
                outputDevice=config.conf['audio']['outputDevice'])
            self._player=player
            session.check()
            audio = auditionSupport.Prefetch(session, chunks)
            audio.start()
            # Decode/condition/generate during the cue and the source, but only
            # the consumer below may send Pocket PCM to the playback device.
            _waitPocketCue(session,self._sourceAnnounced)
            player.feed(source)
            # Never PLAY generated Pocket audio until the source has finished.
            player.sync()
            session.check()
            wx.CallAfter(self._setPlaybackStatus,_("Playing Pocket preview..."))
            announced = threading.Event()
            wx.CallAfter(_announcePocketCue,_("Pocket preview"),announced,self._cancel.is_set)
            _waitPocketCue(session,announced)
            for data in audio:
                session.check()
                player.feed(data)
            if not self._cancel.is_set():player.idle()
        except InterruptedError:
            pass
        except Exception as failure:
            if not self._cancel.is_set():
                log.exception('Pocket voice audition failed')
                error=failure
        finally:
            try:
                if player is not None:player.stop()
            except Exception as failure:
                log.exception('Pocket audition playback cleanup failed')
                error=error or failure
            try:
                if hasattr(audio,'close'):audio.close()
            except Exception as failure:
                log.exception('Pocket audition generation cleanup failed')
                error=error or failure
            self._player=None
            if self._closing:
                session.close()
                self._removeSource()
            else:
                wx.CallAfter(self._auditionFinished,error)

    def _auditionFinished(self, error):
        self._busy=False
        if self._closing:
            # Close can arrive after the worker queued this callback. It could
            # not release a busy session then, so finish that ownership here.
            if self._session is not None:self._session.close()
            self._session=None
            self._removeSource()
            return
        if error:
            if self._session is not None:self._session.close()
            self._session=None
        if self._idleCallback is not None:
            callback,self._idleCallback=self._idleCallback,None
            self._restartPending=False
            callback(error)
            return
        restart = self._restartPending and not error
        self._restartPending = False
        if restart:
            self.start()
            return
        self._setAuditionStatus(_("Preview failed.") if error else
            (_("Preview stopped.") if self._cancel.is_set() else _("Preview finished.")))
        self._finished(error)

    def takeSession(self):
        if self._busy:raise RuntimeError('Preview is still running')
        self._cleanupSource=False  # The explicit save worker now owns it.
        session,self._session=self._session,None
        return session

    def afterStopped(self, callback):
        """GUI continuation after generation joins; never wait on the GUI thread."""
        if self._closing or self._idleCallback is not None:return False
        if self._busy:
            self._idleCallback=callback
            self.stop()
        else:
            self.stop()
            callback(None)
        return True

    def stop(self):
        self._restartPending = False
        self._cancel.set()
        if self._player is not None:self._player.stop()
        self._setAuditionStatus(_("Preview stopped."))

    def close(self):
        self._closing=True
        self._idleCallback=None
        self.stop()
        if self._session is not None and not self._busy:
            self._session.close()
            self._session=None
        if not self._busy:self._removeSource()

    def _removeSource(self):
        if self._cleanupSource and self._source:
            try:os.remove(self._source)
            except FileNotFoundError:pass
            except OSError:log.debugWarning('Pocket recording temporary cleanup failed',exc_info=True)
            self._cleanupSource=False


class CreatePocketVoiceDialog(wx.Dialog):
    """Explicit Install opens naming/restoration, never a preview action."""
    def __init__(self, parent, suggestedName, focusOnOpen=True):
        super().__init__(parent,title=_("Create Pocket voice"))
        main=wx.BoxSizer(wx.VERTICAL)
        main.Add(wx.StaticText(self,label=_("&Voice name:")),0,wx.ALL,8)
        self.nameEdit=wx.TextCtrl(self,value=suggestedName)
        main.Add(self.nameEdit,0,wx.EXPAND|wx.LEFT|wx.RIGHT|wx.BOTTOM,8)
        self.restoreCheck=wx.CheckBox(self,label=_("&Clean and restore recording with AI"))
        self.restoreCheck.SetValue(False)
        main.Add(self.restoreCheck,0,wx.ALL,8)
        buttons=self.CreateButtonSizer(wx.OK|wx.CANCEL)
        main.Add(buttons,0,wx.EXPAND|wx.ALL,8)
        self.SetSizerAndFit(main)
        self.Bind(wx.EVT_BUTTON,self._save,id=wx.ID_OK)
        if focusOnOpen:self.nameEdit.SetFocus()
        self.CentreOnParent()

    def _save(self, evt):
        if not self.nameEdit.GetValue().strip():
            gui.messageBox(_("Please enter a valid voice name."),_("Error"));return
        self.EndModal(wx.ID_OK)


class ImportPocketVoiceDialog(wx.Dialog):
    """Audition a selected local file; Install continues to the clone dialog."""
    def __init__(self,parent,source,focusOnOpen=True):
        super().__init__(parent,title=_("Import Pocket voice"))
        self.target=dict(parent.target)
        self._closing=False
        self._creationHandled=False
        main=wx.BoxSizer(wx.VERTICAL)
        main.Add(wx.StaticText(self,label=os.path.basename(source)),0,wx.ALL,8)
        self.status=wx.StaticText(self,label=_("Preview plays the source, then Pocket. Uses up to {seconds} seconds.").format(
            seconds=languages.reference_seconds(self.target['bundle'])))
        main.Add(self.status,0,wx.ALL,8)
        self.preview=wx.Button(self,label=_("&Preview"))
        main.Add(self.preview,0,wx.ALL,8)
        buttons=wx.StdDialogButtonSizer()
        self.install=wx.Button(self,wx.ID_OK,label=_("&Install..."))
        cancel=wx.Button(self,wx.ID_CANCEL)
        buttons.AddButton(self.install);buttons.AddButton(cancel);buttons.Realize()
        main.Add(buttons,0,wx.EXPAND|wx.ALL,8)
        self.SetSizerAndFit(main)
        self.audition=PocketVoiceAudition(self.target,
            dict(name=os.path.basename(source),kind='recording',reference_language=self.target['language']),
            source,self._changed,self._finished)
        self.preview.Bind(wx.EVT_BUTTON,lambda evt:self.audition.start())
        self.install.Bind(wx.EVT_BUTTON,self._install)
        cancel.Bind(wx.EVT_BUTTON,self._close)
        self.Bind(wx.EVT_CLOSE,self._close)
        self.Bind(wx.EVT_WINDOW_DESTROY,self._destroyed)
        if focusOnOpen:self.preview.SetFocus()
        self.CentreOnParent()

    def _changed(self,busy,message):
        if self._closing or not self:return
        self.status.SetLabel(message)
        self.preview.SetLabel(_("&Preview stop") if self.audition.playing else _("&Preview"))
        self.install.Enable(True)

    def _finished(self,error):
        if error and not self._closing and self:
            gui.messageBox(_("The voice preview failed.\n\n{error}").format(error=error),_("Preview failed"))

    def _install(self,evt):
        if self._closing:return
        preview,self.audition=self.audition,None
        self._closing=True
        self._creationHandled=True
        source=preview._source
        try:
            self.GetParent()._requestVoiceCreation(source,
                os.path.splitext(os.path.basename(source))[0],preview=preview)
        except Exception:
            preview.close()
            raise
        finally:self.EndModal(wx.ID_OK)

    def _close(self,evt):
        self._closing=True
        if self.audition:self.audition.close()
        if self.IsModal():self.EndModal(wx.ID_CANCEL)
        else:self.Destroy()

    def _destroyed(self,evt):
        if evt.GetEventObject() is self:
            self._closing=True
            if self.audition:self.audition.close()
        evt.Skip()


class RecordPocketVoiceDialog(wx.Dialog):
    """Record one short, local microphone sample for Pocket voice cloning."""

    SAMPLE_RATE = 24000
    CHANNELS = 1
    BITS_PER_SAMPLE = 16
    MAX_SECONDS = 30
    NORMALIZED_PEAK = 10 ** (-1.0 / 20.0)

    def __init__(self, parent, focusOnOpen=True):
        super().__init__(parent, title=_("Record a Pocket voice sample"), size=(520, 260))
        self.MAX_SECONDS = languages.reference_seconds(parent.target['bundle'])
        self._devices = None
        self._captureDevices = []
        self._capture = None
        self._captureGeneratorObject = None
        self._recorded = bytearray()
        self._recording = False
        self._limitScheduled = False
        self._previewPlayer = None
        self._previewToken = 0
        self._closing = False
        self._audition = None
        self._auditionSource = None
        self._sourceTransferred = False
        self._creationHandled = False

        main = wx.BoxSizer(wx.VERTICAL)
        main.Add(wx.StaticText(self, label=_("&Microphone:")), 0, wx.ALL, 8)
        self.microphone = wx.Choice(self)
        main.Add(self.microphone, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.status = wx.StaticText(self, label=_("No recording has been made."))
        main.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        actions = wx.BoxSizer(wx.HORIZONTAL)
        self.record = wx.Button(self, label=_("&Start recording"))
        self.preview = wx.Button(self, label=_("&Preview"))
        actions.Add(self.record, 0, wx.ALL, 5)
        actions.Add(self.preview, 0, wx.ALL, 5)
        main.Add(actions, 0, wx.LEFT | wx.RIGHT, 3)

        buttons = wx.StdDialogButtonSizer()
        self.next = wx.Button(self, wx.ID_OK, label=_("&Install..."))
        cancel = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
        buttons.AddButton(self.next)
        buttons.AddButton(cancel)
        buttons.Realize()
        main.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(main)

        self.record.Bind(wx.EVT_BUTTON, self.onRecord)
        self.preview.Bind(wx.EVT_BUTTON, self.onPreview)
        self.Bind(wx.EVT_BUTTON, self.onNext, self.next)
        self.Bind(wx.EVT_BUTTON, self.onClose, cancel)
        self.Bind(wx.EVT_CLOSE, self.onClose)
        self.Bind(wx.EVT_WINDOW_DESTROY,self._recordingDestroyed)
        self._loadMicrophones()
        self._updateButtons()
        if focusOnOpen:self.microphone.SetFocus()
        self.CentreOnParent()

    def _loadMicrophones(self):
        names = [_('Default microphone')]
        try:
            self._devices = miniaudio.Devices()
            self._captureDevices = self._devices.get_captures()
            names.extend(device.get("name") or _("Unnamed microphone") for device in self._captureDevices)
        except Exception:
            log.exception("Pocket TTS: could not enumerate microphones")
            self._captureDevices = []
        self.microphone.Set(names)
        self.microphone.SetSelection(0)

    def _selectedDeviceId(self):
        selection = self.microphone.GetSelection()
        if selection <= 0:
            return None
        index = selection - 1
        return self._captureDevices[index].get("id") if index < len(self._captureDevices) else None

    def _updateButtons(self):
        hasAudio = bool(self._recorded)
        busy=bool(self._audition and self._audition._busy)
        self.record.SetLabel(_("&Stop recording") if self._recording else _("&Start recording"))
        self.record.Enable(not busy)
        self.preview.SetLabel(_("&Preview stop") if self._audition and self._audition.playing else _("&Preview"))
        self.preview.Enable(hasAudio and not self._recording)
        self.next.Enable(hasAudio and not self._recording)
        self.microphone.Enable(not self._recording and not busy)

    def _captureGenerator(self):
        data = yield
        maximum = self.SAMPLE_RATE * self.CHANNELS * (self.BITS_PER_SAMPLE // 8) * self.MAX_SECONDS
        while True:
            if self._recording:
                remaining = maximum - len(self._recorded)
                if remaining > 0:
                    self._recorded.extend(data[:remaining])
                if len(self._recorded) >= maximum and not self._limitScheduled:
                    self._limitScheduled = True
                    wx.CallAfter(self._finishRecording, True)
            data = yield

    def onRecord(self, evt):
        if self._audition and self._audition._busy:return
        if self._recording:
            self._finishRecording(False)
            return
        self._stopPreview()
        if self._audition:self._audition.close()
        self._audition=None
        self._auditionSource=None
        self._sourceTransferred=False
        self._recorded = bytearray()
        self._limitScheduled = False
        try:
            self._capture = miniaudio.CaptureDevice(
                input_format=miniaudio.SampleFormat.SIGNED16,
                nchannels=self.CHANNELS,
                sample_rate=self.SAMPLE_RATE,
                device_id=self._selectedDeviceId(),
                app_name="Sonata Sherpa Voices",
            )
            self._captureGeneratorObject = self._captureGenerator()
            next(self._captureGeneratorObject)
            self._recording = True
            self._capture.start(self._captureGeneratorObject)
        except Exception as error:
            self._recording = False
            self._closeCapture()
            log.exception("Pocket TTS: microphone recording could not start")
            gui.messageBox(
                _("Recording could not start.\n\n{error}").format(error=error),
                _("Recording error"),
            )
        self._updateButtons()

    def _closeCapture(self):
        capture = self._capture
        self._capture = None
        self._captureGeneratorObject = None
        if capture:
            try:
                capture.close()
            except Exception:
                log.debugWarning("Pocket TTS: could not close microphone", exc_info=True)

    def _finishRecording(self, reachedLimit=False):
        if not self._recording:
            return
        self._recording = False
        self._closeCapture()
        self._levelRecording()
        duration = len(self._recorded) / float(self.SAMPLE_RATE * self.CHANNELS * 2)
        self.status.SetLabel(_("Recording complete: {seconds:.1f} seconds.").format(seconds=duration))
        self._updateButtons()
        import ui
        ui.message(_("Recording complete."))

    def _levelRecording(self):
        """Level active speech while preserving silence and preventing clipping."""
        if not self._recorded:
            return
        samples = np.frombuffer(bytes(self._recorded), dtype="<i2").astype(np.float64) / 32768.0
        frameSize = max(1, int(self.SAMPLE_RATE * 0.020))
        frameCount = int(np.ceil(len(samples) / frameSize))
        padded = np.pad(samples, (0, frameCount * frameSize - len(samples)))
        blocks = padded.reshape(frameCount, frameSize)
        rms = np.sqrt(np.mean(blocks * blocks, axis=1) + 1e-12)
        peaks = np.max(np.abs(blocks), axis=1)
        active = rms >= 10 ** (-45.0 / 20.0)
        if not np.any(active):
            log.info("Pocket TTS recorder: captured silence; speech leveling skipped")
            return
        targetRms = float(np.max(rms[active]))
        targetPeak = self.NORMALIZED_PEAK
        requestedGain = np.ones(frameCount)
        requestedGain[active] = np.minimum.reduce((
            targetRms / rms[active],
            targetPeak / np.maximum(peaks[active], 1e-12),
            np.full(int(np.sum(active)), 8.0),
        ))
        # Never raise silence or low room tone. Smooth active gain changes to
        # avoid clicks while still following natural changes in speech level.
        smoothedGain = np.ones(frameCount)
        for index, wanted in enumerate(requestedGain):
            previous = smoothedGain[index - 1] if index else 1.0
            coefficient = 0.45 if wanted < previous else 0.18
            smoothedGain[index] = previous + coefficient * (wanted - previous)
        centers = (np.arange(frameCount) + 0.5) * frameSize
        sampleGain = np.interp(
            np.arange(len(samples)),
            centers,
            smoothedGain,
            left=smoothedGain[0],
            right=smoothedGain[-1],
        )
        leveled = samples * sampleGain
        peak = float(np.max(np.abs(leveled))) if leveled.size else 0.0
        if peak > targetPeak:
            leveled *= targetPeak / peak
        output = np.clip(np.rint(leveled * 32768.0), -32768, 32767).astype("<i2")
        self._recorded = bytearray(output.tobytes())
        log.info(
            "Pocket TTS recorder: speech leveled to %.2f dBFS peak; active gain range %.3fx to %.3fx; clipped samples=%d",
            20.0 * float(np.log10(max(float(np.max(np.abs(output.astype(np.int32)))) / 32768.0, 1e-12))),
            float(np.min(smoothedGain[active])),
            float(np.max(smoothedGain[active])),
            int(np.sum(np.abs(output.astype(np.int32)) >= 32767)),
        )

    def onPreview(self, evt):
        if not self._recorded:
            return
        if self._audition is None:
            self._audition=PocketVoiceAudition(self.GetParent().target,
                dict(name='Recording',kind='recording',reference_language=self.GetParent().target['language']),
                self.saveRecording(),self._recordPreviewChanged,self._recordPreviewFinished,cleanupSource=True)
        self._audition.start()

    def _recordPreviewChanged(self,busy,message):
        if self._closing or not self:return
        self.status.SetLabel(message);self._updateButtons()

    def _recordPreviewFinished(self,error):
        if error and not self._closing and self:
            gui.messageBox(_("The recording preview failed.\n\n{error}").format(error=error),_("Preview failed"))

    def _stopPreview(self):
        if self._audition:self._audition.stop()
        self._updateButtons()

    def saveRecording(self):
        if self._auditionSource:return self._auditionSource
        fd, path = tempfile.mkstemp(prefix="sonata-pocket-recording-", suffix=".wav")
        os.close(fd)
        with wave.open(path, "wb") as output:
            output.setnchannels(self.CHANNELS)
            output.setsampwidth(self.BITS_PER_SAMPLE // 8)
            output.setframerate(self.SAMPLE_RATE)
            output.writeframes(bytes(self._recorded))
        self._auditionSource=path
        return path

    def takeSession(self):
        self._sourceTransferred=True
        return self._audition.takeSession() if self._audition else None

    def _recordingDestroyed(self,evt):
        if evt.GetEventObject() is self:
            self._closing=True
            if self._audition:self._audition.close()
            if self._auditionSource and not self._sourceTransferred and not self._audition:
                try:os.remove(self._auditionSource)
                except OSError:pass
        evt.Skip()

    def onNext(self, evt):
        if self._closing or not self._recorded or self._recording:
            return
        self._stopPreview()
        source=self.saveRecording()
        preview,self._audition=self._audition,None
        self._sourceTransferred=True
        self._creationHandled=True
        self._closing=True
        try:
            self.GetParent()._requestVoiceCreation(source,_detectedUserName(),
                cleanupSource=True,preserveRecordedSource=True,preview=preview)
        except Exception:
            if preview:preview.close()
            else:
                try:os.remove(source)
                except OSError:pass
            raise
        finally:self.EndModal(wx.ID_OK)

    def onClose(self, evt):
        if self._closing:
            return
        self._closing = True
        self._recording = False
        self._closeCapture()
        self._stopPreview()
        if self._audition:self._audition.close()
        if self.IsModal():
            self.EndModal(wx.ID_CANCEL)
        else:
            self.Destroy()


class PocketVoiceManagerPanel(SettingsPanel):
    title = _("Sonata Pocket Voice Manager")

    def makeSettings(self, settingsSizer):
        finder = getattr(type(self), 'findPocketModels', None)
        self._models = finder() if callable(finder) else []
        if not self._models:
            raise RuntimeError("No installed Sonata Pocket model is available.")
        self._creationProgress = None
        self._batchProgress = None
        self._batchCancel = None
        self._targetBusy = False

        intro = wx.StaticText(self, label=_("Create, download, and manage Pocket TTS voices."))
        settingsSizer.Add(intro, 0, wx.ALL, 10)
        from gui.guiHelper import BoxSizerHelper
        helper = BoxSizerHelper(self, sizer=settingsSizer)
        self._languageLabels = {m['language']: m['language_name'] for m in self._models}
        self._languageCodes = sorted(self._languageLabels, key=self._languageLabels.get)
        self.languageChoice = helper.addLabeledControl(
            _('&Language:'), wx.Choice,
            choices=[_(self._languageLabels[code]) for code in self._languageCodes])
        self.languageChoice.Bind(wx.EVT_CHOICE, self._onLanguageChanged)
        chosen = self._models[0]
        try:
            import synthDriverHandler
            synth = synthDriverHandler.getSynth()
            active = synth.tts.speech_options.voice.location
            chosen = next((m for m in self._models if m['root'] == active), chosen)
        except (AttributeError, TypeError):
            pass
        try:
            with open(os.path.join(_POCKET_PARAMETER_DIR, 'pocketVoiceManagerTarget.json'), encoding='utf-8') as stream:
                saved = json.load(stream)['root']
            savedTarget = next((m for m in self._models if os.path.normcase(str(m['root'])) == os.path.normcase(saved)), None)
            if savedTarget:
                # Remember the language, not an obsolete hidden model-choice.
                # Prefer the active compatible root when one exists.
                chosen = sources.choose_target(self._models, savedTarget['language'], chosen['root'])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.languageChoice.SetSelection(self._languageCodes.index(chosen['language']))
        self._populateModels(chosen['root'])

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btnAdd = wx.Button(self, label=_("&Add voice..."))
        self.btnGet = wx.Button(self, label=_("&Get voices..."))
        self.btnManage = wx.Button(self, label=_("&Manage installed voices..."))
        self.btnParameters = wx.Button(self, label=_("&Parameters..."))
        self.btnAdd.Bind(wx.EVT_BUTTON, self.onAddVoiceMenu)
        self.btnGet.Bind(wx.EVT_BUTTON, self.onGetVoices)
        self.btnManage.Bind(wx.EVT_BUTTON, self.onManageVoices)
        self.btnParameters.Bind(wx.EVT_BUTTON, self.onParameters)
        for button in (self.btnAdd, self.btnGet, self.btnManage, self.btnParameters):
            buttons.Add(button, 0, wx.ALL, 5)
        settingsSizer.Add(buttons, 0, wx.ALL, 5)

    def _populateModels(self, preferred=None):
        code = self._languageCodes[self.languageChoice.GetSelection()]
        preferred = preferred or getattr(self, 'target', {}).get('root')
        target = sources.choose_target(self._models, code, preferred)
        if target is None:
            raise RuntimeError('No installed Pocket encoder matches the selected language')
        self._selectTarget(target)

    def _selectTarget(self, target):
        self.target = dict(target)
        self.voices_dir = os.fspath(target['root'] / 'voices')
        self.onnx_dir = os.fspath(target['models_dir'])
        self.tokenizer_path = os.fspath(target['tokenizer'])
        self.pocket_bundle = target['bundle']
        self.preview_text = languages.preview_text(self.pocket_bundle, target['language'])
        os.makedirs(self.voices_dir, exist_ok=True)

    def _onLanguageChanged(self, evt):
        if not self._targetBusy:
            self._populateModels()
            self._saveTarget()

    def _saveTarget(self):
        try:
            os.makedirs(_POCKET_PARAMETER_DIR, exist_ok=True)
            path = os.path.join(_POCKET_PARAMETER_DIR, 'pocketVoiceManagerTarget.json')
            with open(path + '.tmp', 'w', encoding='utf-8') as stream:
                json.dump({'root': str(self.target['root'])}, stream)
            os.replace(path + '.tmp', path)
        except OSError:
            log.debugWarning('Pocket TTS: could not save manager target', exc_info=True)

    def _setTargetBusy(self, busy):
        self._targetBusy = bool(busy)
        for name in ('languageChoice', 'btnGet', 'btnManage', 'btnParameters'):
            control = getattr(self, name, None)
            if control is not None:
                control.Enable(not busy)

    def onGetVoices(self, evt):
        with GetPocketVoicesDialog(self) as dialog:
            dialog.ShowModal()

    def onManageVoices(self, evt):
        if not _loadPocketEngine():
            gui.messageBox(_("The Pocket engine could not be loaded."), _("Error"))
            return
        with ManagePocketVoicesDialog(self) as dialog:
            dialog.ShowModal()

    def onParameters(self, evt):
        with PocketParametersDialog(self) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                _savePocketParameters(dialog.getChanges())
            except Exception:
                log.exception("Pocket TTS: could not save generation parameters")
                gui.messageBox(_("The Pocket parameters could not be saved."), _("Error"))
                return
        import ui
        ui.message(_("Pocket parameters saved."))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_installed_voices(self):
        """Return supported embedding and saved-state voice filenames."""
        if not os.path.exists(self.voices_dir):
            return []
        try:
            return [
                f for f in os.listdir(self.voices_dir)
                if os.path.splitext(f)[1].casefold() in {".npy", ".safetensors"}
            ]
        except Exception:
            return []

    def _refresh_ui(self):
        """Installed voices are read directly from Dan's Pocket voices folder."""
        return

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def onAddVoiceMenu(self, evt):
        menu = wx.Menu()
        recordItem = menu.Append(wx.ID_ANY, _("&Record a voice..."))
        fileItem = menu.Append(wx.ID_ANY, _("Add from &audio file..."))
        directoryItem = menu.Append(wx.ID_ANY, _("Add voices from &directory..."))
        menu.Bind(wx.EVT_MENU, self.onRecordVoice, recordItem)
        menu.Bind(wx.EVT_MENU, self.onAddVoice, fileItem)
        menu.Bind(wx.EVT_MENU, self.onAddDirectory, directoryItem)
        try:
            self.btnAdd.PopupMenu(menu, (0, self.btnAdd.GetSize().height))
        finally:
            menu.Destroy()

    def onRecordVoice(self, evt):
        if not _loadPocketEngine():
            gui.messageBox(
                _("The Pocket cloning engine could not be loaded. Check the NVDA log for details."),
                _("Error"),
            )
            return
        if not _loadRecordingSupport():
            gui.messageBox(_("Microphone recording support could not be loaded."), _("Recording error"))
            return
        audio_src = None
        audition = None
        try:
            with RecordPocketVoiceDialog(self) as recordDialog:
                if recordDialog.ShowModal() != wx.ID_OK:
                    return
                if recordDialog._creationHandled:return
                audio_src = recordDialog.saveRecording()
                audition = recordDialog.takeSession()
            suggestedName = _detectedUserName()
            self._requestVoiceCreation(
                audio_src,
                suggestedName,
                cleanupSource=True,
                preserveRecordedSource=True,
                audition=audition,
            )
            audio_src = None
        finally:
            if audio_src:
                try:
                    os.remove(audio_src)
                except OSError:
                    pass

    def onAddVoice(self, evt):
        """Encode an audio file on a worker thread and save a validated .npy embedding."""
        if not _loadPocketEngine():
            gui.messageBox(
                _("The Pocket cloning engine could not be loaded. Check the NVDA log for details."),
                _("Error"),
            )
            return

        wildcard = _("Audio files (*.wav;*.flac;*.ogg;*.mp3;*.m4a;*.webm)|*.wav;*.flac;*.ogg;*.mp3;*.m4a;*.webm|All files (*.*)|*.*")
        with wx.FileDialog(
            self,
            message=_("Select a voice sample"),
            wildcard=wildcard,
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as fd:
            if fd.ShowModal() != wx.ID_OK:
                return
            audio_src = fd.GetPath()

        suggested_name = os.path.splitext(os.path.basename(audio_src))[0]
        with ImportPocketVoiceDialog(self,audio_src) as previewDialog:
            if previewDialog.ShowModal()!=wx.ID_OK:return
            if previewDialog._creationHandled:return
            audition=previewDialog.audition.takeSession()
        self._requestVoiceCreation(audio_src, suggested_name, cleanupSource=False,audition=audition)

    def _requestVoiceCreation(
        self,
        audio_src,
        suggested_name,
        cleanupSource=False,
        preserveRecordedSource=False,
        audition=None,
        preview=None,
    ):
        def discard():
            if audition is not None:audition.close()
            if preview is not None:preview.close()
            # A recorder preview owns its temporary WAV until its generation
            # thread joins. Never remove that source underneath the encoder.
            if cleanupSource and preview is None:
                try:os.remove(audio_src)
                except OSError:pass
        if preview is not None:preview.stop()
        with CreatePocketVoiceDialog(self, suggested_name) as createDialog:
            if createDialog.ShowModal() != wx.ID_OK:
                discard()
                return
            voice_name = createDialog.nameEdit.GetValue().strip()
            restore_requested = createDialog.restoreCheck.GetValue()

        if restore_requested and not restorationHelper.isInstalled():
            result = gui.messageBox(
                _("AI speech restoration must be downloaded or upgraded before use. "
                  "This installs checked ONNX model files and restoration components, without PyTorch. "
                  "The download is about 1.5 GB. Your existing restoration is kept until the upgrade succeeds. Install it now?"),
                _("Install AI speech restoration"),
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
            )
            if result != wx.YES:
                discard()
                return

        # Keep filenames predictable and prevent path traversal or accidental subdirectories.
        invalid_chars = '<>:"/\\|?*'
        voice_name = ''.join('_' if c in invalid_chars else c for c in voice_name).strip(' .')
        if not voice_name:
            gui.messageBox(_("Please enter a valid voice name."), _("Error"))
            discard()
            return

        dest_path = os.path.join(self.voices_dir, f"{voice_name}.npy")
        replacement = _confirmPocketVoiceReplacement(dest_path, voice_name)
        if replacement is None:
            discard()
            return

        self.btnAdd.Disable()
        self._setTargetBusy(True)
        self.btnAdd.SetLabel(_("Creating voice…"))
        if restore_requested:
            self._showCreationProgress(
                _("Preparing AI speech restoration…"),
                _("AI speech restoration"),
            )
        else:
            import ui
            ui.message(_("Creating voice clone."))

        def begin(error):
            if not self:
                discard()
                return
            if error:
                discard()
                self._voiceCreationFinished(False,voice_name,str(error))
                return
            session=audition
            if preview is not None:
                session=preview.takeSession()
                preview.close()
            threading.Thread(target=self._createVoiceWorker,
                args=(audio_src,dest_path,voice_name,restore_requested,cleanupSource,
                    preserveRecordedSource,session,replacement),
                name="PocketTTSVoiceCreator",daemon=True).start()
        if preview is not None:
            if not preview.afterStopped(begin):
                discard()
                self._voiceCreationFinished(False,voice_name,_("Preview stopped."))
        else:begin(None)

    def _createVoiceWorker(
        self,
        audio_src,
        dest_path,
        voice_name,
        restore_requested,
        cleanupSource=False,
        preserveRecordedSource=False,
        audition=None,
        replacement=None,
    ):
        """Create and validate the embedding without blocking NVDA's GUI thread."""
        temp_path = dest_path + ".tmp.npy"
        source_temp_path = None
        restored_path = None
        try:
            def restore(source):
                if not restorationHelper.isInstalled():
                    restorationHelper.install(self._workerProgress)
                return restorationHelper.restore(source,self._workerProgress)['enhanced']
            if audition is None:
                audition=_newAuditionSession(self.target,
                    dict(name=voice_name,kind='recording',reference_language=self.target['language']),
                    audio_src,restore if restore_requested else None)
            # A dialog-owned cancellation flag must not cancel the transferred
            # session merely because its preview window has now been destroyed.
            audition.cancel_check=None
            audition.set_restoration(restore if restore_requested else None)
            if audition.target['bundle']!=self.pocket_bundle or os.path.normcase(str(audition.target['root']))!=os.path.normcase(str(self.target['root'])):
                raise ValueError('The audition belongs to another Pocket model')
            embedding=audition.encode()
            clone_source=str(audition.voice_wav)
            tts=audition.engine
            if restore_requested:
                preserved_restored=os.path.splitext(dest_path)[0]+'-resemble-enhanced.wav'
                shutil.copy2(clone_source,preserved_restored)
            log.info('Pocket TTS: saving target-encoded audition; bundle=%s source=%r',self.pocket_bundle,clone_source)
            if not isinstance(embedding, np.ndarray):
                raise ValueError("The voice encoder did not return a NumPy array.")
            if embedding.ndim != 3 or embedding.shape[0] != 1 or embedding.shape[1] < 1 or embedding.shape[-1] != tts.conditioning_dim or not np.isfinite(embedding).all():
                raise ValueError("The generated voice embedding is empty or contains invalid values.")

            np.save(temp_path, embedding)
            loaded = np.load(temp_path, allow_pickle=False)
            if loaded.shape != embedding.shape or loaded.dtype != embedding.dtype:
                raise ValueError("The saved voice embedding failed validation.")

            if preserveRecordedSource:
                source_path = os.path.splitext(dest_path)[0] + "-source.wav"
                source_temp_path = source_path + ".tmp"
                shutil.copy2(audio_src, source_temp_path)
                with wave.open(source_temp_path, "rb") as recorded:
                    if recorded.getnframes() <= 0:
                        raise ValueError("The saved source recording contains no audio frames.")
                os.replace(source_temp_path, source_path)
                source_temp_path = None
            languages.write_metadata(temp_path, self.pocket_bundle, {'target_language': self.target['language']},
                reference_windows=getattr(audition,'reference_windows',None),
                reference_tuning=getattr(audition,'reference_tuning',None),native_variants=getattr(audition,'native_variants',None))
            _commitPocketVoice(temp_path, dest_path, tts, replacement,retain_backup=True)
            wx.CallAfter(self._voiceCreationFinished, True, voice_name, None)
        except Exception as e:
            log.exception(f"Pocket TTS: Voice creation failed: {e}")
            try:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception:
                pass
            try:
                if source_temp_path and os.path.exists(source_temp_path):
                    os.remove(source_temp_path)
            except Exception:
                pass
            wx.CallAfter(self._voiceCreationFinished, False, voice_name, str(e))
        finally:
            try:languages.metadata_path(temp_path).unlink(missing_ok=True)
            except OSError:log.debugWarning('Pocket temporary metadata cleanup deferred',exc_info=True)
            if audition is not None:audition.close()
            for path in (restored_path,):
                if path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            if cleanupSource:
                try:
                    os.remove(audio_src)
                except OSError:
                    pass

    @staticmethod
    def _safeVoiceName(name):
        invalid_chars = '<>:"/\\|?*'
        return ''.join('_' if c in invalid_chars else c for c in name).strip(' .')

    def onAddDirectory(self, evt):
        if not _loadPocketEngine():
            gui.messageBox(
                _("The Pocket cloning engine could not be loaded. Check the NVDA log for details."),
                _("Error"),
            )
            return
        with wx.DirDialog(self, message=_("Select a directory of voice recordings"), style=wx.DD_DIR_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            directory = dialog.GetPath()
        supported = {".wav", ".flac", ".ogg"}
        recordings = []
        seenNames = set()
        duplicates = []
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.name.casefold())
        except OSError as error:
            gui.messageBox(_("The directory could not be read.\n\n{error}").format(error=error), _("Directory error"))
            return
        for entry in entries:
            if not entry.is_file() or os.path.splitext(entry.name)[1].lower() not in supported:
                continue
            name = self._safeVoiceName(os.path.splitext(entry.name)[0])
            key = name.casefold()
            if not name or key in seenNames:
                duplicates.append(entry.name)
                continue
            seenNames.add(key)
            recordings.append((entry.path, name, os.path.join(self.voices_dir, name + ".npy")))
        if not recordings:
            gui.messageBox(_("No supported WAV, FLAC, or OGG recordings were found in that directory."), _("No recordings found"))
            return
        replacementCount = sum(os.path.exists(destination) for source, name, destination in recordings)
        replacements={destination:languages.voice_bank_state(destination) for source,name,destination in recordings}
        message = _(
            "Create {count} Pocket voices from this directory? AI restoration is not applied during directory import. To restore a recording, add it individually and select Clean and restore recording with AI."
        ).format(count=len(recordings))
        if replacementCount:
            message += "\n\n" + _(
            "{count} matching installed voices will be replaced only after each new voice has been created and validated. Previous banks and metadata will be kept in the hidden .sonata-pocket-bank-backups folder."
            ).format(count=replacementCount)
        if duplicates:
            message += "\n\n" + _("{count} duplicate or invalid names will be skipped.").format(count=len(duplicates))
        if gui.messageBox(message, _("Add voices from directory"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION) != wx.YES:
            return
        self.btnAdd.Disable()
        self._setTargetBusy(True)
        self.btnAdd.SetLabel(_("Creating voices..."))
        self._batchCancel = threading.Event()
        self._batchProgress = wx.ProgressDialog(
            _("Creating Pocket voices"),
            _("Preparing directory cloning..."),
            maximum=len(recordings),
            parent=self,
            style=wx.PD_APP_MODAL | wx.PD_CAN_ABORT | wx.PD_AUTO_HIDE,
        )
        threading.Thread(
            target=self._createDirectoryWorker,
            args=(recordings, duplicates, self._batchCancel, replacements),
            daemon=True,
            name="PocketTTSDirectoryVoiceCreator",
        ).start()

    def _createDirectoryWorker(self, recordings, duplicates, cancel, replacements=None):
        completed = []
        failed = []
        try:
            tts = PocketTTSCpp(
                models_dir=self.onnx_dir,
                language=self.pocket_bundle,
                tokenizer_path=self.tokenizer_path,
                precision="int8",
                lsd_steps=4,
            )
            for index, (audio_src, voice_name, dest_path) in enumerate(recordings, 1):
                if cancel.is_set():
                    break
                progressAcknowledged = threading.Event()
                wx.CallAfter(
                    self._updateBatchProgress,
                    index - 1,
                    len(recordings),
                    voice_name,
                    progressAcknowledged,
                )
                progressAcknowledged.wait()
                if cancel.is_set():
                    break
                temp_path = dest_path + ".tmp.npy"
                session = None
                try:
                    replacement=(replacements[dest_path] if replacements is not None
                        else languages.voice_bank_state(dest_path))
                    if self.pocket_bundle=='english_2026-04'or languages.clone_reference_support().supported(self.pocket_bundle)or self.target.get('native_english'):
                        session=_newAuditionSession(self.target,
                            dict(name=voice_name,kind='recording',reference_language=self.target['language']),
                            audio_src,cancel_check=cancel.is_set)
                        session.engine=tts
                        embedding=session.encode()
                    else:
                        embedding=tts.encode_voice(audio_src) # Preserve existing non-English input.
                    if not isinstance(embedding, np.ndarray):
                        raise ValueError("The voice encoder did not return a NumPy array.")
                    if embedding.ndim != 3 or embedding.shape[0] != 1 or embedding.shape[1] < 1 or embedding.shape[-1] != tts.conditioning_dim or not np.isfinite(embedding).all():
                        raise ValueError("The generated voice embedding is empty or contains invalid values.")
                    np.save(temp_path, embedding)
                    loaded = np.load(temp_path, allow_pickle=False)
                    if loaded.shape != embedding.shape or loaded.dtype != embedding.dtype:
                        raise ValueError("The saved voice embedding failed validation.")
                    languages.write_metadata(temp_path, self.pocket_bundle, {'target_language': self.target['language']},
                        reference_windows=getattr(session,'reference_windows',None),
                        reference_tuning=getattr(session,'reference_tuning',None),native_variants=getattr(session,'native_variants',None))
                    _commitPocketVoice(temp_path,dest_path,tts,replacement,cancel.is_set,retain_backup=True)
                    completed.append(voice_name)
                except InterruptedError:
                    cancel.set()
                    try:
                        if os.path.exists(temp_path):os.remove(temp_path)
                    except OSError:pass
                    break
                except Exception as error:
                    log.exception("Pocket TTS: directory cloning failed for %r" % voice_name)
                    failed.append((voice_name, str(error)))
                    try:
                        if os.path.exists(temp_path):
                            os.remove(temp_path)
                    except OSError:
                        pass
                finally:
                    try:languages.metadata_path(temp_path).unlink(missing_ok=True)
                    except OSError:pass
                    if session is not None:
                        session.engine=None  # This worker owns the shared encoder.
                        session.close()
        except Exception as error:
            log.exception("Pocket TTS: directory cloning engine failed")
            failed.append((_("Directory cloning"), str(error)))
        finally:
            try:
                tts.close()
            except Exception:
                pass
        wx.CallAfter(self._directoryCreationFinished, completed, failed, duplicates, cancel.is_set())

    def _updateBatchProgress(self, completed, total, voice_name, acknowledged=None):
        dialog = self._batchProgress
        try:
            if not dialog:
                if self._batchCancel:
                    self._batchCancel.set()
                return
            result = dialog.Update(
                completed,
                _("Cloning {current} of {total}: {name}").format(
                    current=min(completed + 1, total), total=total, name=voice_name,
                ),
            )
            keepGoing = result[0] if isinstance(result, tuple) else bool(result)
            if not keepGoing and self._batchCancel:
                self._batchCancel.set()
        except Exception:
            log.debugWarning("Pocket TTS: directory progress dialog could not be updated", exc_info=True)
            if self._batchCancel:
                self._batchCancel.set()
        finally:
            if acknowledged:
                acknowledged.set()

    def _directoryCreationFinished(self, completed, failed, duplicates, cancelled):
        self._setTargetBusy(False)
        dialog = self._batchProgress
        self._batchProgress = None
        self._batchCancel = None
        if dialog:
            try:
                dialog.Destroy()
            except Exception:
                pass
        self.btnAdd.Enable()
        self.btnAdd.SetLabel(_("&Add voice..."))
        if completed:
            try:
                _refreshActivePocketDriver(self.voices_dir)
            except Exception:
                log.exception("Pocket TTS: could not refresh voices after directory cloning")
        summary = _("{count} voices created.").format(count=len(completed))
        if failed:
            summary += "\n" + _("{count} voices failed. Details were written to the NVDA log.").format(count=len(failed))
        if duplicates:
            summary += "\n" + _("{count} duplicate or invalid names were skipped.").format(count=len(duplicates))
        if cancelled:
            summary += "\n" + _("Directory cloning was cancelled.")
        gui.messageBox(summary, _("Directory cloning complete"))

    def _showCreationProgress(self, message, title):
        self._closeCreationProgress()
        style = wx.PD_APP_MODAL
        self._creationProgress = wx.ProgressDialog(
            title,
            message,
            maximum=100,
            parent=self,
            style=style,
        )
        self._creationProgress.Pulse(message)

    def _updateCreationProgress(self, message):
        self.btnAdd.SetLabel(message)
        if self._creationProgress:
            try:
                self._creationProgress.Pulse(message)
            except Exception:
                pass

    def _workerProgress(self, message):
        wx.CallAfter(self._updateCreationProgress, _(message))

    def _closeCreationProgress(self):
        dialog = self._creationProgress
        self._creationProgress = None
        if dialog:
            try:
                dialog.Destroy()
            except Exception:
                pass

    def _setCreationStatus(self, label):
        self._updateCreationProgress(label)

    def _voiceCreationFinished(self, success, voice_name, error):
        """Update the accessible UI after the worker thread exits."""
        self._setTargetBusy(False)
        self._closeCreationProgress()
        self.btnAdd.Enable()
        self.btnAdd.SetLabel(_("&Add voice..."))
        if success:
            self._refresh_ui()
            try:
                _refreshActivePocketDriver(
                    self.voices_dir,
                )
            except Exception:
                log.exception("Pocket TTS: could not refresh voices after cloning")
                gui.messageBox(
                    _("The voice was created, but the active speech voice list could not be refreshed."),
                    _("Voice created"),
                )
                return
            gui.messageBox(
                _("Voice '{name}' was created and is ready to use.").format(name=voice_name),
                _("Voice cloning complete"),
            )
        else:
            # The complete traceback is already written to the NVDA log.  Keep the
            # dialog short so a failing Pocket synthesizer is not asked to speak
            # several screens of Python diagnostics.
            summary = error or _("Unknown AI restoration error.")
            if "PermissionError" in summary and "checkpoints" in summary:
                summary = _("Resemble Enhance could not access its model folder.")
            elif "Traceback" in summary or len(summary) > 500:
                lines = [line.strip() for line in summary.splitlines() if line.strip()]
                summary = lines[-1] if lines else _("AI restoration failed.")
            gui.messageBox(
                _("The voice could not be created.\n\n{error}\n\nFull details were written to the NVDA log.").format(error=summary),
                _("Error"),
            )

    def onRenameVoice(self, evt):
        """Rename the selected .npy file on disk."""
        old_filename = self.voiceList.GetStringSelection()
        new_name = self.nameEdit.GetValue().strip()
        if not old_filename or not new_name:
            return

        old_path = os.path.join(self.voices_dir, old_filename)
        new_path = os.path.join(self.voices_dir, f"{new_name}.npy")

        try:
            os.rename(old_path, new_path)
            self._refresh_ui()
            gui.messageBox(
                _("Voice renamed to '{name}'.").format(name=new_name),
                _("Success"),
            )
        except Exception as e:
            gui.messageBox(f"Failed to rename:\n{e}", _("Error"))

    def onRemoveVoice(self, evt):
        """Delete the selected .npy file after confirmation."""
        sel = self.voiceList.GetStringSelection()
        if not sel:
            return

        if (
            gui.messageBox(
                _("Are you sure you want to remove the voice '{name}'?").format(name=sel),
                _("Confirm"),
                wx.YES_NO | wx.ICON_QUESTION,
            )
            == wx.YES
        ):
            try:
                os.remove(os.path.join(self.voices_dir, sel))
                self._refresh_ui()
            except Exception as e:
                log.error(f"Pocket TTS: Error removing voice: {e}")

    def onVoiceSelect(self, evt):
        """Populate the name field when a voice is selected."""
        filename = self.voiceList.GetStringSelection()
        if filename:
            self.nameEdit.SetValue(os.path.splitext(filename)[0])

    def onSave(self):
        pass

class ManagePocketVoicesDialog(wx.Dialog):
    def __init__(self, panel):
        super().__init__(panel, title=_("Manage installed Pocket voices"), size=(520, 390))
        self.panel = panel
        self._closing = False
        self._previewActive = False
        self._previewToken = 0
        self._previewCancel = None
        self._previewPlayer = None
        self._previewEngine = None
        self._previewEngineError = None
        self._previewEngineReady = threading.Event()
        self._previewEngineLock = threading.Lock()
        self._previewThread = None
        main = wx.BoxSizer(wx.VERTICAL)
        main.Add(wx.StaticText(self, label=_("&Installed voices:")), 0, wx.ALL, 8)
        self.voiceList = wx.ListCtrl(
            self,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_NO_HEADER,
        )
        self.voiceList.InsertColumn(0, _("Installed voices"), width=470)
        main.Add(self.voiceList, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.preview = wx.Button(self, label=_("&Preview"))
        self.rename = wx.Button(self, label=_("&Rename..."))
        self.remove = wx.Button(self, label=_("&Delete"))
        for button in (self.preview, self.rename, self.remove):
            buttons.Add(button, 0, wx.ALL, 5)
        main.Add(buttons, 0, wx.ALL, 3)
        main.Add(self.CreateButtonSizer(wx.CLOSE), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(main)
        self.preview.Bind(wx.EVT_BUTTON, self.onPreview)
        self.rename.Bind(wx.EVT_BUTTON, self.onRename)
        self.remove.Bind(wx.EVT_BUTTON, self.onRemove)
        self.voiceList.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda e: self.updateButtons())
        self.voiceList.Bind(wx.EVT_LIST_ITEM_ACTIVATED, self.onPreview)
        self.Bind(wx.EVT_BUTTON, self.onClose, id=wx.ID_CLOSE)
        self.Bind(wx.EVT_CLOSE, self.onClose)
        self.refresh()
        self.CentreOnParent()
        threading.Thread(
            target=self._warmPreviewEngine,
            daemon=True,
            name="PocketPreviewEngineWarmup",
        ).start()

    def refresh(self, selectName=None):
        previousIndex = self.voiceList.GetFirstSelected()
        previousFiles = getattr(self, '_voiceFiles', ())
        if selectName is None and 0 <= previousIndex < len(previousFiles):
            selectName = previousFiles[previousIndex]
        voices = self.panel._get_installed_voices()
        self._voiceFiles = voices
        self.voiceList.DeleteAllItems()
        for index, filename in enumerate(voices):
            self.voiceList.InsertItem(index, os.path.splitext(filename)[0])
        if voices:
            index = (voices.index(selectName) if selectName in voices else
                min(max(previousIndex, 0), len(voices) - 1))
            self.voiceList.Select(index)
            self.voiceList.Focus(index)
            self.voiceList.EnsureVisible(index)
        self.updateButtons()

    def selected(self):
        index = self.voiceList.GetFirstSelected()
        return self._voiceFiles[index] if 0 <= index < len(self._voiceFiles) else ""

    def updateButtons(self):
        enabled = bool(self.selected())
        self.preview.Enable(enabled and bool(self.panel.preview_text))
        self.rename.Enable(enabled and not self._previewActive)
        self.remove.Enable(enabled and not self._previewActive)
        self.preview.SetLabel(_("&Preview stop") if self._previewActive else _("&Preview"))
        if enabled and self.panel.preview_text:
            self.preview.SetDefault()

    def onPreview(self, evt):
        if self._previewActive:
            self._stopPreview()
            return
        if not self.panel.preview_text:
            gui.messageBox(_("No built-in preview text is available for this model's language. Cloning and voice management are still available."), _("Pocket voice preview"))
            return
        filename = self.selected()
        if not filename:
            return
        self._previewToken += 1
        token = self._previewToken
        cancel = threading.Event()
        self._previewCancel = cancel
        self._previewActive = True
        self.updateButtons()
        self._previewThread = threading.Thread(
            target=self._previewWorker,
            args=(filename, token, cancel),
            daemon=True,
            name="PocketInstalledVoicePreview",
        )
        self._previewThread.start()

    def _warmPreviewEngine(self):
        try:
            if not _loadPocketEngine():
                raise RuntimeError("The Pocket preview engine could not be loaded.")
            engine = PocketTTSCpp(
                models_dir=self.panel.onnx_dir,
                language=self.panel.pocket_bundle,
                tokenizer_path=self.panel.tokenizer_path,
                precision="int8",
                **_loadPocketParameters(self.panel.pocket_bundle, _parameterMetadata(self.panel.target)),
            )
            if not self._closing:
                self._previewEngine = engine
            else:
                engine.close()
        except Exception as error:
            self._previewEngineError = error
            log.exception("Pocket TTS: preview engine warmup failed")
        finally:
            self._previewEngineReady.set()

    @staticmethod
    def _splitPreviewText(text, target=180, maximum=220):
        """Use the same natural-boundary chunk sizes as normal Pocket speech."""
        import re
        text = " ".join(str(text).split())
        spans = []
        for span in re.split(r"(?<=[.!?\u2026;:,])\s+", text):
            while len(span) > maximum:
                cut = span.rfind(" ", 0, maximum + 1)
                if cut < 1:
                    cut = maximum
                spans.append(span[:cut].strip())
                span = span[cut:].strip()
            if span:
                spans.append(span)
        result, current = [], ""
        for span in spans:
            candidate = span if not current else current + " " + span
            if current and len(candidate) > maximum:
                result.append(current)
                current = span
            else:
                current = candidate
            if len(current) >= target or current.endswith((".", "!", "?", "\u2026")):
                result.append(current)
                current = ""
        if current:
            result.append(current)
        return result

    def _previewWorker(self, filename, token, cancel):
        error = None
        try:
            self._previewEngineReady.wait()
            if self._closing or cancel.is_set():
                return
            if self._previewEngineError:
                raise self._previewEngineError
            engine = self._previewEngine
            if engine is None:
                raise RuntimeError("The Pocket preview engine is unavailable.")
            bankPath = os.path.join(self.panel.voices_dir, filename)
            player = WavePlayer(
                channels=1,
                samplesPerSec=24000,
                bitsPerSample=16,
                outputDevice=config.conf["audio"]["outputDevice"],
            )
            self._previewPlayer = player
            with self._previewEngineLock:
                for text in self._splitPreviewText(self.panel.preview_text):
                    if cancel.is_set() or self._closing:
                        break
                    for audio in engine.stream(
                        text=text,
                        voice=bankPath,
                        target_buffer_sec=0.25,
                        cancel_check=cancel.is_set,
                        playback_speed=1.0,
                    ):
                        if cancel.is_set() or self._closing:
                            break
                        pcm = np.clip(audio, -1.0, 1.0)
                        player.feed((pcm * 32767).astype(np.int16).tobytes())
                if not cancel.is_set() and not self._closing:
                    player.sync()
        except Exception as ex:
            if not cancel.is_set() and not self._closing:
                error = ex
                log.exception("Pocket TTS: installed voice preview failed")
        finally:
            self._previewPlayer = None
            self._previewThread = None
            if not self._closing:
                wx.CallAfter(self._previewFinished, token, error, cancel.is_set())

    def _previewFinished(self, token, error, cancelled=False):
        if token != self._previewToken or self._closing:
            return
        self._previewActive = False
        self._previewCancel = None
        self.updateButtons()
        if error and not cancelled:
            gui.messageBox(_("The voice preview failed.\n\n{error}").format(error=error), _("Preview voice"))

    def _stopPreview(self):
        self._previewToken += 1
        cancel = self._previewCancel
        if cancel:
            cancel.set()
        player = self._previewPlayer
        if player:
            try:
                player.stop()
            except Exception:
                log.debugWarning("Pocket TTS: could not stop preview player", exc_info=True)
        self._previewActive = False
        self._previewCancel = None
        self.updateButtons()

    def onClose(self, evt):
        if self._closing:
            return
        self._closing = True
        self._stopPreview()
        previewThread = self._previewThread
        if previewThread and previewThread is not threading.current_thread():
            previewThread.join(5.0)
        engine = self._previewEngine
        self._previewEngine = None
        if engine is not None and previewThread and previewThread.is_alive():
            def closeAfterPreview():
                previewThread.join()
                try:
                    engine.close()
                except Exception:
                    log.debugWarning("Pocket TTS: could not close delayed preview engine", exc_info=True)
            threading.Thread(
                target=closeAfterPreview,
                daemon=True,
                name="PocketPreviewEngineCleanup",
            ).start()
        elif engine is not None:
            try:
                engine.close()
            except Exception:
                log.debugWarning("Pocket TTS: could not close preview engine", exc_info=True)
        gc.collect()
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()

    def _renameCompanionFiles(self, oldName, newName):
        failures = []
        for suffix in ("-source.wav", "-resemble-enhanced.wav", ".pocket-voice.json"):
            oldPath = os.path.join(self.panel.voices_dir, oldName + suffix)
            newPath = os.path.join(self.panel.voices_dir, newName + suffix)
            if not os.path.exists(oldPath) or os.path.abspath(oldPath) == os.path.abspath(newPath):
                continue
            try:
                os.replace(oldPath, newPath)
            except OSError as error:
                log.exception("Pocket TTS: could not rename companion recording %r", oldPath)
                failures.append((oldPath, error))
        return failures

    def _removeCompanionFiles(self, name):
        failures = []
        for suffix in ("-source.wav", "-resemble-enhanced.wav", ".pocket-voice.json"):
            path = os.path.join(self.panel.voices_dir, name + suffix)
            if not os.path.exists(path):
                continue
            try:
                os.remove(path)
            except OSError as error:
                log.exception("Pocket TTS: could not remove companion recording %r", path)
                failures.append((path, error))
        return failures

    def onRename(self, evt):
        oldFile = self.selected()
        if not oldFile:
            return
        oldName = os.path.splitext(oldFile)[0]
        with wx.TextEntryDialog(self, _("Enter the new voice name:"), _("Rename voice"), oldName) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            newName = dialog.GetValue().strip()
        invalid = '<>:"/\\|?*'
        newName = ''.join('_' if c in invalid else c for c in newName).strip(' .')
        if not newName:
            gui.messageBox(_("Please enter a valid voice name."), _("Error"))
            return
        newFile = newName + os.path.splitext(oldFile)[1]
        oldPath = os.path.join(self.panel.voices_dir, oldFile)
        newPath = os.path.join(self.panel.voices_dir, newFile)
        if os.path.exists(newPath) and os.path.normcase(oldPath) != os.path.normcase(newPath):
            gui.messageBox(_("A voice with that name already exists."), _("Rename voice"))
            return
        if os.path.abspath(oldPath) == os.path.abspath(newPath):
            return
        try:
            if os.path.normcase(oldPath) == os.path.normcase(newPath):
                os.replace(oldPath, newPath)
                try:
                    _refreshActivePocketDriver(
                        self.panel.voices_dir,
                        renamedFromFilename=oldFile,
                        renamedToFilename=newFile,
                    )
                except Exception:
                    os.replace(newPath, oldPath)
                    _refreshActivePocketDriver(
                        self.panel.voices_dir,
                        renamedFromFilename=newFile,
                        renamedToFilename=oldFile,
                    )
                    raise
            else:
                # Keep the old bank valid until the helper has selected the new
                # path. A failed refresh removes the copy and leaves speech intact.
                shutil.copy2(oldPath, newPath)
                try:
                    _refreshActivePocketDriver(
                        self.panel.voices_dir,
                        excludedFilenames=(oldFile,),
                        renamedFromFilename=oldFile,
                        renamedToFilename=newFile,
                    )
                except Exception:
                    os.remove(newPath)
                    raise
                os.remove(oldPath)
            removePocketSizeCompanions(oldPath)
            companionFailures = self._renameCompanionFiles(oldName, newName)
            self.refresh(newFile)
            import ui
            ui.message(_("Voice renamed to '{name}'.").format(name=newName))
            if companionFailures:
                gui.messageBox(
                    _("The voice was renamed, but one or more associated recordings could not be renamed. Details were written to the NVDA log."),
                    _("Voice renamed"),
                )
        except Exception as error:
            log.exception("Pocket TTS: could not rename voice")
            gui.messageBox(_("The voice could not be renamed.\n\n{error}").format(error=error), _("Error"))

    def onRemove(self, evt):
        filename = self.selected()
        if not filename:
            return
        voices = self.panel._get_installed_voices()
        if filename not in voices:
            self.refresh()
            return
        if len(voices) <= 1:
            gui.messageBox(
                _("PocketTTS must retain at least one voice. Install another voice before deleting this one."),
                _("Cannot delete voice"),
            )
            return
        name = os.path.splitext(filename)[0]
        if gui.messageBox(_("Delete the voice '{name}'?").format(name=name), _("Delete voice"), wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING) != wx.YES:
            return
        bankPath = os.path.join(self.panel.voices_dir, filename)
        bankDeleted = False
        try:
            self._previewEngineReady.wait()
            engine = self._previewEngine
            if self._previewEngineError:
                raise self._previewEngineError
            if engine is None:
                raise RuntimeError("The Pocket preview engine is unavailable.")
            cachePath = engine.cache_path_for_voice(bankPath)
            # The production helper stops generation and adopts a bank map
            # without this voice before acknowledging this refresh. Also wait
            # for a cancelled preview to leave its engine lock before cleanup.
            _refreshActivePocketDriver(
                self.panel.voices_dir,
                excludedFilenames=(filename,),
            )
            with self._previewEngineLock:
                removePocketSizeCompanions(bankPath)
                try:
                    os.remove(pocketFilesystemPath(cachePath))
                except FileNotFoundError:
                    pass
                # Cache failures must leave the source bank available. Missing
                # generated data is safely rebuilt on its next use.
                os.remove(pocketFilesystemPath(bankPath))
                bankDeleted = True
            if self._removeCompanionFiles(name):
                raise OSError(_("One or more associated recordings could not be removed. Details were written to the NVDA log."))
            self.refresh()
            import ui
            ui.message(_("Voice '{name}' was deleted.").format(name=name))
        except Exception as error:
            log.exception("Pocket TTS: could not remove voice")
            try:
                # Restore availability if removal failed before bank deletion;
                # after deletion rediscovery must not advertise a missing bank.
                _refreshActivePocketDriver(self.panel.voices_dir)
            except Exception:
                log.exception("Pocket TTS: could not refresh voices after removal failure")
            self.refresh()
            if bankDeleted:
                message = _("The voice was deleted, but cleanup could not be completed.\n\n{error}")
            else:
                message = _("The voice could not be deleted.\n\n{error}")
            gui.messageBox(message.format(error=error), _("Error"))


class GetPocketVoicesDialog(wx.Dialog):
    def __init__(self, panel):
        super().__init__(panel, title=_("Get Pocket voices"), size=(750, 650), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.panel = panel
        self.catalog = []
        self.busy = False
        self._statePreview = False
        self._audition = None
        self._auditionItem = None
        self._installPending = False
        # Closing this modal dialog must not retarget an in-flight download if
        # the parent language/model selection is subsequently changed.
        self.target = dict(panel.target)
        self.targets = [dict(t) for t in panel._models
            if sources.code(t['language']) == sources.code(self.target['language'])]
        self._selectedTarget = None
        self._voicesDir = os.path.join(self.target['root'], 'voices')
        self._catalogToken = 0
        self._catalogCancel = threading.Event()
        self._catalogReadLock = threading.Lock()
        self._catalogBranches = {}
        self._catalogReaders = {}
        self._catalogResetting = False
        self._closing = False
        self._cancel = threading.Event()
        self._previewPlayer = None
        main = wx.BoxSizer(wx.VERTICAL)
        self.status = wx.StaticText(self, label=_("Loading available voices..."))
        main.Add(self.status, 0, wx.ALL, 8)
        main.Add(wx.StaticText(self, label=_("&Speakers:")), 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        speakerRow = wx.BoxSizer(wx.HORIZONTAL)
        self.voiceList = wx.TreeCtrl(self, style=wx.TR_HAS_BUTTONS | wx.TR_LINES_AT_ROOT | wx.TR_SINGLE | wx.TR_HIDE_ROOT)
        self.voiceList.SetName(_("Speakers"))
        speakerRow.Add(self.voiceList, 1, wx.EXPAND)
        paging = wx.BoxSizer(wx.VERTICAL)
        self.previousPage = wx.Button(self, label=_("&Back: speakers"))
        self.nextPage = wx.Button(self, label=_("&Next speakers"))
        paging.Add(self.previousPage, 0, wx.ALL, 4)
        paging.Add(self.nextPage, 0, wx.ALL, 4)
        speakerRow.Add(paging, 0, wx.LEFT, 4)
        main.Add(speakerRow, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        main.Add(wx.StaticText(self, label=_("&Details:")), 0, wx.ALL, 8)
        self.details = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 130))
        main.Add(self.details, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.preview = wx.Button(self, label=_("&Preview"))
        self.install = wx.Button(self, label=_("&Install voice"))
        buttons.Add(self.preview, 0, wx.ALL, 5)
        buttons.Add(self.install, 0, wx.ALL, 5)
        main.Add(buttons, 0, wx.ALL, 3)
        main.Add(self.CreateButtonSizer(wx.CLOSE), 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(main)
        self.preview.Bind(wx.EVT_BUTTON, self.onPreview)
        self.install.Bind(wx.EVT_BUTTON, self.onInstall)
        self.previousPage.Bind(wx.EVT_BUTTON, lambda evt: self._page(-1))
        self.nextPage.Bind(wx.EVT_BUTTON, lambda evt: self._page(1))
        self.voiceList.Bind(wx.EVT_TREE_SEL_CHANGED, self._selectionChanged)
        self.voiceList.Bind(wx.EVT_TREE_ITEM_EXPANDING, self._expandCatalogLanguage)
        self.voiceList.Bind(wx.EVT_TREE_ITEM_EXPANDED, self._catalogExpansionChanged)
        self.voiceList.Bind(wx.EVT_TREE_ITEM_COLLAPSED, self._catalogExpansionChanged)
        self.voiceList.Bind(wx.EVT_KEY_DOWN, self._catalogKeyDown)
        self.voiceList.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.onInstall)
        self.Bind(wx.EVT_CLOSE, self.onClose)
        self.Bind(wx.EVT_BUTTON, self.onClose, id=wx.ID_CLOSE)
        self.updateButtons()
        self.CentreOnParent()
        self._reloadCatalog()

    def onClose(self, evt):
        self._closing = True
        self._cancel.set()
        if self._audition:self._audition.close()
        if getattr(self, '_catalogCancel', None) is not None:
            self._catalogCancel.set()
        for cancel in self._catalogReaders.values():
            cancel.set()
        self._catalogReaders.clear()
        self._catalogBranches.clear()
        if self._previewPlayer is not None:
            self._previewPlayer.stop()
        winsound.PlaySound(None, winsound.SND_PURGE)
        if self.IsModal():
            self.EndModal(wx.ID_CLOSE)
        else:
            self.Destroy()

    def _reloadCatalog(self, evt=None):
        self._catalogCancel.set()
        for cancel in self._catalogReaders.values():
            cancel.set()
        self._catalogReaders.clear()
        self._catalogBranches.clear()
        self._catalogCancel = threading.Event()
        self._catalogToken += 1
        token = self._catalogToken
        self.catalog = []
        self._catalogResetting = True
        try:
            self.voiceList.DeleteAllItems()
        finally:
            self._catalogResetting = False
        self.updateButtons()
        threading.Thread(target=self._loadCatalogWorker, args=(token,), daemon=True, name="PocketVoiceCatalog").start()

    def selected(self):
        if not self or self._closing or getattr(self, '_catalogResetting', False) or not self.voiceList:
            return None
        node = self.voiceList.GetSelection()
        item = self.voiceList.GetItemData(node) if node.IsOk() else None
        return item if item and item.get('kind') in ('recording', 'state', 'bundled') else None

    def _selectionChanged(self, evt):
        if not self or self._closing or getattr(self, '_catalogResetting', False) or not self.voiceList:
            return
        item = self.selected()
        self._selectedTarget = sources.choose_target(item.get('targets', ()), item['reference_language'], self.target['root']) if item else None
        node = self.voiceList.GetSelection()
        data = self.voiceList.GetItemData(node) if node.IsOk() else None
        speaker = data.get('_catalogGroup', {}).get('_speaker') if data else None
        if speaker:
            details = '%s\n%s\n%s\n%s: %d' % (speaker['name'], speaker['source'], speaker['evidence'], _("Recordings"), speaker['recordings'])
        else:
            details = sources.details(item) if item else ''
        self.details.ChangeValue(details)
        self.updateButtons()

    def _pagingState(self):
        if getattr(self, '_catalogResetting', False):
            return None
        node = self.voiceList.GetSelection()
        if node.IsOk():
            state = self.voiceList.GetItemData(node)
            if state and '_catalogGroup' in state and self.voiceList.IsExpanded(node):
                return state
            parent = self.voiceList.GetItemParent(node)
            if parent.IsOk():
                state = self.voiceList.GetItemData(parent)
                if state and '_catalogGroup' in state:
                    return state
        root = self.voiceList.GetRootItem()
        return self.voiceList.GetItemData(root) if root.IsOk() else None

    def _updatePaging(self):
        if not self or self._closing:
            return
        state = self._pagingState()
        recordings = bool(state and state['_catalogGroup'].get('_speaker'))
        self.previousPage.SetLabel(_("&Back: recordings") if recordings else _("&Back: speakers"))
        self.nextPage.SetLabel(_("&Next recordings") if recordings else _("&Next speakers"))
        if state and state['loading']:
            # Do not disable the button the user just activated and let Windows
            # move focus to Details. Reentry is rejected by _page while loading.
            return
        ready = bool(state and state.get('loaded') and not state['loading'])
        self.previousPage.Enable(ready and state['start'] > 0)
        self.nextPage.Enable(ready and state.get('more', False))

    def _catalogExpansionChanged(self, evt):
        evt.Skip()
        wx.CallAfter(self._updatePaging)

    def _page(self, direction):
        state = self._pagingState()
        if not state or state['loading'] or not state.get('loaded'):
            return
        start = state['start'] + direction * 100
        if start < 0 or (direction > 0 and not state.get('more')):
            return
        node = state['node']
        root = self.voiceList.GetRootItem()
        # Remove selection before deleting its native item, without moving
        # keyboard focus away from the actual Previous/Next button.
        if node != root:
            self.voiceList.SelectItem(node)
        else:
            self.voiceList.UnselectAll()
        state['select_page'] = True
        state['expand_after_load'] = node != root
        self._startCatalogPage(node, state, start)

    def _showCatalogLanguage(self, group):
        if self._closing:
            return
        for cancel in self._catalogReaders.values():
            cancel.set()
        self._catalogReaders.clear()
        self._catalogBranches.clear()
        self._catalogToken += 1
        self._catalogResetting = True
        try:
            self.voiceList.DeleteAllItems()
            root = self.voiceList.AddRoot(_("Available voices"))
        finally:
            self._catalogResetting = False
        state = dict(_catalogGroup=group, loading=False, nodes=[], start=0,
            key=id(root), node=root)
        self.voiceList.SetItemData(root, state)
        self._catalogBranches[state['key']] = state
        self.details.ChangeValue('')
        self._selectedTarget = None
        self._startCatalogPage(root, state, 0)

    def _catalogKeyDown(self, evt):
        # A Left Arrow during the asynchronous first expansion withdraws the
        # expansion intent; completion must not reopen it behind the user.
        if evt.GetKeyCode() == wx.WXK_LEFT:
            node = self.voiceList.GetSelection()
            state = self.voiceList.GetItemData(node) if node.IsOk() else None
            if state and '_catalogGroup' in state:
                state['expand_after_load'] = False
        evt.Skip()

    def updateButtons(self):
        item = self.selected()
        selectable = item is not None and not item.get('unavailable_reason') and self._selectedTarget is not None
        pending = getattr(self,'_installPending',False)
        enabled = selectable and not self.busy and not pending
        audition_busy = bool(self._audition and self._audition._busy)
        previewing=bool((self._audition and self._audition._busy) or
            (self.busy and getattr(self,'_statePreview',False)))
        self.preview.Enable((enabled or previewing) and not pending)
        playing=bool((self._audition and self._audition.playing) or
            (self.busy and getattr(self,'_statePreview',False)))
        self.preview.SetLabel(_("&Preview stop") if playing else _("&Preview"))
        self.install.Enable(selectable and not pending and (not self.busy or
            (audition_busy and item.get('kind','recording')=='recording')))
        self._updatePaging()
        # Keep the tree enabled so Windows cannot move focus to Details when
        # Preview/Install becomes unavailable. Busy handlers prevent reentry;
        # the running operation owns its independent target snapshot.
        if enabled:
            self.install.SetDefault()

    def _loadCatalogWorker(self, token):
        try:
            catalog = load_installed_catalog(self.targets)
            wx.CallAfter(self._catalogLoaded, token, catalog, None)
        except Exception as error:
            log.exception("Pocket TTS: could not load downloadable voice catalog")
            wx.CallAfter(self._catalogLoaded, token, [], error)

    def _catalogLoaded(self, token, catalog, error):
        if not self or self._closing or token != self._catalogToken:
            return
        # The parent manager already chose the installed model/language. Do
        # not expose a second selector or silently fall through to English.
        self.catalog = [g for g in catalog if sources.code(g['language']) == sources.code(self.target['language'])]
        if self.catalog:
            self._showCatalogLanguage(self.catalog[0])
            self.status.SetLabel(_("Choose a speaker. Expand a speaker for alternate recordings."))
        else:
            self.status.SetLabel(_("Available voices could not be loaded.") if error else _("No voices are available."))
        self.updateButtons()

    def _expandCatalogLanguage(self, evt):
        if not self or self._closing:
            return
        node = evt.GetItem()
        data = self.voiceList.GetItemData(node)
        if not data or '_catalogGroup' not in data or data.get('loaded'):
            evt.Skip()
            return
        data['expand_after_load'] = True
        if not data['loading']:
            self._startCatalogPage(node, data, 0)
        # MSW cannot expand a childless lazy item. Complete that SAME first
        # request after population, rather than requiring a second Right Arrow.
        evt.Veto()

    def _startCatalogPage(self, node, data, start):
        data['loading'] = True
        data['loaded'] = False
        key = data['key']
        previous = self._catalogReaders.pop(key, None)
        if previous is not None:
            previous.set()
        for child in data['nodes']:
            self._discardCatalogBranch(child)
            if child.IsOk():
                self.voiceList.Delete(child)
        data['nodes'] = []
        data['start'] = start
        self._updatePaging()
        group = dict(data['_catalogGroup'], index_start=start, index_limit=501, _branchKey=key)
        cancel = threading.Event()
        self._catalogReaders[key] = cancel
        # Language -> speaker -> recordings, each level populated on demand.
        # One reader and one acknowledged batch keep the event queue bounded.
        threading.Thread(target=self._readCatalogLanguage,
            args=(self._catalogToken, node, group, cancel),
            daemon=True, name='PocketLanguageRecordings').start()

    def _discardCatalogBranch(self, node):
        """Invalidate descendants BEFORE their native tree items are deleted."""
        cancel = self._catalogReaders.pop(id(node), None)
        if cancel is not None:
            cancel.set()
        state = self._catalogBranches.pop(id(node), None)
        if state is not None:
            for child in state['nodes']:
                self._discardCatalogBranch(child)

    def _readCatalogLanguage(self, token, node, group, cancel):
        branch_key = group.get('_branchKey', id(node))
        def check():
            if cancel.is_set():
                raise InterruptedError('Recording catalog closed')
        def deliver(batch):
            acknowledged = threading.Event()
            def append_current():
                if cancel.is_set():
                    acknowledged.set()
                else:
                    self._appendCatalogBatch(token, node, batch, acknowledged, branch_key)
            wx.CallAfter(append_current)
            while not acknowledged.wait(.1):
                check()
        try:
            with self._catalogReadLock:
                check()
                batch = []
                count = 0
                more = False
                directory = sources.speaker_directory()
                if group.get('_speaker'):
                    stream = directory.group_recordings(group['_speaker'], group['language'],
                        group['index_targets'], sources.source_shards(),
                        start=group['index_start'], limit=101, check=check)
                else:
                    stream = directory.merged_groups(group['language'], group['items'],
                        start=group['index_start'], limit=101, check=check)
                for item in stream:
                    if count == 100:
                        more = True
                        break
                    if (not group.get('_speaker') and item.get('recordings') == 1
                            and item.get('identity_status') != 'unidentified'):
                        original = next(directory.group_recordings(item, group['language'],
                            group['index_targets'], sources.source_shards(), limit=1, check=check))
                        item = dict(original, _singleSpeaker=item['name'])
                    elif group.get('_speaker'):
                        item = dict(item, _catalogNumber=group['index_start']+count+1)
                    batch.append(item)
                    count += 1
                    if len(batch) == 32:
                        deliver(batch)
                        batch = []
                if batch:
                    deliver(batch)
                check()
                def finish_current():
                    if not cancel.is_set():
                        self._finishCatalogPage(token, node, group.get('index_start', 0), more, branch_key)
                wx.CallAfter(finish_current)
        except InterruptedError:
            pass
        except Exception:
            log.exception('Pocket TTS: indexed language recordings could not be loaded')
            def fail_current():
                if not cancel.is_set():
                    self._catalogLanguageFailed(token, node, branch_key)
            wx.CallAfter(fail_current)

    def _appendCatalogBatch(self, token, node, batch, acknowledged, branch_key=None):
        try:
            branch_key = id(node) if branch_key is None else branch_key
            if not self or self._closing or token != self._catalogToken or branch_key not in self._catalogBranches:
                return
            # Never select a leaf, move focus, retarget a model, or freeze the
            # whole tree while adding records. Close/navigation remain live.
            for item in batch:
                state = self.voiceList.GetItemData(node)
                parent_group = state['_catalogGroup']
                branch = not parent_group.get('_speaker') and '_singleSpeaker' not in item
                if branch:
                    unknown = item['identity_status'] == 'unidentified'
                    label = _("Unidentified speakers") if unknown else item['name']
                    label += ' — ' + (_("1 recording") if item['recordings'] == 1 else
                        _("{count} recordings").format(count=item['recordings']))
                    data = {'_catalogGroup': dict(parent_group, _speaker=item), 'loading': False, 'nodes': [], 'start': 0}
                else:
                    label = item.get('_singleSpeaker')
                    if not label:
                        label = _("Recording {number}").format(number=item.get('_catalogNumber', 1))
                        if item.get('recording_style'):
                            label += ' — ' + item['recording_style']
                        if item.get('duration_seconds'):
                            label += ' — %.1f s' % item['duration_seconds']
                    if sources.is_inferred(item):
                        label += ' — ' + _('language unconfirmed')
                    data = item
                leaf = self.voiceList.AppendItem(node, label)
                self.voiceList.SetItemData(leaf, data)
                if branch:
                    data['key'] = id(leaf)
                    data['node'] = leaf
                    self._catalogBranches[id(leaf)] = data
                    self.voiceList.SetItemHasChildren(leaf, True)
                if isinstance(state, dict):
                    state['nodes'].append(leaf)
        finally:
            acknowledged.set()

    def _finishCatalogPage(self, token, node, start, more, branch_key=None):
        branch_key = id(node) if branch_key is None else branch_key
        if not self or self._closing or token != self._catalogToken or branch_key not in self._catalogBranches:
            return
        state = self.voiceList.GetItemData(node)
        state['loading'] = False
        state['loaded'] = True
        state['more'] = more
        if state.pop('expand_after_load', False):
            self.voiceList.Expand(node)
        if state.pop('select_page', False) and state['nodes']:
            self.voiceList.SelectItem(state['nodes'][0])
        self._updatePaging()

    def _catalogLanguageFailed(self, token, node, branch_key=None):
        branch_key = id(node) if branch_key is None else branch_key
        if self and not self._closing and token == self._catalogToken:
            if branch_key in self._catalogBranches:
                state = self.voiceList.GetItemData(node)
                state['loading'] = False
                self._updatePaging()
            self.status.SetLabel(_("Available voices could not be loaded."))

    def _download(self, item, path):
        languages.download(item, path, network.urlopen, self._cancel.is_set)

    def onPreview(self, evt):
        if getattr(self,'_installPending',False):return
        if self._audition and self._audition._busy:
            self._audition.start();return
        if self.busy and getattr(self,'_statePreview',False):
            self._cancel.set()
            if self._previewPlayer is not None:self._previewPlayer.stop()
            return
        item = self.selected()
        if not item:
            return
        self._start(item,install=False)

    def _previewRecording(self,item):
        if (self._audition and self._auditionItem==dict(item)
                and self._audition.target==self.target):
            self._audition.start()
            return
        if self._audition:self._audition.close()
        self._auditionItem=dict(item)
        self._audition=PocketVoiceAudition(self.target,item,None,self._previewChanged,self._previewFinished)
        self._audition.start()

    def _previewChanged(self,busy,message):
        if self._closing or not self:return
        self.busy=busy or getattr(self,'_installPending',False)
        self.status.SetLabel(message)
        self.updateButtons()

    def _previewFinished(self,error):
        if getattr(self,'_installPending',False):return
        if error and not self._closing and self:
            gui.messageBox(_("The voice preview failed.\n\n{error}").format(error=error),_("Preview failed"))

    def _takeAudition(self,item,target):
        audition=self._audition
        if not audition:return None
        self._audition=None
        previous=self._auditionItem or {}
        matches=(sources.source_key(previous)==sources.source_key(item) and
            previous.get('id')==item.get('id') and previous.get('source_revision')==item.get('source_revision') and
            audition.target['bundle']==target['bundle'] and
            os.path.normcase(str(audition.target['root']))==os.path.normcase(str(target['root'])))
        session=audition.takeSession() if matches else None
        audition.close()
        return session

    def onInstall(self, evt):
        item = self.selected()
        preview=getattr(self,'_audition',None)
        preview_busy=bool(preview and preview._busy)
        if (not item or self._selectedTarget is None or getattr(self,'_installPending',False)
                or (self.busy and not preview_busy)):
            return
        if item.get('kind','recording')!='recording':
            if self.busy:return
            self._start(item,install=True);return
        item = _catalogRecordingItem(item)
        chosen=dict(self._selectedTarget)
        self._installPending=True
        self.updateButtons()
        if preview is not None:preview.stop()
        queued=False
        try:
            suggested_name = item['name']
            speaker = item.get('speaker_name')
            if (isinstance(speaker, str) and speaker.strip()
                    and item.get('speaker_identity_status') not in (None, '', 'unidentified')):
                suggested_name = speaker.strip()
            with CreatePocketVoiceDialog(self,suggested_name) as dialog:
                if dialog.ShowModal()!=wx.ID_OK:return
                name=dialog.nameEdit.GetValue().strip()
                restore=dialog.restoreCheck.GetValue()
            install_item = dict(item, name=name)
            replacement = _confirmPocketVoiceReplacement(_catalogVoiceDestination(chosen, install_item), name)
            if replacement is None:return
            if restore and not restorationHelper.isInstalled():
                if gui.messageBox(_("AI speech restoration must be downloaded or upgraded before use. "
                        "This installs checked ONNX model files and restoration components, without PyTorch. "
                        "The download is about 1.5 GB. Your existing restoration is kept until the upgrade succeeds. Install it now?"),
                        _("Install AI speech restoration"),wx.YES_NO|wx.NO_DEFAULT|wx.ICON_QUESTION)!=wx.YES:return
            def begin(error):
                if not self or getattr(self,'_closing',False):
                    if preview is not None:preview.close()
                    return
                self._installPending=False
                self.busy=False
                audition=None
                try:
                    if error:raise error
                    audition=self._takeAudition(item,chosen)
                    if restore and audition is None:audition=_newAuditionSession(chosen,item)
                    self._selectedTarget=chosen
                    if not self._start(install_item,install=True,audition=audition,restore=restore,replacement=replacement):
                        if audition is not None:audition.close()
                except Exception as failure:
                    if audition is not None:audition.close()
                    gui.messageBox(_("The voice operation failed.\n\n{error}").format(error=failure),_("Error"))
                finally:
                    if not self.busy:self.updateButtons()
            queued=True
            if preview is not None:
                if not preview.afterStopped(begin):queued=False
            else:begin(None)
        finally:
            if not queued:
                self._installPending=False
                self.busy=bool(self._audition and self._audition._busy)
                self.updateButtons()

    def _start(self, item, install, audition=None, restore=False, replacement=None):
        # List activation can still arrive while the buttons are disabled.
        if self.busy:
            return
        if item.get('unavailable_reason'):
            return
        if self._selectedTarget is None:
            return
        item = _catalogRecordingItem(item)
        # Snapshot the explicit compatible installed target before starting.
        self.target = dict(self._selectedTarget)
        if sources.code(item['reference_language']) != sources.code(self.target['language']):
            return
        if not install and item.get('kind','recording')=='recording':
            self._previewRecording(item);return True
        self._voicesDir = os.path.join(self.target['root'], 'voices')
        if install and replacement is None:
            replacement = _confirmPocketVoiceReplacement(_catalogVoiceDestination(self.target,item),sources.safe_name(item))
            if replacement is None:return
        self.busy = True
        self._statePreview = not install
        self._cancel.clear()
        self.updateButtons()
        self.status.SetLabel(_("Installing voice...") if install else _("Downloading preview..."))
        threading.Thread(target=self._worker, args=(item, install, audition, restore, replacement), daemon=True, name="PocketVoiceDownload").start()
        return True

    def _worker(self, item, install, audition=None, restore=False, replacement=None):
        engine = None
        try:
            cancelled = self._cancel.is_set
            if cancelled():
                raise InterruptedError('Pocket voice operation cancelled')
            with tempfile.TemporaryDirectory(prefix="pocketVoice-") as tempDir:
                kind = item.get('kind', 'recording')
                if not _loadPocketEngine():
                    raise RuntimeError("The Pocket cloning engine could not be loaded.")
                voiceName = sources.safe_name(item)
                if install and kind=='recording'and audition is None:
                    audition=_newAuditionSession(self.target,item,cancel_check=cancelled)
                suffix = '.safetensors' if kind == 'state' else (os.path.splitext(item['file'])[1] if kind == 'bundled' else '.npy')
                destPath = os.path.join(self._voicesDir if install else tempDir, voiceName + suffix)
                if replacement is None and any(os.path.exists(os.path.splitext(destPath)[0] + ext) for ext in ('.npy', '.safetensors')):
                    raise FileExistsError("A voice with this name is already installed.")
                if (kind == 'recording' or not install) and audition is None:
                    engine = PocketTTSCpp(models_dir=self.target['models_dir'], tokenizer_path=self.target['tokenizer'], language=self.target['bundle'], precision="int8", **_loadPocketParameters(self.target['bundle'], _parameterMetadata(self.target)))
                if cancelled():
                    raise InterruptedError('Pocket voice operation cancelled')
                prepared=None
                if audition is not None:
                    audition.cancel_check=cancelled
                    if restore:audition.set_restoration(self._restoreCatalogSource)
                    if os.path.normcase(str(audition.target['root']))!=os.path.normcase(str(self.target['root'])):
                        raise ValueError('The audition belongs to another installed model')
                    prepared=audition.installation_input()
                    engine=audition.engine
                languages.install_bank(dict(item, target_language=self.target['language']), destPath,
                    self.target['bundle'], network.urlopen, engine, cancelled, prepared=prepared,
                    commit=(lambda candidate,dest:_commitPocketVoice(candidate,dest,engine,replacement,cancelled)) if install else None)
                if not install:
                    # Saved states have no recording to play; audition them with
                    # the actual selected language/model and its native text.
                    player = WavePlayer(channels=2, samplesPerSec=24000, bitsPerSample=16,
                                        outputDevice=config.conf['audio']['outputDevice'])
                    self._previewPlayer = player
                    try:
                        for text in ManagePocketVoicesDialog._splitPreviewText(languages.preview_text(self.target['bundle'], self.target['language'])):
                            if cancelled():
                                break
                            for audio in engine.stream(text=text, voice=destPath, target_buffer_sec=0.25,
                                                       cancel_check=cancelled, playback_speed=1.0):
                                if cancelled():
                                    break
                                mono=(np.clip(audio,-1.,1.)*32767).astype('<i2')
                                player.feed(np.repeat(mono[:,None],2,axis=1).tobytes())
                        if not cancelled():
                            player.idle()
                    finally:
                        player.stop()
                        self._previewPlayer = None
                wx.CallAfter(self._finished, None, install, voiceName)
        except InterruptedError:
            wx.CallAfter(self._finished, None, False, item['name'])
        except Exception as error:
            log.exception("Pocket TTS downloadable voice operation failed")
            wx.CallAfter(self._finished, error, install, item["name"])
        finally:
            if audition is not None:
                audition.close()
            elif engine is not None:
                engine.close()

    def _restoreCatalogSource(self,source):
        def progress(message):
            if self._cancel.is_set():raise InterruptedError('Pocket voice operation cancelled')
        if not restorationHelper.isInstalled():restorationHelper.install(progress)
        return restorationHelper.restore(source,progress)['enhanced']

    def _finished(self, error, installed, name):
        self.busy = False
        self._statePreview = False
        # Workers may complete after the user closes/destroys this dialog.
        # Refresh the installed bank independently of any now-deleted controls.
        alive = bool(self) and not getattr(self, '_closing', False)
        if alive:
            self.updateButtons()
        if error:
            if alive:
                self.status.SetLabel(_("Operation failed."))
                gui.messageBox(_("The voice operation failed.\n\n{error}").format(error=error), _("Error"))
        elif installed:
            if alive:
                self.status.SetLabel(_("Voice installed."))
            try:
                _refreshActivePocketDriver(
                    self._voicesDir,
                )
            except Exception:
                log.exception("Pocket TTS: could not refresh voices after installation")
                if alive:
                    gui.messageBox(
                        _("The voice was installed, but the active speech voice list could not be refreshed."),
                        _("Voice installed"),
                    )
                return
            import ui
            # Use NVDA's own deferred, high-priority message API: normal speech
            # can be cancelled by the speaker/settings/focus refresh above.
            getattr(ui, 'delayedMessage', ui.message)(_("Voice '{name}' was installed and is ready to use.").format(name=name))
        elif alive:
            self.status.SetLabel(_("Preview finished."))
