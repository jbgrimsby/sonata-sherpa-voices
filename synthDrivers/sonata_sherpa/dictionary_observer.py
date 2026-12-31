# Adapted from First Essentials nativeDictionaryDecision.py (GPL-2.0-or-later).
# Fallback only when First's existing observer is not loaded. No auto-import of First.
"""Observe substitution counts during the existing native dictionary pass."""

from contextvars import ContextVar
import re
import sys
from threading import current_thread, main_thread

_active = ContextVar("firstDictionaryPass", default=None)


class _CountedPattern:
    def __init__(self, pattern, observation):
        self.pattern = pattern
        self.observation = observation
        self.expected = 0
        self.seen = 0

    def sub(self, replacement, text):
        if _active.get() is not self.observation:
            return self.pattern.sub(replacement, text)
        self.seen += 1
        try:
            result, count = self.pattern.subn(replacement, text)
        except Exception:
            self.observation.unknown = True
            raise
        if count:
            self.observation.matched = True
        return result

    def __getattr__(self, name):
        return getattr(self.pattern, name)


class _Pass:
    def __init__(self, types, pattern_types):
        self.types = types
        self.pattern_types = pattern_types
        self.entries = {}
        self.unknown = False
        self.matched = False
        self.owner_seen = False

    def include(self, dictionary):
        if type(dictionary) is not self.types.SpeechDict or "sub" in vars(dictionary):
            self.unknown = True
            return
        for entry in dictionary:
            if type(entry) is not self.types.SpeechDictEntry or "sub" in vars(entry):
                self.unknown = True
                continue
            existing = self.entries.get(id(entry))
            if existing is not None and entry.compiled is existing[1]:
                existing[1].expected += 1
            elif existing is None and type(getattr(entry, "compiled", None)) in self.pattern_types:
                counted = _CountedPattern(entry.compiled, self)
                counted.expected = 1
                self.entries[id(entry)] = (entry, counted)
                entry.compiled = counted
            else:
                self.unknown = True

    def selected(self, dictionary):
        if _active.get() is not self:
            return
        if self.owner_seen:
            self.unknown = True
            return
        self.owner_seen = True
        if dictionary is not None:
            self.include(dictionary)
            if self.unknown:
                self.restore()

    def restore(self):
        for entry, counted in self.entries.values():
            if getattr(entry, "compiled", None) is counted:
                entry.compiled = counted.pattern
            else:
                self.unknown = True
            if counted.seen != counted.expected:
                self.unknown = True
        self.entries.clear()


def _stock_method(method, module, name):
    return (getattr(method, "__module__", None) == module.__name__
            and getattr(method, "__qualname__", None) == name
            and not hasattr(method, "__wrapped__"))


def _native_layers(module):
    """Only the stock layer types and First's already registered owner qualify."""
    manager = getattr(sys.modules.get("globalPlugins.firstDictionaries"), "manager", None)
    definitions = getattr(module, "definitions", None)
    owner = None
    dictionaries = []
    if definitions is None:
        types = module
        for key in module.dictTypes:
            dictionary = module.dictionaries[key]
            if manager is not None and dictionary is manager and manager.legacy == (module, key):
                owner = manager
            else:
                dictionaries.append(dictionary)
        patterns = (re.Pattern,)
    else:
        types = module.types
        stock_types = (types.SpeechDictDefinition, types.VoiceSpeechDictDefinition)
        for definition in definitions._speechDictDefinitions:
            if manager is not None and definition is manager.definition and definition.sub == manager.sub:
                if definition.enabled:
                    owner = manager
            elif type(definition) not in stock_types or "sub" in vars(definition):
                return None
            elif definition.enabled:
                dictionaries.append(definition.dictionary)
        patterns = (re.Pattern, types.regex.Pattern)
    if (not _stock_method(types.SpeechDict.sub, types, "SpeechDict.sub")
            or not _stock_method(types.SpeechDictEntry.sub, types, "SpeechDictEntry.sub")
            or (definitions is not None and not _stock_method(
                types.SpeechDictDefinition.sub, types, "SpeechDictDefinition.sub"))
            or (owner is not None and owner._dictionaryObserver is not None)):
        return None
    return types, patterns, owner, dictionaries


def process(module, original, text):
    """Run a single stock pass and preserve the native text on uncertainty."""
    if (current_thread() is not main_thread() or _active.get() is not None
            or getattr(original, "__globals__", None) is not vars(module)
            or not _stock_method(original, module, "processText")
            or not getattr(getattr(module, "globalVars", None), "speechDictionaryProcessing", False)):
        token = _active.set(None)
        try:
            return original(text), "unknown"
        finally:
            _active.reset(token)

    try:
        layers = _native_layers(module)
    except (AttributeError, KeyError, TypeError):
        layers = None
    if layers is None:
        return original(text), "unknown"
    types, patterns, owner, dictionaries = layers
    observation = _Pass(types, patterns)
    callback = observation.selected
    token = _active.set(observation)
    try:
        for dictionary in dictionaries:
            observation.include(dictionary)
        if observation.unknown:
            observation.restore()
            _active.set(None)
        elif owner is not None:
            owner._dictionaryObserver = callback
        resolved = original(text)
    finally:
        if owner is not None and owner._dictionaryObserver is callback:
            owner._dictionaryObserver = None
        _active.reset(token)
        observation.restore()

    if observation.matched:
        return resolved, "matched"
    if (observation.unknown or (owner is not None and not observation.owner_seen)
            or not module.globalVars.speechDictionaryProcessing):
        return resolved, "unknown"
    return resolved, "no-match"
