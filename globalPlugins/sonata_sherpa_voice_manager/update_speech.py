"""Main-thread, temporary speech handoff for a transactional model update.

Use NVDA's supported fallback switch, never replace its current-synth pointer.
The model host normally survives a synth switch; its separate directory lease
must be acquired before installation can touch an active or retained model.
"""
from pathlib import Path
import sys


def plain(value):
    if hasattr(value, 'items'):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def restore_values(section, values):
    """Restore captured choices;never delete defaults or another owner's keys.

    NVDA AggregatedSection supports assignment,not general item deletion.
    """
    for key, value in values.items():
        if isinstance(value, dict) and key in section and hasattr(section[key], 'items'):
            restore_values(section[key], value)
        elif key not in section or plain(section[key]) != value:
            section[key] = value


def location(synth):
    return getattr(getattr(getattr(synth, 'tts', None), 'speech_options', None), 'voice', None)


class Handoff:
    def __init__(self, root, handler, speech, conf, client):
        self.root = Path(root).resolve()
        self.handler, self.speech, self.conf, self.client = handler, speech, conf, client
        self.original = handler.getSynth()
        self.profiles = tuple(id(profile) for profile in getattr(conf, 'profiles', ()))
        self.preference = conf['speech'].get('synth')
        self.saved = None
        self.settings = []
        self.temporary = None
        self.localModel = False
        self.lease = None
        self.finished = False
        voice = location(self.original)
        self.active = (getattr(self.original, 'name', None) == 'sonata_sherpa'
                       and voice is not None and Path(voice.location).resolve() == self.root)
        if self.active:
            self.saved = plain(conf['speech']['sonata_sherpa'])
            names = ['voice', 'variant', 'speaker', 'rate', 'rateBoost', 'volume', 'pitch']
            names.extend(setting.id for setting in self.original.supportedSettings
                         if getattr(setting, 'useConfig', True))
            for name in dict.fromkeys(names):
                if name and hasattr(self.original, name):
                    self.settings.append((name, getattr(self.original, name)))

    def start(self):
        self.speech.cancelSpeech()
        try:
            if self.active:
                local=getattr(self.original,'canUseModelUpdateSpeech',None)
                if self.client is not None and callable(local) and local(self.root):
                    self.lease=self.client.begin_model_update(self.root)
                    self.localModel=self.original.beginModelUpdateSpeech(self.root,self.lease)
                    if self.localModel:
                        self.temporary=self.original
                if self.temporary is None:
                    self._external()
                if self.temporary is None:
                    raise RuntimeError('No temporary speaking synthesizer could be loaded;no models were changed')
            if self.client is not None and self.lease is None:
                self.lease = self.client.begin_model_update(self.root)
                if not self.active and getattr(self.original, 'name', None) == 'sonata_sherpa':
                    # The selected unrelated model also used the retired host.
                    # Recreate only it;the updating directory stays fenced.
                    self.client.initialize().result()
                    location(self.original).load()
            self.expected = plain(self.conf['speech'].get('sonata_sherpa', {}))
            return self
        except BaseException:
            self.expected = plain(self.conf['speech'].get('sonata_sherpa', {}))
            self.restore()
            raise

    def _external(self):
        for name in ('oneCore', 'espeak'):
            self.handler.setSynth(name, isFallback=True)
            current=self.handler.getSynth()
            if getattr(current,'name',None) in ('oneCore','espeak'):
                self.temporary=current
                return

    def restore(self):
        if self.finished:
            return False
        self.finished = True
        if self.lease is not None:
            try:
                if self.localModel:
                    self.original.endModelUpdateSpeech(self.lease)
            finally:
                self.client.end_model_update(self.lease)
            self.lease = None
        if not self.active:
            return False
        # A user/profile change made during the operation wins. Do not force
        # the original synth back over a newly selected profile or preference.
        if (tuple(id(p) for p in getattr(self.conf, 'profiles', ())) != self.profiles
                or self.conf['speech'].get('synth') != self.preference
                or plain(self.conf['speech'].get('sonata_sherpa', {})) != self.expected):
            return False
        current = self.handler.getSynth()
        if (self.temporary is not None
                and getattr(current, 'name', None) != self.temporary.name):
            return False
        if not self.handler.setSynth('sonata_sherpa', isFallback=True):
            raise RuntimeError('The model update finished,but Sonata could not be restored;temporary speech remains available')
        restored = self.handler.getSynth()
        if getattr(restored, 'name', None) != 'sonata_sherpa':
            raise RuntimeError('Sonata restoration did not select the requested driver')
        try:
            # Recreated driver rediscovers the new profiles rather than using
            # stale April metadata. Preserve unsaved runtime controls as well.
            for name, value in self.settings:
                setattr(restored, name, value)
            for name, value in self.settings:
                if getattr(restored, name) != value:
                    raise RuntimeError('The original Sonata selection could not be restored exactly')
            voice = location(restored)
            if voice is None or Path(voice.location).resolve() != self.root:
                raise RuntimeError('The restored Sonata model does not match the original model')
        except Exception:
            if self.localModel:self._external()
            else:self.handler.setSynth(getattr(self.temporary, 'name', 'espeak'), isFallback=True)
            raise
        finally:
            restore_values(self.conf['speech']['sonata_sherpa'], self.saved)
        return True


def begin(root):
    """Called only by the Manager UI,never a download worker or registration."""
    import config
    import speech
    import synthDriverHandler
    client = sys.modules.get('synthDrivers.sonata_sherpa.grpc_client')
    current = synthDriverHandler.getSynth()
    if client is None and getattr(current, 'name', None) == 'sonata_sherpa':
        raise RuntimeError('The active Sonata model owner could not be verified')
    return Handoff(root, synthDriverHandler, speech, config.conf, client).start()
