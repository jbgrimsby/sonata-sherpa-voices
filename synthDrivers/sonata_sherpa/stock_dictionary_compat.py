"""Driver-opt-in, reversible stock-NVDA dictionary provenance bridge.

No dictionary function is replaced. The native processText function executes
with a request-local dictionary proxy and the actual installed dictionary
callable runs once. First's observer is reused, never nested or overwritten.
Unknown owners retain their ordinary output without a fabricated verdict.
"""
from functools import wraps
import sys
from threading import current_thread, main_thread
from types import FunctionType, SimpleNamespace
import weakref

from speech.commands import SynthParamCommand, CharacterModeCommand


class DictionaryOverrideCommand(SynthParamCommand):
    def __init__(self, source=None, replacement=None, *, native_output_only=False):
        self.source, self.replacement = source, replacement
        self.native_output_only = native_output_only
        self.isDefault = source is None and replacement is None

    def __repr__(self):
        return 'SonataDictionaryOverride(reset=%r)' % self.isDefault


class _Observed(str):
    def __add__(self, suffix):
        # Stock speak adds its ordinary CHUNK_SEPARATOR after processText.
        # Preserve only that exact,owned transformation,not arbitrary copies.
        bridge = self.bridge()
        if (bridge is not None and not bridge.closed
                and bridge.issued.get(id(self)) is self
                and type(suffix) is str and suffix == self.separator):
            return bridge.carrier(str.__add__(self, suffix), self.source,
                                  self.decision, self.separator)
        return str.__add__(self, suffix)


class _Hook:
    """Do not tear down another add-on's newer wrapper on close."""
    def __init__(self, target, name, factory):
        self.target, self.name = target, name
        self.downstream = getattr(target, name)
        self.active = True
        handler = factory(self.downstream)
        @wraps(self.downstream)
        def callback(*args, **kwargs):
            return (handler if self.active else self.downstream)(*args, **kwargs)
        self.callback = callback
        setattr(target, name, callback)

    def close(self):
        self.active = False
        if getattr(self.target, self.name) is self.callback:
            setattr(self.target, self.name, self.downstream)


def eligible(driver):
    return getattr(driver, 'dictionary_context_protocol', None) == 1


def _first_busy():
    for name, attribute in (('nativeDictionaryDecision', '_active'),
                            ('ownedDateSpeech', '_field'),
                            ('ownedReviewNames', '_current')):
        module = sys.modules.get('globalPlugins.speechEssentialsOrder.' + name)
        context = getattr(module, attribute, None)
        if context is not None and context.get() is not None:
            return True
    return False


def observe(module, invoke, text):
    """Use First's very same counter machinery when present, no second pass."""
    if not getattr(module.globalVars, 'speechDictionaryProcessing', False):
        return invoke(text), 'no-match'  # explicit native OFF,not an identity guess
    if type(text) is not str or current_thread() is not main_thread() or _first_busy():
        return invoke(text), 'unknown'
    first = sys.modules.get('globalPlugins.speechEssentialsOrder.nativeDictionaryDecision')
    if first is None:
        from . import dictionary_observer as observer
    else:
        observer = first
    original = invoke
    # The known First acronym wrapper still runs exactly once. Only its exact
    # registered native downstream is used to qualify the stock implementation.
    acronym = sys.modules.get('globalPlugins.speechEssentialsOrder.acronymProcessing')
    hook = getattr(acronym, '_hook', None)
    if hook is not None and len(hook) == 3 and hook[0] is module and hook[2] is invoke:
        original = hook[1]
    if (not observer._stock_method(original, module, 'processText')
            or getattr(original, '__globals__', None) is not vars(module)
            ):
        return invoke(text), 'unknown'
    try:
        layers = observer._native_layers(module)
    except (AttributeError, KeyError, TypeError):
        layers = None
    if layers is None:
        return invoke(text), 'unknown'
    types, patterns, owner, dictionaries = layers
    observation = observer._Pass(types, patterns)
    callback = observation.selected
    token = observer._active.set(observation)
    try:
        for dictionary in dictionaries:
            observation.include(dictionary)
        if observation.unknown:
            observation.restore()
            observer._active.set(None)
        elif owner is not None:
            owner._dictionaryObserver = callback
        resolved = invoke(text)
    finally:
        if owner is not None and owner._dictionaryObserver is callback:
            owner._dictionaryObserver = None
        observer._active.reset(token)
        observation.restore()
    if observation.matched:
        return resolved, 'matched'
    if observation.unknown or (owner is not None and not observation.owner_seen):
        return resolved, 'unknown'
    return resolved, 'no-match'


class Bridge:
    """One shared bridge for an explicitly supporting active driver.

    Does not import/select any audio player or change another synth's support.
    """
    def __init__(self, driver, speech, dictionaries):
        native = speech.processText
        prior_ref = getattr(native, '_sonata_dictionary_bridge', None)
        prior = prior_ref() if isinstance(prior_ref, weakref.ReferenceType) else None
        # A failed NVDA settings load can abandon a constructed driver before
        # terminate is called. Retire ONLY our exact,currently inactive hook;
        # never unwrap a foreign caller or touch another active synth owner.
        if (isinstance(prior, Bridge) and prior.hooks
                and native is prior.hooks[0].callback and not prior.enabled()):
            prior.close()
            native = speech.processText
        if (getattr(native, '__module__', None) != 'speech.speech'
                or getattr(native, '__qualname__', None) != 'processText'
                or hasattr(native, '__wrapped__')):
            raise RuntimeError('Unqualified speech processText owner; compatibility not installed')
        self.driver = weakref.ref(driver)
        self.closed = False
        self.issued = weakref.WeakValueDictionary()
        self.hooks = []
        self.command = DictionaryOverrideCommand
        self.dictionaries = dictionaries
        self.original = None
        try:
            self.hooks.append(_Hook(speech, 'processText', self._processing))
            self.hooks[0].callback._sonata_dictionary_bridge = weakref.ref(self)
            self.hooks.append(_Hook(speech._manager, 'speak', self._dispatch))
            from .original_text_compat import Preparation
            self.original = Preparation(self,speech,_Hook)
        except Exception:
            self.close()
            raise

    def carrier(self, text, source, decision, separator):
        value = _Observed(text)
        value.source, value.decision = source, decision
        value.bridge, value.separator = weakref.ref(self), separator
        self.issued[id(value)] = value
        return value

    def enabled(self):
        driver = self.driver()
        import synthDriverHandler
        return (not self.closed and driver is not None
                and synthDriverHandler.getSynth() is driver and eligible(driver))

    def _processing(self, native):
        def process(locale, text, symbolLevel, normalize=False):
            if (not self.enabled() or current_thread() is not main_thread()
                    or not isinstance(text, str) or len(text) > 16384):
                return native(locale, text, symbolLevel, normalize=normalize)
            unit=self.original.take(text)if self.original is not None else None
            if self.original is not None:text=self.original.plain(text)
            if unit is not None and not self.original.supports(unit,locale):unit=None
            verdict = [];prepared=[]
            def dictionary(value):
                result, decision = observe(self.dictionaries, self.dictionaries.processText, value)
                verdict.append(decision)
                if unit is not None:
                    result,changed=self.original.prepare_dictionary(unit,locale,result,decision)
                    prepared.append(changed)
                return result
            # Clone only this native function's globals, not the NVDA module.
            # All actual dictionaries, symbols and normalization still execute.
            env = dict(native.__globals__)
            env['speechDictHandler'] = SimpleNamespace(processText=dictionary)
            if unit is not None:
                cp=native.__globals__['characterProcessing']
                class Symbols:
                    def __getattr__(self,name):return getattr(cp,name)
                    def processSpeechSymbols(self,language,value,level):
                        # An actual raw dictionary replacement is literal.
                        # No forced CHAR level or second symbol/dictionary pass.
                        return value if verdict==['matched']else cp.processSpeechSymbols(language,value,level)
                env['characterProcessing']=Symbols()
            local = FunctionType(native.__code__, env, native.__name__, native.__defaults__, native.__closure__)
            local.__kwdefaults__ = native.__kwdefaults__
            result = local(locale, text, symbolLevel, normalize=normalize)
            if prepared==[True]:return self.carrier(result,text,'prepared',native.__globals__.get('CHUNK_SEPARATOR'))
            if verdict == ['no-match']:
                return result
            return self.carrier(result, str.__str__(text),
                verdict[0] if len(verdict)==1 else 'unknown',
                native.__globals__.get('CHUNK_SEPARATOR'))
        return process

    def _dispatch(self, downstream):
        def speak(sequence, *args, **kwargs):
            character = False
            result = []
            for item in sequence:
                if self.original is not None:
                    from .original_text_compat import OriginalSourceCommand
                    if type(item)is OriginalSourceCommand:continue
                if isinstance(item, CharacterModeCommand):
                    character = item.state
                if type(item) is _Observed:
                    owned = self.issued.pop(id(item), None) is item
                    plain = str.__str__(item)
                    if owned and self.enabled()and item.decision=='prepared':
                        if character:result.append(CharacterModeCommand(False))
                        result.append(plain)
                        if character:result.append(CharacterModeCommand(True))
                    elif (owned and self.enabled() and character
                            and item.decision == 'unknown' and len(item.source) == 1
                            and len(plain) <= 16384):
                        # Preserve NVDA's one-pass result without granting a
                        # dictionary verdict or asking Sonata to spell it again.
                        if plain:
                            result.extend((
                                self.command(replacement=plain, native_output_only=True),
                                plain,
                                self.command(),
                            ))
                    elif owned and self.enabled() and (character or item.decision == 'matched'):
                        if item.decision != 'matched' and plain:
                            raise RuntimeError('Sonata character dictionary owner is unknown; refusing an unverified rewrite')
                        result.extend((self.command(item.source, plain), plain, self.command()))
                    else:
                        result.append(plain)
                else:
                    result.append(item)
            return downstream(result, *args, **kwargs)
        return speak

    def close(self):
        self.closed = True
        original=getattr(self,'original',None)
        if original is not None:original.close()
        for hook in reversed(self.hooks):
            hook.close()
        self.hooks.clear()
        self.issued.clear()
