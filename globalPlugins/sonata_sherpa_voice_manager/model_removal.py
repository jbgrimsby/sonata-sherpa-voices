"""Keep NVDA speaking while an installed Sonata model is removed.

This is a Manager/main-thread transaction, not a new synthesizer fallback.
Use NVDA's default driver and the existing helper directory lease. Failed
removal can restore the original selection; successful removal must not.
"""
from pathlib import Path
import sys

from .update_speech import Handoff, location, plain


class LastModelRemoval(Handoff):
    def _external(self):
        # "auto" applies NVDA's system-language default. If loading it fails,
        # NVDA can restore Sonata instead of trying eSpeak, so explicitly try
        # the remaining speaking default too. Never accept the silence driver.
        for name in ('auto', 'espeak'):
            self.handler.setSynth(name, isFallback=True)
            current = self.handler.getSynth()
            if getattr(current, 'name', None) in ('oneCore', 'espeak'):
                self.temporary = current
                return

    def start(self):
        if not self.active or self.client is None:
            raise RuntimeError('The active Sonata model owner could not be verified;no models were removed')
        self.speech.cancelSpeech()
        try:
            self._external()
            if self.temporary is None:
                raise RuntimeError('No speaking NVDA default could be loaded;no models were removed')
            self.lease = self.client.begin_model_update(self.root)
            self.expected = plain(self.conf['speech'].get('sonata_sherpa', {}))
            return self
        except BaseException:
            self.expected = plain(self.conf['speech'].get('sonata_sherpa', {}))
            self.restore()
            raise

    def complete(self):
        """Commit the audible default only after the directory was removed."""
        if self.finished:
            return False
        self.finished = True
        try:
            if self.lease is not None:
                self.client.end_model_update(self.lease)
        finally:
            self.lease = None
            self._remember_default()
        return True

    def _remember_default(self, recreated=False):
        # Respect any intervening user/profile change. Keep all per-model and
        # other synthesizer settings available for a later installation.
        current = self.handler.getSynth()
        same_default = (self.temporary is not None
                        and (current is self.temporary
                             or (recreated and getattr(current, 'name', None) == self.temporary.name)))
        if (same_default
                and tuple(id(p) for p in getattr(self.conf, 'profiles', ())) == self.profiles
                and self.conf['speech'].get('synth') == self.preference
                and plain(self.conf['speech'].get('sonata_sherpa', {})) == self.expected):
            self.conf['speech']['synth'] = current.name

    def restore(self):
        try:
            return super().restore()
        except Exception:
            # A partial filesystem failure can make Sonata un-loadable. Keep
            # the already speaking default rather than saving a broken choice.
            self._remember_default(recreated=True)
            raise


def begin_last_removal(root, installed):
    """Return a handoff only for the final model and an active Sonata driver.

    Multiple profiles beneath the removed directory do not count as another
    installed model. Unrelated active synthesizers are never switched.
    """
    root = Path(root).resolve()
    if any(not Path(item['folder']).resolve().is_relative_to(root) for item in installed):
        return None
    import synthDriverHandler
    if getattr(synthDriverHandler.getSynth(), 'name', None) != 'sonata_sherpa':
        return None
    import config
    import speech
    client = sys.modules.get('synthDrivers.sonata_sherpa.grpc_client')
    return LastModelRemoval(root, synthDriverHandler, speech, config.conf, client).start()


class ModelRemoval(LastModelRemoval):
    """Retire cached handles and commit usable remaining speech,not a restart."""
    def start(self):
        if getattr(self.original,'name',None)!='sonata_sherpa':
            # An inactive retained helper may still own files. Do not cancel or
            # replace another synth just to retire that private helper.
            if self.client is not None:
                self.lease=self.client.begin_model_update(self.root)
            self.expected=plain(self.conf['speech'].get('sonata_sherpa',{}))
            return self
        if self.client is None:
            raise RuntimeError('The active Sonata model owner could not be verified;no models were removed')
        return Handoff.start(self)

    def _owns_choice(self):
        return (tuple(id(p)for p in getattr(self.conf,'profiles',()))==self.profiles
            and self.conf['speech'].get('synth')==self.preference
            and plain(self.conf['speech'].get('sonata_sherpa',{}))==self.expected
            and self.handler.getSynth()is (self.temporary if self.active else self.original))

    def _usable(self,driver):
        voice=location(driver)
        return (getattr(driver,'name',None)=='sonata_sherpa'and voice is not None
            and not Path(voice.location).resolve().is_relative_to(self.root)
            and (Path(voice.location)/getattr(voice,'config_name','voice.json')).is_file())

    def complete(self):
        if self.finished:return False
        owns=self._owns_choice()
        scope=getattr(self.original,'_model_update_speech',None)if self.localModel else None
        replacement=getattr(scope,'voice',None)
        try:
            if self.localModel:self.original.endModelUpdateSpeech(self.lease)
        finally:
            try:
                if self.lease is not None:self.client.end_model_update(self.lease)
            finally:
                self.lease=None;self.finished=True
        if not self.active or not owns:return True
        try:
            if self.localModel:
                if replacement is None:raise RuntimeError('The remaining Sonata model could not be identified')
                current=self.original
                controls={key:getattr(current,key)for key in ('rate','rateBoost','pitch','volume')if hasattr(current,key)}
                current.voice=replacement.key
            else:
                if not self.handler.setSynth('sonata_sherpa',isFallback=True):
                    raise RuntimeError('The removed model is unavailable and remaining Sonata speech could not be loaded')
                current=self.handler.getSynth()
                controls={key:value for key,value in self.settings if key in ('rate','rateBoost','pitch','volume')}
            if not self._usable(current):
                raise RuntimeError('No usable remaining Sonata model was selected')
            for key,value in controls.items():setattr(current,key,value)
            # The deleted manual model cannot be restored. Keep its per-model
            # history, but save the actual remaining selection for next start.
            for key in ('voice','variant','speaker'):
                self.conf['speech']['sonata_sherpa'][key]=getattr(current,key)
            self.conf['speech']['synth']='sonata_sherpa'
            return True
        except Exception:
            self.temporary=None
            self._external()
            self.expected=plain(self.conf['speech'].get('sonata_sherpa',{}))
            self._remember_default()
            raise


def begin_removal(root,installed):
    final=begin_last_removal(root,installed)
    if final is not None:return final
    import synthDriverHandler
    current=synthDriverHandler.getSynth()
    client=sys.modules.get('synthDrivers.sonata_sherpa.grpc_client')
    if getattr(current,'name',None)!='sonata_sherpa'and (client is None or getattr(client,'_process',None)is None):
        return None
    import config
    import speech
    return ModelRemoval(root,synthDriverHandler,speech,config.conf,client).start()
