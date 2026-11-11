"""Type definitions for orthography2ipa.

The core data model supports:
- Single-parent inheritance (simple dialect trees)
- Multi-ancestor relationships (contact languages, creoles, transitional dialects)
- Weighted ancestry for distance calculations
- Positional grapheme-to-IPA mappings for context-sensitive G2P
- Glottolog classification codes for interoperability
- Attestation time spans for diachronic distance metrics
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from enum import Enum
from typing import (Dict, FrozenSet, List, Mapping, Optional, Tuple,
                    Union)

# ═══════════════════════════════════════════════════════════════════════════
# Type aliases
# ═══════════════════════════════════════════════════════════════════════════

EndingValue = Union[str, List[Optional[str]]]
"""One :attr:`LanguageSpec.grammatical_endings` value.

A plain string is one realisation that rewrites the matched tail. A list
is an ORDERED candidate list: element 0 holds rank 1 (``None`` = defer
rank 1 to the grapheme tables), and later elements are lower-ranked licit
readings of the same ending, exposed in the lattice for a downstream
rescorer to choose. Normalised by
:func:`~orthography2ipa.positional.normalize_ending_value`.
"""

import copy as _copy


class FrozenDict(dict):
    """A ``dict`` that refuses in-place mutation.

    A ``LanguageSpec`` is a ``frozen`` dataclass, so its attributes cannot be
    rebound — but ``frozen`` does not reach inside a mutable field. Nothing
    stopped a caller from writing ``spec.graphemes["aqui"] = [...]`` or
    ``spec.plugins["stress"] = ...`` on a spec handed out by
    :func:`registry.get`, and because that spec is the single cached instance
    shared by every subsequent caller in the process, one such mutation
    silently corrupts everyone else's transcriptions. That actually happened
    and poisoned a measurement run.

    Freezing the containers closes the gap at the source, at zero per-``get``
    cost: the registry can keep returning the shared instance (callers rely on
    ``get(alias) is get(canonical)``) because the instance can no longer be
    mutated. It is a real ``dict`` subclass, so reads, ``dataclasses.replace``,
    ``dataclasses.asdict`` and ``copy.deepcopy`` all keep working — only the
    mutating methods are blocked.
    """

    __slots__ = ()

    def _immutable(self, *args, **kwargs):
        raise TypeError(
            "this mapping belongs to a LanguageSpec and is immutable; "
            "registry.get() returns a shared cached instance, so mutating it "
            "would corrupt every other caller. Build a new dict "
            "(e.g. dict(spec.graphemes)) or dataclasses.replace() the spec."
        )

    __setitem__ = _immutable
    __delitem__ = _immutable
    pop = _immutable
    popitem = _immutable
    clear = _immutable
    update = _immutable
    setdefault = _immutable

    # Reconstruct without routing through the blocked __setitem__.
    def __reduce__(self):
        return (FrozenDict, (dict(self),))

    def __copy__(self):
        return FrozenDict(dict(self))

    def __deepcopy__(self, memo):
        return FrozenDict(
            {_copy.deepcopy(k, memo): _copy.deepcopy(v, memo)
             for k, v in self.items()}
        )


def _deep_freeze(value):
    """Recursively freeze the *dict* containers reachable from *value*.

    Every ``dict`` becomes a :class:`FrozenDict`; lists and tuples are walked so
    that dicts nested inside them are frozen too, but their own element type is
    preserved. Lists are deliberately kept as lists rather than turned into
    tuples: the spec's public contract types grapheme/allophone values as
    ``List[str]`` (e.g. :meth:`LanguageSpec.resolve_grapheme` returns a list and
    callers compare against list literals), and this fix targets the corruption
    that actually happened — reassigning, popping or updating a spec's mapping
    *keys* on the shared cached instance. Everything else (strings, enums, frozen
    sub-dataclasses) is already immutable and is returned unchanged.
    """
    if isinstance(value, dict):
        return FrozenDict({k: _deep_freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_deep_freeze(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_deep_freeze(v) for v in value)
    return value


Grapheme2IPA = Dict[str, List[str]]
"""Orthographic grapheme → list of IPA phoneme candidates."""

GraphemeWeights = Dict[str, List[float]]
"""Orthographic grapheme → per-candidate weights (candidate frequencies),
aligned index-for-index with the grapheme's :data:`Grapheme2IPA` list.
Sparse: only graphemes whose spec used the weighted-object JSON form have
an entry. See :mod:`orthography2ipa.weights`."""

AllophoneMap = Dict[str, List[str]]
"""Underlying phoneme → list of surface realisations."""

PositionalGrapheme2IPA = Dict[str, Dict["GraphemePosition", List[str]]]
"""Grapheme → {position: IPA candidates} for context-sensitive mappings."""
class OrthographyKind(str, Enum):
    """What kind of writing a spec's ``graphemes`` actually encode.

    A consumer must be able to tell "this is how Mandarin is officially written"
    from "this is Arabic letters in ASCII". Those are not the same claim.
    """

    NATIVE = "native"
    """The language's own writing system — Han for Chinese, Arabic for Arabic."""

    ROMANIZATION = "romanization"
    """An official or standard alternative orthography that PEOPLE READ AND WRITE:
    Pinyin (ISO 7098), Jyutping, Hepburn, Revised Romanization. A romanization is
    a real orthography OF the language, not a re-encoding of another one, and it is
    usually a plain alphabet — which is why a romanization can be fully
    transcribable when the native script is not."""

    TRANSLITERATION = "transliteration"
    """A lossless re-encoding of ANOTHER SCRIPT, for machines: Buckwalter (Arabic
    letters in ASCII), ITRANS, Harvard-Kyoto. Nobody reads it as a language. It
    inherits every property of the script it re-encodes, including the limits —
    unvocalized Buckwalter is exactly as unreadable as unvocalized Arabic. The
    tell is that a transliteration has no standards body."""



# ═══════════════════════════════════════════════════════════════════════════
# OrthographyStandard — the official published spelling norm, when one exists
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class OrthographyStandard:
    """The official, publicly published orthography of a language.

    Many languages are governed by a named spelling norm issued by a language
    academy or state body — the *Acordo Ortográfico da Língua Portuguesa*
    (1990), the Real Academia Galega's *Normas ortográficas*, the RAE's
    *Ortografía de la lengua española*. Where such a norm exists and is public,
    it is the primary authority for what a grapheme *is* in that language, so
    it is recorded as a first-class reference rather than as one link among
    many in :attr:`LanguageSpec.urls`.

    Parameters
    ----------
    name : str
        Title of the standard, in the language's own naming where sensible.
    authority : Optional[str]
        The academy or body that issues it.
    year : Optional[int]
        Year of the edition referenced.
    url : Optional[str]
        Public link to the standard itself.
    notes : str
        Anything a consumer needs to know (e.g. a variety that does not follow
        it, or a competing norm).
    """

    name: str
    authority: Optional[str] = None
    year: Optional[int] = None
    url: Optional[str] = None
    notes: str = ""


# ═══════════════════════════════════════════════════════════════════════════
# ValidCeiling — the measured PER floor once an unwritten contrast is folded
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class ValidCeiling:
    """The best PER a row can reach once a contrast the orthography does not
    write is folded out of BOTH the prediction and the gold before rescoring.

    This is the instrument that separates a defective row (the engine is
    wrong about something the orthography does encode) from an
    input-limited one (the gold distinguishes something the spelling
    genuinely cannot signal, e.g. tone or vowel length written nowhere in
    the script). A row whose raw PER is high but whose ceiling is low is
    proved input-limited, not broken.

    A fold is defined relative to ONE gold's notation conventions — the
    contrast folded, and the number that comes out, depend on how that
    particular gold marks it. A ``ValidCeiling`` therefore measures a
    (language, dataset) pair, never a language alone; see
    :attr:`LanguageSpec.valid_ceiling`, which keys a mapping of these by
    dataset name so a ceiling is only ever attached to the row it was
    measured against (issue #1350).

    Record only a ceiling that was actually EXECUTED — rescored after
    folding, not asserted. An unmeasured ceiling is worse than an absent
    field: it invites treating a guess as proof the row is fine.

    Parameters
    ----------
    per : float
        The measured PER after folding :attr:`folded` out of both sides.
    folded : str
        The contrast(s) folded to obtain this number, e.g. ``"tone"``,
        ``"vowel length"``, or ``"tone+length"``. These give DIFFERENT
        numbers on the same row and must never be conflated — state
        exactly what was folded, not just "the ceiling".
    citation : str
        Why this contrast is unwritten in the orthography, and where the
        measurement is published (a reference grammar, a PR number, a
        `docs/languages/<code>.md` page). Prose, not a bare URL.
    """

    per: float
    folded: str
    citation: str


# ═══════════════════════════════════════════════════════════════════════════
# AuditConclusion / AuditRecord — a closed, screenable audit verdict
# ═══════════════════════════════════════════════════════════════════════════

class AuditConclusion(str, Enum):
    """Closed set of verdicts a completed audit of a (language, dataset) row
    can reach. This is the load-bearing part of :class:`AuditRecord`: a
    keyword screen over free-text ``notes`` cannot enumerate every phrasing a
    wave will invent (issue #1369 found eight already-closed rows re-audited
    from scratch because their conclusions existed only as prose), but a
    closed enum can always be screened for exactly.

    The set below is drawn from every conclusion shape actually reached in
    the rows re-audited for #1369, not invented ahead of the evidence. Do not
    add a value speculatively; add one only when a real audit reaches a
    verdict none of these represent.
    """

    INPUT_LIMITED = "input_limited"
    """The orthography does not write a contrast the gold transcribes (tone,
    vowel length, ho nam, ...). Usually paired with a measured
    :class:`ValidCeiling` on the same dataset, but also covers cases where
    the right instrument was identified and folding was not run as a number
    (e.g. a consonant-only floor that was never executed)."""

    MISLABELED_GOLD = "mislabeled_gold"
    """The gold does not describe the variety it is filed under — it is
    mislabelled, or another lect re-symbolised (``pt-TL``'s gold is
    ``pt-PT-x-lisboa`` respelled)."""

    SAMPLE_TOO_SMALL = "sample_too_small"
    """The dataset has too few rows for a PER to mean anything (``ar-DZ``,
    n=1)."""

    AT_CEILING_DOCUMENTED = "at_ceiling_documented"
    """The spec already reflects the best-supported analysis and the
    residual PER is a documented gold transcription convention, not a defect
    (``th``: the gap is tone *placement*, not tone identity)."""

    CHANGE_REFUSED_UNCITED = "change_refused_uncited"
    """A specific change was measured and would improve the score, but was
    refused for lack of a citation (``nb``'s [a]/[ɑ] lead)."""

    LOGOGRAPHIC = "logographic"
    """The writing system does not encode pronunciation by rule at all
    (``zh``/``zh-Hani``): no grapheme-level rule set can close the gap
    because the script is not phonemic."""


@dataclass(frozen=True)
class AuditRecord:
    """The machine-readable trace of a completed audit of one (language,
    dataset) row — the record #1369 asks for. It exists so a later wave can
    ask "has this row been audited, and what was decided?" without
    re-deriving the answer from prose.

    Like :class:`ValidCeiling`, an ``AuditRecord`` measures a
    (language, dataset) pair, never a language alone, and is keyed the same
    way in :attr:`LanguageSpec.audit`: what a wave measured and concluded
    for one gold does not transfer to a different gold of the same
    language, which may carry different transcription conventions and has
    not itself been examined.

    Record only a conclusion actually reached by looking at the row — an
    invented record is worse than a missing one, exactly as an unmeasured
    ``ValidCeiling`` would be.

    Parameters
    ----------
    conclusion : AuditConclusion
        The closed verdict — the part a screen can search for exactly.
    measured : str
        What was actually looked at or computed to reach the conclusion
        (free text; the enum is what makes this screenable, not this field).
    reference : str
        Where the full reasoning lives — spec ``notes``, a
        `docs/languages/<code>.md` page, or a PR number. A measurement is
        not recorded until it is in the tree (issue #1369: ``xh``'s ceiling
        existed only in a merged PR body and was invisible to anything
        reading the repository).
    """

    conclusion: AuditConclusion
    measured: str
    reference: str


# ═══════════════════════════════════════════════════════════════════════════
# Location — where a language is (or was) spoken
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Location:
    """A representative point for where a language is spoken.

    A point is a crude proxy for what is really an AREA, and the crudeness is not
    uniform: it is a reasonable summary for a dialect anchored to a region, and
    close to meaningless for a widespread language (a single point for Spanish or
    English is arbitrary — they span hemispheres). Read geographic distance as
    meaningful WITHIN a dialect continuum and treat it sceptically across
    macrolanguages.
    """

    latitude: float
    longitude: float
    source: Optional[str] = None
    """Where the point came from (``"glottolog"``, ``"wikidata"``), so a consumer
    can judge it. A point with no provenance is a guess."""
    notes: str = ""
    """What the point represents — a homeland, a dialect area's centre, a
    family's computed centroid."""


# ═══════════════════════════════════════════════════════════════════════════
# TimeSpan — attestation period for a language
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class TimeSpan:
    """The attestation period during which a language was spoken.

    Parameters
    ----------
    start_year : int
        Year the language variety is first attested or conventionally begins.
        Use negative values for BCE (e.g. ``-200`` = 200 BCE).
    end_year : Optional[int]
        Year the language variety ceased being spoken / merged into a successor.
        ``None`` indicates a living language (ongoing).

    Examples
    --------
    Old English: ``TimeSpan(450, 1150)``
    Modern Spanish: ``TimeSpan(1500, None)``
    """
    start_year: int
    end_year: Optional[int]  # None = living / ongoing


# ═══════════════════════════════════════════════════════════════════════════
# ToneRules — tone computed from the shape of the syllable
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class ToneRules:
    """How an orthography that does not spell tone directly encodes it.

    In a Tai-style writing system the tone of a syllable is not written by
    any one grapheme. It follows from four things the spelling states
    jointly: the CLASS its initial consonant belongs to, whether the rime
    is checked (dead) or not (live), the length of the vowel, and which
    of the tone marks — if any — rides the initial. Every one of those is
    recoverable from the written word, so the tone is too, but only once
    the syllable has been assembled: a grapheme table cannot hold it.

    This block states the system as data. :func:`orthography2ipa.tone.
    assign_computed_tones` reads it and names no language.

    ``classes`` maps a consonant letter to its class name, ``marks`` maps
    a tone mark to its name, and ``tones`` maps a tone's name to the IPA
    it is transcribed with. ``table`` is the system itself, read
    ``table[class][shape][mark]`` where *shape* is ``live``,
    ``dead_short`` or ``dead_long`` — plus the pseudo-shape ``any`` for
    the marks whose reading does not depend on the shape of the rime.
    ``dead_codas`` are the coda phonemes that check a syllable.
    """

    classes: Mapping[str, str] = field(default_factory=dict)
    marks: Mapping[str, str] = field(default_factory=dict)
    tones: Mapping[str, str] = field(default_factory=dict)
    table: Mapping[str, Mapping[str, Mapping[str, str]]] = \
        field(default_factory=dict)
    dead_codas: Tuple[str, ...] = ()
    no_mark: str = "none"
    notes: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════
# StressRules — declarative word-stress placement
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class StressRules:
    """Declarative rules for primary word-stress placement.

    Captures the semi-predictable, orthography-driven stress systems of
    languages like Portuguese, Spanish or Italian: a default syllable
    position, ending patterns that shift it, and accented vowels that
    override everything.

    Detection precedence (see :func:`orthography2ipa.stress.detect_stress`):

    1. A syllable containing a ``marked_vowels`` character is stressed.
    2. A word ending in one of ``final_stress_endings`` is oxytone.
    3. A word ending in one of ``penult_stress_endings`` is paroxytone.
    4. A word ending in one of ``antepenult_stress_endings`` is
       proparoxytone.
    5. Otherwise ``default_position`` applies.

    Parameters
    ----------
    default_position : int
        Stressed syllable position. Negative values count from the end:
        ``-1`` final (oxytone), ``-2`` penultimate (paroxytone),
        ``-3`` antepenultimate. Positive values count from the start:
        ``1`` = first syllable (initial stress), ``2`` = second syllable.
        ``0`` is not valid. Range: ``-4`` to ``2`` (excluding ``0``).
    final_stress_endings : Tuple[str, ...]
        Orthographic word endings that attract final stress
        (Portuguese ``-r``, ``-l``, ``-z``, ``-im``, ``-ão`` …).
    penult_stress_endings : Tuple[str, ...]
        Endings that force penultimate stress when the default differs.
    antepenult_stress_endings : Tuple[str, ...]
        Endings that force ANTEPENULTIMATE stress — the third syllable from
        the end. The end-anchored twin of :attr:`penult_stress_endings`, for
        the suffix classes whose stress lands two syllables before the word
        edge rather than one: English ``-ity`` (aˈbility), ``-ify``
        (ˈclassify), ``-ography`` (phoˈtography), ``-ology`` (biˈology).
        These are two-syllable suffixes whose stress-attracting behaviour is
        the SAME "one syllable before the suffix" relation the one-syllable
        suffixes in :attr:`penult_stress_endings` express — the position
        differs only because the suffix is longer (Fudge 1984, *English
        Word-Stress*, ch. 3-4, on pre-stressed suffix classes). Clamped into
        the word, so a disyllable that matches falls back to its first
        syllable.
    marked_vowels : Tuple[str, ...]
        Vowel characters whose written accent marks the stressed
        syllable (``á é í ó ú â ê ô ã õ``).
    stress_mark : str
        IPA symbol inserted before the stressed syllable (``ˈ``).
    diphthongs : Tuple[str, ...]
        Orthographic vowel sequences that form a SINGLE syllable nucleus.
        The bundled syllabifier counts each maximal run of vowel letters as
        one nucleus, which is right for a language whose vowel runs are all
        diphthongs but wrong wherever the orthography also writes hiatus:
        Catalan ``tenia`` is te-ni-a, not te-nia, and mis-counting its
        syllables puts the stress (and therefore the unstressed-vowel
        reduction it conditions) on the wrong vowel.

        When this tuple is non-empty the syllabifier splits a vowel run into
        nuclei, consuming a listed sequence (longest first) as one nucleus and
        every other vowel letter as a nucleus of its own — so Catalan's
        ``("ai", "au", "ei", "eu", "iu", "oi", "ou", "ui", "ua", "ue", "uo")``
        keeps ``ciu-tat`` and ``ai-gua`` intact while splitting ``te-ni-a``.
        Empty (the default) preserves the merge-the-whole-run behaviour, so
        every spec that does not declare it is unaffected.
    vowel_letters : Tuple[str, ...]
        The letters this orthography uses as syllable NUCLEI, for the bundled
        syllabifier. Left empty (the default) the splitter falls back to a
        cross-linguistic vowel test that reads a letter's shape, and that test
        counts ⟨y⟩ and ⟨w⟩ as vowels because some orthographies use them so.
        Where a language does not — Xhosa ⟨y⟩ is /j/ and ⟨w⟩ is /w/, both
        onsets — the run ⟨oya⟩ collapses into a single nucleus, the syllable
        count drops, and every position the count feeds (stress, and the
        ``nucleus_stressed`` entries that hang off it) lands on the wrong
        vowel or on two at once.

        Declaring the set states the language's own answer and nothing else
        changes: the letters listed are nuclei, every other letter is not.
        A spec that does not declare it keeps the shape-based test exactly as
        before.
    quantity_sensitive : bool
        Stress is placed by **syllable weight**, not by an orthographic
        ending. A quantity-sensitive system reads the *transcription* — a
        syllable is heavy because its vowel is long or it has a coda — so no
        ending table can express it, and the four detection rules above do not
        apply. This is the Arabic and Latin system.

        When set, stress is computed from the IPA by
        :func:`~orthography2ipa.stress.detect_stress_by_weight`:

        1. the final syllable, if it is **superheavy** (CVːC / CVCC) and
           :attr:`superheavy_final_attracts` is set;
        2. otherwise the penult, if it is **heavy** (CVː / CVC);
        3. otherwise :attr:`default_position` (the antepenult, for Arabic).

        Weight is only recoverable when the transcription is complete — for an
        abjad that means the input must be diacritized. An undiacritized
        skeleton has no vowels to weigh.
    superheavy_final_attracts : bool
        A superheavy final syllable takes the stress (Arabic ``kiˈtaːb``).
        Unset for a system that never stresses the final syllable regardless of
        its weight — the Latin rule. Only read when
        :attr:`quantity_sensitive` is set.
    max_onset : int
        The most consonants a syllable may take as its onset, used to divide a
        medial cluster between the previous syllable's coda and the next one's
        onset. Weight depends entirely on where that boundary falls: with an
        onset-maximising split, ``mudarris`` is ``mu-da-rris`` and its penult is
        light; with Arabic's obligatory single onset it is ``mu-dar-ris``, the
        penult is heavy, and the stress lands there — ``muˈdarris``, which is
        the correct form.

        Read by the quantity-sensitive cascade, and — when the spec actually
        declares it (:attr:`max_onset_declared`) — as a hard cap on the
        orthographic syllabifier's onsets too. The cap outranks the sonority
        reasoning that otherwise derives the licit onsets: a language owner who
        writes ``max_onset`` has stated the language's onset size, and that is
        not something to second-guess.
    max_onset_declared : bool
        Whether :attr:`max_onset` came from the spec or is merely the default.
        The two must be told apart: the default 1 is a *placeholder* and
        applying it as a cap would force every language to a single-consonant
        onset, splitting ⟨tr⟩ and ⟨bl⟩. Set by the loader, never by hand.
    onset_clusters : Tuple[str, ...]
        The language's complex onsets, in IPA. Declared, they decide every
        complex onset the stress marker judges, in place of the built-in
        sonority shapes — which are calibrated on Germanic, Slavic and Romance
        and are wrong in both directions elsewhere: Greek opens words with
        ⟨κτ πτ σμ⟩, which no shape licenses, and Spanish opens none with /s/ +
        stop, which the sibilant appendix licenses for everyone. A simple
        onset and a rise onto a glide stay licit under any inventory and need
        no entry here. Left empty, the built-in shapes decide.
    constrain_mark_onsets : bool
        Whether the stress mark's syllable division consults onset
        phonotactics at all. Clear it for a language the built-in shapes get
        wrong and whose own inventory is not written down yet — Khmer, whose
        subscript consonants make onsets no sonority scale predicts. The mark
        then falls where a plain vowel-group split puts it.
    cliticless_words : Tuple[str, ...]
        Orthographic forms that carry **no lexical stress** of their own —
        prosodic clitics. A clitic is not an independent phonological word: it
        leans on an adjacent host and falls inside the host's stress domain, so
        it is never assigned a word stress (Watson 2002, *The Phonology and
        Morphology of Arabic*, ch. 3, on stress domains; a clitic attaches to a
        host and the host bears the stress). The four end-anchored rules and the
        quantity-sensitive cascade both assume the word is a full prosodic word
        and place a stress on it; for a listed form that assumption is wrong, and
        this class turns the placement off so the form surfaces unstressed.

        The forms are matched against the input word language-aware-lowercased
        and NFC-normalized — the same key an inline ``word_exceptions`` entry
        uses — so a spec lists them in the orthography of its input contract (for
        Arabic, the diacritized function words ``مَا فِي مِن يَا …``). The class is
        opt-in: a spec that does not declare it is unaffected. It is a purely
        orthographic rule and cannot see syntax, so a homograph that is a clitic
        in one reading and a full word in another (Gulf ``يَا`` — vocative
        particle vs. the verb *yā* 'came') is destressed in every occurrence.

        A written stress mark outranks the class: where the spec declares a
        silent stress mark and the input carries it, the caller has named the
        stressed syllable outright and the form keeps that stress (Russian во́
        against clitic во). This is the one whole-word lookup matched on the
        raw word rather than the mark-stripped key, because it is the one that
        answers the same question the mark does.
    coda_liquid_capture : bool
        Opt-in sonority-based syllabification for the stress-mark splitter. The
        bundled splitter is onset-maximising and hands a whole medial consonant
        cluster forward as the next onset; for a ``liquid + consonant`` cluster
        that is wrong (a liquid cannot open a rising onset), so the mark lands
        one segment early — ``buˈɾmejʎu`` instead of ``buɾˈmejʎu``. With this set,
        a leading liquid of a medial cluster closes the preceding syllable as its
        coda, so the mark lands on the true onset. Default off: it changes only
        where an existing stress mark is *drawn* (never which nucleus is
        stressed, nor the segments), and only for specs that opt in.
    accent2_mark : str
        Pitch-accent 2 marker for the Scandinavian tonal word accents
        (Swedish/Norwegian). When non-empty, a word whose stress falls on
        the penult and whose final orthographic letter is in
        :attr:`accent2_final_letters` is marked with this character instead
        of :attr:`stress_mark` — the citable first approximation of the
        accent-2 distribution (Riad 2014: accent 2 needs a post-stress
        syllable; disyllabic trochees in ⟨-a⟩/⟨-e⟩ are its core class,
        while antepenult-stressed words keep accent 1). Empty (the
        default) = no pitch accent, plain stress marking.
    accent2_final_letters : Tuple[str, ...]
        The final orthographic letters that select :attr:`accent2_mark`.
    secondary_stress : str
        Whether the language has a SECOND degree of prominence below the main
        word stress, and by which rule it is placed. Word stress is not a
        binary stressed/unstressed switch: a metrical grid has levels, and a
        syllable can be metrically strong (a foot head) without carrying the
        word's main accent (Liberman & Prince 1977, *On Stress and Linguistic
        Rhythm*, LI 8; Hayes 1995, *Metrical Stress Theory*, ch. 2-3).

        Values:

        ``""``
            (default) no second level. The engine's prominence stays binary
            and nothing changes for the spec.
        ``"alternating"``
            binary feet built LEFTWARD from the main stress: the second
            syllable before it, the fourth, and so on, are foot heads and
            carry secondary stress (Hayes 1995 ch. 3 on binary, quantity-
            insensitive foot construction; ˌcombiˈnation, ˌrepreˈsentative).
            A main stress on the first or second syllable leaves nothing to
            build, so nothing is marked.

        What the level *does* is not cosmetic. A secondary-stressed syllable
        is **not unstressed**, so it stops matching the spec's
        ``nucleus_unstressed`` (and ``nucleus_unstressed_open`` /
        ``nucleus_unstressed_closed``) entries and matches
        ``nucleus_secondary`` instead; a reduction rule written for weak
        syllables therefore no longer reduces it. Position relative to the
        main stress (``pretonic`` / ``posttonic``) is a different fact and is
        still emitted. When a spec declares this,
        :func:`~orthography2ipa.stress.apply_stress_mark` also writes the
        secondary mark ``ˌ`` before those syllables.
    iambic_length : bool
        Whether prominent syllables of a word are realised with a LONG
        nucleus, independently of where the word-accent mark
        (:attr:`stress_mark`) is written. Some languages accent an
        end-anchored syllable for the accent mark, yet lengthen a
        *different* syllable of the word by a weight-alternating footing
        rule (Courtz 2008, *A Carib Grammar and Dictionary*, §2.3.1
        "even syllables ... if the word initial syllable is light [...] odd
        syllables ... [if it is] heavy" and §2.4.1 "All vowels may be
        pronounced a little longer ... when stressed" — a description of
        Eastern Surinamese Carib the author states explicitly differs from
        Hoff 1968's Western Surinamese Carib stress system, so Hoff is not a
        source for this rule even where a spec also cites Hoff for its
        end-anchored accent mark). The rule
        (:func:`~orthography2ipa.stress.iambic_length_positions`): a word of
        fewer than three syllables is unaffected; otherwise every other
        syllable is a foot head, starting from the first syllable if it is
        HEAVY (a diphthong or a coda) or from the second if the first is
        LIGHT (an open short-vowel syllable) — the word-final syllable is
        never a foot head. A foot head lengthens only if it is itself light:
        a syllable already closed or diphthongal is not further lengthened.
        Weight is read off the resolved IPA (a property of the
        transcription, like :attr:`quantity_sensitive`), so it runs before
        the stress mark is written and never moves it.
    source : str
        Where the stress comes from. ``"rules"`` (the default) means this block —
        declarative data a language owner wrote, that anyone can read, cite and
        diff. ``"plugin"`` means *this language's stress is not expressible here*,
        and a registered :class:`~orthography2ipa.stress_plugin.StressPlugin` must
        supply it.

        A spec has to opt in, because a plugin that places the stress **changes
        the transcription**, and the transcription must be a function of the spec
        and the input — never of what happens to be installed. If a spec asks for
        a plugin and none is registered, that is an error, not a quiet fallback to
        a different answer.
    notes : str
        Free-form provenance / convention notes.
    """
    default_position: int = -2
    final_stress_endings: Tuple[str, ...] = ()
    penult_stress_endings: Tuple[str, ...] = ()
    antepenult_stress_endings: Tuple[str, ...] = ()
    marked_vowels: Tuple[str, ...] = ()
    stress_mark: str = "ˈ"
    diphthongs: Tuple[str, ...] = ()
    vowel_letters: Tuple[str, ...] = ()
    quantity_sensitive: bool = False
    superheavy_final_attracts: bool = True
    max_onset: int = 1
    max_onset_declared: bool = False
    onset_clusters: Tuple[str, ...] = ()
    constrain_mark_onsets: bool = True
    cliticless_words: Tuple[str, ...] = ()
    coda_liquid_capture: bool = False
    accent2_mark: str = ""
    accent2_final_letters: Tuple[str, ...] = ()
    secondary_stress: str = ""
    iambic_length: bool = False
    source: str = "rules"
    notes: str = ""


# ═══════════════════════════════════════════════════════════════════════════
# GraphemePosition — positional contexts for grapheme→IPA disambiguation
# ═══════════════════════════════════════════════════════════════════════════

class GraphemePosition(str, Enum):
    """Positional context in which a grapheme occurs.

    These positions are standard in phonological descriptions and cover
    the major environments where grapheme-to-phoneme mappings diverge.
    They correspond to well-established concepts in phonology:

    - **Word boundaries** (WORD_INITIAL, WORD_FINAL): Documented in
      virtually every phonology textbook. E.g., German Auslautverhärtung
      (final devoicing), English aspiration of word-initial stops.

    - **Intervocalic** (INTERVOCALIC): The V_V environment is the most
      important single context for lenition processes cross-linguistically.
      E.g., Spanish /b d ɡ/ → [β ð ɣ] between vowels; Portuguese
      intervocalic /s/ → [z]; Latin intervocalic voicing > Romance.

    - **Cross-word intervocalic** (INTERVOCALIC_CROSS_WORD): Sandhi
      environments where a consonant at a word boundary is flanked by
      vowels across words. E.g., French liaison, Portuguese resyllabification
      of final /s/ before a vowel-initial word.

    - **Syllable positions** (ONSET, NUCLEUS, CODA): The three structural
      positions of a syllable. E.g., English /l/ is clear [l] in onset
      but dark [ɫ] in coda; Korean obstruent neutralisation in coda.

    - **DEFAULT**: Fallback when no specific positional context applies.
      Equivalent to the existing context-free ``graphemes`` mapping.

    References
    ----------
    - Kenstowicz, M. (1994). *Phonology in Generative Grammar*. Blackwell.
    - Hayes, B. (2009). *Introductory Phonology*. Wiley-Blackwell.
    - Zsiga, E. (2013). *The Sounds of Language*. Wiley-Blackwell.
    """
    WORD_INITIAL = "word_initial"
    """Absolute word-initial position (#_).
    E.g., English ⟨k⟩ → [kʰ] word-initially (aspiration);
    German ⟨s⟩ → [z] word-initially before vowels."""

    WORD_FINAL = "word_final"
    """Absolute word-final position (_#).
    E.g., German ⟨d⟩ → [t] word-finally (Auslautverhärtung);
    Portuguese ⟨s⟩ → [ʃ] word-finally (Lisbon)."""

    INTERVOCALIC = "intervocalic"
    """Between two vowels within the same word (V_V).
    E.g., Spanish ⟨b⟩ → [β] intervocalically (lenition);
    Portuguese ⟨s⟩ → [z] between vowels; American English ⟨t⟩ → [ɾ]."""

    INTERVOCALIC_CROSS_WORD = "intervocalic_cross_word"
    """Between vowels across a word boundary (V#_V or V_#V).
    E.g., French liaison ⟨s⟩ → [z] before vowel-initial word;
    Portuguese coda ⟨s⟩ → [z] before vowel-initial next word."""

    ONSET = "onset"
    """Syllable onset position (beginning of syllable).
    E.g., English ⟨l⟩ → [l] (clear l) in onset;
    Korean aspirated stops in onset."""

    NUCLEUS_STRESSED = "nucleus_stressed"
    """Syllable nucleus position (typically a vowel).
    This is the defining sound of the syllable."""

    NUCLEUS_UNSTRESSED = "nucleus_unstressed"
    """Syllable nucleus position (typically a vowel).
    E.g., reduced vowels in unstressed nuclei — Portuguese ⟨e⟩ → [ɨ]
    vs. [ɛ] in stressed nucleus; English ⟨a⟩ → [ə] in unstressed."""

    NUCLEUS_SECONDARY = "nucleus_secondary"
    """Nucleus of a syllable carrying SECONDARY stress — a foot head that is
    not the main word accent (Liberman & Prince 1977; Hayes 1995 ch. 3).
    Emitted only for a spec that declares
    :attr:`~orthography2ipa.types.StressRules.secondary_stress`, and emitted
    INSTEAD OF :attr:`NUCLEUS_UNSTRESSED` (and instead of the unstressed
    aperture pair), because such a syllable is not weak: English keeps its
    vowel full under secondary stress — ˌcombiˈnation, not *ˌkəmbiˈnation.
    A spec that declares nothing for it falls through to the grapheme's
    default mapping, which is the full-quality vowel."""

    CODA = "coda"
    """Syllable coda position (end of syllable).
    E.g., English ⟨l⟩ → [ɫ] (dark l) in coda;
    Korean obstruent neutralisation in coda;
    Portuguese ⟨l⟩ → [w] in coda (Brazilian)."""

    FIRST_PRETONIC = "first_pretonic"
    """The syllable immediately before the stressed one. Languages whose
    reduction distinguishes the immediate pretonic from further pretonic
    syllables (Russian akanje: first-pretonic [ɐ] vs. [ə] elsewhere,
    Timberlake 2004 §2.2.4) key on this; it is emitted BEFORE the generic
    PRETONIC, so a spec that defines both gets the specific one here and
    the generic one everywhere else before the stress."""

    PRETONIC = "pretonic"
    """default value when before the stressed/tonic syllable."""

    POSTTONIC = "posttonic"
    """default value when after the stressed/tonic syllable."""

    BEFORE_VOWEL = "before_vowel"

    BEFORE_FINAL_VOWEL = "before_final_vowel"
    """Before a vowel letter that is ITSELF the word-final grapheme (or is
    followed only by a single further grapheme the spec's own
    ``positional_graphemes`` already silences at ``word_final``, e.g. a
    silent inflectional ``-s``) — a hiatus with an apocopated/mute tail
    vowel, as opposed to one that survives as a syllable nucleus. Checked
    BEFORE the generic per-letter ``BEFORE_E``/``BEFORE_VOWEL`` positions,
    so a spec that defines it can block glide formation specifically when
    there is nothing left afterward to carry the syllable — e.g. French
    word-final unmarked ⟨ie⟩ stays [i] (vie [vi], envie [ɑ̃vi], vies [vi])
    while the SAME ⟨i⟩-before-⟨e⟩ context mid-word still glides when a
    real coda follows (pied [pje], fiacre [fjakʁ]), because there the
    following ⟨e⟩ is not the word's last (or last-but-silent) segment and
    must survive as the syllable's only nucleus (Tranel 1987 §5-6)."""

    BEFORE_MUTE_E = "before_mute_e"
    """Nucleus of the ⟨VCe⟩ pattern: this vowel grapheme is followed by
    exactly one consonant grapheme and then a word-final mute ⟨e⟩, where a
    single trailing inflectional ⟨-s⟩ or ⟨-d⟩ counts as transparent
    (``hope``/``hopes``/``hoped`` all state the same fact about ⟨o⟩). This
    is the discontinuous "split digraph" that no contiguous grapheme key
    can express, and in English it is the single most productive
    vowel-value correspondence there is: ⟨a⟩ eɪ (name), ⟨e⟩ iː (these),
    ⟨i⟩ aɪ (time), ⟨o⟩ əʊ (hope), ⟨u⟩ juː (use), against the checked
    values the same letters take in a closed syllable (Carney 1994 on the
    ⟨VCe⟩ correspondences; Wells 1982 vol. 1 for the RP lexical-set
    values). The single-consonant requirement is what keeps ⟨table⟩,
    ⟨waste⟩ and ⟨dense⟩ out: with two consonant graphemes between the
    nucleus and the ⟨e⟩ the pattern is no longer the split digraph.

    The mute ⟨e⟩ itself is NOT silenced by this position — that stays a
    spec's own business (a ``word_final`` entry, or the same
    inflection-aware allophone rules that already handle ⟨-ed⟩), because
    the ⟨e⟩ of ⟨hated⟩ is epenthetic rather than mute and only the spec
    knows which of its own rules owns that slot."""

    AFTER_VOWEL = "after_vowel"

    BEFORE_CONSONANT = "before_consonant"

    AFTER_CONSONANT = "after_consonant"

    BEFORE_A = "before_a"
    BEFORE_E = "before_e"
    BEFORE_I = "before_i"
    BEFORE_O = "before_o"
    BEFORE_U = "before_u"
    BEFORE_Y = "before_y"
    """Before the letter ⟨y⟩ — the third front-vowel spelling English
    softening keys on, alongside ⟨e⟩ and ⟨i⟩ (⟨cycle⟩, ⟨cynic⟩, ⟨gym⟩,
    ⟨gyrate⟩). ⟨y⟩ is a vowel letter in some scripts and a consonant in
    others, so the position is emitted on the letter, not on a vowel
    class, exactly like its four siblings."""

    BEFORE_FRONT_VOWEL = "before_front_vowel"
    """Before a *front* vowel letter (``e i y`` + accented/rounded variants,
    membership decided by :func:`orthography2ipa.vowels.is_front_vowel`).
    The class-level condition for Romance c/g softening: a single
    ``BEFORE_FRONT_VOWEL`` entry replaces enumerating ``BEFORE_E`` +
    ``BEFORE_I`` + every accented ⟨e⟩/⟨i⟩. An exact per-letter position
    (e.g. ``BEFORE_E``) declared for the same grapheme still wins over
    this class position."""

    BEFORE_BACK_VOWEL = "before_back_vowel"
    """Before a *back* vowel letter (``a o u`` + accented variants,
    membership decided by :func:`orthography2ipa.vowels.is_back_vowel`).
    The class-level condition for the "hard" realisation in Romance
    c/g softening. Exact per-letter positions win over it."""

    AFTER_FRONT_VOWEL = "after_front_vowel"
    """After a *front* vowel letter (mirrors :attr:`BEFORE_FRONT_VOWEL`).
    E.g. German ⟨ch⟩ → [ç] (Ich-Laut) after front vowels. Exact per-letter
    positions (``AFTER_E`` …) win over it."""

    AFTER_BACK_VOWEL = "after_back_vowel"
    """After a *back* vowel letter (mirrors :attr:`BEFORE_BACK_VOWEL`).
    E.g. German ⟨ch⟩ → [x] (Ach-Laut) after back vowels. Exact per-letter
    positions (``AFTER_A`` …) win over it."""

    BEFORE_PALATAL = "before_palatal"
    """Before a *palatal / palato-alveolar consonant* — the consonant-side
    mirror of :attr:`BEFORE_FRONT_VOWEL`. Membership is decided by the IPA the
    following grapheme maps to (:func:`orthography2ipa.vowels.is_palatal_consonant`
    — ``ʎ ɲ ʃ ʒ j`` and the affricates ``tʃ``/``dʒ`` …), not by its written
    letter, so a single ``BEFORE_PALATAL`` entry covers every digraph that
    produces a palatal (⟨lh⟩→ʎ, ⟨nh⟩→ɲ, ⟨ch⟩→ʃ, ⟨x⟩, ⟨j⟩). The class-level
    condition for e.g. European Portuguese stressed ⟨e⟩ → [ɐ] before ⟨lh⟩. An
    exact per-letter position declared for the same grapheme still wins over
    this class position."""

    AFTER_PALATAL = "after_palatal"
    """After a *palatal / palato-alveolar consonant* (mirrors
    :attr:`BEFORE_PALATAL`; membership via
    :func:`orthography2ipa.vowels.is_palatal_consonant` on the preceding
    grapheme's IPA). Exact per-letter positions win over it."""

    AFTER_A = "after_a"
    """Preceding token's grapheme starts with ``a`` (mirrors BEFORE_A).
    E.g., German ⟨ch⟩ after back vowels ``a/o/u`` → [x] (Ach-Laut)."""

    AFTER_E = "after_e"
    """Preceding token's grapheme starts with ``e`` (mirrors BEFORE_E).
    E.g., German ⟨ch⟩ after front vowels ``e/i`` → [ç] (Ich-Laut)."""

    AFTER_I = "after_i"
    """Preceding token's grapheme starts with ``i`` (mirrors BEFORE_I)."""

    AFTER_O = "after_o"
    """Preceding token's grapheme starts with ``o`` (mirrors BEFORE_O)."""

    AFTER_U = "after_u"
    """Preceding token's grapheme starts with ``u`` (mirrors BEFORE_U)."""

    CONSONANTAL = "consonantal"
    VOCALIC = "vocalic"

    DEFAULT = "default"
    """Fallback when no specific positional context applies."""

    NUCLEUS = "nucleus"
    """Generic syllable nucleus (when stress is not distinguished)."""

    OPEN_SYLLABLE = "open_syllable"
    """Nucleus of a syllable with no coda (CV): the *libre* environment of
    the Romance *loi de position* and of the Germanic open/closed vowel
    alternation. E.g. French ⟨eu⟩ → [ø] in *heu·reux* but [œ] in *fleur*;
    Dutch ⟨e⟩ → [eː] in *le·zen* but [ɛ] in *lek*. Aperture is decided on
    the spec's own syllabification of the ORTHOGRAPHIC word (a syllable is
    open when its last character is a vowel letter, after the trailing
    graphemes the spec itself emits nothing for have been stripped), so
    it is available only where a syllabification is; a spec that declares
    none of these keys is never syllabified for their sake and these
    positions are simply not emitted.

    References: Fougeron & Smith (1993) *Illustrations of the IPA:
    French* (``fougeron_smith1993``, cited in ``fr-FR``'s ``sources``),
    which states the loi de position as close-mid e/ø/o in open
    syllables against open-mid ɛ/œ/ɔ in closed ones; Tranel (1987) *The
    Sounds of French* ch. 4 (``tranel1987``, same ``sources`` array).
    The environment is not French-specific — it is where the Germanic
    open-syllable length alternations are stated too — but those are the
    two sources this repository actually carries for it."""

    CLOSED_SYLLABLE = "closed_syllable"
    """Nucleus of a syllable that has a coda (CVC): the *entravé*
    counterpart of :attr:`OPEN_SYLLABLE`."""

    NUCLEUS_STRESSED_OPEN = "nucleus_stressed_open"
    """Stressed nucleus in an open syllable — the two conditions the
    mid-vowel alternations actually key on, jointly. Emitted BEFORE the
    aperture-only and stress-only positions, so a spec that declares it
    wins over both."""

    NUCLEUS_STRESSED_CLOSED = "nucleus_stressed_closed"
    """Stressed nucleus in a closed syllable."""

    NUCLEUS_UNSTRESSED_OPEN = "nucleus_unstressed_open"
    """Unstressed nucleus in an open syllable."""

    NUCLEUS_UNSTRESSED_CLOSED = "nucleus_unstressed_closed"
    """Unstressed nucleus in a closed syllable."""


# ═══════════════════════════════════════════════════════════════════════════
# AncestorRole
# ═══════════════════════════════════════════════════════════════════════════

class AncestorRole(str, Enum):
    """How an ancestor language relates to its descendant."""

    PARENT = "parent"
    """Primary genetic descent.  The main lineage: Latin -> Spanish.
    Every language has at most one PARENT.  Weight typically 0.7-1.0."""

    PARENT_DIALECT = "parent_dialect"
    """Direct dialectal ancestor within the same language.
    E.g. a regional variety descending from a broader standard."""

    PROTO_LANGUAGE = "proto_language"
    """Reconstructed common ancestor at the top of a lineage.
    E.g. Proto-Indo-European, Proto-Germanic, Proto-Semitic."""

    ANCESTOR = "ancestor"
    """Earlier historical stage of the same lineage that is not the
    immediate parent.  E.g. Old Spanish in the ancestry of modern Spanish."""

    SUBSTRATE = "substrate"
    """Language of population BEFORE adopting current language.
    E.g. Basque substrate in Castilian (f->h), Gaulish in French."""

    SUPERSTRATE = "superstrate"
    """Language of dominant group eventually ABSORBED into local language.
    E.g. Frankish in French, Norse in English, Arabic in Mozarabic."""

    ADSTRATE = "adstrate"
    """Ongoing contact influence from neighboring language at equal status.
    E.g. Arabic adstrate on Ibero-Romance (4000+ loanwords)."""

    LEXIFIER = "lexifier"
    """Language providing most vocabulary in a creole/pidgin.
    E.g. Portuguese lexifier of Papiamento, English of Tok Pisin."""

    CREOLE_BASE = "creole_base"
    """Substrate language contributing to creole formation.
    E.g. West African languages as base for Atlantic creoles."""

    RELATED = "related"
    """Sister language with shared features but no direct descent.
    Used for typological comparison rather than inheritance."""


# ═══════════════════════════════════════════════════════════════════════════
# QualityTier — data maturity classification
# ═══════════════════════════════════════════════════════════════════════════

class QualityTier(str, Enum):
    """Classification of data quality and completeness for a language spec."""

    STUB = "stub"
    """Code + name + family + script only."""

    SKELETON = "skeleton"
    """Graphemes + allophones from auto-generation (unvalidated)."""

    RESEARCH = "research"
    """Validated against published phonology; positional rules present."""

    PRODUCTION = "production"
    """Full coverage, regression-tested, cited sources."""


# ═══════════════════════════════════════════════════════════════════════════
# ScriptType — typological classification of writing systems
# ═══════════════════════════════════════════════════════════════════════════

class ScriptType(str, Enum):
    """Typological classification of a writing system."""

    ALPHABET = "alphabet"
    """Latin, Cyrillic, Greek, Armenian, Georgian."""

    ABJAD = "abjad"
    """Arabic, Hebrew — consonants primary, vowels optional."""

    ABUGIDA = "abugida"
    """Devanagari, Bengali, Tamil, Thai — inherent vowel."""

    SYLLABARY = "syllabary"
    """Kana, Cherokee."""

    LOGOGRAPHIC = "logographic"
    """Hanzi / CJK ideographs."""

    FEATURAL = "featural"
    """Hangul."""

    MIXED = "mixed"
    """Japanese (logographic + syllabary)."""

    RECONSTRUCTION = "reconstruction"
    """IPA-based phonological reconstruction for unwritten/extinct languages
    (PIE, Proto-Germanic, Proto-Semitic, etc.). Grapheme keys ARE the IPA
    transcription convention. Enables phonetic distance calculations without
    implying any historical script existed."""


# ═══════════════════════════════════════════════════════════════════════════
# WeightedDistance — result of a weighted inter-language distance calculation
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class WeightedDistance:
    """Result of ``weighted_full_distance()`` with all component scores visible.

    Attributes
    ----------
    inventory : float
        Feature-mean inventory distance in [0, 1].
    grapheme : float
        Mean IPA distance for shared graphemes in [0, 1].
    allophone : float
        Jaccard allophone *similarity* in [0, 1] (higher = more overlap).
    ancestry : float
        Ancestry *similarity* in [0, 1] (higher = more related).
    combined : float
        Weighted combined *distance* in [0, 1].
    weights : Tuple[float, float, float, float]
        The component weights used: ``(w_inventory, w_grapheme, w_allophone, w_ancestry)``.
    """

    inventory: float
    grapheme: float
    allophone: float
    ancestry: float
    temporal: Optional[float]
    """Temporal distance in [0, 1], or ``None`` if timespan data is unavailable."""
    combined: float
    weights: Tuple[float, float, float, float, float]
    """Component weights: ``(w_inventory, w_grapheme, w_allophone, w_ancestry, w_temporal)``."""


@dataclass(frozen=True)
class LinguisticSource:
    """A bibliographic reference for a phonological decision.

    Parameters
    ----------
    id : str
        Short cite key, e.g. ``"wells1982"``.
    author : str
        Author(s), e.g. ``"Wells, J.C."``.
    year : int
        Publication year.
    title : str
        Full title of the work.
    publisher : Optional[str]
        Publisher name, if applicable.
    url : Optional[str]
        URL or DOI for online resources; ``None`` for print-only works.
    doi : Optional[str]
        Digital Object Identifier, e.g. ``"10.1017/S0025100323000105"``. The
        preferred stable identifier for a citation: it resolves for as long
        as the publisher exists, unlike a `url`, which rots.
    wikipedia_url : Optional[str]
        Wikipedia article URL for this source or the phenomenon it describes;
        intended as a quick human reference, not a citable source.
    pages : Optional[str]
        Specific page range referenced, e.g. ``"pp. 45-72"``.
    notes : Optional[str]
        Optional annotation about what this source supports.
    """

    id: str
    author: str
    year: int
    title: str
    publisher: Optional[str] = None
    url: Optional[str] = None
    doi: Optional[str] = None
    wikipedia_url: Optional[str] = None
    pages: Optional[str] = None
    notes: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════
# SandhiRule — cross-word-boundary phonological rule
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class SandhiRule:
    """A single sandhi / liaison rule applied across word boundaries.

    Parameters
    ----------
    id : str
        Unique identifier (e.g. ``"FR_LIAISON_Z"``).
    name : str
        Human-readable description.
    left_context : str
        Regex on IPA of word-final segment(s).
    right_context : str
        Regex on IPA of next-word-initial segment(s).
    transform : Optional[str]
        Replacement pattern substituted for the ``left_context`` match in the
        LEFT word. ``None`` leaves the left word untouched (a right-only
        rule); ``""`` deletes the match.
    right_transform : Optional[str]
        Replacement pattern substituted for the ``right_context`` match in the
        RIGHT word. ``None`` (the default) leaves the right word untouched, so
        a rule that declares only ``transform`` behaves exactly as it always
        has. This is the mirror of :attr:`transform`: it is what a rule needs
        when the TARGET of the change is the right word, whatever conditions
        it. Catalan phrase-level spirantization is the case in point — a
        PROGRESSIVE (left-conditioned) process, continuant-spreading rightwards
        across the boundary: the *following* word's initial /b d ɡ/ lenites
        because the *preceding* word ends in a continuant (``de`` → [ðə] in
        ``la seva germana … de decidir``). The same shape covers
        Spanish/Galician phrase-level lenition. Nothing in the field is tied to
        the direction of conditioning: a genuinely regressive rule (right
        context conditioning the left word) is expressed with ``transform``.

        A single boundary may need both halves (``els dos`` → [əlz ðos]:
        the left ⟨s⟩ voices *and* the right ⟨d⟩ lenites), so the two sides are
        resolved independently — see :meth:`~orthography2ipa.sandhi.SandhiEngine.apply`.
    obligatory : bool
        Whether this rule applies unconditionally.
    notes : str
        Optional notes.
    """
    id: str
    name: str
    left_context: str
    right_context: str
    transform: Optional[str] = None
    right_transform: Optional[str] = None
    obligatory: bool = True
    notes: str = ""


# ═══════════════════════════════════════════════════════════════════════════
# AllophoneRule — post-lexical, context-conditioned phoneme→surface rewrite
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class AllophoneRule:
    """One declarative, context-conditioned ``phoneme → surface`` rewrite.

    This is the mirror of ``positional_graphemes`` on the *phoneme* side: it
    is the POST-lexical half of the library's "two maps" (orthography →
    phoneme → surface allophone). Where ``positional_graphemes`` conditions
    a grapheme's IPA on orthographic context, an ``AllophoneRule`` conditions
    a selected phoneme's *surface* realisation on phonological context —
    syllable position, stress, word position and neighbouring segments.

    Rules are **pure data** (no code in specs). They compile into a
    :class:`~orthography2ipa.rescorer.LatticeRescorer`
    (:class:`orthography2ipa.allophony.AllophoneRescorer`) that runs as the
    engine's post-lexical pass — after positional/weight phoneme selection,
    before stress-mark insertion and cross-word sandhi.

    A rule fires for a lattice slot when the slot's chosen phoneme is one of
    :attr:`phonemes` **and every declared condition holds** (all conditions
    are ANDed; a condition left ``None`` / empty is "don't care"). When it
    fires the slot's matching candidate is rewritten to :attr:`surface` at
    the same beam cost — a deterministic realisation, not a new beam branch.

    The condition vocabulary is deliberately small but expressive enough to
    state the cross-linguistically common post-lexical processes:

    - **Final-obstruent devoicing** — ``word_final=True``.
    - **Unstressed vowel reduction** — ``stress="unstressed"`` (engine path
      only; stress is unavailable to the standalone tokenizer, so a
      stress-conditioned rule is inert there, exactly like the
      stress-conditioned positional rules).
    - **Intervocalic flapping** — ``preceded_by="vowel"`` +
      ``followed_by="vowel"``.
    - **Nasal place assimilation** — ``followed_by_phoneme=("k", "ɡ")`` (→
      velar) or ``("p", "b", "m")`` (→ labial), matching the *next slot's*
      chosen phoneme rather than its grapheme.

    Parameters
    ----------
    id : str
        Unique identifier (e.g. ``"CA_DEVOICE_D"``). Used for id-keyed
        inheritance overlay (:class:`InheritanceMode.OVERLAY_BY_ID`), exactly
        like :class:`SandhiRule`: a child spec redeclaring this ``id``
        replaces the inherited rule in place; a new ``id`` is appended.
    phonemes : Tuple[str, ...]
        The underlying phoneme(s) this rule targets. A bare string is
        accepted and normalised to a 1-tuple.

        An **empty** tuple targets nothing, so the rule can never fire. That
        is how a child spec **disables** a rule it inherits by ``id``: the
        overlay replaces rules by id but cannot delete them, and a dialect
        that simply lacks a parent's process needs to say so. Valencian
        keeps word-final ⟨-r⟩ and the final ⟨-nt⟩ stop that Central Catalan
        deletes, and states it by re-declaring those ids with no phonemes.
    surface : str
        The surface realisation the matched phoneme is rewritten to.
    word_initial, word_final : Optional[bool]
        Require the grapheme to be word-initial / word-final (or, when
        ``False``, require it *not* to be). ``None`` = don't care.
    stress : Optional[str]
        ``"stressed"`` or ``"unstressed"`` — require the grapheme's syllable
        to carry (or not carry) primary stress. Needs engine-supplied stress
        context; inert on the standalone tokenizer path.
    syllable_position : Optional[str]
        ``"onset"``, ``"coda"`` or ``"nucleus"``. A vowel is a nucleus; a
        consonant followed by a vowel (same word) is an onset, otherwise a
        coda (maximal-onset heuristic).
    preceded_by, followed_by : Optional[str]
        A neighbouring-*grapheme* class the previous / next grapheme must
        match: ``"vowel"``, ``"consonant"``, ``"consonant_cluster"`` (the
        neighbour begins two or more consonant segments, counting away from
        this grapheme — a geminate, a multi-consonant grapheme such as ⟨x⟩
        /ks/, or a consonant whose own neighbour is a consonant; this is the
        context closed-syllable shortening and complementary quantity need),
        ``"coda"`` (the neighbour is in coda position — what a vowel needs to
        see to nasalise before a coda nasal, while leaving an onset nasal
        alone), ``"front_vowel"``, ``"back_vowel"``, ``"palatal"`` (a palatal /
        palato-alveolar consonant, decided by the neighbour's IPA — the
        mirror of the ``BEFORE_PALATAL`` position), ``"emphatic"`` (a
        pharyngealized / "emphatic" consonant, decided by the neighbour's IPA
        carrying the ``ˤ`` diacritic — a generic feature class, not
        Arabic-specific, though Arabic's ``sˤ dˤ tˤ ðˤ`` triggering
        emphasis-spread/tafkhim vowel backing is its best-known instance:
        Watson 2002; Davis 1995) or ``"word_boundary"`` (no neighbour).
        Predicates delegate to :mod:`orthography2ipa.vowels`.
    preceded_by_2, followed_by_2 : Optional[str]
        The same neighbour-class vocabulary, tested TWO graphemes away. A
        phonological process often looks past a mute letter: Russian
        final devoicing applies to the ⟨в⟩ of ⟨любовь⟩ [lʲʊˈbofʲ] because the
        ⟨ь⟩ that follows it is word-final, and the ⟨ь⟩ itself is silent
        (``followed_by_phoneme=["ʲ"]`` + ``followed_by_2="word_boundary"``).
        Without it a spec has to enumerate the consonant × soft-vowel product
        as spellings, which is a design violation. The vocabulary includes
        ``"any"`` — matches any existing neighbour grapheme regardless of
        class, the "there IS a grapheme here" test (as opposed to
        ``"word_boundary"``, which tests the opposite). Before ``"any"``
        existed, a rule that only cared *whether* a grapheme stood two away
        (not what class it was) had to be declared as a redundant
        vowel/consonant PAIR — see ``EN_GB_ED_SYNCOPE_AFTER_V`` /
        ``_AFTER_C`` in ``en-GB.json``, kept as two rules for that historical
        reason even though ``"any"`` would now collapse them to one.
    preceded_by_3 : Optional[str]
        The same neighbour-class vocabulary (including ``"any"``), tested
        THREE graphemes away. English past-tense ⟨-ed⟩ needs this for its
        "is there a stem in front of the ending" gate: ``fed``/``ted`` are
        monosyllables whose ⟨ed⟩ IS the stem, not the suffix, and the
        stem-final consonant sits only ONE grapheme before the mute ⟨e⟩
        (⟨preceded_by_2⟩ from the ⟨d⟩) — always present, so it cannot tell
        a real stem from none. The grapheme BEFORE that stem consonant
        (⟨preceded_by_3⟩ from the ⟨d⟩) exists only when there is an actual
        stem (``used``, ``watched``) and not in the three-letter monosyllables
        (Cruttenden 2014, § 4.3 treats ⟨-ed⟩ as the past/participial suffix,
        which by definition attaches to something).
    preceded_by_phoneme, followed_by_phoneme : Tuple[str, ...]
        The chosen phoneme of the previous / next lattice slot must be one of
        these — the *phoneme*-level neighbour condition (for e.g. nasal place
        assimilation, which conditions on the following consonant's place).
        Empty = don't care.
    preceded_by_phoneme_2, followed_by_phoneme_2 : Tuple[str, ...]
        Like :attr:`preceded_by_phoneme`/:attr:`followed_by_phoneme` but two
        graphemes away, read from the GRAPHEME layer's first declared
        candidate — the UNDERLYING phoneme, known before any rule has run
        (Russian ⟨с⟩ of ⟨гости⟩ palatalises because the ⟨т⟩ after it stands
        before a soft vowel; that is a fact about the ⟨т⟩'s underlying
        identity, not about what it surfaces as). Empty = don't care.
    requires_other_nucleus : Optional[bool]
        Require (``True``) — or forbid (``False``) — that some OTHER slot
        in the word carries a syllable nucleus. A rule that DELETES a
        vowel (``surface: ""``) must not empty the word of its only
        nucleus: every prosodic word contains at least one syllable
        (Hayes 2009, ch. 13; Blevins 1995, "The syllable in phonological
        theory"). Romanian's asyllabic word-final ⟨i⟩ is the motivating
        case — a desinence, so ⟨lupi⟩ is [lupʲ] but the monosyllables
        ⟨și⟩ [ʃi], ⟨fi⟩ [fi], ⟨zi⟩ [zi] keep a full vowel because they
        have no other nucleus (Chitoran 2002, ch. 5). ``None`` = don't
        care.
    followed_by_nucleus : Optional[bool]
        Require (``True``) — or forbid (``False``) — that a syllable
        nucleus occurs LATER in the word than this slot. This is the
        final-syllable predicate: ``False`` selects the last nucleus of
        the word, ``True`` every earlier one. Distinct from
        :attr:`requires_other_nucleus`, which is direction-blind and asks
        only whether some other slot anywhere in the word is a nucleus.
        Non-final reduction and final-syllable strengthening both need
        the direction. ``None`` = don't care.
    preceded_by_surface_phoneme_2 : Tuple[str, ...]
        Like :attr:`preceded_by_phoneme_2` but reads the LATTICE SLOT two
        positions back — the resolved, pre-this-rescorer SURFACE candidate
        (:attr:`~orthography2ipa.rescorer.RescoreContext.slots`\\
        ``[index - 2].top``), not the grapheme's first declared candidate.
        Needed whenever the underlying/declared candidate order disagrees
        with the actually-selected surface: English ⟨-ed⟩ devoicing must
        see whether the STEM ends in a voiced or voiceless consonant as
        actually pronounced — ``used``/``closed``/``pleased``/``breathed``
        already resolve their stem-final ⟨s⟩/⟨th⟩ to voiced [z]/[ð] by
        ordinary intervocalic weighting before this rule ever runs, but
        ⟨s⟩'s and ⟨th⟩'s first DECLARED candidate is the voiceless member
        ([s], [θ]), which is a lie about this word (Cruttenden 2014, § 4.3:
        the devoicing trigger is the stem's actual final segment). Empty =
        don't care.
    preceded_by_grapheme : Tuple[str, ...]
        The previous slot's *source grapheme* (matched case-insensitively)
        must be one of these — the backward counterpart of
        :attr:`followed_by_grapheme`. A rule often needs to know which
        LETTER stands before it even though that letter spells nothing, and
        the phoneme layer cannot report a silent neighbour: English
        ⟨-ed⟩ devoices to [t] after a voiceless stem (*walked*) but the
        trigger is only the past-tense ending, so the ⟨d⟩ must see the
        mute ⟨e⟩ before it and not fire in *food* (Cruttenden 2014,
        § 4.3). Empty = don't care.
    followed_by_grapheme : Tuple[str, ...]
        The next slot's *source grapheme* (matched case-insensitively) must
        be one of these. The positive counterpart of
        :attr:`followed_by_grapheme_not`, for processes triggered by a
        letter group whose phoneme hides its cluster nature — Swedish
        stressed vowels are short before ⟨ng⟩ ⟨nk⟩ ⟨sk⟩ (historically /ŋɡ
        ŋk sk/ clusters, Riad 2014), but ⟨ng⟩'s phoneme is the single [ŋ]
        and ⟨sk⟩'s first candidate the single [ɧ], so the generic
        consonant-cluster neighbour class cannot see them. Empty = don't
        care.
    followed_by_grapheme_not : Tuple[str, ...]
        The next slot's *source grapheme* (matched case-insensitively) must
        NOT be one of these. Orthographies mark phonological facts in the
        spelling of the following letter group — German writes a short vowel
        before ⟨ss⟩/⟨ck⟩/⟨tz⟩, whose single-consonant phonemes are
        indistinguishable at the phoneme layer from the plain letters that
        permit a long vowel — so this is the only layer that can veto such a
        rule. Empty = don't care.
    word_contains_grapheme : Tuple[str, ...]
        At least one of these letters must occur ANYWHERE in the current
        source word (matched case-insensitively). Word-scope rather than
        neighbour-scope: some orthographies mark a property of the whole
        word on a single consonant letter that may stand any distance from
        the segment it conditions. Ottoman Turkish is the case that
        motivated it — the abjad leaves most vowels unwritten, and the
        choice between the back and front member of a vowel-harmony pair is
        signalled by whether the word is spelt with a "hard" letter
        ⟨ح خ ص ض ط ظ ع غ ق⟩ or a "soft" one ⟨ت س ك گ ه⟩, which the
        neighbour conditions cannot see across intervening letters. The check
        is a raw substring test over the joined source word, so a multi-
        character grapheme key matches wherever that sequence occurs as a
        substring rather than by slot-grapheme membership. Empty = don't
        care.
    word_contains_grapheme_not : Tuple[str, ...]
        None of these letters may occur anywhere in the current source word.
        The negative counterpart of :attr:`word_contains_grapheme`, needed
        so a default (unmarked-harmony) reading can be stated as "no hard
        letter anywhere" rather than enumerated. Empty = don't care.
    grapheme : Optional[Tuple[str, ...]]
        Require the slot's own *source grapheme* to be one of these (matched
        case-insensitively). This lets a rule target a surface shift that
        depends on where the phoneme came from — e.g. Portuguese unstressed
        ⟨o⟩ reduces to [u], but before a coda nasal that reduced [u] lowers
        back to [o] ([õ]) whereas a lexical ⟨u⟩ stays [ũ]; both are the same
        phoneme [u], so only the source grapheme distinguishes them. ``None``
        / empty = don't care.
    word : Optional[Tuple[str, ...]]
        Require the slot's whole **source word** to be one of these (matched
        case-insensitively against the concatenated source graphemes of the
        current word). This is the lexeme-level hook for facts that are
        genuinely lexical rather than phonological — above all the
        unpredictable open/close quality of a stressed mid vowel in Romance
        (Portuguese ⟨sopa⟩ [ˈsopɐ] with close [o] vs ⟨sova⟩ [ˈsɔvɐ] with open
        [ɔ]; the two are spelled and stressed alike, only the lexeme decides).
        Unlike a whole-word ``word_exceptions`` entry — which freezes the
        entire pronunciation and so cannot be shared across dialects that
        differ elsewhere in the word — a ``word``-keyed rule pins ONLY the one
        surface it rewrites and lets every other process (reduction, sandhi,
        rhotic choice, affrication) run normally, so it inherits cleanly to
        child dialects. ``None`` / empty = don't care.
    append : str
        IPA appended to the matched phoneme instead of replacing it, so the
        realisation is ``phoneme + append`` and one rule can state an
        insertion for a whole class of targets at once. Epenthesis is the
        motivating process: the inserted vowel is the same wherever it goes,
        while the segment it attaches to is any member of a class, and a
        fixed :attr:`surface` string can only name one of them. Mutually
        exclusive with :attr:`surface`; empty (the default) = this rule
        rewrites rather than inserts.
    notes : str
        Free-form provenance / convention notes.
    mutates_neighbor : Optional[str]
        An IPA modifier/diacritic (e.g. ``"ʲ"``) this rule adds to an
        ADJACENT slot's candidate when this rule fires — combined with
        ``surface=""`` this is the "marker grapheme" pattern: a written
        letter that palatalizes (or otherwise mutates) its neighbour and
        contributes no segment of its own. Goidelic slender/broad marking
        (Manx ``giare`` → [ɡʲɛːr]: the ⟨i⟩ of ⟨gia-⟩ palatalizes ⟨g⟩ and does
        not itself surface) is the motivating case; the mechanism is
        generic — Slavic/Cyrillic soft-sign palatalization and similar
        marker-grapheme phenomena in other orthographies fit the same
        shape. ``None`` (the default) = this rule does not mutate a
        neighbour. Requires :attr:`mutates_neighbor_side`. See
        [`docs/allophony.md`](../docs/allophony.md#marker-graphemes)
        for the worked example and the honest gv WikiPron delta.
    mutates_neighbor_side : Optional[str]
        Which adjacent slot receives :attr:`mutates_neighbor`'s feature,
        relative to THIS rule's own anchor grapheme: ``"preceding"`` (the
        grapheme before it — the Goidelic case, a trailing slender vowel
        palatalizing the consonant onset before it) or ``"following"``
        (the grapheme after it). Required together with
        :attr:`mutates_neighbor`.
    """
    id: str
    phonemes: Tuple[str, ...]
    surface: str = ""
    append: str = ""
    word_initial: Optional[bool] = None
    word_final: Optional[bool] = None
    stress: Optional[str] = None
    syllable_position: Optional[str] = None
    preceded_by: Optional[str] = None
    followed_by: Optional[str] = None
    preceded_by_2: Optional[str] = None
    followed_by_2: Optional[str] = None
    preceded_by_3: Optional[str] = None
    preceded_by_phoneme_2: Tuple[str, ...] = ()
    followed_by_phoneme_2: Tuple[str, ...] = ()
    preceded_by_surface_phoneme_2: Tuple[str, ...] = ()
    requires_other_nucleus: Optional[bool] = None
    followed_by_nucleus: Optional[bool] = None
    preceded_by_phoneme: Tuple[str, ...] = ()
    followed_by_phoneme: Tuple[str, ...] = ()
    preceded_by_grapheme: Tuple[str, ...] = ()
    followed_by_grapheme: Tuple[str, ...] = ()
    followed_by_grapheme_not: Tuple[str, ...] = ()
    word_contains_grapheme: Tuple[str, ...] = ()
    word_contains_grapheme_not: Tuple[str, ...] = ()
    grapheme: Optional[Tuple[str, ...]] = None
    word: Optional[Tuple[str, ...]] = None
    notes: str = ""
    mutates_neighbor: Optional[str] = None
    mutates_neighbor_side: Optional[str] = None

    def __post_init__(self) -> None:
        if isinstance(self.phonemes, str):
            object.__setattr__(self, "phonemes", (self.phonemes,))
        else:
            object.__setattr__(self, "phonemes", tuple(self.phonemes))
        object.__setattr__(
            self, "preceded_by_phoneme", tuple(self.preceded_by_phoneme))
        object.__setattr__(
            self, "followed_by_phoneme", tuple(self.followed_by_phoneme))
        object.__setattr__(
            self, "preceded_by_phoneme_2", tuple(self.preceded_by_phoneme_2))
        object.__setattr__(
            self, "followed_by_phoneme_2", tuple(self.followed_by_phoneme_2))
        object.__setattr__(
            self, "preceded_by_surface_phoneme_2",
            tuple(self.preceded_by_surface_phoneme_2))
        object.__setattr__(
            self, "preceded_by_grapheme",
            tuple(g.lower() for g in self.preceded_by_grapheme))
        object.__setattr__(
            self, "followed_by_grapheme",
            tuple(g.lower() for g in self.followed_by_grapheme))
        object.__setattr__(
            self, "followed_by_grapheme_not",
            tuple(g.lower() for g in self.followed_by_grapheme_not))
        object.__setattr__(
            self, "word_contains_grapheme",
            tuple(g.lower() for g in self.word_contains_grapheme))
        object.__setattr__(
            self, "word_contains_grapheme_not",
            tuple(g.lower() for g in self.word_contains_grapheme_not))
        if self.grapheme is not None:
            object.__setattr__(
                self, "grapheme",
                tuple(g.lower() for g in self.grapheme))
        if self.word is not None:
            object.__setattr__(
                self, "word",
                tuple(w.lower() for w in self.word))
        if self.surface and self.append:
            raise ValueError(
                f"AllophoneRule {self.id!r}: surface and append are "
                f"mutually exclusive — a rule either rewrites the phoneme "
                f"or inserts material next to it")
        if self.stress is not None and self.stress not in (
                "stressed", "unstressed", "pretonic", "posttonic"):
            raise ValueError(
                f"AllophoneRule {self.id!r}: stress must be 'stressed', "
                f"'unstressed', 'pretonic', 'posttonic' or None, "
                f"got {self.stress!r}")
        if self.syllable_position is not None and self.syllable_position not in (
                "onset", "coda", "nucleus"):
            raise ValueError(
                f"AllophoneRule {self.id!r}: syllable_position must be "
                f"'onset', 'coda', 'nucleus' or None, "
                f"got {self.syllable_position!r}")
        _classes = ("vowel", "consonant", "consonant_cluster", "coda",
                    "coda_nasal", "front_vowel", "back_vowel", "palatal",
                    "emphatic", "word_boundary", "any")
        for attr in ("preceded_by", "followed_by",
                     "preceded_by_2", "followed_by_2", "preceded_by_3"):
            val = getattr(self, attr)
            if val is not None and val not in _classes:
                raise ValueError(
                    f"AllophoneRule {self.id!r}: {attr} must be one of "
                    f"{_classes} or None, got {val!r}")
        if self.mutates_neighbor_side is not None and \
                self.mutates_neighbor_side not in ("preceding", "following"):
            raise ValueError(
                f"AllophoneRule {self.id!r}: mutates_neighbor_side must be "
                f"'preceding', 'following' or None, "
                f"got {self.mutates_neighbor_side!r}")
        if (self.mutates_neighbor is None) != (self.mutates_neighbor_side is None):
            raise ValueError(
                f"AllophoneRule {self.id!r}: mutates_neighbor and "
                f"mutates_neighbor_side must be set together (both or "
                f"neither)")


# ═══════════════════════════════════════════════════════════════════════════
# Ancestor
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class Ancestor:
    """A single ancestry link from a language to one of its ancestors.

    Parameters
    ----------
    code : str
        Language code of the ancestor (must exist in registry).
    role : AncestorRole
        Type of historical relationship.
    weight : float
        Approximate contribution to descendant's phonological system
        [0.0, 1.0].  Guidelines:
        - PARENT: 0.7-1.0 (dominant genetic lineage)
        - SUBSTRATE: 0.05-0.30 (phonological/structural traces)
        - SUPERSTRATE: 0.10-0.40 (heavy lexical / some structural)
        - ADSTRATE: 0.05-0.20 (ongoing contact)
        - LEXIFIER: 0.50-0.80 (vocabulary source for creoles)
        - CREOLE_BASE: 0.20-0.50 (grammar source for creoles)
    notes : str
        Optional notes about this specific relationship.
    """
    code: str
    role: AncestorRole
    weight: float = 0.5
    notes: str = ""

    def __post_init__(self):

        # Normalise str to AncestorRole
        if not isinstance(self.role, AncestorRole):
            object.__setattr__(self, "role", AncestorRole(self.role))

        # Normalise list to str
        if isinstance(self.notes, list):
            object.__setattr__(self, "notes", "\n".join(self.notes))

    def __repr__(self) -> str:
        return f"Ancestor({self.code!r}, {self.role.value}, w={self.weight:.2f})"


# ═══════════════════════════════════════════════════════════════════════════
# InheritanceMode — explicit, enforced manifest of how each LanguageSpec
# field participates (or doesn't) in the ``*_base`` / ancestry inheritance
# chain resolved by :mod:`orthography2ipa.json_loader`.
# ═══════════════════════════════════════════════════════════════════════════

class InheritanceMode(str, Enum):
    """How a ``LanguageSpec`` field is resolved when a spec declares a base
    (``graphemes_base`` / ``allophones_base`` / ``positional_graphemes_base``)
    or an ancestry ``parent``.
    """

    BASE_MERGE = "base_merge"
    """Dict-valued field. Own values overlay the resolved base's values key
    by key (``{**base, **own}``). Used by ``graphemes``, ``allophones`` and
    ``positional_graphemes``."""

    OVERLAY_BY_ID = "overlay_by_id"
    """Sequence of id-keyed rule objects. The base's rules are inherited in
    order; own rules with a matching ``id`` replace the inherited rule
    in-place, own rules with a new ``id`` are appended. Used by
    ``sandhi_rules`` and ``allophone_rules`` — a blind dict-splat is wrong
    here because rules are identified by ``id``, not by a single dict key.

    ``allophone_rules`` inherits this way because a post-lexical process is
    typically a property of a whole language: Catalan final-obstruent
    devoicing and nasal place assimilation hold in every Catalan variety, so
    a dialect that sets ``graphemes_base`` to the standard should inherit the
    realisation rules for free while still being able to override a single
    rule by ``id`` (e.g. a dialect that resists a specific devoicing) or
    append its own — exactly the id-keyed overlay ``sandhi_rules`` needs."""

    NOT_INHERITED = "not_inherited"
    """Own-file-only by design. The field never propagates through
    inheritance even though a base/parent is set — this is a deliberate
    modeling choice (documented per-field), not an oversight. Used by
    ``stress`` and ``grapheme_weights``.

    ``word_exceptions`` moved from this mode to BASE_MERGE: a dialect child
    that pulls its graphemes from the standard should see the standard's
    word-level exception overrides too (a child previously dropped ALL of
    the parent's exceptions silently). Like every BASE_MERGE field it is
    opt-in via the ``word_exceptions_base`` JSON key, and the child's own
    entries win per word.

    ``grapheme_weights`` is own-only for two reasons. First, candidate
    weights are *corpus-frequency* data specific to one variety — the
    relative frequency of ⟨ou⟩ → /aʊ/ vs /uː/ in en-GB is not the same
    statistic as in en-US, so a child variety must cite its own weights
    rather than silently inherit its parent's. Second, keeping weights
    off the inheritance edge means a child that pulls its ``graphemes``
    from a weighted parent via ``graphemes_base`` still gets the plain
    IPA lists and *rank* ordering — its transcription is byte-identical
    to before weights existed. Within one spec the weights ride inside
    the grapheme's own weighted-object JSON value, so a grapheme's IPA
    list and its weights are always authored (and overridden) together;
    the ``graphemes``/``grapheme_weights`` split is purely an internal
    representation that keeps ``spec.graphemes`` a plain ``list[str]``
    map for every existing consumer."""

    BASE_SCALAR = "base_scalar"
    """Scalar field that follows the ``graphemes_base`` edge. A spec that does
    not state the field takes the value of the spec it pulls its grapheme table
    from; stating it (either way) wins.

    Used by ``constrain_onsets``. Whether a grapheme table's onsets are
    constrained is a property OF that table, so a variety that inherits the
    table inherits the judgement with it — otherwise ``de-AT`` and ``de-CH``
    read ``de-DE``'s graphemes while silently syllabifying them by a different
    rule than ``de-DE`` does, and that split is a language-feature parity gap,
    which this project treats as a bug."""

    OWN_ONLY = "own_only"
    """Identity / bibliographic / classification field that never
    participates in inheritance resolution at all (e.g. ``code``, ``name``,
    ``family``, ``sources``, ``timespan``)."""


FIELD_INHERITANCE: Dict[str, InheritanceMode] = {
    "code": InheritanceMode.OWN_ONLY,
    "name": InheritanceMode.OWN_ONLY,
    "family": InheritanceMode.OWN_ONLY,
    "script": InheritanceMode.OWN_ONLY,
    "graphemes": InheritanceMode.BASE_MERGE,
    "allophones": InheritanceMode.BASE_MERGE,
    "parent": InheritanceMode.OWN_ONLY,
    "ancestors": InheritanceMode.OWN_ONLY,
    "positional_graphemes": InheritanceMode.BASE_MERGE,
    "glottolog_code": InheritanceMode.OWN_ONLY,
    "notes": InheritanceMode.OWN_ONLY,
    "quality": InheritanceMode.OWN_ONLY,
    "script_type": InheritanceMode.OWN_ONLY,
    "inherent_vowel": InheritanceMode.OWN_ONLY,
    # Which marks the orthography omits is a property of the writing system, and
    # a spec that inherits a grapheme table does not thereby inherit a script —
    # so each spec declares its own, exactly as it declares script_type.
    # A dialect inherits its parent's engine choices unless it says otherwise:
    # Najdi wants the same diacritizer as MSA. OVERLAY_BY_ID would need ids; a
    # plain dict merge is what "same, plus my overrides" means here.
    "plugins": InheritanceMode.OWN_ONLY,
    "optional_marks": InheritanceMode.OWN_ONLY,
    "fold_diacritics": InheritanceMode.OWN_ONLY,
    "vowel_graphemes": InheritanceMode.OWN_ONLY,
    "dependent_vowels": InheritanceMode.OWN_ONLY,
    "preposed_vowels": InheritanceMode.OWN_ONLY,
    "coda_no_inherent_vowel": InheritanceMode.OWN_ONLY,
    "inherent_vowel_final": InheritanceMode.OWN_ONLY,
    "virama_final_vowel": InheritanceMode.OWN_ONLY,
    "collapse_geminates": InheritanceMode.OWN_ONLY,
    "doubled_letters_geminate": InheritanceMode.OWN_ONLY,
    "constrain_onsets": InheritanceMode.BASE_SCALAR,
    "phonemes": InheritanceMode.OWN_ONLY,
    "orthography_kind": InheritanceMode.OWN_ONLY,
    "iso639_3": InheritanceMode.OWN_ONLY,
    "wikidata_qid": InheritanceMode.OWN_ONLY,
    "phoible_id": InheritanceMode.OWN_ONLY,
    "wals_code": InheritanceMode.OWN_ONLY,
    "trailing_vowel_axis_digraphs": InheritanceMode.OWN_ONLY,
    "sandhi_rules": InheritanceMode.OVERLAY_BY_ID,
    "allophone_rules": InheritanceMode.OVERLAY_BY_ID,
    "allophone_passes": InheritanceMode.NOT_INHERITED,
    "tone_rules": InheritanceMode.OWN_ONLY,
    "tone_inventory": InheritanceMode.OWN_ONLY,
    "tone_marks_syllable_final": InheritanceMode.OWN_ONLY,
    "sources": InheritanceMode.OWN_ONLY,
    "wikipedia": InheritanceMode.OWN_ONLY,
    "urls": InheritanceMode.OWN_ONLY,
    "orthography_standard": InheritanceMode.OWN_ONLY,
    "location": InheritanceMode.OWN_ONLY,
    "timespan": InheritanceMode.OWN_ONLY,
    # A ceiling is a measurement executed against THIS code's own gold rows;
    # a dialect child scores its own row against its own gold, so its parent's
    # number would assert a measurement that was never run for the child.
    "valid_ceiling": InheritanceMode.OWN_ONLY,
    # An audit is executed by looking at THIS code's own gold rows and spec
    # state, exactly like valid_ceiling — a dialect child inheriting a
    # parent's graphemes has not thereby had its own rows looked at, so it
    # must earn its own audit record rather than inherit the parent's verdict.
    "audit": InheritanceMode.OWN_ONLY,
    "stress": InheritanceMode.NOT_INHERITED,
    "word_exceptions": InheritanceMode.BASE_MERGE,
    # Suffix morphology is shared by a dialect that shares its graphemes —
    # en-US palatalizes ⟨-tion⟩ exactly as en-GB does — so a child opts in
    # with grammatical_endings_base and overrides per ending, the same
    # overlay shape word_exceptions uses.
    "grammatical_endings": InheritanceMode.BASE_MERGE,
    "grapheme_weights": InheritanceMode.NOT_INHERITED,
    "clade": InheritanceMode.OWN_ONLY,
    "family_path": InheritanceMode.OWN_ONLY,
}
"""Explicit, enforced registry of every ``LanguageSpec`` field's inheritance
behavior. ``tests/test_types.py`` asserts this covers every field returned by
``dataclasses.fields(LanguageSpec)`` — a field added to the dataclass without
a registered decision here fails that test, which is the forcing function:
no field can silently skip inheritance resolution again the way
``sandhi_rules`` and ``word_exceptions`` did before this registry existed.
"""


def fields_missing_inheritance_decision() -> FrozenSet[str]:
    """Return the set of ``LanguageSpec`` field names absent from
    :data:`FIELD_INHERITANCE`. Empty when the manifest is complete."""
    declared = {f.name for f in fields(LanguageSpec)}
    return frozenset(declared - set(FIELD_INHERITANCE.keys()))


# ═══════════════════════════════════════════════════════════════════════════
# LanguageSpec
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class LanguageSpec:
    """Complete phonological specification for one language / variety.

    The ``positional_graphemes`` field provides optional context-sensitive
    IPA mappings that override the base ``graphemes`` for specific
    phonological positions.  When absent or empty, the base ``graphemes``
    mapping is used for all positions (backward-compatible).

    The ``glottolog_code`` field provides an optional Glottolog languoid
    identifier for cross-referencing with the Glottolog classification
    (e.g. ``'cast1244'`` for Castilian). This enables interoperability
    with Glottolog's genealogical database while keeping our own BCP-47
    codes as primary identifiers.
    """

    code: str
    """BCP-47 or ISO 639 code."""

    name: str
    """Human-readable name."""

    family: str
    """Language family, as a classification path (``"Indo-European > Italic >
    Romance > Ibero-Romance"``).

    Derived, not hand-maintained: the loader joins :attr:`family_path`, which
    it reads off the clade nodes on the ancestry chain. A JSON spec may still
    carry an explicit ``family`` string, which then wins — that escape hatch
    is for groupings that are not genetic clades (creoles, constructed
    languages, isolates, unclassified languages)."""

    script: str
    """Primary script."""

    graphemes: Grapheme2IPA
    """Orthographic grapheme -> canonical IPA phoneme(s).
    This is the context-free DEFAULT mapping, used when no positional
    override is available."""

    allophones: AllophoneMap
    """Phoneme -> contextual surface realisations."""

    phonemes: Tuple[str, ...] = ()
    """The language's phoneme inventory — the sounds it HAS, stated directly.

    Deliberately independent of :attr:`graphemes`. A language's sounds are not a
    property of its writing system: most of the world's languages have a
    documented phonology and NO orthography at all (PHOIBLE catalogues inventories
    for thousands of them), and a logographic script encodes no sound, so reading
    the inventory out of the spelling cannot work for either.

    When empty, the inventory is DERIVED from ``graphemes`` — which is what every
    spec did before this field existed, and what leaves them unchanged. That
    derivation is a fallback, not the definition: it reads the sounds out of the
    spelling, which is backwards, and it is why a reconstructed language had to
    fake an identity orthography (Proto-Indo-European declaring ``p`` -> [p])
    merely to have an inventory at all.
    """

    orthography_kind: OrthographyKind = OrthographyKind.NATIVE
    """Whether ``graphemes`` encodes the language's own script, a romanization
    people actually use, or a machine transliteration of another script."""

    parent: Optional[str] = None
    """Primary parent code (backward-compatible shorthand).
    If ancestors is also set, should match the PARENT-role ancestor."""

    ancestors: Tuple[Ancestor, ...] = ()
    """Full ancestry specification.  Encodes multiple parents,
    substrates, superstrates, contact languages, creole origins.
    If empty but parent is set, a default PARENT ancestor is inferred."""

    positional_graphemes: Optional[PositionalGrapheme2IPA] = None
    """Optional positional grapheme→IPA overrides.

    Maps grapheme keys to dicts of ``{GraphemePosition: [IPA candidates]}``.
    Only graphemes whose IPA mapping changes by position need entries here.
    For any grapheme+position combination not present, the base ``graphemes``
    mapping is used as fallback.

    Example::

        positional_graphemes = {
            "s": {
                GraphemePosition.WORD_INITIAL: ["s"],
                GraphemePosition.INTERVOCALIC: ["z"],
                GraphemePosition.WORD_FINAL: ["ʃ"],
            },
            "l": {
                GraphemePosition.ONSET: ["l"],
                GraphemePosition.CODA: ["w"],
            },
        }
    """

    glottolog_code: Optional[str] = None
    """Optional Glottolog languoid code (e.g. 'cast1244' for Castilian,
    'west2813' for West Iberian). Enables cross-referencing with
    Glottolog's genealogical classification database.
    See https://glottolog.org for the full catalogue."""

    notes: str = ""
    """Free-form notes."""

    quality: QualityTier = QualityTier.RESEARCH
    """Data maturity tier.  Existing production specs default to RESEARCH."""

    script_type: ScriptType = ScriptType.ALPHABET
    """Typological classification of the primary writing system."""

    inherent_vowel: Optional[str] = None
    """For abugidas — the vowel assumed when no vowel mark is present
    (e.g. ``"ə"`` for Hindi, ``"a"`` for Sanskrit)."""

    inherent_vowel_final: Optional[str] = None
    """What :attr:`inherent_vowel` becomes on a word-final consonant letter.

    Several Indo-Aryan orthographies write the inherent vowel on every
    consonant letter but do not pronounce it at the end of a word: Assamese
    ⟨বছৰ⟩ is /bɔsɔɹ/, not */bɔsɔɹɔ/ (Roy & Mahanta 2018).
    Declaring ``""`` deletes it there; any other string substitutes that
    vowel instead. Unset (the default) leaves the inherent vowel standing.

    The substitution is skipped unless the syllable being closed already has
    a nucleus, which puts two floors under it at once. A prosodic word keeps
    a syllable (Hayes 2009; Blevins 1995) — Assamese ⟨ক⟩ stays /kɔ/ rather
    than becoming a bare */k/ — and a deletion never manufactures a complex
    coda the language does not allow, so ⟨অংক⟩ keeps its final vowel as
    /ɔŋkɔ/ instead of closing on */ŋk/. This is the floor
    :attr:`AllophoneRule.requires_other_nucleus` puts under a vowel-deleting
    allophone rule, applied where the vowel is unwritten and so has no slot
    of its own for a rule to target."""

    virama_final_vowel: Optional[str] = None
    """What an absolute word-final virama-marked consonant is realised with.

    A virama (halant/chandrakkala) ordinarily suppresses a consonant
    letter's inherent vowel outright — the mark exists to spell a bare
    consonant cluster (C+virama+C is a conjunct). But when the mark sits at
    the very end of the word, some abugida orthographies still give that
    "silenced" consonant a non-phonemic epenthetic vowel rather than true
    zero: Malayalam's word-final consonant+chandrakkala is not mute but
    carries the "enunciative" close central vowel [ɨ] — the samvrutokaram
    — e.g. ⟨അത്⟩ /ɐd̪ɨ/ 'that', not */ɐd̪/ (Valentine 1976; Mohanan 1986;
    Asher & Kumari 1997; reported in Namboodiripad & Garellek 2017: 115,
    Journal of the IPA 47(1)).

    Unset (the default) leaves virama-final deletion in place — the
    behaviour every other abugida spec already has. Declaring a vowel here
    substitutes it ONLY when the virama is the word's last character; a
    virama anywhere else keeps deleting the vowel to form its conjunct."""

    plugins: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    """Which plugin this language wants, per stage — keyed by entry-point name.

    A plugin that CHANGES THE TRANSCRIPTION must be named here. That is what keeps
    the output a function of the spec and the input rather than of whatever
    happens to be installed::

        "plugins": {"normalize": "text2tashkeel", "sandhi": "arbtok"}

    A named plugin that is not installed is an ERROR, not a quiet fallback — a
    quiet fallback is how you get two transcriptions for one word and no way to
    know which one you got.

    ``syllabify`` is deliberately NOT declared here: a syllabifier is a
    refinement, not a decision. It must reach the same answer by better means, and
    the conformance kit fails it if it does not. See
    :mod:`orthography2ipa.plugins`."""

    constrain_onsets: bool = False
    """Opt in to phonotactically constrained syllabification. Off by default,
    and deliberately so.

    The bundled splitter maximises the onset. With this set it maximises it
    only as far as the language licenses — the shapes documented on
    ``orthography2ipa.stress._OnsetJudge``, which are calibrated on the
    Germanic and Romance onset inventories: an obstruent head with a
    liquid, glide or labial approximant after it, a voiceless sibilant
    appendix, ⟨kn gn pn⟩, ⟨Cj⟩.

    A language whose onsets exceed that core must NOT set it until it can
    declare its own inventory. Modern Greek is the clear case: ⟨σμ κτ πτ
    φτ χτ φθ γν μν βγ βδ⟩ all begin Greek words and are therefore
    tautosyllabic (a cluster that can begin a word does not split —
    Malikouti-Drachman, "Greek Phonology", in *Journal of Greek
    Linguistics* 2001; Holton, Mackridge & Philippaki-Warburton, *Greek: A
    Comprehensive Grammar*, Routledge 2012, § 1.4), and none of them is
    reachable from the shapes above. Turning this on for Greek would split
    every one of them. The same holds for the Slavic and Uralic
    inventories, which have not been checked.

    Its purpose is the aperture positions: open/closed syllable is only as
    good as the boundary, so the languages that read aperture need the
    boundary to be right. Those are the languages that set it.

    It is inherited along the ``graphemes_base`` edge
    (:attr:`InheritanceMode.BASE_SCALAR`): whether a grapheme table's onsets
    are constrained is a property of that table, so a variety that pulls the
    table in gets the judgement with it — ``nl-BE`` from ``nl``, ``de-AT`` and
    ``de-CH`` from ``de-DE``, ``de-x-bavarian`` from ``de-AT`` in turn. A
    variety that must NOT inherit says so with an explicit ``false``.
    ``nl-NL`` is a standalone spec with no ``graphemes_base``, so it declares
    the flag itself.
    """

    doubled_letters_geminate: bool = True
    """Whether two adjacent identical consonant letters spell ONE long segment.

    The allophony pass protects a geminate from being split: a rule fired by
    material outside it may not rewrite a single half. That protection assumes
    the orthography writes gemination by doubling, which most do. A
    consonantal-skeleton transliteration does not: Egyptological ⟨bbr⟩ is a
    three-radical root b-b-r whose two ⟨b⟩ are separate consonant slots, and the
    reading convention puts a vowel between them. Declaring ``false`` says the
    doubling is two segments, so a rule may act on either.

    Distinct from :attr:`collapse_geminates`, which is about English-style
    doubling that spells a single SHORT consonant and merges the two phonemes
    after transcription."""

    collapse_geminates: bool = False
    """Collapse a doubled consonant letter's phonemes to one.

    English orthographic doubling is not gemination: ⟨tt⟩ in *butter*, ⟨nn⟩ in
    *running*, ⟨pp⟩ in *happy* each spell a SINGLE consonant (the doubling marks
    the preceding vowel, historically). Without this the engine reads two, and
    *summer* comes out /sʌmmə/ for /sʌmə/. A language that CONTRASTS gemination —
    Italian, Finnish, Arabic — must leave this off; it is inherited, so a family
    turns it on once. Cruttenden (2014); Carney, *A Survey of English Spelling*
    (1994)."""

    fold_diacritics: Tuple[str, ...] = ()
    """Combining marks stripped from the input before it is read — a broad
    transcription that does not encode them.

    Some scripts write a diacritic that a broad transcription leaves out: the
    Ancient Greek pitch accents (acute, grave, perispomeni) and the length
    marks (macron, breve) ride on a vowel letter and are not segments. Without
    this the accented letter ⟨ό⟩ is a character the grapheme table has never
    seen — an ``UNKNOWN`` token — and the vowel under it is dropped, so ⟨λόγος⟩
    reads ``lɡos``.

    Each entry is a single combining codepoint. The input is decomposed, the
    listed marks removed, and recomposed, before tokenising — so ⟨ό⟩ becomes
    ⟨ο⟩ and reads as the vowel it is. This is for a mark that carries no segment
    of its own; a mark that *is* a segment (the Hebrew niqqud, a tone letter the
    language contrasts) belongs in the grapheme table, not here."""

    optional_marks: Tuple[str, ...] = ()
    """The diacritics this orthography habitually **omits** — the Arabic
    ḥarakāt, the Hebrew niqqud.

    :attr:`script_type` records that an orthography is an abjad; this records
    what that costs. Standard Arabic writes no short vowels outside the Qurʾān,
    children's books and pedagogy, so a letter carrying none of these marks is
    **underdetermined**: the engine cannot know which vowel follows it, and any
    reading it produces is a guess dressed as an answer.

    Declaring the marks makes that measurable rather than invisible — see
    :mod:`orthography2ipa.underspecification`, which reports where a reading is
    underdetermined instead of letting a spec silently default. It changes no
    transcription: it is the *honesty* layer over one, and the substrate a
    downstream diacritizer needs to act as a scorer over licensed candidates
    rather than a free generator.

    Empty for every orthography that writes its vowels (the default), which is
    most of them."""

    vowel_graphemes: Tuple[str, ...] = ()
    """Explicit orthographic vowel-letter declarations that OVERRIDE the
    closed-inventory answer for Latin/Greek/harakat (see
    :mod:`orthography2ipa.vowels`).

    The Latin, Greek and Arabic-harakat letter sets are closed inventories:
    a Latin letter absent from them (⟨w⟩, ⟨y⟩, ⟨r⟩) is a consonant letter by
    construction, and that is deliberate — Czech syllabic ⟨r⟩ and English
    ⟨y⟩ must not flip into vowels just because some *other* language's IPA
    for the same letter happens to be a vowel. But some orthographies really
    do use a closed-inventory consonant LETTER to spell a vowel — Hmong RPA
    ⟨w⟩ = /ɨ/, Welsh ⟨w⟩ = /ʊ, w/ — and no per-script hand-list can capture
    that without breaking the guarantee above.

    ``vowel_graphemes`` is the escape hatch: each entry is a whole grapheme
    string (matched in full, not by its first character) that this spec
    declares a vowel letter regardless of what the closed inventory says.
    Declaring it here is a per-language fact, exactly like ``script_type``
    or ``optional_marks`` — it changes nothing for any other spec. Empty
    (the default) is the previous behaviour exactly."""

    dependent_vowels: Tuple[str, ...] = ()
    """Escape hatch for :meth:`PhonetokTokenizer._supplies_vowel` — dependent
    (matra) vowel signs the inherent-vowel test must recognise even though
    Unicode does not mark them as combining.

    The inherent-vowel cancellation test that makes ⟨क⟩ read /kə/ but ⟨कि⟩
    read /ki/ decides "does a dependent vowel sign follow?" from the
    following character's Unicode general category (``Mn``/``Mc``,
    combining marks). That works for Devanagari and most Brahmic scripts,
    where a matra genuinely is a combining mark. It fails for the Tai
    scripts (Thai, Lao): their spacing dependent vowel signs — Thai ⟨า ะ⟩,
    Lao ⟨າ ະ⟩ and kin — are Unicode general category ``Lo`` (spacing
    letter), identical to a base consonant, because Thai/Lao script
    encoding never gave them combining-mark status. Unicode category is
    therefore not a reliable script-agnostic signal for "dependent vowel"
    in every abugida; it is a good default, not a law of nature.

    ``dependent_vowels`` is the same kind of escape hatch as
    ``vowel_graphemes``: each entry is a whole grapheme string that this
    spec declares supplies a syllable nucleus for the purpose of inherent-
    vowel cancellation, regardless of its Unicode category. It changes
    nothing for a spec that leaves it empty (the default) — Devanagari and
    every other Mn/Mc-based abugida are unaffected byte-for-byte.

    An entry may be longer than one character, which is what the Myanmar
    script needs: a Burmese RHYME is written as a unit (an optional vowel
    sign, an optional final consonant letter carrying the asat ⟨်⟩, and an
    optional tone mark) and it is the whole unit that supplies the nucleus —
    ⟨ကန်⟩ is [kàɴ], while its first character alone is the ordinary letter
    ⟨န⟩ /n/. The longest entry matching at the position decides."""

    preposed_vowels: Tuple[str, ...] = ()
    """Dependent vowel signs written BEFORE the consonant they attach to but
    pronounced AFTER it — Thai ⟨เ แ โ ใ ไ⟩, Lao ⟨ເ ແ ໂ ໃ ໄ⟩ (Enfield 2007;
    Iwasaki & Ingkaphirom, *A Reference Grammar of Thai*, 2005).

    Every other mechanism in this engine (inherent-vowel cancellation,
    positional graphemes, the beam) assumes a grapheme's reading position
    in the IPA output matches its position in the text. Preposed vowels
    break that assumption by construction: ⟨เก⟩ orders the vowel letter
    first but reads /keː/, consonant first. ``preposed_vowels`` names the
    graphemes for which :class:`~orthography2ipa.phonetok.PhonetokTokenizer`
    swaps emission order — it still consumes the vowel grapheme from its
    written (pre-consonant) position, but appends the consonant's IPA
    before the vowel's. Empty (the default) leaves every other script
    untouched."""

    coda_no_inherent_vowel: bool = False
    """The third Tai abugida mechanism (Iwasaki & Ingkaphirom 2005; Enfield
    2007), scoped out of ``dependent_vowels``/``preposed_vowels`` (#781) as a
    follow-up: a bare consonant that CLOSES a syllable already given its
    nucleus by a preceding dependent vowel sign takes no inherent vowel of
    its own. Thai/Lao write no vowel sign for a syllable coda — ⟨ลาว⟩ (Lao,
    the country) is ⟨ล⟩+⟨า⟩+⟨ว⟩ = /l/ + /aː/ + /w/-as-coda = /laːw/, not
    */laːwo/. Without this flag the engine's generic inherent-vowel rule
    (a bare consonant with nothing supplying a vowel after it gets
    ``inherent_vowel`` appended) cannot tell that ⟨ว⟩ is a coda rather than
    a fresh syllable onset, and appends the Lao/Thai inherent vowel to it.

    What makes this decidable without a real syllabifier: when the
    consonant immediately preceding the current one was itself a dependent
    vowel sign (``dependent_vowels``, or a preposed vowel's merged nucleus),
    the current syllable already HAS a nucleus, so a following bare
    consonant with nothing supplying a vowel of its own cannot be a new
    onset needing its own inherent vowel — it can only be closing the
    syllable that already has one. That is exactly the case this flag
    covers, no more. A written coda may be more than one letter, so the
    search looks back across bare consonants: the Tibetan post-suffix
    ⟨ས⟩ stands after the suffix ⟨ག ང བ མ⟩, and in ⟨ཁམས⟩ the nucleus is
    two letters behind it.

    What it deliberately does NOT cover: a bare-consonant sequence with NO
    vowel sign anywhere before it (e.g. Thai ⟨คน⟩ /kʰon/, two consonant
    letters and no written vowel at all). Telling "coda of an implicit-o
    dead syllable" from "onset of a fresh syllable" there needs real
    syllable-boundary knowledge — a dictionary or a statistical
    syllabifier — that this engine does not have; #781 named this the same
    honest limit and it still applies. Such sequences keep their PRE-#781/
    #TAI-CODA behaviour (inherent vowel surfaces on the first consonant)
    unchanged.

    Word-final unreleased stops (Thai/Lao dead syllables surfacing [k̚ t̚
    p̚]) are a separate, orthogonal fact handled by ``allophone_rules``
    (``word_final=True`` rewrites) — this flag only suppresses the spurious
    VOWEL; it emits no allophone of its own. Default ``False`` — every
    other spec is byte-for-byte unaffected."""

    iso639_3: Optional[str] = None
    """ISO 639-3 three-letter code for PHOIBLE/Glottolog cross-referencing."""

    wikidata_qid: Optional[str] = None
    """Optional Wikidata item id (e.g. ``"Q1321"`` for Spanish). The hub of the
    linked-data graph: one QID resolves to this language's Glottolog code,
    ISO 639-3 code, PHOIBLE inventories, WALS entry and Wikipedia articles in
    every edition. See https://www.wikidata.org."""

    phoible_id: Optional[str] = None
    """Optional PHOIBLE identifier for the language's attested phoneme
    inventories. PHOIBLE catalogues cross-linguistic phoneme inventories and is
    the reference against which a spec's emitted phoneme set can be validated.
    See https://phoible.org."""

    wals_code: Optional[str] = None
    """Optional WALS (World Atlas of Language Structures) code, for typological
    cross-referencing. See https://wals.info."""

    sandhi_rules: Tuple[SandhiRule, ...] = ()
    """Cross-word-boundary phonological rules (liaison, sandhi)."""

    trailing_vowel_axis_digraphs: Tuple[str, ...] = ()
    """Multi-letter vowel graphemes (matched case-insensitively) for which the
    AFTER_FRONT_VOWEL/AFTER_BACK_VOWEL axis is read off the digraph's TRAILING
    letter rather than its opening one, for a grapheme immediately following.

    The engine's default assumption is that a following consonant abuts the
    grapheme's opening letter — true for the common case where a digraph is a
    single sound written two ways. Old Irish ⟨ía úa⟩ are the opposite: they
    spell a long vowel plus an offglide, and *caol le caol* / *leathan le
    leathan* reads the quality that reaches the next consonant off the
    digraph's CLOSING letter, so ⟨n⟩ in ⟨cían⟩ is broad (the digraph ends in
    ⟨a⟩), not slender off the opening ⟨í⟩ (Thurneysen 1946; McCone 2005).

    This is an opt-in per spec, not a global engine behaviour: naming a
    digraph here changes only that grapheme, only in this language. Every
    other spec's multi-letter vowel graphemes keep the opening-letter
    (``grapheme[0]``) reading — German ⟨eu äu⟩ before ⟨ch⟩ still take the
    ach-Laut off the back vowel ⟨u⟩, and Modern Irish ⟨ae⟩ still leaves the
    following consonant broad, both flanked by their opening letter's axis.
    Default empty leaves every spec byte-for-byte unaffected."""

    allophone_rules: Tuple["AllophoneRule", ...] = ()
    """Post-lexical, context-conditioned ``phoneme → surface`` rewrites.

    The POST-lexical half of the "two maps": where ``positional_graphemes``
    conditions orthography→phoneme, these condition phoneme→surface allophone
    on syllable position, stress, word position and neighbouring segments.
    They compile into a
    :class:`~orthography2ipa.rescorer.LatticeRescorer`
    (:class:`orthography2ipa.allophony.AllophoneRescorer`) applied by
    :class:`~orthography2ipa.g2p.G2P` after phoneme selection and before
    stress/sandhi. Empty (the default) for every spec that has not opted in,
    so the field is a no-op — the engine behaves byte-identically. Inherited
    by id-keyed overlay (:class:`InheritanceMode.OVERLAY_BY_ID`), like
    ``sandhi_rules``. See :mod:`orthography2ipa.allophony` and
    ``docs/allophony.md``."""

    allophone_passes: int = 1
    """How many times the compiled ``allophone_rules`` pass is applied,
    bounded to feed one rule's output into another's context.

    A single pass reads every rule's neighbouring segments from the state
    *before* the pass, so two rules cannot feed each other in one word: a
    Brazilian-Portuguese final ⟨-es⟩ that only becomes [i] by a raising rule
    cannot then trigger /t/→[t͡ʃ] affrication on its left neighbour, because
    the affrication rule saw the pre-raise vowel. Setting this to ``2`` (or
    more) re-runs the whole allophone pass, and each extra pass rebuilds the
    segment context from the previous pass's output, so the raise now feeds
    the affrication (estes → [ˈest͡ʃis]).

    Default ``1`` — the engine is byte-identical for every spec that does not
    opt in. It is opt-in per spec on purpose (``NOT_INHERITED``, like
    ``stress``): re-running the pass can re-fire a non-idempotent rule, so each
    spec must restate the count and confirm — against its own gold — that the
    extra pass changes only the intended feeding cases. A palatalising
    Brazilian dialect that shares pt-BR's affrication restates ``2``; a
    conservative-dental dialect that disables the affrication leaves the
    default ``1`` (its raising needs no second pass). Bounded (no unbounded
    fixpoint) so a pathological rule set cannot loop."""

    tone_rules: Optional[ToneRules] = None
    """Optional computed-tone system: see :class:`ToneRules`.

    Declared by an orthography that spells tone with the shape of the
    syllable rather than with a tone letter, so that no grapheme carries
    it. Absent for every orthography whose graphemes already do."""

    tone_inventory: Optional[Dict[str, str]] = None
    """Optional tone inventory: IPA tone mark → label
    (e.g. ``{"˥": "high", "˧˥": "rising"}``)."""

    tone_marks_syllable_final: bool = False
    """Whether tone marks dock at the end of their syllable.

    Set it when the orthography writes tone as a diacritic on the nucleus
    letter: the grapheme table then yields the mark inside the rime
    (⟨ōng⟩ → ``o³³ŋ``) where IPA writes it after the rime (``oŋ³³``).
    See :func:`~orthography2ipa.tone.dock_tone_marks`. Orthographies that
    spell tone in the slot it is transcribed in leave it off."""

    sources: Tuple["LinguisticSource", ...] = field(default_factory=tuple)
    """Bibliographic references supporting the phonological decisions in this spec."""

    wikipedia: Tuple[str, ...] = ()
    """Wikipedia article URLs for this language or dialect.

    Multiple URLs are encouraged — link articles in different languages or
    covering distinct aspects (phonology, history, dialectology) to give a
    complete cross-reference picture.  Order: English article first, then
    by relevance."""

    urls: Tuple[str, ...] = ()
    """Other reference URLs — Glottolog, Ethnologue, dialect articles.
    Wikipedia articles belong in :attr:`wikipedia`; the official spelling norm
    belongs in :attr:`orthography_standard`."""

    orthography_standard: Optional["OrthographyStandard"] = None
    """The official published orthography, where the language has one.

    ``None`` means either that no official norm exists (many varieties and all
    reconstructions) or that this spec follows its parent's — a dialect that
    spells by its standard language's norm simply omits the field, since a
    standard is a property of the language, not of every dialect of it."""

    location: Optional["Location"] = None
    """Where the language is (or was) spoken — a representative point.

    ``None`` when unknown, or when a point would be actively misleading."""

    timespan: Optional["TimeSpan"] = None
    """Attestation period.  ``None`` if unknown.

    For living languages, set ``end_year=None``.  For historical/extinct
    languages, set both ``start_year`` and ``end_year``.  Enables
    :func:`~orthography2ipa.distance.temporal_distance` and
    ancestor weight decay in
    :func:`~orthography2ipa.distance.ancestry_similarity`."""

    valid_ceiling: Optional[Dict[str, "ValidCeiling"]] = None
    """Measured PER floors, keyed by the gold **dataset** each was folded
    against — ``{"wikipron": ValidCeiling(...)}``.  A fold is defined
    relative to one gold's notation conventions (how it marks tone, length,
    etc.), so the measurement is scoped to a (language, dataset) pair, never
    to the language alone: a ceiling measured on one gold does not carry
    over to another gold of the same language, which may use different
    conventions and has not been folded (issue #1350).  A language may
    legitimately carry several entries, one per gold it has been measured
    against.  ``None``, or a dataset absent from the mapping, means no such
    measurement has been executed for that row yet — the honest default: an
    absent ceiling is a "not measured", never a "measured as zero"."""

    audit: Optional[Dict[str, "AuditRecord"]] = None
    """Machine-readable audit conclusions, keyed by the gold **dataset** each
    was reached against — ``{"wikipron": AuditRecord(...)}``, mirroring how
    :attr:`valid_ceiling` is keyed.  This is the record issue #1369 asks for:
    without it, a row that was fully audited with a firm "nothing to fix"
    conclusion leaves no trace a machine can find, and gets re-audited from
    scratch by a later wave.  A ``valid_ceiling`` entry proves a NUMBER; an
    ``audit`` entry records a VERDICT — the two commonly travel together (an
    ``input_limited`` conclusion usually cites the ``ValidCeiling`` that
    measured it) but an audit can conclude without ever producing a ceiling
    (``mislabeled_gold``, ``sample_too_small``, ``logographic``, ...).
    ``None``, or a dataset absent from the mapping, means this row has not
    been through a recorded audit — never assume an absent entry means
    "known-good"."""

    stress: Optional["StressRules"] = None
    """Declarative primary-stress placement rules.  ``None`` when the
    language has no (encoded) predictable stress system.

    Not inherited through ancestry — each spec declares its own block;
    consumed by :func:`orthography2ipa.stress.detect_stress`."""

    grapheme_weights: Optional[GraphemeWeights] = None
    """Optional per-candidate weights for :attr:`graphemes`.

    Sparse map: an entry exists only for graphemes whose spec JSON used
    the weighted-object form ``{"ipa": [...], "weights": [...]}``. Each
    value is aligned index-for-index with that grapheme's IPA list and
    represents candidate frequency (from cited corpora). When a grapheme
    has no entry here the beam uses uniform-descending *rank* cost, which
    is byte-identical to the behaviour that predates weights.

    Not inherited through ancestry — see :data:`FIELD_INHERITANCE` /
    :class:`InheritanceMode.NOT_INHERITED`. The beam turns a weight into
    a ``-log(p)`` cost via :func:`orthography2ipa.weights.candidate_base_costs`."""

    clade: bool = False
    """True for a classification-only node (``Romance``, ``West Germanic``).

    A clade carries no phonology — empty ``graphemes`` / ``allophones`` — and
    is never a data-inheritance source: the loader walks *through* clade nodes
    when it looks for the nearest data-bearing ancestor. Clades exist purely
    as steps in the ancestry chain, which is where :attr:`family_path` (and
    therefore :attr:`family`) is read from.

    A reconstructed PROTO-LANGUAGE (Proto-Bantu, Hispanic Vulgar Latin) is
    *not* a clade: it is a language, it carries graphemes, and it legitimately
    acts as a data ancestor."""

    family_path: Tuple[str, ...] = ()
    """Derived classification path — the names of the clade nodes on this
    spec's ancestry chain, broadest first (``("Indo-European", "Italic",
    "Romance", "Ibero-Romance")``). Computed by the loader by walking
    ``parent``; never hand-written in JSON."""

    word_exceptions: Optional[Dict[str, str]] = None
    """Whole-word IPA overrides for a closed set of irregular words that
    the rule system (flat graphemes / positional_graphemes) cannot
    express cleanly — e.g. monosyllabic function words whose sole vowel
    is a positionally-conditioned e caduc (French ``le`` → ``lə``) that
    would otherwise be silenced by a ``word_final`` rule tuned for
    polysyllables. Keys are lowercase orthographic word forms; matched
    case-insensitively before positional-beam search. Not inherited
    through ancestry — each spec declares its own block."""

    grammatical_endings: Optional[Dict[str, EndingValue]] = None
    """Word-ending → IPA, for **suffix morphology**: an orthographic
    ending whose realisation belongs to the grammatical ending rather
    than to the letter sequence that spells it.

    Three phenomena this exists for:

    * **French mute ⟨-er⟩/⟨-ez⟩.** The infinitive and agent-noun ⟨-er⟩ is
      [e] (``parler``, ``boulanger``) and the 2pl ⟨-ez⟩ is [e]
      (``mangez``, ``nez``, ``chez``) — final-consonant elision in the
      grammatical ending (Fouché 1959; Tranel 1987 §3). The same letters
      inside a word (``personne``, ``version``, ``terre``) are ordinary
      graphemes and are untouched; the closed set of nouns that keep
      /ɛʁ/ (``mer``, ``hiver``) lives in :attr:`word_exceptions`.
    * **English suffix palatalization.** ⟨-tion⟩ → /ʃən/, ⟨-cious⟩ →
      /ʃəs/, ⟨-tial⟩ → /ʃəl/ — palatalization of the stem-final coronal
      before the ``-ion`` suffix (Chomsky & Halle 1968 §4 *The Sound
      Pattern of English*; surface values per Wells 2008 LPD).
    * **Morphologically ambiguous ending realisations, exposed for
      downstream rescoring.** The reference case is French verbal
      ⟨-ent⟩: the 3PL inflection is mute (*ils parlent* [paʁl]) while
      the noun/adjective ⟨-ent⟩ is [ɑ̃] (*vent*, *cent*, *moment*)
      (Fouché 1959, *Traité de prononciation française*; Tranel 1987 §3;
      Divay & Vitale 1997 for the same ending as the standard worked
      example of a G2P rule that needs part of speech). The two readings
      are told apart by part of speech and by nothing orthographic.

      **o2i does not resolve it, and does not accept a POS tag as an
      input** (owner ruling; ``AGENTS.md`` §4 and §6). Part of speech
      belongs to the downstream rescorer. What this layer owes instead
      is that the unchosen reading still EXISTS in the lattice, because
      a ranking error is downstream-fixable and a coverage hole is not.
      Before this field accepted candidate lists, [paʁl] was absent from
      ``word_candidates("parlent")`` at every *k* and every beam width —
      no rescorer, however good, could recover it.

      An ambiguous ending is declared as an **ordered candidate list** —
      the discipline :attr:`graphemes` and :attr:`positional_graphemes`
      already follow, and of which a single-valued ending was the
      outlier::

          "grammatical_endings": {"ent": [null, ""], "ment": [null]}

      Element 0 is the rank-1 realisation; ``null`` there means "rank 1
      is whatever the grapheme tables already produce". That is the
      shape French uses, because ⟨-ent⟩'s nasal reading is ALREADY what
      nasal ⟨en⟩ + silent ⟨t⟩ yields, so deferring keeps every current
      1-best AND every current candidate ordering byte-identical while
      the ending contributes only the missing mute reading. Elements
      1..n are lower-ranked licit readings, costed by rank exactly as an
      ordered grapheme list is (:mod:`orthography2ipa.weights`), and
      they reach :meth:`~orthography2ipa.g2p.G2P.word_candidates`,
      oracle@k and any ``RescorerPlugin``. A one-element list of a
      string is exactly equivalent to that string, and ``[null]``
      declares an ending that is NOT ambiguous — its only effect is
      longest-match shielding, which is how French ⟨-ment⟩ keeps the
      adverb class off ⟨-ent⟩.

      Ordering the list is itself a claim. For ⟨-ent⟩ the
      frequency-honest order (nasal first) is the type-count-dishonest
      one — 3873 gold-mute types against 287 nasal — and the nasal
      reading keeps rank 1 because this library feeds TTS, where type
      counts do not price a mispronounced *vent*. Oracle@k rises; 1-best
      does not move, by construction. That asymmetry is the intended
      shape and must not be read as a win on a 1-best number.

    Keys are lowercase orthographic endings, matched only at the word's
    *effective* end — the last grapheme tokens, or the last tokens before
    a transparent grammatical suffix the spec silences (French plural
    ⟨-s⟩/⟨-x⟩), which is
    :func:`~orthography2ipa.positional.effective_word_end`'s question.
    Longest match wins, so ⟨-stion⟩ overrides ⟨-tion⟩. A match replaces
    the emitted IPA of those trailing tokens only; tokenization of the
    word's interior is unchanged, which is what separates this from
    spelling a morpheme as a grapheme key (forbidden — see AGENTS.md).

    Precedence: :attr:`word_exceptions` **>** ``grammatical_endings``
    **>** :attr:`graphemes` / :attr:`positional_graphemes`."""

    def __post_init__(self) -> None:
        # Normalise None to empty dict
        if self.positional_graphemes is None:
            object.__setattr__(self, "positional_graphemes", {})
        if self.graphemes is None:
            object.__setattr__(self, "graphemes", {})
        if self.allophones is None:
            object.__setattr__(self, "allophones", {})
        if self.grapheme_weights is None:
            object.__setattr__(self, "grapheme_weights", {})

        # filter values explicitly nulled during inheritance
        for graph in set(self.graphemes.keys()):
            if self.graphemes[graph] is None:
                self.graphemes.pop(graph)
        for graph in set(self.positional_graphemes.keys()):
            if self.positional_graphemes[graph] is None:
                self.positional_graphemes.pop(graph)
        for graph in set(self.allophones.keys()):
            if self.allophones[graph] is None:
                self.allophones.pop(graph)

        # Derive a baseline identity allophone map when none is provided.
        # Every phoneme a grapheme can produce is, at minimum, its own
        # surface realisation; this keeps the allophone map well-defined
        # for specs that only declare graphemes.
        if not self.allophones and self.graphemes:
            derived: AllophoneMap = {}
            for ipa_candidates in self.graphemes.values():
                if not ipa_candidates:
                    continue
                for phoneme in ipa_candidates:
                    if phoneme and phoneme not in derived:
                        derived[phoneme] = [phoneme]
            object.__setattr__(self, "allophones", derived)

        # Normalise list to str
        if isinstance(self.notes, list):
            object.__setattr__(self, "notes", "\n".join(self.notes))

        # Normalise str to enums for new fields
        if isinstance(self.quality, str):
            object.__setattr__(self, "quality", QualityTier(self.quality))
        if isinstance(self.script_type, str):
            object.__setattr__(self, "script_type", ScriptType(self.script_type))

        # Normalize positional_graphemes to use Enum
        for grapheme, pos_map in self.positional_graphemes.items():
            for pos in set(pos_map.keys()):
                if not isinstance(pos, GraphemePosition):
                    new_pos = GraphemePosition(pos)
                    self.positional_graphemes[grapheme][new_pos] = self.positional_graphemes[grapheme].pop(pos)

        # ensure main parent is set
        if not self.ancestors and self.parent:
            object.__setattr__(self, "ancestors", [Ancestor(code=self.parent, role=AncestorRole.PARENT, weight=1.0,
                                                            notes="primary parent")])
        # if "parent" is not set, check if it is defined in "ancestors"
        #  this is technically incomplete json, but handle it
        elif not self.parent and self.ancestors:
            for a in self.ancestors:
                if a.role == AncestorRole.PARENT:
                    object.__setattr__(self, "parent", a.code)
                    break

        # Deep-freeze every field. All construction-time mutation above is now
        # done; from here the spec is genuinely immutable, so registry.get()
        # can safely hand out the shared cached instance (see FrozenDict).
        for _f in fields(self):
            object.__setattr__(self, _f.name, _deep_freeze(getattr(self, _f.name)))

    # ─── Positional grapheme resolution ─────────────────────────────
    def resolve_grapheme(
            self,
            grapheme: str,
            position: Optional[GraphemePosition] = None,
    ) -> List[str]:
        """Resolve a grapheme to its IPA candidates for a given position.

        Lookup order:
        1. ``positional_graphemes[grapheme][position]`` — exact match
        2. ``positional_graphemes[grapheme][DEFAULT]`` — positional default
        3. ``graphemes[grapheme]`` — base mapping fallback

        Parameters
        ----------
        grapheme : str
            The orthographic grapheme key.
        position : GraphemePosition
            The phonological position to resolve for.

        Returns
        -------
        List[str]
            IPA candidates, ordered from most to least common.

        Raises
        ------
        KeyError
            If the grapheme is not found in any mapping.
        """
        # Check positional overrides first
        if position is not None:
            if self.positional_graphemes and grapheme in self.positional_graphemes:
                pos_map = self.positional_graphemes[grapheme]
                if position in pos_map:
                    return pos_map[position]

        # Fallback to base graphemes
        if grapheme in self.graphemes:
            return self.graphemes[grapheme]

        raise KeyError(
            f"Grapheme {grapheme!r} not found in {self.code} mappings"
        )

    def has_positional_data(self) -> bool:
        """Return True if this spec has any positional grapheme overrides."""
        return bool(self.positional_graphemes)

    def positional_grapheme_keys(self) -> FrozenSet[str]:
        """Return the set of graphemes that have positional overrides."""
        if not self.positional_graphemes:
            return frozenset()
        return frozenset(self.positional_graphemes.keys())

    def positions_for_grapheme(self, grapheme: str) -> Tuple[GraphemePosition, ...]:
        """Return the positions defined for a grapheme in positional data.

        Returns empty tuple if the grapheme has no positional overrides.
        """
        if not self.positional_graphemes or grapheme not in self.positional_graphemes:
            return ()
        return tuple(self.positional_graphemes[grapheme].keys())

    # ─── Ancestry accessors ─────────────────────────────────────────

    def get_ancestors(self, role: Optional[AncestorRole] = None) -> Tuple[Ancestor, ...]:
        """Return ancestors, optionally filtered by role.
        Synthesises from parent field if ancestors tuple is empty."""
        anc = self.ancestors
        if not anc and self.parent:
            anc = (Ancestor(self.parent, AncestorRole.PARENT, 1.0),)
        if role is not None:
            anc = tuple(a for a in anc if a.role == role)
        return anc

    @property
    def primary_parent(self) -> Optional[str]:
        """The primary parent code."""
        if self.parent:
            return self.parent
        parents = self.get_ancestors(AncestorRole.PARENT)
        return parents[0].code if parents else None

    @property
    def substrate_codes(self) -> Tuple[str, ...]:
        return tuple(a.code for a in self.get_ancestors(AncestorRole.SUBSTRATE))

    @property
    def superstrate_codes(self) -> Tuple[str, ...]:
        return tuple(a.code for a in self.get_ancestors(AncestorRole.SUPERSTRATE))

    @property
    def contact_codes(self) -> Tuple[str, ...]:
        """All non-parent ancestor codes."""
        return tuple(
            a.code for a in self.get_ancestors()
            if a.role != AncestorRole.PARENT
        )
