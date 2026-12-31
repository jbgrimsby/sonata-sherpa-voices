"""Explicit source-bound speech requests; no backend, NVDA, or automatic hook.

The producer must capture review intent and native decisions BEFORE splitting.
This module never infers original context from a CharacterMode scalar. Canonical
words come from one language resolver, not from voice/model identifiers.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NativeUnit:
    source: str
    policy: str  # unresolved / native_label / native_silence
    replacement: str | None = None

    def __post_init__(self):
        if (type(self.source) is not str or not self.source or len(self.source) > 64
                or type(self.policy) is not str):
            raise ValueError("Invalid original native unit")
        if self.policy == "unresolved":
            valid = self.replacement is None
        elif self.policy == "native_label":
            valid = type(self.replacement) is str and bool(self.replacement.strip()) and len(self.replacement) <= 1024
        elif self.policy == "native_silence":
            valid = self.replacement == "" and type(self.replacement) is str
        else:
            valid = False
        if not valid:
            raise ValueError("Invalid native policy")


@dataclass(frozen=True, slots=True)
class OriginalReviewRequest:
    original_unit: str
    locale: str
    source: str
    intent: str
    outer_character_mode: bool
    spelling_functionality: bool
    descriptions: bool
    native_units: tuple[NativeUnit, ...]
    native_language_switch: bool = False

    def __post_init__(self):
        if (type(self.original_unit) is not str or not self.original_unit
                or len(self.original_unit) > 64
                or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in self.original_unit)
                or type(self.locale) is not str or not 1 <= len(self.locale) <= 64
                or type(self.source) is not str or type(self.intent) is not str
                or any(type(v) is not bool for v in (
                    self.outer_character_mode, self.spelling_functionality, self.descriptions,
                    self.native_language_switch))
                or type(self.native_units) is not tuple or not 1 <= len(self.native_units) <= 64
                or any(type(x) is not NativeUnit for x in self.native_units)
                or ''.join(x.source for x in self.native_units) != self.original_unit):
            raise ValueError("Original request must retain an exact immutable source partition")

    @property
    def eligible(self):
        if not self.outer_character_mode or not self.spelling_functionality:
            return False
        if self.source == "review_character_before_native_split":
            return self.intent == "character_description" and self.descriptions
        # Truthful Word/Line requests reuse the same original-grapheme
        # semantic resolver as Character review. Admission must not select a
        # language or two literal spellings before that shared qualification.
        # The resolver still declines unknown/multiple graphemes atomically;
        # this is not permission to reconstruct a parent from native children.
        return (self.source in ("review_word_before_native_split", "review_line_before_native_split")
                and self.intent == ("character_description" if self.descriptions else "character_spelling")
                and len(self.native_units) == 1
                and self.native_units[0].source == self.original_unit)


@dataclass(frozen=True, slots=True)
class SpokenEquivalent:
    original: OriginalReviewRequest
    parts: tuple[str, ...]

    @property
    def text(self):
        # Deliberate silence is an owned outcome, not missing data.
        return ' '.join(part for part in self.parts if part)


def prepare(request, resolve):
    """Return one canonical equivalent or decline atomically.

    resolve(original_request, native_unit_index) is the SINGLE shared language
    semantic resolver. It does not receive backend IDs or a voice. Unknown
    semantics decline the whole request; native labels/silence are never
    offered to the resolver or overwritten by its language data.
    """
    if type(request) is not OriginalReviewRequest or not request.eligible:
        return None
    parts = []
    for index, native in enumerate(request.native_units):
        if native.policy == 'native_silence':
            parts.append('')
        elif native.policy == 'native_label':
            parts.append(native.replacement)
        else:
            try:
                value = resolve(request, index)
            except Exception:
                return None
            if type(value) is not str or not value.strip() or len(value) > 1024:
                return None
            parts.append(value)
    equivalent = SpokenEquivalent(request, tuple(parts))
    return equivalent if len(equivalent.text) <= 16384 else None


def resolve_existing_language_unit(request, index):
    """Reuse the existing language semantics; no extra names/model policy.

    This does not qualify any previously held Sinhala name. A new source-bound
    interpretation must be reviewed once and added to the shared resolver,not
    guessed here or replicated in each backend adapter.
    """
    from . import character_packet, join_character_packet
    from .uniseg.graphemecluster import grapheme_clusters
    source = request.native_units[index].source
    # Existing standalone readings must NOT become descriptions of arbitrary
    # scalar children inside a syllable. Whole-context component semantics need
    # their own jointly qualified resolver;native labels/silence bypass this.
    if (len(request.native_units) != 1 or source != request.original_unit
            or len(list(grapheme_clusters(source))) != 1):
        return None
    if (request.source == 'review_character_before_native_split'
            and request.intent == 'character_description' and request.descriptions
            and request.locale.replace('_', '-').lower() in ('bn', 'bn-bd')
            and source in ('\u0989', '\u098a')):
        # First d0db37cd qualifies ORIGINAL Character double-description only.
        # Written short/long identifications, not pronunciation-length rules.
        # No raw scalar table, Word/Line, script alias or parent reconstruction;
        # native labels/silence bypass the resolver in prepare().
        return {'\u0989': 'হ্রস্ব উ', '\u098a': 'দীর্ঘ ঊ'}[source]
    if (request.source == 'review_character_before_native_split'
            and request.intent == 'character_description' and request.descriptions
            and request.locale.replace('_', '-').lower() in ('fo', 'fo-latn')
            and source in ('\u00f0', '\u00d0')):
        # First a54d66f9 proves literal originals,not normalized U1D9E children.
        # One retained written name;no bare table,Word/Line or voice-tag repair.
        return 'edd'
    if (request.source == 'review_character_before_native_split'
            and request.intent == 'character_description' and request.descriptions
            and request.outer_character_mode and request.spelling_functionality
            and request.locale.replace('_', '-').lower() in ('my', 'my-mm')
            and request.native_units[index].policy == 'unresolved'
            and source in ('\u1000', '\u1001', '\u1002', '\u1021')):
        # Original Character-double witness only;First c0e1dbd9 qualifies the
        # whole default partition/envelope. Sawada TUFS v2.03 Appendix1 p6.
        # U1021's conventional written name is identical,not a raw/identity
        # fallback. Native labels/silence bypass this resolver in prepare().
        return {'\u1000': 'ကကြီး', '\u1001': 'ခခွေး', '\u1002': 'ဂငယ်', '\u1021': 'အ'}[source]
    if len(source) == 1 and source in '0123456789':
        # Preserve canonical written decimal VALUE;no invented word provider.
        return source
    if (request.locale.replace('_', '-').lower() in ('si', 'si-lk', 'si-sinh', 'si-sinh-lk')
            and source in ('\u0d9a\u0dd2', '\u0d9a\u0dd9\u0dca')):
        # Two qualified ORIGINAL review units,not detached mark names. Native
        # labels/silence bypass this resolver;split native partitions decline
        # above. Canonical composition avoids eSpeak naming the decomposed
        # virama while the immutable original remains exact. No NFKC/prose hook.
        import unicodedata
        return unicodedata.normalize('NFC', source)
    packet = character_packet(source, request.locale)
    if any(words is None or kind in ('unresolved', 'unexpanded_digit') for _, words, kind in packet):
        return None
    return join_character_packet(packet, request.locale)
