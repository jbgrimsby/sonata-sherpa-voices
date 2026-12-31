"""Opt-in original-review semantics before native processing/backend choice.

Prepared equivalents pass through normal NVDA dictionaries/symbols. Context is
metadata only: a stale/mutated carrier never reconstructs origin or rewrites
legacy text. This API is not discovered or activated automatically.
"""
from dataclasses import dataclass
from uuid import uuid4
import weakref

import synthDriverHandler
from speech.commands import SynthParamCommand, CharacterModeCommand, LangChangeCommand

from ._spokenWords import request_context
from .text_processing import _shape

PROTOCOL_VERSION = 1
_registered = False


@dataclass(frozen=True, slots=True, repr=False)
class PreparedReview:
    owner: str
    request_id: str
    equivalent: request_context.SpokenEquivalent

    def __repr__(self):
        return 'PreparedReview(redacted=True)'


@dataclass(frozen=True, slots=True, repr=False)
class ReviewContextCommand(SynthParamCommand):
    prepared: PreparedReview | None = None

    @property
    def isDefault(self):
        return self.prepared is None

    def __repr__(self):
        return 'ReviewContextCommand(reset=%r)' % self.isDefault


def _bind(speechSequence):
    api = getattr(synthDriverHandler.getSynth(), '_sharedSpeechRequestApi', None)
    if type(api) is not SharedSpeechRequestApi:
        api = None
    if api is not None:
        api.clear_dispatch()
    clean, bound = [], []
    current = None
    for item in speechSequence:
        if type(item) is ReviewContextCommand:
            current = item.prepared if api is not None and api.owns(item.prepared) else None
            continue
        # Core dictionaries and processText padding are intentional speech
        # transformations. Preserve original request metadata AND bind the
        # actual post-core list;never strip/reconstruct an original from text.
        if type(item) is str and current is not None:
            bound.append((len(clean), current))
        clean.append(item)
    if len(clean) != len(speechSequence):
        speechSequence[:] = clean
    if api is not None and bound:
        api._pending = (speechSequence, _shape(speechSequence), tuple(bound))


class SharedSpeechRequestApi:
    protocol_version = PROTOCOL_VERSION
    input_scope = 'explicit_original_review_before_native_split;word_line_existing_original_grapheme_semantics_only'

    def __init__(self, driver):
        global _registered
        self._driver = weakref.ref(driver)
        self._owner = uuid4().hex
        self._issued = {}
        self._pending = None
        self._closed = False
        if not _registered:
            synthDriverHandler.pre_synthSpeak.register(_bind)
            _registered = True

    def prepare_review(self, request):
        if self._closed or self._driver() is None:
            return None
        equivalent = request_context.prepare(request, request_context.resolve_existing_language_unit)
        if equivalent is None:
            return None
        value = PreparedReview(self._owner, uuid4().hex, equivalent)
        if len(self._issued) >= 64:
            self._issued.pop(next(iter(self._issued)))
        self._issued[value.request_id] = value
        return value

    def prepare_original_review(self, *, original_unit, locale, source, intent,
                                outer_character_mode, spelling_functionality,
                                descriptions, native_units, native_language_switch=False):
        """Primitive-only optional protocol;caller need not import Sonata.

        native_units is an immutable tuple of (source, policy, replacement)
        tuples. Source/intent and all decisions must be captured by the actual
        producer before native splitting,not reconstructed by this factory.
        """
        if (type(native_units) is not tuple or not 1 <= len(native_units) <= 64
                or any(type(item) is not tuple or len(item) != 3 for item in native_units)):
            return None
        try:
            request = request_context.OriginalReviewRequest(
                original_unit, locale, source, intent, outer_character_mode,
                spelling_functionality, descriptions,
                tuple(request_context.NativeUnit(*item) for item in native_units),
                native_language_switch)
        except (ValueError, TypeError):
            return None
        return self.prepare_review(request)

    def owns(self, value):
        return (not self._closed and self._driver() is not None and type(value) is PreparedReview
                and value.owner == self._owner and self._issued.get(value.request_id) is value)

    def context_command(self, prepared=None):
        if prepared is not None and not self.owns(prepared):
            raise ValueError('Original review context is not owned by this active API')
        return ReviewContextCommand(prepared)

    def speech_sequence(self, prepared):
        """Explicit producer output, not interception of ordinary spelling.

        The canonical equivalent is spoken text, not raw letter-mode input.
        Normal core dictionaries/symbol policy remain in the delivery path.
        The original immutable unit remains available as metadata,not braille.
        """
        if not self.owns(prepared):
            raise ValueError('Original review context is unavailable')
        language = ([LangChangeCommand(prepared.equivalent.original.locale)]
                    if prepared.equivalent.original.native_language_switch else [])
        return [self.context_command(prepared), *language, CharacterModeCommand(False),
                prepared.equivalent.text, self.context_command()]

    def consume_dispatch(self, sequence):
        pending, self._pending = self._pending, None
        if (self._closed or pending is None or pending[0] is not sequence
                or pending[1] != _shape(sequence)
                or any(not self.owns(v) for _, v in pending[2])):
            return ()
        for _, value in pending[2]:
            self._issued.pop(value.request_id, None)
        return pending[2]

    def clear_dispatch(self):
        self._pending = None

    def cancel(self):
        self.clear_dispatch()
        self._issued.clear()

    def close(self):
        self.cancel()
        self._closed = True
