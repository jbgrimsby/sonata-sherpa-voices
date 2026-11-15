"""Opt-in, versioned text preparation; never bypasses the model safety pass.

The caller owns effective profile options and invokes preparation before NVDA's
dictionaries/symbol processing. V1 admits only complete unsigned ASCII integer
fields, not clocks, dates, currency, identifiers or arbitrary prose. First does
not activate this contract yet. Already prepared words remain usable if the
queued consumer changes; the dispatch bridge removes private commands then.
"""

from dataclasses import dataclass
import re
import unicodedata
from uuid import uuid4
import weakref

import synthDriverHandler
from speech.commands import SynthParamCommand

from . import _spokenWords
from .language_switching import select_voice_for_language


PROTOCOL_VERSION = 1
_bridge_registered = False
_SCALAR = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")
_DIGITS = re.compile(r"[0-9]{1,9}\Z")
_STYLE_KEYS = frozenset({"dateOrder", "separators", "welshOrdinalStyle"})


def _explicit_script(language):
    scripts = set()
    for part in str(language).replace("-", "_").split("_")[1:]:
        if len(part) == 1 and part.isalnum():
            break  # BCP47 extensions/private use are not script subtags.
        if len(part) == 4 and part.isalpha():
            scripts.add(part.title())
    return next(iter(scripts)) if len(scripts) == 1 else "" if scripts else None


def _output_matches_script(text, script):
    if script is None:
        return True  # Keep ordinary unscripted/default-language behavior.
    prefix = {"Latn": "LATIN ", "Cyrl": "CYRILLIC "}.get(script)
    if prefix is None:
        return False  # Unqualified explicit script keeps the old caller path.
    letters = [ch for ch in text if unicodedata.category(ch).startswith("L")]
    return bool(letters) and all(unicodedata.name(ch, "").startswith(prefix) for ch in letters)


@dataclass(frozen=True, slots=True)
class PreparedTextV1:
    version: int
    owner_token: str
    request: str
    profile: str
    language: str
    voice: str
    options: tuple[tuple[str, bool | str], ...]
    decimal: str
    date_order: str
    source_text: str
    prepared_text: str
    categories: tuple[str, ...]

    def __post_init__(self):
        if (type(self.version) is not int or any(type(getattr(self, name)) is not str for name in (
                "owner_token", "request", "profile", "language", "voice", "decimal", "date_order",
                "source_text", "prepared_text"))
                or type(self.options) is not tuple or any(
                    type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not str
                    or type(pair[1]) not in (bool, str) for pair in self.options)
                or type(self.categories) is not tuple or any(type(key) is not str for key in self.categories)):
            raise TypeError("Prepared context must contain immutable scalar/tuple values")


@dataclass(frozen=True, slots=True, repr=False)
class TextContextCommandV1(SynthParamCommand):
    """Reassert before every text item, then issue a default reset at end."""

    prepared: PreparedTextV1 | None = None

    @property
    def isDefault(self):
        return self.prepared is None

    def __repr__(self):
        # Never expose source speech/profile/voice content in command logs.
        return "TextContextCommandV1(reset=%r)" % self.isDefault


def _shape(sequence):
    """Bind to exact list/items and native scalar command values, once only."""
    return tuple(
        (type(item), id(item), item if type(item) is str else tuple(
            (name, getattr(item, name, None))
            for name in ("lang", "state", "index", "time", "newValue")))
        for item in sequence
    )


def _bind_dispatch(speechSequence):
    """Registered only on explicit API discovery; kept to scrub stale queues."""
    synth = synthDriverHandler.getSynth()
    api = getattr(synth, "_speechTextProcessingApi", None)
    if type(api) is not TextProcessingApiV1:
        api = None
    if api is not None:
        api.clear_dispatch()
    clean, contexts = [], []
    current = None
    for item in speechSequence:
        if type(item) is TextContextCommandV1:
            current = item.prepared if api is not None and api.owns(item.prepared) else None
            continue
        if type(item) is str and current is not None:
            contexts.append((len(clean), current))
        clean.append(item)
    # Do not replace untouched core lists or introduce new utterance boundaries.
    if len(clean) != len(speechSequence):
        speechSequence[:] = clean
    if api is not None and contexts:
        api._pending = (speechSequence, _shape(speechSequence), tuple(contexts))


def _ensure_bridge():
    global _bridge_registered
    if not _bridge_registered:
        synthDriverHandler.pre_synthSpeak.register(_bind_dispatch)
        _bridge_registered = True


class TextProcessingApiV1:
    protocol_version = PROTOCOL_VERSION
    input_scope = "unsigned_ascii_integer_fields_max_9_digits"

    def __init__(self, driver):
        self._driver = weakref.ref(driver)
        self._token = uuid4().hex
        self._pending = None
        self._closed = False
        _ensure_bridge()

    def _voice(self, language):
        driver = self._driver()
        if self._closed or driver is None:
            return None
        base = driver.tts.speech_options.voice
        voice = select_voice_for_language(driver.voices, base, language)
        # Existing provider preparation uses the resolved voice's primary
        # locale. Multilingual metadata alone must not claim a different parser.
        if voice is None or _spokenWords.locale_code(voice.language) != _spokenWords.locale_code(language):
            return None
        requested_script = _explicit_script(language)
        if requested_script is not None:
            # Explicit request, voice metadata and actual formatter output are
            # independent. Never infer transliteration or one from another.
            voice_script = _explicit_script(voice.language)
            if (requested_script not in ("Latn", "Cyrl")
                    or voice_script is not None and voice_script != requested_script):
                return None
        return voice

    def supported_categories(self, language: str) -> tuple[str, ...]:
        """Potential categories, not a range promise; prepare_text may refuse."""
        voice = self._voice(language)
        if voice is None:
            return ()
        flags = _spokenWords.capability(voice.language)
        # Partial digit tables do not license complete-field delegation.
        return tuple(key for key in ("numbers", "digits") if flags[key])

    def prepare_text(self, text: str, *, language: str, character_mode: bool,
                     options: tuple[tuple[str, bool | str], ...], decimal: str,
                     date_order: str, profile: str = "") -> PreparedTextV1 | None:
        """Return immutable prepared words or None; None means old caller path."""
        if (type(text) is not str or type(language) is not str or not language
                or type(profile) is not str or character_mode is not False
                or decimal != "." or date_order not in ("mdy", "dmy", "ymd")
                or type(options) is not tuple or len(options) > 32):
            return None
        frozen, flags = [], {}
        for pair in options:
            if (type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not str
                    or type(pair[1]) not in (bool, str) or pair[0] in flags):
                return None
            key, value = pair
            # False extra categories are safe; active unknown categories retain
            # their existing parser, rather than silently losing precedence.
            if key not in ("numbers", "digits") and key not in _STYLE_KEYS and value is not False:
                return None
            if key in ("numbers", "digits") and type(value) is not bool:
                return None
            flags[key] = value
            frozen.append((key, value))
        category = "numbers" if flags.get("numbers") else "digits" if flags.get("digits") else None
        if category is None or not (_SCALAR if category == "numbers" else _DIGITS).fullmatch(text):
            return None
        voice = self._voice(language)
        if voice is None or category not in self.supported_categories(language):
            return None
        try:
            # Use the established public path, not a lower-level cardinal
            # provider with different English wording/precedence conventions.
            words = _spokenWords.convert(text, voice.language,
                                         {"numbers": category == "numbers", "digits": flags.get("digits", False)})
        except Exception:
            # An optional protocol must leave the established caller path
            # available even when a provider fails unexpectedly. Never log text.
            return None
        if (type(words) is not str or not words.strip() or any(ch.isdecimal() for ch in words)
                or not _output_matches_script(words, _explicit_script(language))):
            return None
        return PreparedTextV1(PROTOCOL_VERSION, self._token, uuid4().hex, profile,
                              str(language), str(voice.key), tuple(frozen), decimal,
                              date_order, text, words, (category,))

    def owns(self, prepared):
        return (not self._closed and self._driver() is not None and type(prepared) is PreparedTextV1
                and type(prepared.version) is int and prepared.version == PROTOCOL_VERSION
                and prepared.owner_token == self._token)

    def context_command(self, prepared: PreparedTextV1 | None = None) -> TextContextCommandV1:
        if prepared is not None and not self.owns(prepared):
            raise ValueError("Prepared text belongs to an unavailable protocol or driver instance")
        return TextContextCommandV1(prepared)

    def consume_dispatch(self, sequence):
        pending, self._pending = self._pending, None
        if (self._closed or pending is None or pending[0] is not sequence
                or pending[1] != _shape(sequence)
                or any(not self.owns(context) for _, context in pending[2])):
            return ()
        return pending[2]

    def clear_dispatch(self):
        self._pending = None

    def close(self):
        self.clear_dispatch()
        self._closed = True
        # Keep the module-level bridge registered: old queued markers must still
        # be stripped after Sonata terminates or another synth becomes active.
