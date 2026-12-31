# Derived from NVDA nvwave.py, GPL-2.0-or-later; see NOTICE.txt/COPYING.txt.
# Copyright (C) 2007-2025 NV Access Limited and named upstream contributors.
from __future__ import annotations
import typing
import weakref
import time
from ctypes import c_uint, byref, c_void_p, CFUNCTYPE, c_float, c_char_p, cast
from comtypes.hresult import E_INVALIDARG
import garbageHandler
import config
import core
from logHandler import log
from nvwave import AudioPurpose
from winBindings.mmeapi import WAVEFORMATEX as _WAVEFORMATEX
from speech.commands import BreakCommand
from synthDriverHandler import pre_synthSpeak
from . import wasapi
from .com_lifetime import MtaLease
from .wasapi import wasPlay_callback
WAVE_FORMAT_PCM=1

class WavePlayer(garbageHandler.TrackedObject):
    """Synchronously play a stream of audio using WASAPI.
	To use, construct an instance and feed it waveform audio using L{feed}.
	Keeps device open until it is either not available, or WavePlayer is explicitly closed / deleted.
	Will attempt to use the preferred device, if not will fallback to the default device.
	"""
    audioDeviceError_static: bool = False
    _instances = weakref.WeakValueDictionary()
    _IDLE_TIMEOUT: int = 10
    _IDLE_CHECK_INTERVAL: int = 5000
    _isIdleCheckPending: bool = False
    DEFAULT_DEVICE_KEY = typing.cast(str, config.conf.getConfigValidation(('audio', 'outputDevice')).default)
    _silenceDevice: str | None = None

    def __init__(self, channels: int, samplesPerSec: int, bitsPerSample: int, outputDevice: str=DEFAULT_DEVICE_KEY, wantDucking: bool=True, purpose: AudioPurpose=AudioPurpose.SPEECH):
        """Constructor.
		@param channels: The number of channels of audio; e.g. 2 for stereo, 1 for mono.
		@param samplesPerSec: Samples per second (hz).
		@param bitsPerSample: The number of bits per sample.
		@param outputDevice: The name of the audio output device to use, defaults to WasapiWavePlayer.DEFAULT_DEVICE_KEY
		@param wantDucking: if true then background audio will be ducked on Windows 8 and higher
		@param purpose: The purpose of this audio.
		@note: If C{outputDevice} is a name and no such device exists, the default device will be used.
		@raise WindowsError: If there was an error opening the audio output device.
		"""
        self._player = None
        self._mtaLease = None
        self._mtaLease = MtaLease()
        self.channels = channels
        self.samplesPerSec = samplesPerSec
        self.bitsPerSample = bitsPerSample
        format = self._format = _WAVEFORMATEX()
        format.wFormatTag = WAVE_FORMAT_PCM
        format.nChannels = channels
        format.nSamplesPerSec = samplesPerSec
        format.wBitsPerSample = bitsPerSample
        format.nBlockAlign: int = bitsPerSample // 8 * channels
        format.nAvgBytesPerSec = samplesPerSec * format.nBlockAlign
        self._lastActiveTime: float | None = None
        self._audioDucker = None
        if wantDucking:
            import audioDucking
            if audioDucking.isAudioDuckingSupported():
                self._audioDucker = audioDucking.AudioDucker()
        self._purpose = purpose
        if outputDevice == self.DEFAULT_DEVICE_KEY:
            outputDevice = ''
        try:
            self._player = wasapi.wasPlay_create(outputDevice, format, WavePlayer._callback)
            self._doneCallbacks = {}
            self._instances[self._player] = self
            self.open()
        except BaseException:
            # A retained exception traceback must not retain a failed native
            # player or its COM cookie until a later collection cycle.
            self.__del__()
            raise
        self._isPaused: bool = False
        if config.conf['audio']['audioAwakeTime'] > 0 and WavePlayer._silenceDevice != outputDevice:
            if self._silenceDevice is not None:
                wasapi.wasSilence_terminate()
            if config.conf['audio']['audioAwakeTime'] > 0:
                wasapi.wasSilence_init(outputDevice)
                WavePlayer._silenceDevice = outputDevice
        self.enableTrimmingLeadingSilence(purpose is AudioPurpose.SPEECH and config.conf['speech']['trimLeadingSilence'])
        if self._enableTrimmingLeadingSilence:
            self.startTrimmingLeadingSilence()
        self._isLeadingSilenceInserted: bool = False
        pre_synthSpeak.register(self._onPreSpeak)

    @wasPlay_callback
    def _callback(cppPlayer, feedId):
        pyPlayer = WavePlayer._instances[cppPlayer]
        onDone = pyPlayer._doneCallbacks.pop(feedId, None)
        if onDone:
            onDone()

    def __del__(self):
        if not hasattr(self, '_player'):
            return
        if not wasapi:
            return
        if self._player:
            wasapi.wasPlay_destroy(self._player)
            self._player = None
        lease = getattr(self, '_mtaLease', None)
        if lease is not None:
            lease.close()
            self._mtaLease = None
        pre_synthSpeak.unregister(self._onPreSpeak)

    def open(self):
        """Open the output device.
		This will be called automatically when required.
		It is not an error if the output device is already open.
		"""
        try:
            wasapi.wasPlay_open(self._player)
        except OSError:
            log.warning("Couldn't open specified or default audio device. There may be no audio devices.")
            WavePlayer.audioDeviceError_static = True
            raise
        WavePlayer.audioDeviceError_static = False
        self._setVolumeFromConfig()

    def close(self):
        """Close the output device."""
        self.stop()

    def feed(self, data: bytes | c_void_p, size: int | None=None, onDone: typing.Callable | None=None, *, _ownedTicket=None) -> None:
        """Feed a chunk of audio data to be played.
			This will block until there is sufficient space in the buffer.
			However, it will return well before the audio is finished playing.
			This allows for uninterrupted playback as long as a new chunk is fed before
			the previous chunk has finished playing.
			@param data: Waveform audio in the format specified when this instance was constructed.
			@param size: The size of the data in bytes if data is a ctypes pointer.
				If data is a Python bytes object, size should be None.
			@param onDone: Function to call when this chunk has finished playing.
			@raise WindowsError: If there was an error initially opening the device.
			"""
        if _ownedTicket is None:
            self.open()
        else:
            try:
                result = wasapi.wasPlay_openOwned(self._player, _ownedTicket)
            except OSError:
                WavePlayer.audioDeviceError_static = True
                raise
            if result == 1:  # S_FALSE:cancelled/stale candidate,no PCM to publish.
                return
            WavePlayer.audioDeviceError_static = False
        if self._audioDucker:
            self._audioDucker.enable()
        feedId = c_uint() if onDone else None
        self._lastActiveTime = None
        if self._purpose is AudioPurpose.SPEECH and self._isLeadingSilenceInserted:
            self.startTrimmingLeadingSilence(False)
        dataptr = cast(data, c_char_p)
        try:
            if _ownedTicket is None:
                wasapi.wasPlay_feed(self._player, dataptr, size if size is not None else len(data), byref(feedId) if onDone else None)
            else:
                wasapi.wasPlay_feedOwned(self._player, dataptr, size if size is not None else len(data), byref(feedId) if onDone else None, _ownedTicket)
        except OSError:
            if _ownedTicket is not None:
                WavePlayer.audioDeviceError_static = True
                raise
            log.debugWarning('Error feeding audio', exc_info=True)
            return
        if onDone:
            self._doneCallbacks[feedId.value] = onDone
        self._lastActiveTime = time.time()
        self._scheduleIdleCheck()
        if config.conf['audio']['audioAwakeTime'] > 0:
            wasapi.wasSilence_playFor(1000 * config.conf['audio']['audioAwakeTime'], c_float(config.conf['audio']['whiteNoiseVolume'] / 100.0))

    def createOwnedFeed(self):
        if not hasattr(wasapi, 'wasPlay_ticket'):
            return self.feed
        ticket = wasapi.wasPlay_ticket(self._player)

        def feed(data, *args, **kwargs):
            return self.feed(data, *args, _ownedTicket=ticket, **kwargs)
        return feed

    def sync(self):
        """Synchronise with playback.
		This method blocks until the previously fed chunk of audio has finished playing.
		"""
        wasapi.wasPlay_sync(self._player)

    def idle(self):
        """Indicate that this player is now idle; i.e. the current continuous segment  of audio is complete."""
        self.sync()
        if self._enableTrimmingLeadingSilence:
            self.startTrimmingLeadingSilence()
        if self._audioDucker:
            self._audioDucker.disable()

    def stop(self):
        """Stop playback."""
        if self._audioDucker:
            self._audioDucker.disable()
        wasapi.wasPlay_stop(self._player)
        if self._enableTrimmingLeadingSilence:
            self.startTrimmingLeadingSilence()
        self._lastActiveTime = None
        self._isPaused = False
        self._doneCallbacks = {}
        self._setVolumeFromConfig()

    def pause(self, switch: bool):
        """Pause or unpause playback.
		@param switch: C{True} to pause playback, C{False} to unpause.
		"""
        if self._audioDucker:
            if switch:
                self._audioDucker.disable()
            else:
                self._audioDucker.enable()
        if switch:
            wasapi.wasPlay_pause(self._player)
        else:
            wasapi.wasPlay_resume(self._player)
            if self._lastActiveTime:
                self._lastActiveTime = time.time()
                self._scheduleIdleCheck()
        self._isPaused = switch

    def setVolume(self, *, all: float | None=None, left: float | None=None, right: float | None=None):
        """Set the volume of one or more channels in this stream.
		Levels must be specified as a number between 0 and 1.
		@param all: The level to set for all channels.
		@param left: The level to set for the left channel.
		@param right: The level to set for the right channel.
		"""
        if all is None and left is None and (right is None):
            raise ValueError('At least one of all, left or right must be specified')
        if all is not None:
            if left is not None or right is not None:
                raise ValueError('all specified, so left and right must not be specified')
            left = right = all
        wasapi.wasPlay_setChannelVolume(self._player, 0, c_float(left))
        try:
            wasapi.wasPlay_setChannelVolume(self._player, 1, c_float(right))
        except OSError as e:
            if not (all is not None and e.winerror == E_INVALIDARG):
                raise

    def enableTrimmingLeadingSilence(self, enable: bool) -> None:
        """Enable or disable automatic leading silence removal.
		This is by default enabled for speech audio, and disabled for non-speech audio."""
        self._enableTrimmingLeadingSilence = enable
        if not enable:
            self.startTrimmingLeadingSilence(False)

    def startTrimmingLeadingSilence(self, start: bool=True) -> None:
        """Start or stop trimming the leading silence from the next audio chunk."""
        wasapi.wasPlay_startTrimmingLeadingSilence(self._player, start)

    def _setVolumeFromConfig(self):
        if self._purpose is not AudioPurpose.SOUNDS:
            return
        volume = config.conf['audio']['soundVolume']
        if config.conf['audio']['soundVolumeFollowsVoice']:
            import synthDriverHandler
            synth = synthDriverHandler.getSynth()
            if synth and synth.isSupported('volume'):
                volume = synth.volume
        self.setVolume(all=volume / 100)

    @classmethod
    def _scheduleIdleCheck(cls):
        if not cls._isIdleCheckPending:
            try:
                core.callLater(cls._IDLE_CHECK_INTERVAL, cls._idleCheck)
            except core.NVDANotInitializedError:
                pass
            cls._isIdleCheckPending = True

    @classmethod
    def _idleCheck(cls):
        """Check whether there are open audio streams that should be considered
		idle. If there are any, stop them. If there are open streams that
		aren't idle yet, schedule another check.
		This is necessary because failing to stop streams can prevent sleep on some
		systems.
		We do this in a single, class-wide check rather than separately for each
		instance to avoid continually resetting a timer for each call to feed().
		Resetting timers from another thread involves queuing to the main thread.
		Doing that for every chunk of audio would not be very efficient.
		Doing this with a class-wide check means that some checks might not take any
		action and some streams might be stopped a little after the timeout elapses,
		but this isn't problematic for our purposes.
		"""
        cls._isIdleCheckPending = False
        threshold = time.time() - cls._IDLE_TIMEOUT
        stillActiveStream = False
        for player in cls._instances.values():
            if not player._lastActiveTime or player._isPaused:
                continue
            if player._lastActiveTime <= threshold:
                try:
                    wasapi.wasPlay_idle(player._player)
                    if player._enableTrimmingLeadingSilence:
                        player.startTrimmingLeadingSilence()
                except OSError:
                    log.exception('Error calling wasPlay_idle')
                player._lastActiveTime = None
            else:
                stillActiveStream = True
        if stillActiveStream:
            cls._scheduleIdleCheck()

    def _onPreSpeak(self, speechSequence: SpeechSequence):
        self._isLeadingSilenceInserted = False
        for item in speechSequence:
            if isinstance(item, BreakCommand):
                self._isLeadingSilenceInserted = True
                break
            elif isinstance(item, str):
                break
