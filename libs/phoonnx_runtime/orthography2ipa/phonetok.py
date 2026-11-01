"""phonetok — Language-agnostic grapheme tokenizer with IPA beam expansion.

Tokenises raw text into grapheme tokens using a language's grapheme table
(maximal-munch / longest-match), then expands those tokens into all
possible IPA transcription paths via beam search.

Design principles
─────────────────
1. **Language-agnostic algorithm**: the tokenizer knows nothing about any
   specific language.  All linguistic knowledge comes from LanguageSpec.
2. **Maximal munch**: at each position the longest matching grapheme wins.
   Ties are impossible because grapheme keys are unique strings.
3. **Special tokens**: whitespace, punctuation, digits, and unknown
   characters each get their own token type so downstream consumers
   can handle them uniformly.
4. **Beam search IPA expansion**: because a single grapheme can map to
   multiple IPA values (e.g. English ⟨c⟩ → /k/ or /s/), the full
   transcription of a word is a combinatorial product.  We provide
   beam-width-bounded enumeration of all paths, optionally with
   allophone expansion.

Usage
─────
    >>> from orthography2ipa import get
    >>> from orthography2ipa.phonetok import PhonetokTokenizer
    >>> tok = PhonetokTokenizer(get("pt-BR"))
    >>> tokens = tok.tokenize("chuva")
    >>> [t.grapheme for t in tokens]
    ['ch', 'u', 'v', 'a']
    >>> paths = tok.ipa_beam("chuva", beam_width=4)
    >>> paths[0]
    ['ʃ', 'u', 'v', 'a']

    >>> tok_en = PhonetokTokenizer(get("en-GB"))
    >>> tokens = tok_en.tokenize("the cat")
    >>> [(t.kind.name, t.grapheme) for t in tokens]
    [('GRAPHEME', 'th'), ('GRAPHEME', 'e'), ('WHITESPACE', ' '),
     ('GRAPHEME', 'c'), ('GRAPHEME', 'a'), ('GRAPHEME', 't')]
"""
from __future__ import annotations

import itertools
import math
import re
import unicodedata
from dataclasses import dataclass
from enum import Enum, auto
from typing import Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from orthography2ipa.types import GraphemePosition, LanguageSpec
from orthography2ipa.vowels import (
    SYLLABIC_MARKS,
    grapheme_is_vowel,
    grapheme_vowel_axis,
    is_front_vowel,
    is_ipa_vowel,
    is_orthographic_vowel,
    is_palatal_consonant,
    is_pharyngealized_consonant,
)
from orthography2ipa.positional import build_branches, resolve_branches

# ── Positional-nasalisation guard (see PhonetokTokenizer._expand_beam) ──
# The combining tilde a coda ⟨m/n⟩ slot emits to nasalise the preceding
# vowel. It is a valid segment only when it lands on an ORAL vowel or a
# glide; landing on a consonant or an already-nasalised nucleus yields
# invalid IPA, so the guard drops such a branch.
_NASAL_TILDE = "̃"
_NASAL_CARRIERS = frozenset(
    # oral IPA vowels (deliberately excludes the precomposed nasal vowels
    # ã ẽ ĩ õ ũ and every combining mark, so a second tilde never stacks)
    "aeiou"
    "ɛɔəɨʉɯæɐʌɒœøɪʊɤɵɞɑɘɚɜɝɶy"
    # glides that legitimately carry a nasal offglide (nasal diphthongs
    # ɐ̃w̃ / ɐ̃j̃ from ⟨ão ãe õe⟩)
    "wjɥɰ"
)
#: Trailing suprasegmental marks that sit AFTER the vowel they modify and
#: must not be mistaken for the vowel itself when checking whether a
#: segment can carry the nasal tilde (``aː`` is a long ORAL vowel, not the
#: consonant-shaped thing ``"ː"`` looks like in isolation).
_LENGTH_MARKS = frozenset("ːˑ")


def _carrier_split_index(seg: str) -> int:
    """Index right after *seg*'s base vowel/glide character.

    Walks back over trailing length marks (``ː``/``ˑ``) and any other
    non-tilde combining diacritic (stress, breathiness, etc.), so a long
    or otherwise modified vowel like ``aː`` or ``a̤ː`` is split after its
    base vowel ``a``, not after the trailing mark. Returns ``0`` for an
    empty or all-diacritic segment.
    """
    j = len(seg)
    while j > 0 and (seg[j - 1] in _LENGTH_MARKS or
                      (seg[j - 1] != _NASAL_TILDE and
                       unicodedata.combining(seg[j - 1]))):
        j -= 1
    return j


def _carrier_tail(seg: str) -> str:
    """The character a following nasal tilde would actually attach to.

    See :func:`_carrier_split_index`. Returns ``""`` for an empty or
    all-diacritic segment.
    """
    j = _carrier_split_index(seg)
    return seg[j - 1] if j > 0 else ""


def _splice_nasal_tilde(segs: List[str]) -> List[str]:
    """Insert the nasal tilde into its carrier segment in IPA normal form.

    Nasalisation marks the VOWEL, and length is a property that follows
    it: canonical IPA and every gold this engine is measured against
    write a long nasalised vowel as ``ũː`` (tilde on the base vowel,
    length mark after), never as ``uː̃`` (tilde trailing the length
    mark). Appending the tilde as its own trailing segment — which is
    what the beam's segment-per-slot bookkeeping does by default —
    produces the latter, wrong order whenever the carrier is long or
    otherwise diacritic-marked. This splices the tilde into the last
    non-empty segment right after its base vowel/glide
    (:func:`_carrier_split_index`) instead, and appends an empty
    placeholder for the tilde's own slot so ``segments`` stays one entry
    per grapheme token. A short, plain vowel (``j == len(seg)``) is
    unaffected: the tilde simply becomes the segment's last character,
    same as appending it did before.
    """
    new_segs = list(segs)
    for i in range(len(new_segs) - 1, -1, -1):
        seg = new_segs[i]
        if not seg:
            continue
        j = _carrier_split_index(seg)
        new_segs[i] = seg[:j] + _NASAL_TILDE + seg[j:]
        new_segs.append("")
        return new_segs
    # No prior non-empty segment to attach to (defensive path; the guard
    # in _expand_beam means this is not reachable via a validated carrier).
    new_segs.append(_NASAL_TILDE)
    return new_segs
from orthography2ipa.rescorer import (
    LatticeRescorer, RescorerArg, apply_rescorers, normalize_rescorers,
)

from typing import TYPE_CHECKING

__all__ = [
    "TokenKind",
    "Token",
    "IPAPath",
    "Candidate",
    "SegmentSlot",
    "GraphemeContext",
    "TokenSequence",
    "flat_contexts",
    "constrain_nasal_carriers",
    "slot_confidence",
    "lattice_confidence",
    "PhonetokTokenizer",
    "lower_str",
    "PAUSE_PUNCTUATION",
]


# ═══════════════════════════════════════════════════════════════════════════
# Arabic-script pre-tokenization normalization
# ═══════════════════════════════════════════════════════════════════════════
#
# Two script-scoped normalizations run *before* grapheme tokenization for
# Arabic-script specs. Both are opt-in by script/spec so no other script is
# ever touched (Latin, Devanagari, … are byte-identical).
#
# 1. Presentation-form / ligature decomposition. The Arabic Presentation
#    Forms-A (U+FB50–U+FDFF) and Forms-B (U+FE70–U+FEFF) blocks hold
#    contextual glyph variants and ligatures — most importantly the four
#    lam-alif ligatures ﻻ/ﻷ/ﻵ/ﻹ (U+FEFB/FEF7/FEF5/FEF9), which decompose to
#    ل + ا/أ/آ/إ. These are *glyphs*, not letters: the base grapheme table
#    keys them on the canonical letters, so a bare ﻻ would otherwise
#    tokenize to nothing and yield an empty transcription. We NFKC-decompose
#    only codepoints inside those two blocks (leaving every other codepoint,
#    and every other script, untouched — a plain global NFKC would also fold
#    Latin ligatures, full-width forms, etc.).
# 2. Gemination (shadda, ّ U+0651). A consonant carrying shadda is a
#    geminate — it surfaces as a doubled/long consonant, and this holds for
#    the glides ي/و, which geminate as the consonants they are (Ryding 2005,
#    *A Reference Grammar of Modern Standard Arabic*, "Phonology and script",
#    doubling of consonants and the approximants/semivowels waaw & yaa,
#    pp. 15–16; Watson 2002, *The Phonology and Morphology of Arabic*, on MSA
#    gemination via shadda). We model it as a text-level transform: double
#    the base consonant and drop the shadda,
#    so downstream per-slot resolution sees two ordinary consonant slots
#    (surface e.g. عَمَّ → [ʕamma], not a length mark stranded on the vowel).
#    Both Unicode orderings of the mark cluster are handled: the canonical
#    consonant+shadda+harakat and the equally-valid consonant+harakat+shadda
#    (they render identically and NFC does not reorder them, since shadda
#    ccc=33 and the harakat ccc=27–32 are distinct non-zero classes).

#: Arabic base letters (hamza U+0621 … yeh U+064A) that a shadda geminates.
_AR_LETTER = "ء-ي"
#: Arabic short-vowel / nunation / sukun / superscript-alef marks that may
#: sit between a consonant and its shadda (or after it).
_AR_HARAKAT = "ً-ِْٰ"
_AR_SHADDA = "ّ"

# consonant + shadda + harakat  →  consonant consonant harakat
_AR_GEM_SHADDA_FIRST = re.compile(
    f"([{_AR_LETTER}]){_AR_SHADDA}([{_AR_HARAKAT}])"
)
# consonant + harakat + shadda  →  consonant consonant harakat
_AR_GEM_HARAKAT_FIRST = re.compile(
    f"([{_AR_LETTER}])([{_AR_HARAKAT}]){_AR_SHADDA}"
)
# consonant + shadda (no adjacent harakat, e.g. before a consonant / pause)
_AR_GEM_BARE = re.compile(f"([{_AR_LETTER}]){_AR_SHADDA}")


def _decompose_arabic_presentation_forms(text: str) -> str:
    """NFKC-decompose only Arabic Presentation-Form codepoints.

    Codepoints in U+FB50–U+FDFF (Forms-A) and U+FE70–U+FEFF (Forms-B) —
    ligatures and contextual glyph variants, including the lam-alif
    ligatures — are replaced by their compatibility decomposition to the
    canonical Arabic letters. Every other codepoint is returned unchanged,
    so no other script is disturbed.
    """
    def _is_presentation_form(ch: str) -> bool:
        cp = ord(ch)
        # Forms-A: U+FB50–U+FDFF ; Forms-B: U+FE70–U+FEFF
        return 0xFB50 <= cp <= 0xFDFF or 0xFE70 <= cp <= 0xFEFF

    if not any(_is_presentation_form(ch) for ch in text):
        return text
    return "".join(
        unicodedata.normalize("NFKC", ch) if _is_presentation_form(ch) else ch
        for ch in text
    )


def _expand_arabic_gemination(text: str) -> str:
    """Expand shadda gemination: double the carrying consonant, drop shadda.

    Handles both mark orderings, then any remaining bare shadda (gemination
    with no adjacent harakat). See the module block comment for the sources.
    """
    if _AR_SHADDA not in text:
        return text
    text = _AR_GEM_SHADDA_FIRST.sub(r"\1\1\2", text)
    text = _AR_GEM_HARAKAT_FIRST.sub(r"\1\1\2", text)
    text = _AR_GEM_BARE.sub(r"\1\1", text)
    return text


# ═══════════════════════════════════════════════════════════════════════════
# Locale-aware casing
# ═══════════════════════════════════════════════════════════════════════════

# Python's `str.lower()` is locale-agnostic and mishandles Turkish
# dotted/dotless I: 'I'.lower() == 'i' (should be dotless 'ı'), and
# 'İ'.lower() == 'i̇' (a combining-dot artifact, should be plain
# 'i'). Explicit substitution tables, applied only for Turkish
# (`tr`, `tr-*`), keep every other language on plain `str.lower()`.
_TR_LOWER_MAP: Dict[str, str] = {"I": "ı", "İ": "i"}


#: Cap on candidate combinations synthesized for one canonically-decomposed
#: character (step d2 in ``tokenize``): pieces' candidate lists multiply, and
#: a 3-piece Hangul syllable with ambiguous jamo must not explode the beam.
_MAX_DECOMPOSED_COMBOS = 4

#: Unicode canonical combining class assigned to every Brahmic virama/halant
#: (Devanagari, Bengali, Tamil, Telugu, Kannada, Malayalam, Sinhala, Khmer,
#: Myanmar, …). Testing the class rather than enumerating codepoints keeps the
#: abugida model script-agnostic: a script the library has never seen works.
_VIRAMA_COMBINING_CLASS = 9



#: Combining marks that move their base letter between the consonant
#: REGISTERS of a two-series abugida. They rewrite which inherent vowel the
#: letter carries, never whether it carries one, so a key spelling one is a
#: consonant letter. Named rather than ranged, and listed exhaustively
#: because Unicode gives register shifters no shared name element the way it
#: does subjoined letters and medials.
_REGISTER_SHIFTER_NAMES = frozenset((
    "KHMER SIGN MUUSIKATOAN",
    "KHMER SIGN TRIISAP",
))


def _is_subjoined_letter_cluster(grapheme: str) -> bool:
    """True when *grapheme* is a base letter followed by ONSET CONSONANT marks.

    A subjoined letter is a full consonant that Unicode encodes as a
    combining mark so it stacks under its base — Tibetan U+0F90..U+0FBC
    (``TIBETAN SUBJOINED LETTER KA`` …). A key spelling such a stack is
    therefore a consonant LETTER, not a bare mark, and takes the inherent
    vowel: ⟨ཀྲ⟩ is [ʈɑ].

    A MEDIAL consonant sign is the same thing under another name: Myanmar
    U+103B..U+103E (``MYANMAR CONSONANT SIGN MEDIAL YA`` …) add a glide or a
    laryngeal feature to the onset the base letter opens, so ⟨ကျ⟩ is a
    consonant cluster [tɕ] that still needs the inherent vowel ([tɕa̰]), not
    a bare mark.

    A REGISTER SHIFTER is the third: Khmer ``MUUSIKATOAN`` ⟨៉⟩ and
    ``TRIISAP`` ⟨៊⟩ move the base letter between the a-series and the
    o-series, which changes which inherent vowel the letter carries and
    never whether it carries one. ⟨ប៉⟩ is the consonant letter [p] with
    inherent â, so ⟨ប៉ង⟩ is [pɑːŋ]; read as a bare mark it lost its
    nucleus and came out *[pŋɔː].

    Decided from the Unicode NAME rather than a codepoint range, so it
    generalises to any script that encodes subjoined letters, medials or
    register shifters, and it deliberately does NOT match the modifier
    marks that share the shape (``… SIGN NUKTA``, anusvara, visarga),
    whose inherent-vowel behaviour is a separate question this predicate
    must not answer.
    """
    if len(grapheme) < 2:
        return False
    if unicodedata.category(grapheme[0]) in ("Mn", "Mc"):
        return False
    tail = grapheme[1:]
    return all(
        "SUBJOINED LETTER" in unicodedata.name(ch, "")
        or "CONSONANT SIGN MEDIAL" in unicodedata.name(ch, "")
        or unicodedata.name(ch, "") in _REGISTER_SHIFTER_NAMES
        for ch in tail
    )


def _is_virama(ch: str) -> bool:
    """True if ``ch`` is a virama/halant — a mark that suppresses the
    inherent vowel of the consonant it follows."""
    return unicodedata.combining(ch) == _VIRAMA_COMBINING_CLASS


#: Combining marks that make the segment they attach to SYLLABIC — i.e. a
#: nucleus. U+0329 (below) and U+030D (above) are the IPA syllabicity marks;
#: they are what makes /r̩/ in ⟨कृ⟩ a nucleus rather than an onset. Owned by
#: :mod:`orthography2ipa.vowels`, which shares the notion with the
#: script-agnostic vowel-hood predicates.
_SYLLABIC_MARKS = SYLLABIC_MARKS


def _is_nucleus(ipa: str) -> bool:
    """True if *ipa* can be a syllable nucleus.

    A nucleus is a vowel **or a syllabic consonant**. The second half matters
    for abugidas: the vocalic-R/L matras map to /r̩/, /l̩/ — consonant letters
    carrying a syllabicity mark — and they are the syllable's nucleus just as
    a vowel is.
    """
    return (any(is_ipa_vowel(c) for c in ipa)
            or any(m in ipa for m in _SYLLABIC_MARKS))


def _ends_in_a_vowel(ipa: str) -> bool:
    """True if *ipa* ends on a vowel, ignoring length and tone diacritics.

    A reading that ends open still needs a coda; one that ends on a consonant
    or glide — Thai ⟨ไ⟩ /aj/ — has closed its syllable itself.
    """
    for ch in reversed(ipa):
        if unicodedata.category(ch) in ("Mn", "Lm") or ch in ("ː", "ˑ"):
            continue
        return is_ipa_vowel(ch)
    return False


def _is_a_mark(ch: str) -> bool:
    """True if *ch* is a combining mark, which rides the letter it is on."""
    return unicodedata.combining(ch) != 0 or unicodedata.category(ch) == "Mn"


def _is_turkish(lang: str) -> bool:
    return lang == "tr" or lang.startswith("tr-")


def _lower(ch: str, lang: str) -> str:
    """Language-aware lowercasing for a single character.

    Falls back to plain :meth:`str.lower` for every language except
    Turkish, where dotted/dotless I is handled via explicit mapping.
    """
    if lang and _is_turkish(lang):
        mapped = _TR_LOWER_MAP.get(ch)
        if mapped is not None:
            return mapped
    return ch.lower()


def lower_str(text: str, lang: str) -> str:
    """Language-aware lowercasing for a whole string.

    Same rationale as :func:`_lower`, applied character-by-character
    so it is a drop-in replacement for ``text.lower()`` at call sites
    that need Turkish-correct casing (e.g. word-exception lookups)."""
    if lang and _is_turkish(lang):
        return "".join(_lower(ch, lang) for ch in text)
    return text.lower()


# ═══════════════════════════════════════════════════════════════════════════
# Token types
# ═══════════════════════════════════════════════════════════════════════════

class TokenKind(Enum):
    """Classification of a single token produced by the tokenizer."""

    GRAPHEME = auto()
    """A linguistically meaningful grapheme from the language's table."""

    WHITESPACE = auto()
    """One or more whitespace characters (space, tab, newline, …)."""

    PUNCTUATION = auto()
    """Punctuation mark (.,;:!?…—–-/\\()[]{}⟨⟩«»""''‹›)."""

    DIGIT = auto()
    """One or more consecutive digit characters."""

    UNKNOWN = auto()
    """Character(s) not matched by any grapheme, punctuation, or digit."""

    BOS = auto()
    """Beginning-of-sequence sentinel."""

    EOS = auto()
    """End-of-sequence sentinel."""


@dataclass(frozen=True, slots=True)
class Token:
    """A single token emitted by :class:`PhonetokTokenizer`."""

    kind: TokenKind
    """What kind of token this is."""

    grapheme: str
    """The grapheme key this token matched (lower-cased for GRAPHEME tokens;
    original case for others).

    This is the *table key*, not necessarily the full input span: an abugida
    consonant followed by a virama matches the bare consonant key while
    consuming the virama too. Use :meth:`text_span` to recover the characters
    actually consumed — ``length`` is authoritative, ``len(grapheme)`` is not.
    """

    ipa: Tuple[str, ...]
    """Possible IPA values for this token.  Empty for non-GRAPHEME tokens."""

    position: int
    """Character offset into the original input string."""

    length: int
    """Number of characters consumed from the input."""

    def text_span(self, text: str) -> str:
        """The characters this token consumed from *text*.

        *text* must be the same (normalised) string the token was produced
        from, since :attr:`position` indexes into it.
        """
        return text[self.position:self.position + self.length]

    def __repr__(self) -> str:
        ipa_str = "|".join(self.ipa) if self.ipa else ""
        return (
            f"Token({self.kind.name}, {self.grapheme!r}, "
            f"[{ipa_str}], pos={self.position})"
        )


# ═══════════════════════════════════════════════════════════════════════════
# IPA path (a single candidate transcription)
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True, slots=True)
class IPAPath:
    """One possible IPA transcription path through a token sequence."""

    segments: Tuple[str, ...]
    """IPA segment for each GRAPHEME token (whitespace etc. excluded)."""

    score: float
    """Heuristic score (lower = more canonical). By default the first IPA
    listed for each grapheme is the canonical form (cost 0) and
    alternatives receive +1 each. When a spec declares per-candidate
    weights the per-grapheme cost is ``-log(p)`` instead — see
    :mod:`orthography2ipa.weights` and ``docs/candidate_scoring.md``."""

    graphemes: Tuple[str, ...] = ()
    """The grapheme key each segment came from, parallel to
    :attr:`segments` and empty when the producer did not record it. A
    reading whose tone is computed from the syllable's shape (see
    :func:`orthography2ipa.tone.assign_computed_tones`) needs to know
    which letter opened each syllable, and the segment alone no longer
    says: a slot can spell nothing, and a preposed vowel is read by the
    consonant that follows it."""

    @property
    def ipa(self) -> str:
        """Concatenated IPA string."""
        return "".join(self.segments)

    def __repr__(self) -> str:
        return f"IPAPath({self.ipa!r}, score={self.score:.1f})"


# ═══════════════════════════════════════════════════════════════════════════
# Structured lattice (per-position ranked candidates)
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True, slots=True)
class Candidate:
    """One ranked IPA option for a single lattice slot.

    ``cost`` is the additive beam cost of choosing this option: for a spec
    that declares per-candidate weights it is the ``-log P`` of the
    candidate's (normalised) probability; for a plain-list spec it is the
    uniform-descending *rank* cost (``0.0`` for the canonical candidate,
    ``1.0`` for the next, …). Lower cost = more likely. See
    :mod:`orthography2ipa.weights` and ``docs/lattice.md``.
    """

    ipa: str
    """The IPA string for this option (a single grapheme's realisation)."""

    cost: float
    """Additive beam cost — ``-log P`` (weighted spec) or rank cost."""

    def __repr__(self) -> str:
        return f"Candidate({self.ipa!r}, cost={self.cost:.4f})"


@dataclass(frozen=True, slots=True)
class SegmentSlot:
    """One position in the structured pronunciation lattice.

    A slot corresponds to a single GRAPHEME token of the input and carries
    the ranked IPA options that grapheme may realise as in its context.
    :meth:`PhonetokTokenizer.ipa_lattice` returns the slots in **surface
    order**, and concatenating each slot's top (lowest-cost) candidate
    reproduces :meth:`PhonetokTokenizer.ipa_best` called with default
    arguments (the lattice has no slots for whitespace, so a non-empty
    ``word_separator`` or ``include_special=True`` is not reflected). This
    is the per-position lattice — the structured object downstream engines
    consume — not a flattened list of whole-word path strings (that is
    :class:`IPAPath` / :meth:`PhonetokTokenizer.ipa_beam`).

    Extension seams (implemented in later work, noted here so the shape is
    stable): a *rescorer* (B4) hooks in by adjusting each candidate's
    ``cost`` given the surrounding slots before a path is chosen; a
    *confidence* signal (B5) is derived from the top-1 vs top-2 ``cost``
    margin within a slot. Both read this object without changing it.
    """

    grapheme: str
    """The source grapheme (lower-cased, as tokenised)."""

    span: Tuple[int, int]
    """``(start, end)`` character offsets locating the grapheme, following
    the same NFC/casefold contract as :attr:`GraphemeContext.span`::

        import unicodedata
        unicodedata.normalize("NFC", text)[start:end].lower() == grapheme
    """

    candidates: Tuple[Candidate, ...]
    """Ranked IPA options, best (lowest ``cost``) first. Never empty for a
    GRAPHEME slot; ``candidates[0]`` is the canonical realisation."""

    @property
    def top(self) -> Candidate:
        """The best (lowest-cost) candidate for this slot."""
        return self.candidates[0]

    def __repr__(self) -> str:
        return (
            f"SegmentSlot({self.grapheme!r}, span={self.span}, "
            f"candidates={self.candidates!r})"
        )


# ═══════════════════════════════════════════════════════════════════════════
# Per-word confidence / OOV signal (B5)
# ═══════════════════════════════════════════════════════════════════════════
#
# A pure, deterministic read off the lattice slots — no global state, no
# randomness, thread-safe. The signal answers one question for a downstream
# specialized phonemizer: *where should it spend its expensive lexicon/rules?*
# High confidence ⇒ trust the base engine's fallback; low confidence ⇒ the
# base engine is unsure, so the specialized engine earns its keep there.
#
# It is built entirely from costs the lattice already carries
# (``Candidate.cost`` = −log P for a weighted spec, rank cost otherwise; see
# ``docs/lattice.md``), combining three signals:
#
# 1. **Ambiguity** — the top-1 vs top-2 ``cost`` margin *within* a slot. A
#    large margin means one option dominates (confident); a margin of ``0``
#    means two options tie (maximally ambiguous). A slot with a single
#    candidate has no rival, so its margin is ``+inf`` (fully unambiguous).
#    Mapped to ``[0, 1]`` by ``1 − exp(−margin)``: ``margin=0 → 0``,
#    ``margin=+inf → 1``.
# 2. **Rarity** — the absolute cost of the *best* candidate. A slot whose
#    winner is itself high-cost (a rare mapping, large −log P) is less
#    trustworthy than one whose winner is the canonical ``cost=0`` option.
#    Mapped by ``exp(−cost1)``: ``cost1=0 → 1``, larger cost → smaller.
# 3. **Coverage / OOV** — folded in by the caller (see
#    :meth:`G2P.word_confidence`): any unmapped grapheme multiplies the
#    lattice confidence by ``coverage`` (< 1), sharply lowering it.
#
# Per slot the ambiguity and rarity factors multiply; across the word the
# **minimum** slot confidence wins ("weakest link"): a single ambiguous or
# rare position drags the whole word down, which is exactly the position a
# downstream engine should target.


def slot_confidence(slot: "SegmentSlot") -> float:
    """Confidence in ``slot.top`` being the right realisation, in ``[0, 1]``.

    Combines the intra-slot **ambiguity** margin (top-1 vs top-2 ``cost``)
    with the **rarity** of the winning candidate (its absolute ``cost``).
    Returns ``1.0`` for an unambiguous, canonical slot (single candidate, or
    a decisive margin over a zero-cost winner) and approaches ``0.0`` as the
    top two candidates tie and/or the winner is a rare (high-cost) mapping.
    A pure function of the slot — no state, deterministic.
    """
    cands = slot.candidates
    if not cands:
        return 0.0
    cost1 = cands[0].cost
    if len(cands) >= 2:
        margin = cands[1].cost - cost1
        ambiguity = 1.0 - math.exp(-margin)
    else:
        ambiguity = 1.0  # no rival candidate → unambiguous
    rarity = math.exp(-cost1) if cost1 > 0.0 else 1.0
    return ambiguity * rarity


def lattice_confidence(slots: Sequence["SegmentSlot"]) -> float:
    """Aggregate :func:`slot_confidence` across a word's lattice ``slots``.

    Uses the **minimum** ("weakest link") slot confidence: the least
    confident position bounds the word. An empty lattice (no grapheme slots)
    returns ``1.0`` — there is nothing the engine was unsure about. Does not
    fold OOV/coverage; the caller multiplies that in (see
    :meth:`G2P.word_confidence`).
    """
    if not slots:
        return 1.0
    return min(slot_confidence(s) for s in slots)


# ═══════════════════════════════════════════════════════════════════════════
# Context-aware grapheme view
# ═══════════════════════════════════════════════════════════════════════════

class GraphemeContext:
    """A context-aware view over one GRAPHEME :class:`Token`.

    Wraps a single grapheme token and exposes what phonemizers built on
    top of this library otherwise re-roll by hand: access to neighbouring
    grapheme tokens (``prev``/``next``, arbitrary ``±N`` offsets and a
    ``neighbors`` window), the grapheme's character span, and
    phonological-class predicates that delegate to
    :mod:`orthography2ipa.vowels` (the single source of truth for vowel
    classification — no vowel set is defined here).

    Neighbours are **word-local**: they are the nearest GRAPHEME tokens
    *within the same run of graphemes*, and never cross a WHITESPACE,
    PUNCTUATION, DIGIT or UNKNOWN token. The first grapheme of a word has
    ``prev is None``; the last has ``next is None``. Offsets that fall past
    a word edge return ``None`` (from :meth:`at`) or are omitted (from
    :meth:`neighbors`).

    Class predicates delegate to :mod:`orthography2ipa.vowels` on the
    grapheme's first character. For the common single-character vowel
    graphemes this is exact; for multi-character graphemes (digraphs such
    as ``ch``/``qu``/``ai``) the leading character is used, so a
    consonant digraph reports as a consonant and a vowel digraph reports
    by its leading vowel.

    Instances are cheap flyweights created once per
    :meth:`PhonetokTokenizer.tokenize_with_context` call (O(n) overall)
    and hold back-references into their :class:`TokenSequence`; they are
    not intended to be constructed directly.
    """

    __slots__ = ("token", "index", "_run", "_run_pos", "_vowel_graphemes")

    def __init__(
            self,
            token: Token,
            index: int,
            run: List["GraphemeContext"],
            run_pos: int,
            vowel_graphemes: FrozenSet[str] = frozenset(),
    ) -> None:
        self.token = token
        """The wrapped GRAPHEME :class:`Token`."""

        self.index = index
        """Zero-based position of this grapheme among *all* GRAPHEME tokens
        in the sequence (whitespace/punctuation excluded)."""

        self._run = run
        self._run_pos = run_pos
        self._vowel_graphemes = vowel_graphemes
        """The owning spec's ``vowel_graphemes`` override set (default empty
        — the previous closed-inventory-only behaviour)."""

    # ─── Convenience passthroughs ───────────────────────────────────────

    @property
    def grapheme(self) -> str:
        """The surface grapheme string (lower-cased, as tokenised)."""
        return self.token.grapheme

    @property
    def ipa(self) -> Tuple[str, ...]:
        """Possible IPA values for this grapheme (from the token)."""
        return self.token.ipa

    @property
    def span(self) -> Tuple[int, int]:
        """``(start, end)`` character offsets locating this grapheme.

        The offsets index the **NFC-normalised** form of the input that
        :meth:`tokenize` works on, and :attr:`grapheme` is **case-folded**
        (lower-cased). The exact contract is therefore::

            import unicodedata
            unicodedata.normalize("NFC", text)[start:end].lower() == grapheme

        A raw ``text[start:end]`` round-trip against the caller's original
        string only holds when that string is already lower-case NFC — it
        breaks for upper-case input (offsets index the un-folded text) and
        for NFD input (offsets index the NFC-normalised text)."""
        start = self.token.position
        return (start, start + self.token.length)

    # ─── Word-local neighbour access ────────────────────────────────────

    def at(self, offset: int) -> Optional["GraphemeContext"]:
        """Return the grapheme *offset* positions away within the same word.

        ``at(0)`` is ``self``, ``at(1)`` the next grapheme, ``at(-2)`` two
        graphemes back. Returns ``None`` when the offset falls before the
        first or past the last grapheme of the current word (run).
        """
        j = self._run_pos + offset
        if 0 <= j < len(self._run):
            return self._run[j]
        return None

    @property
    def prev(self) -> Optional["GraphemeContext"]:
        """Nearest preceding grapheme within the same word, or ``None``."""
        return self.at(-1)

    @property
    def next(self) -> Optional["GraphemeContext"]:
        """Nearest following grapheme within the same word, or ``None``."""
        return self.at(1)

    def neighbors(self, n: int = 1) -> List["GraphemeContext"]:
        """Return up to ``2*n`` neighbouring graphemes within ``±n``.

        Ordered left-to-right (``-n … -1, +1 … +n``); ``self`` is excluded.
        Offsets past a word edge are clamped away (omitted), so a word-edge
        grapheme returns fewer than ``2*n`` neighbours.
        """
        if n < 1:
            return []
        out: List["GraphemeContext"] = []
        for k in range(-n, n + 1):
            if k == 0:
                continue
            ctx = self.at(k)
            if ctx is not None:
                out.append(ctx)
        return out

    # ─── Phonological-class predicates (delegate to vowels.py) ──────────

    @property
    def is_vowel(self) -> bool:
        """True if this grapheme is a written vowel — in **any** script
        (:func:`orthography2ipa.vowels.grapheme_is_vowel`).

        Latin and Greek are decided by the letter itself; every other script is
        decided by the spec's own data (the grapheme's flat-table IPA) and by
        Unicode. ``self.ipa`` is the *flat* ``spec.graphemes`` entry, not a
        positionally-resolved realisation, so the positional resolution that
        consults this predicate cannot loop back into itself."""
        return grapheme_is_vowel(self.grapheme, self.ipa, self._vowel_graphemes)

    @property
    def is_consonant(self) -> bool:
        """True if this grapheme is not a vowel (its complement among
        GRAPHEME tokens)."""
        return bool(self.grapheme) and not self.is_vowel

    @property
    def is_front(self) -> bool:
        """True if this grapheme is a *front* vowel, in any script
        (:func:`orthography2ipa.vowels.grapheme_vowel_axis`) — the letter for
        Latin/Greek, the spec's IPA elsewhere."""
        return grapheme_vowel_axis(self.grapheme, self.ipa, self._vowel_graphemes) == "front"

    @property
    def is_back(self) -> bool:
        """True if this grapheme is a *back* vowel, in any script
        (:func:`orthography2ipa.vowels.grapheme_vowel_axis`) — the letter for
        Latin/Greek, the spec's IPA elsewhere."""
        return grapheme_vowel_axis(self.grapheme, self.ipa, self._vowel_graphemes) == "back"

    @property
    def is_palatal(self) -> bool:
        """True if this grapheme's *primary IPA* is a palatal / palato-alveolar
        consonant (:func:`orthography2ipa.vowels.is_palatal_consonant`).

        Unlike the vowel-class predicates (which read the written letter), this
        reads the sound the grapheme maps to — ``ipa[0]`` — because palatality
        is a property of the phoneme: ⟨lh⟩→/ʎ/, ⟨nh⟩→/ɲ/, ⟨ch⟩→/ʃ/ all report
        palatal regardless of their spelling. Used by the ``BEFORE_PALATAL`` /
        ``AFTER_PALATAL`` positions and the ``"palatal"`` allophone-rule class."""
        return bool(self.ipa) and is_palatal_consonant(self.ipa[0])

    @property
    def is_emphatic(self) -> bool:
        """True if this grapheme's *primary IPA* is a pharyngealized
        ("emphatic") consonant (:func:`orthography2ipa.vowels.is_pharyngealized_consonant`).

        Like :attr:`is_palatal`, this reads the sound the grapheme maps to,
        not its spelling: any IPA carrying the ``ˤ`` diacritic qualifies,
        so it is a generic feature class — not Arabic-specific — even
        though Arabic's ``sˤ dˤ tˤ ðˤ`` are its best-known instance (Watson
        2002; Davis 1995). Used by the ``"emphatic"`` allophone-rule
        neighbour class (emphasis-spread / tafkhim vowel backing)."""
        return bool(self.ipa) and is_pharyngealized_consonant(self.ipa[0])

    def __repr__(self) -> str:
        return f"GraphemeContext({self.grapheme!r}, index={self.index})"


class TokenSequence:
    """An indexed, context-aware view over a tokenised string.

    Built once by :meth:`PhonetokTokenizer.tokenize_with_context`, it keeps
    the full token stream (``tokens``) and wraps every GRAPHEME token in a
    :class:`GraphemeContext` that can reach its word-local neighbours in
    O(1). Iterating a :class:`TokenSequence` yields the
    :class:`GraphemeContext` views in order; indexing and ``len`` operate
    on the grapheme contexts too.

    The underlying full token list (including whitespace/punctuation) stays
    available via :attr:`tokens` for callers that need it.
    """

    __slots__ = ("tokens", "_contexts")

    def __init__(
            self,
            tokens: List[Token],
            vowel_graphemes: FrozenSet[str] = frozenset(),
    ) -> None:
        self.tokens = tokens
        """The complete token list, exactly as :meth:`tokenize` produced it."""

        contexts: List[GraphemeContext] = []
        run: List[GraphemeContext] = []
        for tok in tokens:
            if tok.kind == TokenKind.GRAPHEME:
                ctx = GraphemeContext(
                    tok, len(contexts), run, len(run), vowel_graphemes)
                run.append(ctx)
                contexts.append(ctx)
            else:
                # Any non-grapheme token ends the current word run.
                run = []
        self._contexts = contexts

    @property
    def graphemes(self) -> List[GraphemeContext]:
        """All :class:`GraphemeContext` views, in order."""
        return self._contexts

    def __iter__(self):
        return iter(self._contexts)

    def __len__(self) -> int:
        return len(self._contexts)

    def __getitem__(self, i):
        return self._contexts[i]

    def __repr__(self) -> str:
        return f"TokenSequence(graphemes={len(self._contexts)})"


def flat_contexts(
        g_tokens: List[Token],
        vowel_graphemes: FrozenSet[str] = frozenset(),
) -> List["GraphemeContext"]:
    """Wrap a flat list of GRAPHEME tokens as one contiguous run.

    Unlike :class:`TokenSequence` (which starts a new word-local run at
    every non-grapheme token), this treats *all* the given tokens as a
    single neighbour run. The engine calls it after word-splitting has
    already stripped whitespace/punctuation, so the per-word grapheme
    tokens (including any that flank an in-word UNKNOWN character) stay
    adjacent — preserving the engine's established neighbour semantics.
    """
    run: List["GraphemeContext"] = []
    for i, tok in enumerate(g_tokens):
        run.append(GraphemeContext(tok, i, run, i, vowel_graphemes))
    return run


# ═══════════════════════════════════════════════════════════════════════════
# Punctuation / digit detection
# ═══════════════════════════════════════════════════════════════════════════

#: Punctuation that writes a PAUSE — the mark of an intonational-phrase
#: boundary. Cross-word phonology (sandhi, liaison) applies inside a
#: phonological phrase and stops at this break: nothing joins the two words a
#: pause separates (Nespor & Vogel 1986, *Prosodic Phonology*, on the
#: intonational phrase). It is therefore a WRITING-SYSTEM fact, not a Latin
#: one, and every script's pause marks are named here rather than left to an
#: ASCII set that silently exempts every non-Latin orthography.
#:
#: Each entry is named because a set of bare code points cannot be reviewed.
#: Only marks that end an utterance or a clause are listed: quotation marks,
#: brackets, hyphens, apostrophes and word SEPARATORS (Ethiopic wordspace,
#: Tibetan tsheg) are not pauses and stay out.
PAUSE_PUNCTUATION: Dict[str, str] = {
    # ── Latin / common ──────────────────────────────────────────────────
    ".": "FULL STOP",
    ",": "COMMA",
    ";": "SEMICOLON",
    ":": "COLON",
    "!": "EXCLAMATION MARK",
    "?": "QUESTION MARK",
    "\u2026": "HORIZONTAL ELLIPSIS",
    "\u037E": "GREEK QUESTION MARK",
    "\u2E2E": "REVERSED QUESTION MARK",
    # ── Armenian / Hebrew ───────────────────────────────────────────────
    # Armenian ՛ ՜ ՞ sit INSIDE the word on the stressed vowel and are not
    # pauses; only the sentence-final ։ is.
    "\u0589": "ARMENIAN FULL STOP",
    "\u05C3": "HEBREW PUNCTUATION SOF PASUQ",
    # ── Arabic script (Arabic, Persian, Urdu) ───────────────────────────
    "\u060C": "ARABIC COMMA",
    "\u061B": "ARABIC SEMICOLON",
    "\u061E": "ARABIC TRIPLE DOT PUNCTUATION MARK",
    "\u061F": "ARABIC QUESTION MARK",
    "\u06D4": "ARABIC FULL STOP",
    # ── Syriac ──────────────────────────────────────────────────────────
    "\u0700": "SYRIAC END OF PARAGRAPH",
    "\u0701": "SYRIAC SUPRALINEAR FULL STOP",
    "\u0702": "SYRIAC SUBLINEAR FULL STOP",
    "\u0703": "SYRIAC SUPRALINEAR COLON",
    "\u0704": "SYRIAC SUBLINEAR COLON",
    # ── N'Ko ────────────────────────────────────────────────────────────
    "\u07F8": "NKO COMMA",
    "\u07F9": "NKO EXCLAMATION MARK",
    # ── Brahmic: danda and its descendants ──────────────────────────────
    "\u0964": "DEVANAGARI DANDA",
    "\u0965": "DEVANAGARI DOUBLE DANDA",
    "\u104A": "MYANMAR SIGN LITTLE SECTION",
    "\u104B": "MYANMAR SIGN SECTION",
    "\u17D4": "KHMER SIGN KHAN",
    "\u17D5": "KHMER SIGN BARIYOOSAN",
    "\u1944": "LIMBU EXCLAMATION MARK",
    "\u1945": "LIMBU QUESTION MARK",
    "\u1C7E": "OL CHIKI PUNCTUATION MUCAAD",
    "\u1C7F": "OL CHIKI PUNCTUATION DOUBLE MUCAAD",
    "\uA9C7": "JAVANESE PADA PANGKAT",
    "\uA9C8": "JAVANESE PADA LINGSA",
    "\uA9C9": "JAVANESE PADA LUNGSI",
    "\uAA5D": "CHAM PUNCTUATION DANDA",
    "\uAA5E": "CHAM PUNCTUATION DOUBLE DANDA",
    "\uAA5F": "CHAM PUNCTUATION TRIPLE DANDA",
    "\uABEB": "MEETEI MAYEK CHEIKHEI",
    # ── Ethiopic ────────────────────────────────────────────────────────
    # U+1361 ETHIOPIC WORDSPACE separates words, so it is not listed.
    "\u1362": "ETHIOPIC FULL STOP",
    "\u1363": "ETHIOPIC COMMA",
    "\u1364": "ETHIOPIC SEMICOLON",
    "\u1365": "ETHIOPIC COLON",
    "\u1367": "ETHIOPIC QUESTION MARK",
    # ── Other scripts ───────────────────────────────────────────────────
    "\u166E": "CANADIAN SYLLABICS FULL STOP",
    "\u1802": "MONGOLIAN COMMA",
    "\u1803": "MONGOLIAN FULL STOP",
    "\uA4FE": "LISU PUNCTUATION COMMA",
    "\uA4FF": "LISU PUNCTUATION FULL STOP",
    "\uA60D": "VAI COMMA",
    "\uA60E": "VAI FULL STOP",
    "\uA60F": "VAI QUESTION MARK",
    # ── CJK, fullwidth and halfwidth forms ──────────────────────────────
    "\u3001": "IDEOGRAPHIC COMMA",
    "\u3002": "IDEOGRAPHIC FULL STOP",
    "\uFF01": "FULLWIDTH EXCLAMATION MARK",
    "\uFF0C": "FULLWIDTH COMMA",
    "\uFF0E": "FULLWIDTH FULL STOP",
    "\uFF1A": "FULLWIDTH COLON",
    "\uFF1B": "FULLWIDTH SEMICOLON",
    "\uFF1F": "FULLWIDTH QUESTION MARK",
    "\uFF61": "HALFWIDTH IDEOGRAPHIC FULL STOP",
    "\uFF64": "HALFWIDTH IDEOGRAPHIC COMMA",
}

#: Character class of every pause mark, spliced into ``_PUNCT_RE`` below.
#: Generating it from :data:`PAUSE_PUNCTUATION` is what keeps the two in step:
#: a pause mark the tokenizer does not classify as PUNCTUATION never reaches
#: the phrase-boundary check at all — it glues to the word instead (the
#: Arabic comma did exactly that, so ``فِي، البَيْتِ`` elided across its own
#: comma while the ASCII comma blocked).
_PAUSE_CLASS = "".join(re.escape(c) for c in sorted(PAUSE_PUNCTUATION))

# Broad punctuation set covering Latin, CJK, and typographic marks.
_PUNCT_RE = re.compile(
    r"["
    + _PAUSE_CLASS +
    r"\u0021-\u002F"  # ! " # $ % & ' ( ) * + , - . /
    r"\u003A-\u0040"  # : ; < = > ? @
    r"\u005B-\u0060"  # [ \ ] ^ _ `
    r"\u007B-\u007E"  # { | } ~
    r"\u00A1-\u00BF"  # ¡ ¢ … ¿
    r"\u2010-\u2027"  # ‐ – — ― … ‧
    r"\u2030-\u205E"  # ‰ ′ ″ …
    r"\u3001-\u3003"  # 、。〃 (CJK)
    r"\uFF01-\uFF0F"  # ！ … ／ (fullwidth)
    r"\uFF1A-\uFF20"  # ： … ＠
    r"\uFF3B-\uFF40"  # ［ … ｀
    r"\uFF5B-\uFF65"  # ｛ … ･
    r"\u00AB\u00BB"  # « »
    r"\u2018-\u201F"  # ' ' ‚ ‛ " " „ ‟
    r"\u2039\u203A"  # ‹ ›
    r"]+"
)

_DIGIT_RE = re.compile(r"[0-9\u0660-\u0669\u06F0-\u06F9\u0966-\u096F]+")

_WS_RE = re.compile(r"\s+")


# ═══════════════════════════════════════════════════════════════════════════
# Trie for grapheme matching (maximal munch)
# ═══════════════════════════════════════════════════════════════════════════

class _TrieNode:
    """Simple prefix-trie node for grapheme lookup."""

    __slots__ = ("children", "grapheme_key")

    def __init__(self) -> None:
        self.children: Dict[str, _TrieNode] = {}
        self.grapheme_key: Optional[str] = None  # set at leaf


class _GraphemeTrie:
    """Prefix trie built from a grapheme table.

    Supports case-insensitive longest-match lookup.
    """

    def __init__(self, graphemes: Dict[str, List[str]], lang: str = "") -> None:
        self.lang = lang
        self.root = _TrieNode()
        self.max_len = 0
        for key in graphemes:
            lk = key.lower()
            node = self.root
            for ch in lk:
                if ch not in node.children:
                    node.children[ch] = _TrieNode()
                node = node.children[ch]
            node.grapheme_key = lk
            self.max_len = max(self.max_len, len(lk))

    def longest_match(self, text: str, start: int) -> Optional[str]:
        """Return the longest grapheme key matching at *start*, or None."""
        node = self.root
        best: Optional[str] = None
        for i in range(start, min(start + self.max_len, len(text))):
            ch = _lower(text[i], self.lang)
            if ch not in node.children:
                break
            node = node.children[ch]
            if node.grapheme_key is not None:
                best = node.grapheme_key
        return best


def constrain_nasal_carriers(
        slot_branches: List[List[Tuple[str, float]]],
) -> List[List[Tuple[str, float]]]:
    """Push the nasal-carrier requirement back onto the preceding slot.

    A slot whose ONLY reading is the bare combining tilde (a coda ⟨ں⟩ /
    ⟨m n⟩ nasalisation slot) cannot be realised unless the segment before
    it is an oral vowel or a glide — that is the guard in
    :meth:`PhonetokTokenizer._expand_beam`. The guard is a BIGRAM
    constraint, but it is only evaluated once the previous slot has
    already been chosen, so a narrow beam can commit to a non-carrier
    reading and then have no legal continuation at all. Urdu's
    hamza-on-waw plurals are exactly that shape: ⟨ؤ⟩ resolves to /ʔ/ at
    cost 0 and to /o/ at cost 1, so a width-1 (greedy) search takes /ʔ/
    and is then stuck, while a width-8 search keeps /o/ alive and returns
    the legal *aːnsəõ*. The two paths disagreed, which is precisely the
    ``word_candidates()[0] != transcribe_word()`` divergence.

    Resolving the constraint HERE — before any pruning — makes it
    search-width independent: each candidate predecessor slot simply loses
    the readings that cannot carry the tilde, provided it keeps at least
    one that can. An empty (deleted) reading is always kept: it
    contributes no segment, so the carrier can be supplied by a slot
    further left — and because a deletable slot means the ACTUAL carrier
    might land on whichever slot precedes it, the filter walks back past
    every such deletable slot (not just the immediate predecessor) until
    it reaches one that cannot delete itself. A slot with an oral
    fallback beside the tilde is left alone — there the runtime guard
    (:meth:`PhonetokTokenizer._expand_beam`) has a legal alternative and
    no backwards pressure is needed.

    A shape that is NOT covered by construction: a chain where the
    deletable slot sits behind another non-deletable, non-carrier slot
    that has no oral fallback of its own (e.g. two stacked silent
    letters between the vowel and the tilde, where the outer one cannot
    itself resolve to an oral vowel). No language spec shipped with this
    package has that shape — verified by an exhaustive search over every
    deletable-grapheme pair in every tilde-bearing language's inventory,
    not just spot-checked — so it is left undocumented as a test case
    rather than carrying a speculative ``xfail``; add one if such a
    shape is ever added to a spec.

    Emitted IPA normal form: nasalisation marks the base VOWEL, with any
    length mark following it (``ũː``), never the reverse (``uː̃``, tilde
    trailing the length mark) — see :func:`_splice_nasal_tilde`, which
    performs the actual insertion once :meth:`PhonetokTokenizer.
    _expand_beam` accepts a tilde branch; this function only decides
    which branches survive, not how the accepted tilde is written.

    Mutates and returns *slot_branches*.
    """
    for idx in range(1, len(slot_branches)):
        branches = slot_branches[idx]
        if not branches or any(ipa != _NASAL_TILDE for ipa, _ in branches):
            continue
        j = idx - 1
        while j >= 0:
            prev = slot_branches[j]
            if not prev:
                break
            has_empty = any(not ipa for ipa, _ in prev)
            kept = [(ipa, cost) for ipa, cost in prev
                    if not ipa or _carrier_tail(ipa) in _NASAL_CARRIERS]
            if kept and len(kept) != len(prev):
                slot_branches[j] = kept
            if not has_empty:
                break
            j -= 1
    return slot_branches


def _path_similarity(a: IPAPath, b: IPAPath) -> float:
    """Fraction of aligned segments two equal-length paths share (0..1).

    Paths through one word's lattice always share a segment count, so a
    positional (Hamming-style) overlap is well defined; for the rare
    differing-length case the shorter length is used as the denominator.
    """
    n = min(len(a.segments), len(b.segments))
    if n == 0:
        return 0.0
    same = sum(1 for x, y in zip(a.segments, b.segments) if x == y)
    return same / n


def _rerank_diverse(paths: List[IPAPath], diversity: float) -> List[IPAPath]:
    """Maximal-Marginal-Relevance re-ranking that demotes near-duplicates.

    The lowest-cost path is kept first; each subsequent pick minimises
    ``score + diversity × (max similarity to an already-selected path)``,
    so paths that differ from the top only in a single grapheme are pushed
    down in favour of genuinely different pronunciations. Ties fall back to
    the incoming ``(score, ipa)`` order (``paths`` is pre-sorted).
    """
    remaining = list(paths)
    selected: List[IPAPath] = []
    while remaining:
        if not selected:
            selected.append(remaining.pop(0))
            continue
        best_i = 0
        best_key: Optional[Tuple[float, str]] = None
        for i, p in enumerate(remaining):
            sim = max(_path_similarity(p, s) for s in selected)
            key = (p.score + diversity * sim, p.ipa)
            if best_key is None or key < best_key:
                best_key = key
                best_i = i
        selected.append(remaining.pop(best_i))
    return selected


# ═══════════════════════════════════════════════════════════════════════════
# Main tokenizer
# ═══════════════════════════════════════════════════════════════════════════

class PhonetokTokenizer:
    """Language-agnostic grapheme tokenizer with IPA beam expansion.

    Parameters
    ----------
    spec : LanguageSpec
        The language specification providing grapheme→IPA mappings.
    add_bos : bool
        Prepend a BOS token to every tokenize() result.
    add_eos : bool
        Append an EOS token to every tokenize() result.
    collapse_whitespace : bool
        Merge consecutive whitespace into a single WHITESPACE token.
    """

    # Special token surface strings
    BOS_STR = "<bos>"
    EOS_STR = "<eos>"
    UNK_STR = "<unk>"
    WS_STR = " "
    PUNCT_STR = "<punct>"
    DIGIT_STR = "<digit>"

    def __init__(
            self,
            spec: LanguageSpec,
            *,
            add_bos: bool = False,
            add_eos: bool = False,
            collapse_whitespace: bool = True,
    ) -> None:
        self.spec = spec
        self._fold_diacritics = frozenset(spec.fold_diacritics)
        self.add_bos = add_bos
        self.add_eos = add_eos
        self.collapse_whitespace = collapse_whitespace
        # Build normalised lookup (lowercase keys) from the base grapheme
        # table first.
        self._grapheme_ipa: Dict[str, Tuple[str, ...]] = {
            k.lower(): tuple(v) for k, v in spec.graphemes.items()
        }

        # Per-candidate weights aligned to `_grapheme_ipa` (lowercased
        # keys). Sparse — only graphemes whose spec used the weighted-object
        # form appear. Absent → `weights_for` returns None → the beam uses
        # rank cost (byte-identical to the pre-weights behaviour).
        self._grapheme_weights: Dict[str, Tuple[float, ...]] = {
            k.lower(): tuple(w)
            for k, w in (spec.grapheme_weights or {}).items()
        }

        # Grapheme keys that exist *only* as positional overrides (no entry
        # in the base `graphemes` table) must still be discoverable by the
        # maximal-munch trie, otherwise the tokenizer never recognises the
        # sequence and falls back to matching it character-by-character
        # (or as UNKNOWN tokens). Seed a fallback IPA value for those keys
        # from their positional candidates (DEFAULT position preferred,
        # else the first declared position) so tokenize() always has an
        # `ipa` value to attach; g2p.py's positional resolution logic
        # still consults `spec.positional_graphemes` afterwards to pick
        # the context-correct candidate.
        if spec.positional_graphemes:
            for grapheme, pos_map in spec.positional_graphemes.items():
                key = grapheme.lower()
                if key in self._grapheme_ipa or not pos_map:
                    continue
                candidates = pos_map.get(GraphemePosition.DEFAULT)
                if candidates is None:
                    candidates = next(iter(pos_map.values()))
                self._grapheme_ipa[key] = tuple(candidates)

        self._trie = _GraphemeTrie(self._grapheme_ipa, spec.code)

        # Escape hatches for the two abugida predicates below — see their
        # docstrings on LanguageSpec for the Thai/Lao motivation.
        self._dependent_vowels: FrozenSet[str] = frozenset(spec.dependent_vowels)
        #: Declared dependent-vowel graphemes longer than one character, by
        #: descending length — the lengths ``_supplies_vowel_at`` must try
        #: before falling back to the single-character test.
        self._dependent_vowel_spans: Tuple[int, ...] = tuple(sorted(
            {len(v) for v in self._dependent_vowels if len(v) > 1}, reverse=True
        ))
        self._preposed_vowels: FrozenSet[str] = frozenset(
            v.lower() for v in spec.preposed_vowels
        )
        self._coda_no_inherent_vowel: bool = spec.coda_no_inherent_vowel
        self._inherent_vowel_final: Optional[str] = spec.inherent_vowel_final

    def _supplies_vowel_at(self, text: str, pos: int) -> bool:
        """True if the grapheme starting at *pos* supplies a syllable nucleus.

        A dependent vowel sign is not always one character. A Burmese RHYME is
        written as a unit — an optional vowel sign, an optional final
        consonant carrying the asat ⟨်⟩, and an optional tone mark — and it
        is the unit that carries the nucleus: ⟨ကန်⟩ is [kàɴ], not *[ka̰nà].
        Only the whole ⟨န်⟩ says so; its first character alone is the letter
        ⟨န⟩, an ordinary /n/. Multi-character entries in
        :attr:`LanguageSpec.dependent_vowels` name such units, and the longest
        one matching at *pos* decides. Specs that declare only
        single-character dependent vowels reach the fallback unchanged.

        A mark the spec maps to NOTHING is transparent here. Such a mark
        spells no segment, so it cannot stand between a consonant and the
        vowel sign that is its nucleus: the Thai tone marks ⟨่ ้ ๊ ๋⟩ are
        written on the initial consonant while the vowel sign that follows
        them is the syllable's nucleus (⟨ก่อน⟩ is /kɔːn/, not *[ko.ʔɔːn]),
        and reading the mark itself as "no vowel here" surfaced the
        inherent vowel on a consonant that has one written for it.
        """
        while pos < len(text) and self._spells_nothing(text[pos]):
            pos += 1
        if pos >= len(text):
            return False
        for span in self._dependent_vowel_spans:
            key = text[pos:pos + span]
            if key in self._dependent_vowels:
                ipa_vals = self._grapheme_ipa.get(key)
                return bool(ipa_vals and ipa_vals[0] and _is_nucleus(ipa_vals[0]))
        return self._supplies_vowel(text[pos])

    def _spells_nothing(self, ch: str) -> bool:
        """True when *ch* is a combining mark the spec maps to nothing.

        Only an unconditional single empty candidate counts, the same test
        :meth:`_silenced_before_consonant` applies: a grapheme that also
        lists a real reading has not been declared segmentally empty. The
        transparency further requires *ch* to be a combining mark
        (:func:`unicodedata.combining` or category ``Mn``): a mark rides on
        the letter it attaches to and cannot itself divide a syllable.
        A syllable *separator* spelling nothing — Tibetan/Dzongkha's tsheg
        ⟨་⟩, category ``Po`` — is not a mark, and letting it stand as
        transparent here walks a look-back across the syllable boundary it
        marks and deletes the next syllable's inherent vowel.

        A multi-character key passes the same test on its parts: a letter (or
        mark) carrying only marks is still one letter with its marks, and a
        spec that maps the whole sequence to nothing has cancelled that
        letter. Thai thanthakhat does exactly this — ⟨ม์⟩ is silent in
        ⟨คลอโรฟอร์ม⟩ /kʰlɔːroːfɔːm/ — and leaving the killed cluster opaque
        surfaced an inherent vowel on the consonant in front of it.
        """
        ipa_vals = self._grapheme_ipa.get(ch)
        if ipa_vals is None or list(ipa_vals) != [""]:
            return False
        if len(ch) == 1:
            return _is_a_mark(ch)
        return (unicodedata.category(ch[0]).startswith("L") or _is_a_mark(ch[0])) \
            and all(_is_a_mark(c) for c in ch[1:])

    def _match_transparent(
            self, text: str, start: int,
            is_transparent: Callable[[str], bool],
    ) -> Tuple[Optional[str], int]:
        """Longest trie match at *start*, skipping transparent marks.

        Like :meth:`_GraphemeTrie.longest_match`, but once a character has
        advanced the trie, a run of characters *is_transparent* accepts is
        stepped over without moving the trie node — so a multi-character
        key such as Lao ⟨ົາ⟩ still matches ⟨ົ⟩ + tone mark + ⟨າ⟩. Returns
        the matched key (or ``None``) and the text offset just past it, so
        the caller can consume the mark it swallowed along with the key.
        """
        node = self._trie.root
        i = start
        n = len(text)
        best: Optional[str] = None
        best_end = start
        started = False
        while i < n:
            ch = _lower(text[i], self._trie.lang)
            if ch in node.children:
                node = node.children[ch]
                i += 1
                started = True
                if node.grapheme_key is not None:
                    best = node.grapheme_key
                    best_end = i
            elif started and is_transparent(text[i]):
                i += 1
            else:
                break
        return best, best_end

    def _silent_marker_head(self, gkey: str) -> Optional[str]:
        """The leading letter *gkey* declares silent, or None.

        A digraph whose reading is exactly the reading of its tail declares
        its first letter to spell nothing of its own: Thai ho nam ⟨หม⟩ reads
        /m/, the same as ⟨ม⟩ alone, because ⟨ห⟩ there is a tone-class marker
        written on the sonorant that OPENS the syllable (⟨หมา⟩ /maː/). A
        digraph that adds or changes a segment (⟨ทร⟩ /s/, ⟨กร⟩ /kr/) does not
        match this test.
        """
        if len(gkey) < 2:
            return None
        head, tail = gkey[0], gkey[1:]
        head_ipa = self._grapheme_ipa.get(head)
        if not head_ipa or not head_ipa[0]:
            return None
        if list(self._grapheme_ipa.get(gkey) or ()) != list(
                self._grapheme_ipa.get(tail) or (None,)):
            return None
        return head

    def _marker_head_is_the_onset(
        self, gkey: str, ckey: str, text: str, after: int,
    ) -> bool:
        """True when a preposed vowel makes a digraph's silent head the onset.

        A silent-head digraph (see :meth:`_silent_marker_head`) asserts that
        its tail opens the syllable. A preposed vowel written in front of the
        head can contradict that: the vowel belongs to the letter it precedes,
        so the head can be the onset and the tail the coda. Which reading
        holds is decided by whether the syllable still has a coda slot for the
        tail to leave empty. Thai ⟨ไหม⟩ is /maj/ and ⟨เหลือ⟩ is /lɯːɔː/ —
        ⟨ไ⟩ spells its own final glide and ⟨เ◌ือ⟩ writes the rest of its
        nucleus after the cluster, so the syllable is already closed or still
        unfinished and ho nam stands. ⟨โหมด⟩ is /moːt̚/, where ⟨ด⟩ takes the
        coda slot. Only when the vowel ends open AND nothing follows the tail
        is the tail the one available coda, and then the head is the onset:
        ⟨โหม⟩ is /hoːm/, not */moː/.
        """
        v_ipa = self._grapheme_ipa.get(gkey) or ()
        if not v_ipa or not _ends_in_a_vowel(v_ipa[0]):
            return False
        pos = after + len(ckey)
        first = True
        while pos < len(text):
            nkey = self._trie.longest_match(text, pos)
            if nkey is None:
                return not text[pos].isalpha()
            n_ipa = self._grapheme_ipa.get(nkey) or ()
            if any(n_ipa):
                return False
            if first and self._spells_nothing(nkey):
                # A mark rides the letter it is written on, and a tone mark
                # is written on the SYLLABLE INITIAL (⟨ก่อน⟩ /kɔːn/ marks
                # ⟨ก⟩). A mark standing on the tail therefore confirms the
                # tail is the initial and the digraph's reading stands:
                # ⟨แหล่⟩ is /lɛː/, not */hɛːl/.
                return False
            first = False
            pos += len(nkey)
        return True

    def _supplies_vowel(self, ch: str) -> bool:
        """True if *ch* is a combining mark that supplies a vowel of its own.

        This is what distinguishes a dependent vowel sign (matra) — which
        *replaces* a consonant's inherent vowel — from the other marks that may
        follow a consonant (anusvara, candrabindu, nukta, visarga), which do
        not and so leave the inherent vowel standing.

        The test is data-driven rather than a codepoint list: a mark supplies a
        vowel when the spec itself maps it to one. A spec that maps its
        anusvara to a nasal consonant therefore keeps the inherent vowel with
        no special-casing anywhere in the engine.
        """
        if (
            unicodedata.category(ch) not in ("Mn", "Mc")
            and ch not in self._dependent_vowels
        ):
            # Category Mn/Mc (combining mark) is the default, script-agnostic
            # signal that a character is a dependent vowel sign rather than a
            # base letter. It fails for the Tai scripts: Thai/Lao spacing
            # vowel signs (⟨า ะ⟩ / ⟨າ ະ⟩) are encoded as category Lo — plain
            # spacing letters, indistinguishable from a consonant by category
            # alone. `dependent_vowels` is the spec-level escape hatch (see
            # LanguageSpec.dependent_vowels) naming the graphemes that are
            # dependent vowel signs despite their Unicode category; every
            # other spec leaves it empty and this check is a no-op.
            return False
        ipa_vals = self._grapheme_ipa.get(ch)
        if not ipa_vals:
            return False
        first = ipa_vals[0]
        if not first:
            return False
        head = first[0]
        if unicodedata.combining(head):
            # The mark's IPA opens with a combining diacritic (e.g. Malayalam
            # anusvara → "◌̃m"). A diacritic *modifies* a neighbouring vowel; it
            # never supplies a syllable nucleus of its own, so the consonant's
            # inherent vowel still surfaces and is what the diacritic attaches
            # to.
            return False
        # What cancels the inherent vowel is a NUCLEUS — and a nucleus is not
        # only a vowel letter. The vocalic-R/L matras (Devanagari ⟨ृ⟩ and its
        # cognates across Brahmic) map to SYLLABIC CONSONANTS — /r̩/, /l̩/ —
        # which are the syllable's nucleus exactly as /a/ is. Testing only the
        # head character misses them, because that head is a consonant letter:
        # ⟨कृ⟩ → "r̩" left the inherent vowel standing, giving कृष्ण *kər̩əʂɳə
        # for kr̩ʂɳə. Syllabicity is marked by a combining diacritic (U+0329
        # below, U+030D above), so scan the whole string rather than the head.
        return _is_nucleus(first)

    def _declares_postvocalic_reading(self, gkey: str) -> bool:
        """True when the spec gives *gkey* its own reading AFTER a vowel.

        This is the data's way of saying a letter can close a syllable: a
        spec writes ``positional_graphemes[gkey]["after_vowel"]`` for the
        letters that follow a nucleus, which for Tibetan is exactly the
        suffix set ⟨ག ང ད ན བ མ འ ར ལ ས⟩ and for Dzongkha its own
        smaller one. A letter with no such entry is never described
        post-vocalically by its spec, so nothing licenses reading it as
        part of a coda.
        """
        entry = self.spec.positional_graphemes.get(gkey)
        return bool(entry) and GraphemePosition.AFTER_VOWEL in entry

    def _syllable_has_nucleus(self, tokens: Sequence[Token]) -> bool:
        """True if the syllable being built already has its vowel.

        :meth:`_prev_gives_nucleus` reads only the token before, which is
        enough while a syllable has at most one coda letter. A written coda
        may be longer: the Tibetan post-suffix ⟨ས⟩ stands after the suffix
        ⟨ག ང བ མ⟩, so in ⟨ཁམས⟩ the letter before it is the coda ⟨མ⟩ and the
        nucleus lies one further back.

        The walk back is bounded by the spec's OWN coda declaration, and
        that bound is the whole point. Only a letter the spec describes
        post-vocalically (:meth:`_declares_postvocalic_reading`) is
        transparent here; anything else stops the search. Without the
        bound this asks "is there a vowel anywhere behind me", and in a
        script that writes a syllable's vowel nowhere at all the answer is
        yes for a letter that is really the ONSET of the next syllable:
        Thai ⟨เอกชน⟩ and Lao ⟨ພຸດທະ⟩ would lose the implicit vowel of
        their second syllable and collapse into consonant runs the
        phonotactics forbid. Neither spec declares any post-vocalic
        reading, so for them the search stops at the first letter and the
        pre-existing one-token behaviour stands.

        A mark the spec maps to nothing is transparent for the same reason
        it is transparent to :meth:`_supplies_vowel_at`: it spells no
        segment, so it is not the letter that stops the walk. Thai writes
        its tone mark on the initial consonant, between that consonant's
        vowel sign and the coda letter (⟨ยิ้ม⟩ = ⟨ย⟩+⟨ิ⟩+⟨้⟩+⟨ม⟩, /jim/),
        and treating the mark as an opaque letter made the coda ⟨ม⟩ open a
        syllable of its own.
        """
        for tok in reversed(tokens):
            if (tok.kind == TokenKind.GRAPHEME
                    and list(tok.ipa or ()) == [""]
                    and self._spells_nothing(tok.grapheme)):
                continue
            if self._prev_gives_nucleus(tok):
                return True
            if tok.kind != TokenKind.GRAPHEME:
                return False
            ipa_vals = tok.ipa
            first = ipa_vals[0] if ipa_vals else ""
            if (first and not _is_nucleus(first)
                    and self._declares_postvocalic_reading(tok.grapheme)):
                continue          # a declared coda letter: look further back
            return False
        return False

    def _prev_gives_nucleus(self, prev_tok: Optional[Token]) -> bool:
        """True if *prev_tok* already supplied the current syllable's vowel.

        Gates :attr:`LanguageSpec.coda_no_inherent_vowel` (the third Tai
        mechanism, #781's follow-up): a bare consonant immediately after a
        token that already realised a nucleus — a dependent/preposed vowel
        sign, or a consonant token whose IPA was itself extended with a
        vowel (the preposed-vowel merge path) — is closing that syllable,
        not opening a fresh one, so it gets no inherent vowel of its own.
        Undecidable sequences (no vowel token at all before the consonant)
        are not matched here and keep the pre-existing behaviour.
        """
        if prev_tok is None or prev_tok.kind != TokenKind.GRAPHEME:
            return False
        if (
            prev_tok.grapheme in self._dependent_vowels
            or prev_tok.grapheme in self._preposed_vowels
        ):
            return True
        ipa_vals = prev_tok.ipa
        return bool(ipa_vals) and bool(ipa_vals[0]) and _is_nucleus(ipa_vals[0])

    def _silenced_before_consonant(self, gkey: str) -> bool:
        """True when the spec itself gives *gkey* NO realisation before a
        consonant — ``positional_graphemes[gkey]["before_consonant"] == [""]``.

        Such a grapheme is a SILENT LETTER in that position, and a silent
        letter carries no inherent vowel: the Tibetan prefixed letters
        (⟨ག ད བ མ འ⟩, van Driem 1998 ch. 2) are written before the root of
        their own syllable and are not pronounced at all, so ⟨གསུམ⟩ is [sum]
        — the ⟨ག⟩ contributes neither a consonant nor a vowel. Appending the
        inherent vowel first and silencing the consonant afterwards left the
        vowel behind as a phantom nucleus, which then made the ROOT look like
        a coda under :attr:`LanguageSpec.coda_no_inherent_vowel`.

        Only an unconditional single empty candidate counts: a spec that
        lists a real reading alongside the empty one has not decided the
        letter is silent here, and its inherent vowel stays.
        """
        entry = self.spec.positional_graphemes.get(gkey)
        if not entry:
            return False
        candidates = entry.get(GraphemePosition.BEFORE_CONSONANT)
        return bool(candidates) and list(candidates) == [""]

    def weights_for(self, grapheme: str) -> Optional[Tuple[float, ...]]:
        """Return the per-candidate weights for *grapheme*, or ``None``.

        ``None`` means the grapheme has no declared weights and the beam
        should fall back to uniform-descending *rank* cost. The lookup key
        is lower-cased to match the tokenizer's normalised grapheme table.
        """
        return self._grapheme_weights.get(grapheme.lower())

    # ─── Core tokenization ─────────────────────────────────────────────

    def tokenize(self, text: str) -> List[Token]:
        """Tokenize *text* into a list of :class:`Token` objects.

        Algorithm:
        1. Scan left-to-right.
        2. At each position, try (in order):
           a. Whitespace match.
           b. Punctuation match.
           c. Digit match.
           d. Longest grapheme match via trie.
           e. Single unknown character.
        3. Optionally wrap with BOS/EOS.
        """
        # NFC normalization handles combining marks (Arabic harakat,
        # Devanagari matras, accented Latin characters)
        text = unicodedata.normalize("NFC", text)

        # Fold away the diacritics the spec declares as segment-less — the Greek
        # pitch accents and length marks, say. Decompose so a precomposed letter
        # exposes its combining marks, drop the listed ones, recompose: ⟨ό⟩ →
        # ⟨ο⟩, which the grapheme table can read, instead of an UNKNOWN token
        # that drops the vowel with it.
        if self._fold_diacritics:
            decomposed = unicodedata.normalize("NFD", text)
            stripped = "".join(c for c in decomposed
                               if c not in self._fold_diacritics)
            text = unicodedata.normalize("NFC", stripped)

        # Arabic-script pre-tokenization normalization (script-scoped; no
        # other script is touched). See the module block comment for detail.
        if self.spec.script == "Arabic":
            text = _decompose_arabic_presentation_forms(text)
            # Gemination is only expanded for specs that actually model
            # shadda (arb and its descendants declare ّ in their grapheme
            # table); this leaves Arabic-script specs that do not — e.g.
            # Persian — byte-identical.
            if _AR_SHADDA in self._grapheme_ipa:
                text = _expand_arabic_gemination(text)

        tokens: List[Token] = []
        n = len(text)
        pos = 0

        if self.add_bos:
            tokens.append(Token(
                kind=TokenKind.BOS, grapheme=self.BOS_STR,
                ipa=(), position=0, length=0,
            ))

        while pos < n:
            # (a) Whitespace
            m = _WS_RE.match(text, pos)
            if m:
                span = m.group()
                surface = " " if self.collapse_whitespace else span
                tokens.append(Token(
                    kind=TokenKind.WHITESPACE, grapheme=surface,
                    ipa=(), position=pos, length=len(span),
                ))
                pos = m.end()
                continue

            # (b) Punctuation — unless a grapheme claims these characters, in
            # which case the grapheme wins. Two ways that happens: the spec
            # registers the punctuation span itself as a grapheme (apostrophe
            # as glottal stop in Tetum), or a LONGER grapheme starts here and
            # merely opens with punctuation (pinyin's empty rime ⟨-i⟩). The
            # second case needs the trie: matching punctuation first would bite
            # off the ⟨-⟩ and leave ⟨i⟩ behind, so ⟨-i⟩ could never be matched
            # at all. Maximal munch is the tokenizer's rule; it must hold here
            # too.
            m = _PUNCT_RE.match(text, pos)
            if m:
                span = m.group()
                claimed_by_grapheme = (
                    span in self._grapheme_ipa
                    or self._trie.longest_match(text, pos) is not None
                )
                if not claimed_by_grapheme:
                    tokens.append(Token(
                        kind=TokenKind.PUNCTUATION, grapheme=span,
                        ipa=(), position=pos, length=len(span),
                    ))
                    pos = m.end()
                    continue

            # (c) Digits — unless a grapheme claims them, the same escape
            # maximal munch already grants punctuation. An orthography may
            # spell a segment with a digit: numbered Pinyin writes the four
            # lexical tones ⟨1 2 3 4⟩, and the Arabic chat alphabet writes
            # ⟨3⟩ for /ʕ/. Matching the digit run first made those graphemes
            # unreachable, so the tone or the consonant was dropped.
            m = _DIGIT_RE.match(text, pos)
            if m:
                span = m.group()
                claimed_by_grapheme = (
                    span in self._grapheme_ipa
                    or self._trie.longest_match(text, pos) is not None
                )
                if not claimed_by_grapheme:
                    tokens.append(Token(
                        kind=TokenKind.DIGIT, grapheme=span,
                        ipa=(), position=pos, length=len(span),
                    ))
                    pos = m.end()
                    continue

            # (d) Longest grapheme match (trie)
            gkey = self._trie.longest_match(text, pos)
            if gkey is not None and gkey in self._preposed_vowels:
                # Preposed dependent vowel (Thai ⟨เ แ โ ใ ไ⟩, Lao ⟨ເ ແ ໂ ໃ ໄ⟩):
                # written before the consonant, pronounced after it. ⟨เก⟩ is
                # /keː/, not */eːk/.
                #
                # The token LIST stays in text (written) order — the vowel
                # token still comes first, at its true position/length, so
                # every position-dependent consumer downstream (surface
                # reconstruction in g2p._group_words, stress, syllabification,
                # span reporting) keeps working on an unmodified invariant:
                # tokens are monotonic in text position. What changes is which
                # token carries the IPA: the vowel token is emitted SILENT
                # (``ipa=()``) and the consonant token's candidates already
                # have the vowel's reading appended *after* the consonant's —
                # i.e. pronunciation order lives inside one token's IPA
                # string, not in token list order.
                consumed_v = len(gkey)
                after = pos + consumed_v
                ckey = self._trie.longest_match(text, after)
                if ckey is not None:
                    head = self._silent_marker_head(ckey)
                    if head is not None and self._marker_head_is_the_onset(
                            gkey, ckey, text, after):
                        # The digraph's silent head carries this vowel and is
                        # the onset; its tail tokenises next pass as the coda.
                        ckey = head
                c_ipa_vals = (
                    self._grapheme_ipa.get(ckey) if ckey else None
                )
                # A preposed sign IS the syllable's nucleus, so the grapheme
                # it attaches to fills the syllable-INITIAL slot. A spec that
                # states a syllable-initial reading for that grapheme — its
                # ``word_initial`` entry — states exactly that fact, and it
                # outranks the flat reading here even though the position is
                # not word-initial in the written string, because the
                # preposed sign standing in front of it is not a segment of
                # its own. Lao ⟨ອ⟩ is the vowel /ɔː/ after an onset
                # (⟨ດອກ⟩ /dɔːk̚/) and the zero-consonant carrier /ʔ/ when it
                # opens a syllable, so ⟨ເອກ⟩ is /ʔeːk̚/ and not */eːɔːk̚/.
                initial_vals = (
                    (self.spec.positional_graphemes or {}).get(ckey) or {}
                ).get(GraphemePosition.WORD_INITIAL) if ckey else None
                onset_reading = bool(
                    initial_vals
                    and c_ipa_vals
                    and _is_nucleus(c_ipa_vals[0])
                    and not _is_nucleus(initial_vals[0])
                )
                if onset_reading:
                    c_ipa_vals = tuple(initial_vals)
                # A grapheme written with a combining mark is a dependent
                # vowel sign only when it READS as one. Some scripts write a
                # consonant with a combining mark too — Lao subscript lo
                # ⟨ຼ⟩ (U+0EBC, category Mn) spells the /l/ of ⟨ຫຼ⟩ — and the
                # bare category test called those vowels, which left the
                # preposed sign unsilenced (⟨ເຫຼົ້າ⟩ came out */eːlo.../
                # instead of /law/). A mark with no reading of its own, such
                # as a tone mark, stays on the dependent side.
                is_c_dependent_vowel = bool(ckey) and not onset_reading and (
                    (
                        unicodedata.category(ckey[-1]) in ("Mn", "Mc")
                        and not (c_ipa_vals and c_ipa_vals[0]
                                 and not _is_nucleus(c_ipa_vals[0]))
                    )
                    or ckey in self._dependent_vowels
                    or ckey in self._preposed_vowels
                )
                if (
                    ckey is not None
                    and c_ipa_vals
                    and not is_c_dependent_vowel
                    and not _is_nucleus(c_ipa_vals[0])
                ):
                    consumed_c = len(ckey)
                    post_pos = after + consumed_c
                    v_ipa_vals = self._grapheme_ipa[gkey]

                    # Circumfix continuation: some Tai vowels are written
                    # AROUND the consonant — Lao ⟨ເ◌ືອ⟩ /ɯa/ spells one vowel
                    # with a preposed half (ເ) and a postposed half (ືອ) that,
                    # together, are one orthographic-and-phonemic unit (Enfield
                    # 2007). When a dependent vowel grapheme immediately
                    # follows the consonant here, IT supplies the complete
                    # nucleus and the preposed half contributes no reading of
                    # its own (avoiding a doubled vowel, e.g. */eːɯa/ instead
                    # of /ɯa/) — the postposed grapheme is left for the next
                    # loop iteration to tokenise normally (ordinary
                    # maximal-munch multigraph match), which is also what
                    # keeps its own span/position correct.
                    # A tone mark can sit INSIDE the postposed half of a
                    # circumfix vowel (Lao ⟨ເ◌ົ້າ⟩ = ⟨ເ⟩ + C + ⟨ົ⟩ + tone
                    # mark + ⟨າ⟩, spelling the same /aw/ as mark-free
                    # ⟨ເ◌ົາ⟩): the mark rides the vowel sign it is written
                    # on and is not a segment of its own, so it must not
                    # split the two-part vowel key ⟨ົາ⟩ the grapheme table
                    # declares. ``_match_transparent`` walks the trie the
                    # same way ``longest_match`` does but is allowed to
                    # step over a run of marks the spec reads as nothing
                    # between two matched characters — the same
                    # transparency the syllable-position test already
                    # applies, scoped to this lookup only so no other
                    # script's tokenization changes.
                    pkey, pkey_end = self._match_transparent(
                        text, post_pos, self._spells_nothing,
                    )
                    p_ipa_vals = self._grapheme_ipa.get(pkey) if pkey else None
                    is_circumfix_tail = bool(pkey) and p_ipa_vals and (
                        unicodedata.category(pkey[0]) in ("Mn", "Mc")
                        or pkey in self._dependent_vowels
                    ) and _is_nucleus(p_ipa_vals[0])

                    c_combined = (
                        c_ipa_vals if is_circumfix_tail else
                        tuple(c + v for c in c_ipa_vals for v in v_ipa_vals)
                    )

                    tokens.append(Token(
                        kind=TokenKind.GRAPHEME, grapheme=gkey,
                        ipa=(), position=pos, length=consumed_v,
                    ))
                    tokens.append(Token(
                        kind=TokenKind.GRAPHEME, grapheme=ckey,
                        ipa=c_combined, position=after, length=consumed_c,
                    ))
                    if is_circumfix_tail and pkey_end > post_pos:
                        # ``grapheme`` is the actual raw span, not the trie
                        # key: the key ``pkey`` skipped a mark that sits
                        # BETWEEN its characters, so it is not a prefix of
                        # the span the way an abugida virama's key is —
                        # slicing surface reconstruction on
                        # ``len(token.grapheme)`` (``_group_words``) would
                        # otherwise re-append the swallowed mark's tail as
                        # spurious extra text.
                        tokens.append(Token(
                            kind=TokenKind.GRAPHEME,
                            grapheme=text[post_pos:pkey_end],
                            ipa=tuple(p_ipa_vals), position=post_pos,
                            length=pkey_end - post_pos,
                        ))
                        pos = pkey_end
                    else:
                        pos = post_pos
                    continue
                # No consonant follows (word-final preposed vowel, or two
                # preposed vowels in a row): fall through to ordinary
                # single-grapheme handling below, which reads gkey normally.

            if gkey is not None:
                # Vowel-gated digraph. A consonant-initial digraph ending in a
                # high glide letter ⟨u⟩/⟨i⟩ (Romance ⟨gu qu gi ci⟩ …) uses that
                # letter as a mute/glide marker only when a vowel follows —
                # ⟨gue gua⟩ = [ɡe ɡwa]. Before a consonant or word-end the same
                # letter is a syllabic nucleus (⟨seguro laguna⟩ = [seɣuɾo
                # laɣuna], not *[seɣɾo laɣna]); the maximal-munch digraph would
                # wrongly swallow it. When the digraph-minus-glide is itself a
                # mapped grapheme, back off to it so the glide letter tokenises
                # as its own vowel on the next pass. Pure orthographic geometry
                # (no language hard-coded); vowel-initial diphthongs ⟨au ou ui⟩
                # are untouched (first letter is a vowel).
                if (
                    len(gkey) >= 2
                    and gkey[-1] in ("u", "i")
                    and not is_orthographic_vowel(gkey[0])
                    and gkey[:-1] in self._grapheme_ipa
                ):
                    after = pos + len(gkey)
                    next_ch = text[after] if after < n else ""
                    nlow = _lower(next_ch, self.spec.code) if next_ch else ""
                    if not (next_ch and is_orthographic_vowel(next_ch)):
                        # (1) Before a consonant or word-end the ⟨u⟩/⟨i⟩ may be a
                        # syllabic nucleus the digraph wrongly swallows. Only
                        # back off when the reading that would apply here spells
                        # the letter as no vowel at all — Spanish ⟨gu⟩=[ɡ] or
                        # ⟨gu⟩=[ɡw] drops/glides ⟨u⟩, so ⟨seguro laguna⟩ recover
                        # it as [seɣuɾo laɣuna]. Readings that already voice the
                        # letter as a full vowel (Czech ⟨di⟩=[ɟɪ], a spec that
                        # spells ⟨gu⟩+C as [ɡu]) keep it and are left intact.
                        pg = self.spec.positional_graphemes.get(gkey) or {}
                        if next_ch:
                            reading = pg.get(GraphemePosition.BEFORE_CONSONANT)
                        else:
                            reading = pg.get(GraphemePosition.WORD_FINAL)
                        if reading is None:
                            reading = (
                                pg.get(GraphemePosition.DEFAULT)
                                or self._grapheme_ipa.get(gkey)
                            )
                        if not (
                            reading
                            and any(is_ipa_vowel(c) for c in reading[0])
                        ):
                            gkey = gkey[:-1]
                    elif not is_front_vowel(nlow):
                        # (2) Glide before a back/central vowel, after a plain
                        # vowel. When the spec reads the digraph as a [w]/[j]
                        # glide (Spanish ⟨gu⟩+a = [ɡw], flagged by its own
                        # ``before_a`` entry) and the glide+vowel is itself a
                        # registered digraph, back off to C + glide-digraph so
                        # the consonant undergoes its normal positional lenition:
                        # ⟨agua⟩ = [aɣwa]. The back-off is gated on the PRECEDING
                        # segment being a plain vowel, which is exactly the
                        # spirantisation environment — an utterance-initial
                        # onset (⟨guarda⟩ = [ˈɡwaɾða]), a post-nasal onset
                        # (⟨lengua⟩ = [ˈlenɡwa]) or a post-glide onset (Mirandese
                        # ⟨eigual⟩ = [ɐjˈɡwal]) keep the stop, matching the gold.
                        # Silent-glide readings (⟨gue⟩ = [ɡe], a front vowel) are
                        # excluded above, so this never disturbs them.
                        prev_tok = None
                        for _t in reversed(tokens):
                            if _t.kind == TokenKind.GRAPHEME:
                                prev_tok = _t
                                break
                        prev_ipa = (
                            prev_tok.ipa[0] if prev_tok and prev_tok.ipa else ""
                        )
                        prev_is_vowel = bool(prev_ipa) and is_ipa_vowel(
                            prev_ipa[-1]
                        )
                        pg = self.spec.positional_graphemes.get(gkey) or {}
                        marker = (
                            pg.get(GraphemePosition.BEFORE_A)
                            or pg.get(GraphemePosition.BEFORE_BACK_VOWEL)
                        )
                        if (
                            prev_is_vowel
                            and marker
                            and any(g in marker[0] for g in ("w", "j"))
                            and (gkey[-1] + nlow) in self._grapheme_ipa
                        ):
                            gkey = gkey[:-1]
                ipa_vals = self._grapheme_ipa[gkey]
                consumed = len(gkey)
                # Inherent vowel for abugidas. A consonant letter carries an
                # inherent vowel, but that vowel is *cancelled* — not added to —
                # when the following character supplies the syllable's vowel
                # itself (a dependent vowel sign) or suppresses it (a virama).
                # Both are combining marks, so one lookahead decides. Marks that
                # supply no vowel (anusvara, nukta, visarga) leave it standing.
                #
                # The inherent vowel belongs to a consonant LETTER. Deciding
                # that from the IPA alone is a phonetic proxy that misfires: a
                # combining MARK whose IPA happens to be consonantal (Bengali
                # anusvara ⟨ং⟩ → /ŋ/) would collect an inherent vowel of its
                # own — বাংলা *baŋɔla for baŋla. So gate on the grapheme's
                # Unicode category, and use the IPA only to tell a consonant
                # letter from a vowel letter.
                #
                # A CONJUNCT STACK is the exception: a letter plus one or more
                # SUBJOINED LETTERS, which Unicode encodes as combining marks
                # (Tibetan ⟨ཀྲ⟩ = ཀ + U+0FB2 TIBETAN SUBJOINED LETTER RA, an
                # Mn). Reading the category off the key's LAST character called
                # the whole stack a bare mark and dropped its vowel, so
                # ⟨ཀྲ⟩ came out *[ʈ] for [ʈɑ]. A subjoined LETTER is a
                # letter, so such a key is a consonant letter and takes the
                # inherent vowel like any other.
                #
                # The exception is deliberately narrow: it asks Unicode whether
                # the trailing mark is a subjoined LETTER, not merely whether
                # the key is longer than one character. A letter plus a NUKTA
                # (⟨क़⟩ = क + U+093C DEVANAGARI SIGN NUKTA) has the same shape
                # but is a different thing — the nukta modifies the letter it
                # sits on instead of adding a consonant to a stack — and
                # whether those keys should take the inherent vowel is a
                # question about the Brahmic specs' own schwa handling, with
                # its own fleet-wide cost. They keep their existing behaviour
                # here so this change has one blast radius; the finding is
                # recorded in docs/benchmarks.md for its own PR.
                if self.spec.inherent_vowel and ipa_vals:
                    first_ipa = ipa_vals[0]
                    is_mark = (
                        unicodedata.category(gkey[-1]) in ("Mn", "Mc")
                        and not _is_subjoined_letter_cluster(gkey)
                    )
                    if first_ipa and not is_mark and not _is_nucleus(first_ipa):
                        next_pos = pos + consumed
                        next_ch = text[next_pos] if next_pos < n else ""
                        if next_ch and _is_virama(next_ch):
                            # Virama — bare consonant; consume the mark so that
                            # C+virama+C falls out as a cluster (conjuncts).
                            # An absolute word-final virama gets a different
                            # reading (``virama_final_vowel``, applied as a
                            # whole-word finalisation stage in g2p.py rather
                            # than here) — fused into THIS token it would
                            # hide the bare consonant from gemination rules
                            # that need to see it, e.g. Malayalam's
                            # ⟨റ്റ⟩ = /tː/ (TA_GEM1_r/TA_GEM2_r).
                            consumed += 1
                        elif not self._supplies_vowel_at(text, next_pos):
                            # Nothing supplies a vowel — but if the current
                            # syllable already got one from the token just
                            # before this consonant (Tai coda_no_inherent_vowel,
                            # #781's follow-up), this consonant is closing
                            # that syllable, not opening its own: leave it
                            # bare instead of surfacing the inherent vowel.
                            if (
                                not (
                                    self._coda_no_inherent_vowel
                                    and self._syllable_has_nucleus(tokens)
                                )
                                and not (
                                    next_ch
                                    and self._silenced_before_consonant(gkey)
                                )
                            ):
                                # Word-finally the spec may realise the
                                # inherent vowel differently (or not at all),
                                # but never at the cost of the word's last
                                # nucleus — see inherent_vowel_final.
                                vowel = self.spec.inherent_vowel
                                if (not next_ch
                                        and self._inherent_vowel_final is not None
                                        and self._syllable_has_nucleus(tokens)):
                                    vowel = self._inherent_vowel_final
                                ipa_vals = tuple(v + vowel for v in ipa_vals)
                        # else: a dependent vowel sign follows and is tokenised on
                        # the next pass, supplying this syllable's vowel instead.
                tokens.append(Token(
                    kind=TokenKind.GRAPHEME, grapheme=gkey,
                    ipa=ipa_vals, position=pos, length=consumed,
                ))
                pos += consumed
                continue

            # (d2) Canonical decomposition fallback. The tokenizer works on
            # NFC text, so a script whose atoms only exist *composed* never
            # meets its own graphemes: a Hangul syllable block (한 U+D55C)
            # canonically decomposes to conjoining jamo (ᄒ+ᅡ+ᆫ) — the units
            # a spec can actually map — but NFC recomposes them on input.
            # When a character has no trie entry of its own, decompose it
            # canonically; if EVERY piece is a mapped grapheme, emit ONE
            # token for the original character whose candidates are the
            # (ranked, capped) combinations of the pieces' candidates.
            # Pure Unicode canonical equivalence — no script special-cased;
            # any precomposed character whose parts the spec maps benefits.
            # All pieces must map: a partial match would silently drop
            # phonemes, and UNKNOWN is the honest answer there.
            ch = text[pos]
            decomposed = unicodedata.normalize("NFD", ch)
            if decomposed != ch:
                piece_vals = [self._grapheme_ipa.get(p) for p in decomposed]
                if all(v is not None for v in piece_vals):
                    combos = itertools.islice(
                        itertools.product(*piece_vals), _MAX_DECOMPOSED_COMBOS)
                    ipa_vals = tuple("".join(c) for c in combos)
                    tokens.append(Token(
                        kind=TokenKind.GRAPHEME, grapheme=ch,
                        ipa=ipa_vals, position=pos, length=1,
                    ))
                    pos += 1
                    continue

            # (e) Unknown single character
            tokens.append(Token(
                kind=TokenKind.UNKNOWN, grapheme=ch,
                ipa=(), position=pos, length=1,
            ))
            pos += 1

        if self.add_eos:
            tokens.append(Token(
                kind=TokenKind.EOS, grapheme=self.EOS_STR,
                ipa=(), position=n, length=0,
            ))

        return tokens

    # ─── Convenience: grapheme strings only ─────────────────────────────

    def graphemes(self, text: str) -> List[str]:
        """Return just the grapheme strings (all token types)."""
        return [t.grapheme for t in self.tokenize(text)]

    def grapheme_tokens(self, text: str) -> List[Token]:
        """Return only GRAPHEME-kind tokens (skip whitespace, punct, etc.)."""
        return [t for t in self.tokenize(text) if t.kind == TokenKind.GRAPHEME]

    # ─── Context-aware view ─────────────────────────────────────────────

    def tokenize_with_context(self, text: str) -> TokenSequence:
        """Tokenise *text* and return a context-aware :class:`TokenSequence`.

        The sequence wraps every GRAPHEME token in a
        :class:`GraphemeContext` exposing word-local neighbour access
        (``prev``/``next``/``at``/``neighbors``), character spans and
        phonological-class predicates (``is_vowel``/``is_consonant``/
        ``is_front``/``is_back``) that delegate to
        :mod:`orthography2ipa.vowels`.

        This is a purely additive convenience layer over :meth:`tokenize`;
        it does not alter tokenisation or IPA expansion.
        """
        return TokenSequence(self.tokenize(text), self.spec.vowel_graphemes)

    # ─── Slot resolution / rescoring helpers (shared by beam + lattice) ─

    def _grapheme_slots(
            self,
            tokens: List[Token],
            contexts: Sequence["GraphemeContext"],
            *,
            allophone_map: Optional[Dict[str, List[str]]],
    ) -> List[SegmentSlot]:
        """Fully resolved (untruncated) lattice slots, one per GRAPHEME.

        Each slot's candidates are the complete ``resolve_branches`` output
        — no per-slot truncation — so a rescorer sees every option. The
        standalone tokenizer supplies no stress context, so the
        stress-conditioned positions are omitted (matching :meth:`ipa_beam`).
        """
        slots: List[SegmentSlot] = []
        g_idx = 0
        for token in tokens:
            if token.kind != TokenKind.GRAPHEME:
                continue
            branches = resolve_branches(
                self.spec, contexts[g_idx],
                weights_for=self.weights_for,
                allophone_map=allophone_map)
            g_idx += 1
            slots.append(SegmentSlot(
                grapheme=token.grapheme,
                span=(token.position, token.position + token.length),
                candidates=tuple(
                    Candidate(ipa=ipa, cost=cost) for ipa, cost in branches),
            ))
        return slots

    def _rescored_branches(
            self,
            tokens: List[Token],
            contexts: Sequence["GraphemeContext"],
            rescorers: Sequence[LatticeRescorer],
            *,
            allophone_map: Optional[Dict[str, List[str]]],
    ) -> List[List[Tuple[str, float]]]:
        """Per-grapheme ``(ipa, cost)`` branches after rescoring.

        Resolves full slots, runs the rescorers (in order) over them, and
        flattens each slot back to the ``(ipa, cost)`` branch shape the beam
        consumes. An empty inner list marks a rescorer-deleted slot.
        """
        slots = self._grapheme_slots(
            tokens, contexts, allophone_map=allophone_map)
        rescored = apply_rescorers(slots, contexts, rescorers)
        return [
            [(c.ipa, c.cost) for c in slot.candidates]
            for slot in rescored
        ]

    # ─── IPA beam search ────────────────────────────────────────────────

    def ipa_beam(
            self,
            text: str,
            *,
            beam_width: int = 8,
            expand_allophones: bool = False,
            word_separator: str = " ",
            include_special: bool = False,
            length_norm: bool = False,
            diversity: float = 0.0,
            rescorer: RescorerArg = None,
    ) -> List[IPAPath]:
        """Expand all possible IPA transcription paths via beam search.

        For each GRAPHEME token, we branch on every possible IPA value
        from the grapheme table.  If *expand_allophones* is True, we
        further branch on every allophone of each phoneme.

        The search is bounded by *beam_width*: at each token we keep
        only the top-*beam_width* partial paths (ranked by score).

        Parameters
        ----------
        text : str
            Input text to transcribe.
        beam_width : int
            Maximum number of concurrent hypotheses (paths) to maintain.
            Set to -1 or a very large number for exhaustive enumeration.
        expand_allophones : bool
            If True, expand each phoneme into its allophonic variants
            from ``spec.allophones``, multiplying the search space.
        word_separator : str
            String to insert between words in the IPA output.  Set to
            ``""`` for no separator.
        include_special : bool
            If True, include whitespace/punct/digit tokens in the IPA
            path as literal strings instead of ignoring them.
        length_norm : bool
            Opt-in scoring quality knob (default ``False`` preserves the
            exact current ordering). When ``True`` each returned path's
            :attr:`IPAPath.score` is the **mean per-segment cost**
            (cumulative cost ÷ number of segments) instead of the raw
            cumulative cost, and paths are ranked by it. Beam *pruning* is
            unchanged (still by raw cumulative cost), so a single word's
            hypotheses — which all share the same segment count — keep
            their relative order; the normalisation only makes scores
            comparable across inputs of different length.
        diversity : float
            Opt-in diversity penalty (default ``0.0`` = off, preserving the
            exact current ordering). When ``> 0`` the returned paths are
            re-ranked with a Maximal-Marginal-Relevance pass: the top path
            is kept, and each subsequent path is penalised by
            ``diversity × (fraction of segments it shares with the nearest
            already-selected path)``. This demotes near-duplicates of the
            top path (which otherwise dominate a long word's beam, differing
            in only one grapheme) in favour of genuinely different
            pronunciations. The top-1 path never changes.
        rescorer : LatticeRescorer | Iterable[LatticeRescorer] | None
            Optional lattice rescorer(s) (Workstream B4). When given, each
            grapheme slot's resolved candidates are re-costed by the
            rescorer(s), *in order*, **before** beam path selection — the
            downstream-enablement seam by which a rule cascade (sun-letter
            assimilation, silent-``e``) refines the shared lattice instead
            of forking a tokenizer. ``None`` (default) is byte-identical to
            no rescoring. A rescorer that returns no candidates for a slot
            deletes it (the grapheme contributes no segment). See
            :mod:`orthography2ipa.rescorer`. Stress-conditioned context is
            unavailable on this standalone path (``context.is_stressed`` is
            ``None``); the full engine supplies it.

        Returns
        -------
        List[IPAPath]
            All paths found within beam width, sorted by score (best first).
        """
        tokens = self.tokenize(text)
        if beam_width < 0:
            beam_width = 2 ** 31

        # Word-local context views over the grapheme tokens: they give
        # each grapheme its neighbours so positional overrides (incl. the
        # vowel-class positions) resolve exactly as the full engine does.
        seq = TokenSequence(tokens, self.spec.vowel_graphemes)
        contexts = seq.graphemes

        # Each beam entry: (segments_so_far, cumulative_score)
        beam: List[Tuple[List[str], float]] = [([], 0.0)]

        allophone_map = self.spec.allophones if expand_allophones else None

        # Optional rescoring (B4): when rescorer(s) are supplied, pre-resolve
        # every grapheme slot, re-cost through the rescorers, and index the
        # resulting branches by grapheme position. Absent a rescorer this is
        # skipped entirely so the default path stays byte-identical.
        rescorers = normalize_rescorers(rescorer)
        if rescorers:
            slot_branches = self._rescored_branches(
                tokens, contexts, rescorers, allophone_map=allophone_map)
        else:
            slot_branches = [
                resolve_branches(
                    self.spec, ctx,
                    weights_for=self.weights_for,
                    allophone_map=allophone_map)
                for ctx in contexts
            ]
        constrain_nasal_carriers(slot_branches)

        g_idx = 0
        spelled: List[str] = []
        for token in tokens:
            if token.kind == TokenKind.GRAPHEME:
                # Stress/sandhi are engine-only (no sentence context here),
                # so the stress-conditioned nucleus positions are omitted;
                # every other position agrees with G2P per word.
                branches = slot_branches[g_idx]
                g_idx += 1
                if not branches:
                    # No candidates — a rescorer deleted the slot, or the
                    # grapheme is deliberately silent (e.g. a preposed
                    # dependent vowel token whose reading was folded into
                    # the following consonant's IPA, see the preposed-vowel
                    # branch in `tokenize`). Either way it contributes no
                    # segment and leaves the hypotheses untouched.
                    continue
                spelled.append(token.grapheme)
                beam = self._expand_beam(beam, branches, beam_width)

            elif include_special:
                if token.kind == TokenKind.WHITESPACE:
                    spelled.append(token.grapheme)
                    beam = self._expand_beam(
                        beam, [(word_separator, 0.0)], beam_width,
                    )
                elif token.kind in (
                        TokenKind.PUNCTUATION, TokenKind.DIGIT, TokenKind.UNKNOWN,
                ):
                    spelled.append(token.grapheme)
                    beam = self._expand_beam(
                        beam, [(token.grapheme, 0.0)], beam_width,
                    )

        # Convert to IPAPath objects. The raw cumulative cost is the
        # canonical ranking key (byte-identical to historical behaviour);
        # length_norm/diversity are opt-in refinements applied afterwards.
        graphemes = tuple(spelled)
        paths = [
            IPAPath(segments=tuple(segs), score=sc, graphemes=graphemes)
            for segs, sc in beam
        ]
        paths.sort(key=lambda p: (p.score, p.ipa))

        if length_norm:
            paths = [
                IPAPath(segments=p.segments,
                        score=(p.score / len(p.segments)) if p.segments
                        else p.score,
                        graphemes=p.graphemes)
                for p in paths
            ]
            paths.sort(key=lambda p: (p.score, p.ipa))

        if diversity > 0.0:
            paths = _rerank_diverse(paths, diversity)

        return paths

    def ipa_best(
            self,
            text: str,
            *,
            expand_allophones: bool = False,
            word_separator: str = " ",
            include_special: bool = False,
            rescorer: RescorerArg = None,
    ) -> str:
        """Return the single best (most canonical) IPA transcription.

        Equivalent to ``ipa_beam(..., beam_width=1)[0].ipa``. Accepts the
        same optional *rescorer* (B4) as :meth:`ipa_beam`.
        """
        paths = self.ipa_beam(
            text,
            beam_width=1,
            expand_allophones=expand_allophones,
            word_separator=word_separator,
            include_special=include_special,
            rescorer=rescorer,
        )
        return paths[0].ipa if paths else ""

    # ─── Structured lattice ─────────────────────────────────────────────

    def ipa_lattice(
            self,
            text: str,
            *,
            beam_width: int = 8,
            expand_allophones: bool = False,
            rescorer: RescorerArg = None,
    ) -> List[SegmentSlot]:
        """Return the structured pronunciation lattice for *text*.

        Unlike :meth:`ipa_beam` (which flattens the search into whole-word
        :class:`IPAPath` strings), this returns one :class:`SegmentSlot`
        per GRAPHEME token, **in surface order**, each carrying its source
        grapheme, character span and the *ranked* IPA
        :class:`Candidate`\\ s available at that position. Non-grapheme
        tokens (whitespace/punctuation/digits) produce no slot.

        Each slot's candidates come from the *same* shared branch resolver
        the beam uses (:func:`orthography2ipa.positional.resolve_branches`),
        so positional overrides — including the vowel-class positions — and
        per-candidate weights apply here exactly as in
        :meth:`ipa_beam`/:class:`G2P`. Candidate ``cost`` is therefore a
        real ``-log P`` for a weighted spec and rank cost for a plain-list
        spec, and — because costs are additive and independent per slot —
        concatenating each slot's :attr:`~SegmentSlot.top` candidate
        reproduces :meth:`ipa_best` called with default arguments (the
        lattice has no whitespace slots, so a non-empty ``word_separator``
        or ``include_special=True`` is not reflected); a chosen path's
        total score is the sum of its per-slot chosen-candidate costs.

        Parameters
        ----------
        text : str
            Input text to build the lattice for.
        beam_width : int
            Maximum ranked candidates to keep *per slot*. The canonical
            candidate is always at index 0, so truncation never changes the
            top-of-slot concatenation. ``-1`` keeps every candidate.
        expand_allophones : bool
            Enumerate surface allophone variants (from ``spec.allophones``)
            as extra candidates, mirroring :meth:`ipa_beam`.
        rescorer : LatticeRescorer | Iterable[LatticeRescorer] | None
            Optional lattice rescorer(s) (Workstream B4). When given, each
            slot's candidates are re-costed by the rescorer(s), in order,
            *before truncation*, so the returned lattice reflects the
            rescored costs. A rescorer that returns no candidates for a slot
            deletes it (the slot is omitted from the returned list).
            ``None`` (default) leaves the lattice byte-identical. See
            :mod:`orthography2ipa.rescorer`.

        Notes
        -----
        This is the object downstream engines consume. A *rescorer* (B4)
        re-costs each slot's candidates given the neighbouring slots before
        a path is chosen; a per-word *confidence* (B5) is read from the
        top-1 vs top-2 ``cost`` margin across slots. Neither changes the
        slot shape returned here.
        """
        tokens = self.tokenize(text)
        contexts = TokenSequence(tokens, self.spec.vowel_graphemes).graphemes
        allophone_map = self.spec.allophones if expand_allophones else None
        keep = 2 ** 31 if beam_width < 0 else beam_width

        rescorers = normalize_rescorers(rescorer)
        if rescorers:
            full = self._grapheme_slots(
                tokens, contexts, allophone_map=allophone_map)
            rescored = apply_rescorers(full, contexts, rescorers)
            return [
                SegmentSlot(grapheme=s.grapheme, span=s.span,
                            candidates=s.candidates[:keep])
                for s in rescored
                if s.candidates  # a rescorer that empties a slot deletes it
            ]

        slots: List[SegmentSlot] = []
        g_idx = 0
        for token in tokens:
            if token.kind != TokenKind.GRAPHEME:
                continue
            ctx = contexts[g_idx]
            g_idx += 1
            branches = resolve_branches(
                self.spec, ctx,
                weights_for=self.weights_for,
                allophone_map=allophone_map)
            cands = tuple(
                Candidate(ipa=ipa, cost=cost)
                for ipa, cost in branches[:keep]
            )
            if not cands:
                # A silenced marker grapheme (e.g. a preposed dependent vowel
                # whose reading was folded into its consonant) resolves to no
                # candidates. The lattice contract reserves empty candidates
                # for rescorer deletion — the slot is omitted, exactly as on
                # the rescorer path — so `slot.top` stays total and
                # word confidence is computed over sounding slots only.
                continue
            slots.append(SegmentSlot(
                grapheme=token.grapheme,
                span=(token.position, token.position + token.length),
                candidates=cands,
            ))
        return slots

    # ─── Vocabulary / special tokens ────────────────────────────────────

    @property
    def vocab(self) -> Dict[str, int]:
        """Return a vocabulary mapping: token_string → integer ID.

        Ordering:
        0: <pad>
        1: <bos>
        2: <eos>
        3: <unk>
        4: <ws>   (whitespace)
        5: <punct>
        6: <digit>
        7…: grapheme keys sorted alphabetically
        """
        v: Dict[str, int] = {
            "<pad>": 0,
            "<bos>": 1,
            "<eos>": 2,
            "<unk>": 3,
            "<ws>": 4,
            "<punct>": 5,
            "<digit>": 6,
        }
        idx = len(v)
        for g in sorted(self._grapheme_ipa):
            v[g] = idx
            idx += 1
        return v

    @property
    def vocab_size(self) -> int:
        """Total vocabulary size including special tokens."""
        return 7 + len(self._grapheme_ipa)

    def encode(self, text: str) -> List[int]:
        """Encode *text* into integer token IDs using :attr:`vocab`."""
        v = self.vocab
        tokens = self.tokenize(text)
        ids: List[int] = []
        for t in tokens:
            if t.kind == TokenKind.BOS:
                ids.append(v["<bos>"])
            elif t.kind == TokenKind.EOS:
                ids.append(v["<eos>"])
            elif t.kind == TokenKind.WHITESPACE:
                ids.append(v["<ws>"])
            elif t.kind == TokenKind.PUNCTUATION:
                ids.append(v["<punct>"])
            elif t.kind == TokenKind.DIGIT:
                ids.append(v["<digit>"])
            elif t.kind == TokenKind.GRAPHEME:
                ids.append(v.get(t.grapheme, v["<unk>"]))
            else:
                ids.append(v["<unk>"])
        return ids

    def decode(self, ids: Sequence[int]) -> str:
        """Decode integer token IDs back into a grapheme string.

        A special token is identified by its **id** (the reserved 0…6 block),
        never by its spelling: a transliteration scheme may use ``<`` as a
        letter — Buckwalter writes ⟨إ⟩ as ``<`` — and a ``startswith("<")``
        test would silently drop it.
        """
        v = self.vocab
        inv = {i: tok for tok, i in v.items()}
        whitespace = v["<ws>"]
        special = {v[t] for t in
                   ("<pad>", "<bos>", "<eos>", "<unk>", "<punct>", "<digit>")}
        parts: List[str] = []
        for i in ids:
            if i == whitespace:
                parts.append(" ")
            elif i in special:
                continue
            else:
                tok = inv.get(i)
                if tok is not None:
                    parts.append(tok)
        return "".join(parts)

    # ─── Internal helpers ───────────────────────────────────────────────

    @staticmethod
    def _ipa_branches(
            token: Token,
            allophone_map: Optional[Dict[str, List[str]]],
            weights: Optional[Sequence[float]] = None,
    ) -> List[Tuple[str, float]]:
        """Return (ipa_string, cost) branches for one GRAPHEME token.

        Without *weights* (plain-list grapheme): cost 0 for the first
        (canonical) IPA and +1 for each alternative — the rank ordering.
        With valid *weights* the per-candidate cost is ``-log(p)`` (see
        :func:`orthography2ipa.weights.candidate_base_costs`); the branch
        shape ``(ipa, cost)`` is unchanged so ``_expand_beam`` is agnostic.
        If allophone expansion is on, each phoneme further branches into
        its allophonic variants at +0.5 cost each beyond the first.

        This is a thin wrapper over
        :func:`orthography2ipa.positional.build_branches`, the single
        shared branch-builder used by both the tokenizer beam and the
        engine's positional beam; it does **not** apply positional
        overrides (those need context — see :func:`~orthography2ipa.
        positional.resolve_branches`).
        """
        return build_branches(
            token.ipa, weights, allophone_map, token.grapheme)

    @staticmethod
    def _expand_beam(
            beam: List[Tuple[List[str], float]],
            branches: List[Tuple[str, float]],
            beam_width: int,
    ) -> List[Tuple[List[str], float]]:
        """Expand every beam entry with every branch, then prune.

        Positional-nasalisation guard: a lone combining tilde branch
        (U+0303 emitted by a coda ⟨m/n⟩ → nasalised-vowel slot) is only a
        valid segment when it attaches to a preceding *oral vowel or glide*.
        If the phoneme it would land on is a consonant (e.g. a ⟨gu⟩→[ɡ]
        vowel-drop artefact: *algum* → [ɡ̃]) or an already-nasalised nucleus
        (double tilde: *inn* → [ĩ̃]), the tilde would produce invalid IPA, so
        that branch is dropped and the slot's oral fallback (the coda nasal
        as a plain consonant) wins instead. This suppresses only the invalid
        tilde-on-consonant / double-tilde; every branch that lands on a vowel
        is untouched, so all pre-existing behaviour is byte-identical.

        A valid tilde branch is not appended as its own trailing segment:
        :func:`_splice_nasal_tilde` inserts it into the carrier segment
        right after the base vowel, so a long nasalised vowel comes out in
        IPA normal form (``ũː``, nasalisation on the vowel, length after)
        rather than with the tilde trailing the length mark (``uː̃``,
        which every downstream gold and citation writes as the former).
        """
        new_beam: List[Tuple[List[str], float]] = []
        for segs, sc in beam:
            for ipa, cost in branches:
                if ipa == _NASAL_TILDE:
                    tail = ""
                    for seg in reversed(segs):
                        if seg:
                            tail = _carrier_tail(seg)
                            break
                    if tail not in _NASAL_CARRIERS:
                        continue
                    new_beam.append((_splice_nasal_tilde(segs), sc + cost))
                    continue
                new_beam.append((segs + [ipa], sc + cost))
        if not new_beam:
            # Every branch was a guarded tilde with no valid carrier and no
            # oral alternative in this slot — keep them rather than drop the
            # slot entirely (defensive; the coda ⟨m/n⟩ slots always carry an
            # oral consonant fallback so this is not reached in practice).
            for segs, sc in beam:
                for ipa, cost in branches:
                    if ipa == _NASAL_TILDE:
                        new_beam.append((_splice_nasal_tilde(segs), sc + cost))
                    else:
                        new_beam.append((segs + [ipa], sc + cost))
        # Sort by score, keep top beam_width
        new_beam.sort(key=lambda x: x[1])
        return new_beam[:beam_width]

    # ─── repr ───────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return (
            f"PhonetokTokenizer(lang={self.spec.code!r}, "
            f"graphemes={len(self._grapheme_ipa)}, "
            f"vocab_size={self.vocab_size})"
        )
