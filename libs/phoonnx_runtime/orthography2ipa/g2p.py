"""g2p — Top-level grapheme→IPA engine.

One obvious call to transcribe text in any covered language::

    >>> import orthography2ipa
    >>> orthography2ipa.transcribe("olá mundo", "pt")
    'oˈla ˈmundo'

The :class:`G2P` engine composes the package's pieces into a
data-driven pipeline:

1. **normalize** — a caller-supplied callable (diacritization, number
   expansion); identity by default.
2. **word split** — :class:`~orthography2ipa.phonetok.PhonetokTokenizer`
   token stream grouped at whitespace/punctuation; punctuation marks
   pausal positions.
3. **per-word search** — greedy (``beam_width=1``) or beam expansion of
   IPA candidates. Beaming per word avoids the combinatorial blow-up of
   whole-sentence beams.
4. **stress** — when the spec declares
   :class:`~orthography2ipa.types.StressRules`, the stressed syllable is
   detected (per-language syllabifier plugins are honoured) and marked.
5. **sandhi** — the spec's cross-word rules via
   :class:`~orthography2ipa.sandhi.SandhiEngine`.
6. **dialect transform** — :func:`~orthography2ipa.transforms.apply_transform`
   profile, applied last.

The engine is intentionally self-contained: it never loads external
G2P implementations. Downstream engines (arbtok for Arabic, tugaphone
for Portuguese) *consume* this library — its spec data, tokenizer,
stress rules and base types — and own their richer pipelines.
"""
from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Optional, Set, Tuple

from orthography2ipa.exceptions import UnmappedScriptError
from orthography2ipa.features import (
    GraphemeFeatures,
    WordFeatures,
    build_word_features,
)
from orthography2ipa.inventory import phoneme_inventory
from orthography2ipa.inventory import tokenize as inventory_tokenize
from orthography2ipa.lexicon import get_lexicon
from orthography2ipa.markup import MarkupError, parse_markup
from orthography2ipa.phonetok import (
    PAUSE_PUNCTUATION,
    Candidate,
    IPAPath,
    PhonetokTokenizer,
    SegmentSlot,
    Token,
    TokenKind,
    constrain_nasal_carriers,
    flat_contexts,
    lattice_confidence,
    lower_str,
    slot_confidence,
)
from orthography2ipa.phonetok import _VIRAMA_COMBINING_CLASS
from orthography2ipa.vowels import is_ipa_vowel
from orthography2ipa.allophony import compile_allophone_rescorer
from orthography2ipa.positional import (match_grammatical_ending,
                                        merge_nucleusless_final_syllable,
                                        resolve_branches)
from orthography2ipa.rescorer import (
    LatticeRescorer, RescorerArg, apply_rescorers, normalize_rescorers,
)
from orthography2ipa.registry import get, get_declared_plugins, resolve
from orthography2ipa.weights import candidate_base_costs
from orthography2ipa.sandhi import SandhiEngine
from orthography2ipa.sentence import (
    Position,
    SentenceLattice,
    SentenceRescorer,
    SentenceRescorerArg,
    WordSlot,
    apply_sentence_rescorers,
    normalize_sentence_rescorers,
    span_position,
)
from orthography2ipa.stress import (
    _syllables_for, apply_iambic_length, apply_stress_mark, cliticless_keys,
    detect_stress, detect_stress_by_weight, secondary_stress_positions,
    syllabify, syllabify_ipa,
)
from orthography2ipa.tone import assign_computed_tones, dock_tone_marks
from orthography2ipa.transforms import apply_transform
from orthography2ipa.types import GraphemePosition, LanguageSpec

__all__ = [
    "G2P",
    "transcribe",
    "WordTranscription",
    "TranscriptionResult",
    "ConfidenceBreakdown",
    "WordFeatures",
    "GraphemeFeatures",
    "UnmappedScriptError",
    "MarkupError",
]

_log = logging.getLogger(__name__)

#: Pause marks across every writing system — see
#: :data:`orthography2ipa.phonetok.PAUSE_PUNCTUATION` for the named list
#: and why an ASCII-only set silently exempted every non-Latin script.
_PAUSE_PUNCTUATION = frozenset(PAUSE_PUNCTUATION)

#: Sentinel ``stressed_syll_idx`` for a prosodic clitic (a word listed in
#: ``stress.cliticless_words``). It leans on its host and bears no lexical
#: stress, so no syllable is "the stressed one". A negative index never equals
#: a real 0-based syllable index, so ``RescoreContext.is_stressed`` reads
#: ``False`` (not ``None``) for every syllable: stress-gated allophone rules
#: (e.g. north-western tonic-mid diphthongisation) are withheld, while
#: unstressed-gated reduction rules still apply. The stress mark itself is
#: suppressed separately in ``_transcribe_word`` (Vigário 2003, *The Prosodic
#: Word in European Portuguese*, on clitics as non-prosodic-words).
_CLITIC_NO_STRESS = -1

#: Vowels never collapse — ⟨ee⟩/⟨oo⟩ are real long vowels, not doubled letters.
#: Length and stress marks are not segments, so a run is identical across them.
_VOWEL_IPA = set("aeiouɑɐɒæɓəɘɛɜɞɤɪɨɯɵøœʊʉʌʏyɶ")


#: Positions whose value depends on syllable aperture. A spec that keys on
#: none of them never needs a syllabification for their sake.
_APERTURE_POSITIONS = frozenset({
    GraphemePosition.OPEN_SYLLABLE,
    GraphemePosition.CLOSED_SYLLABLE,
    GraphemePosition.NUCLEUS_STRESSED_OPEN,
    GraphemePosition.NUCLEUS_STRESSED_CLOSED,
    GraphemePosition.NUCLEUS_UNSTRESSED_OPEN,
    GraphemePosition.NUCLEUS_UNSTRESSED_CLOSED,
})


class _ApertureView:
    """The syllable list APERTURE reads, and how to index it.

    Aperture and stress want two different lists. Stress needs the
    syllabifier's own output. Aperture needs it with any nucleus-less
    final syllable folded away (French mute ⟨e⟩: *jeu·ne* is one closed
    syllable), which shifts the last index and changes which syllable is
    word-final. This holds the merged list and the index remapping in one
    place so the two beams cannot drift apart.

    ``enabled`` is the spec's ``_uses_aperture``: when the spec declares
    no aperture key nothing is merged, ``syllable()`` answers ``None``
    ("no aperture context") and ``is_final()`` falls back to plain
    last-index arithmetic, exactly as before syllable merging existed.
    """

    __slots__ = ("syllables", "_merged", "_enabled")

    def __init__(self, syllables: List[str], spec, *, enabled: bool):
        self._enabled = enabled
        self.syllables = (merge_nucleusless_final_syllable(syllables, spec)
                          if enabled else syllables)
        self._merged = len(self.syllables) < len(syllables)

    def _index(self, idx: Optional[int]) -> Optional[int]:
        """*idx*, a syllable index of the RAW list, remapped onto this one.

        :meth:`G2P._map_tokens_to_syllables` may leave a token unplaced
        (``None``), which stays unplaced here.
        """
        if idx is None:
            return None
        if self._merged:
            idx = min(idx, len(self.syllables) - 1)
        if not (0 <= idx < len(self.syllables)):
            return None
        return idx

    def syllable(self, idx: Optional[int]) -> Optional[str]:
        """The syllable string aperture should judge, or ``None``."""
        if not self._enabled:
            return None
        i = self._index(idx)
        return None if i is None else self.syllables[i]

    def is_final(self, idx: Optional[int]) -> Optional[bool]:
        """Does *idx*'s syllable end the word IN THIS list?

        Word-final is the one place a silent tail comes off, so this must
        be answered after the merge, never by comparing raw indices.
        """
        i = self._index(idx)
        return None if i is None else i == len(self.syllables) - 1


def _collapse_geminates(ipa: str) -> str:
    """Collapse a run of the same consonant to one — ``sʌmmə`` → ``sʌmə``.

    For a language whose orthographic doubling is not gemination (``spec.
    collapse_geminates``). Only identical adjacent CONSONANT segments merge; a
    doubled vowel letter is a long vowel and is left alone, and a length or
    stress mark riding between two identical consonants does not block the
    merge (there is none to ride in these orthographies, but the guard is cheap).
    """
    out: List[str] = []
    for ch in ipa:
        if (out and ch == out[-1] and ch not in _VOWEL_IPA
                and ch not in "ːˑ" and not ch.isspace()):
            continue
        out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class WordTranscription:
    """One word of a transcription, with its alternatives."""

    word: str
    """Orthographic surface form (as it appeared after normalization)."""

    ipa: str
    """Chosen IPA transcription."""

    candidates: Tuple[IPAPath, ...] = ()
    """Beam alternatives, best first. Empty for greedy search."""

    unmapped: Tuple[str, ...] = ()
    """Characters in :attr:`word` with no grapheme mapping in the spec's
    table (i.e. the tokenizer emitted an ``UNKNOWN`` token for them).
    Empty when every character mapped, including for words that are
    genuinely silent (pure punctuation) — those never reach this stage
    since punctuation is stripped during word splitting."""

    coverage: float = 1.0
    """Fraction of :attr:`word`'s characters that mapped to a grapheme,
    in ``[0.0, 1.0]``. ``1.0`` when :attr:`unmapped` is empty."""

    confidence: float = 1.0
    """Per-word confidence that :attr:`ipa` is the right pronunciation, in
    ``[0.0, 1.0]`` — a pure, deterministic read off the pronunciation
    lattice (Workstream B5). It is the ``[0, 1]``-normalised weakest-link
    of three lattice signals: the top-1 vs top-2 ``cost`` **margin** per
    slot (small margin = ambiguous), the **rarity** of each slot's winning
    candidate (a high-cost winner is a rare mapping), and this word's
    :attr:`coverage` (any unmapped grapheme sharply lowers it). An
    unambiguous, fully-mapped word scores near ``1.0``; a known-ambiguous
    word (e.g. English ⟨th⟩) scores clearly lower; a word with an OOV
    character scores low. It exists so a downstream specialized phonemizer
    can spend its expensive lexicon/rules only where the base engine is
    unsure and trust the fallback elsewhere. See :meth:`G2P.word_confidence`
    and ``docs/lattice.md`` for the exact formula. ``1.0`` is the neutral
    default for a word built without the lattice (e.g. a plain
    :class:`WordTranscription` constructed by a caller)."""


@dataclass(frozen=True)
class ConfidenceBreakdown:
    """Richer, per-signal view behind :attr:`WordTranscription.confidence`.

    Returned by :meth:`G2P.confidence_breakdown`. All fields are in
    ``[0.0, 1.0]`` and derived purely from the lattice; :attr:`value` is the
    single number surfaced on :class:`WordTranscription`."""

    value: float
    """The headline confidence: :attr:`lattice` × :attr:`coverage`."""

    lattice: float
    """Weakest-link (minimum) per-slot confidence, before folding coverage."""

    per_slot: Tuple[float, ...] = ()
    """Each grapheme slot's confidence, in surface order."""

    coverage: float = 1.0
    """The word's grapheme coverage (OOV signal); < 1 when characters were
    unmapped."""

    unmapped: Tuple[str, ...] = ()
    """The unmapped characters folded into :attr:`coverage`, if any."""


@dataclass(frozen=True)
class TranscriptionResult:
    """Detailed result of :meth:`G2P.transcribe_detailed`."""

    ipa: str
    """Full transcription — word IPAs joined with spaces."""

    words: Tuple[WordTranscription, ...] = ()
    """Per-word breakdown, in input order."""

    lang: str = ""
    """The resolved canonical language code used."""


@dataclass(frozen=True)
class _Word:
    """Internal: a word occurrence in the input."""

    surface: str
    pausal: bool = False  # followed by pause punctuation or end of text
    sentence_initial: bool = False
    sentence_final: bool = False
    #: IPA the caller forced with ``<phoneme ph="…">``, bypassing the rules.
    forced_ipa: Optional[str] = None



def _as_names(plugins: dict) -> dict:
    """Normalise a caller's ``{stage: name}`` / ``{stage: [names]}`` to tuples."""
    return {
        stage: ((names,) if isinstance(names, str) else tuple(names))
        for stage, names in plugins.items()
    }


class _StagePlugins:
    """The plugins this engine runs, resolved once, per stage.

    Resolution is lazy per stage and cached: a spec that names nothing pays
    nothing, and a spec that names something missing fails the first time that
    stage runs — loudly, with the name it wanted and the names it found.
    """

    def __init__(self, spec, declared: dict) -> None:
        self._spec = spec
        self._declared = declared
        self._cache: dict = {}

    def get(self, stage: str) -> list:
        if stage not in self._cache:
            # The caller's choice overrides the spec's, so resolve against the
            # merged view rather than the spec's own block.
            merged = replace(self._spec, plugins=self._declared)
            self._cache[stage] = get_declared_plugins(stage, merged)
        return self._cache[stage]


class G2P:
    """Grapheme→IPA engine for one language.

    Parameters
    ----------
    lang : str
        Language code; resolved like :func:`orthography2ipa.get` (bare
        tags, ISO 639-3 aliases and nearest-match all work).
    spec : Optional[LanguageSpec]
        Run on this spec instead of the registry's. For a caller whose spec
        is a variation on a shipped one — a ``dataclasses.replace`` copy
        that teaches the stress rules one more written accent, say — this is
        the way to build the engine on it, because everything the engine
        derives from a spec (tokenizer, sandhi engine, allophone rescorer)
        is compiled during construction and reading it from an attribute
        afterwards is too late. The engine never writes to the spec, so the
        registry's shared object is unaffected either way; *lang* is still
        resolved, and still names the language the result is reported under.
    expand_allophones : bool
        Enumerate surface variants: branch the beam over every allophone of
        each phoneme from ``spec.allophones`` (flat ``+0.5`` cost each). This
        *inflates* the search space with every variant; it does not pick the
        contextually-correct one. Use it to see all surface possibilities.
        Independent of :paramref:`apply_allophony` (the realisation path).
    apply_allophony : bool
        Apply the spec's declarative ``allophone_rules`` — the post-lexical
        ``phoneme → surface`` realisation pass (Workstream B8) — as a
        rescorer after phoneme selection and before stress/sandhi. Default
        ``True``, but a **no-op for every spec that declares no**
        ``allophone_rules`` (i.e. all shipped specs bar the pilots), so the
        default engine path stays byte-identical. Set ``False`` to force
        broad/phonemic output even for a spec that declares rules. See
        :mod:`orthography2ipa.allophony`.
    dialect_profile : Optional[str]
        ``DIALECT_PROFILES`` key applied to the final IPA
        (see :func:`orthography2ipa.apply_transform`).
    apply_sandhi : bool
        Apply the spec's cross-word sandhi rules (default).
    apply_stress : bool
        Insert stress marks when the spec declares stress rules
        (default).
    normalizer : Optional[Callable[[str], str]]
        Pre-G2P text preparation (diacritization, number expansion);
        identity when omitted.
    on_unmapped : str
        How to react when a word contains characters absent from the
        spec's grapheme table (e.g. feeding Hanzi to a pinyin-only spec,
        or precomposed Hangul to a compatibility-jamo spec). One of:

        - ``"ignore"`` (default): no behavior change — the word's
          uncovered characters silently contribute nothing to ``ipa``,
          exactly as before this option existed. Inspect
          :attr:`WordTranscription.unmapped` /
          :attr:`WordTranscription.coverage` via
          :meth:`transcribe_detailed` to detect this after the fact.
        - ``"log"``: same output as ``"ignore"``, plus a
          ``logging.warning`` emitted once per distinct ``(lang, word)``
          pair.
        - ``"raise"``: raises
          :class:`~orthography2ipa.exceptions.UnmappedScriptError`
          instead of returning a result for that word.
    """

    def __init__(
        self,
        lang: str,
        *,
        spec: Optional[LanguageSpec] = None,
        expand_allophones: bool = False,
        dialect_profile: Optional[str] = None,
        apply_sandhi: bool = True,
        apply_stress: bool = True,
        apply_allophony: bool = True,
        normalizer: Optional[Callable[[str], str]] = None,
        plugins: Optional[dict] = None,
        on_unmapped: str = "ignore",
        rescorer: RescorerArg = None,
        sentence_rescorer: SentenceRescorerArg = None,
        allow_undeclared_phonemes: bool = False,
        expose_ambiguous_endings: bool = True,
    ) -> None:
        self.allow_undeclared_phonemes = allow_undeclared_phonemes
        #: Whether a list-valued ``grammatical_endings`` entry contributes
        #: its lower-ranked readings to the beam (see
        #: :attr:`~orthography2ipa.types.LanguageSpec.grammatical_endings`).
        #: ON by default, because exposing the reading this engine cannot
        #: choose is the whole point of declaring the ending ambiguous.
        #:
        #: The one caller that turns it OFF is the benchmark harness's
        #: scoreboard run. The board defines ``PER - Oracle@k`` as RANKING
        #: error — "the engine produced a better reading and mis-ranked it"
        #: — and a deliberately injected alternative moves that gap by
        #: construction, since adding candidates can only lower an oracle.
        #: Left on, any spec could inflate its own headroom by declaring
        #: more alternatives. So the published oracle columns are measured
        #: on the beam the engine RANKS, and the movement caused by an
        #: injected alternative is reported separately as reachability
        #: (docs/benchmarks.md, "Injected alternatives do not count as
        #: ranking error"). 1-best is unaffected either way: an
        #: alternative can never reach rank 1.
        self.expose_ambiguous_endings = expose_ambiguous_endings
        if on_unmapped not in ("ignore", "log", "raise"):
            raise ValueError(
                "on_unmapped must be 'ignore', 'log' or 'raise', "
                f"got {on_unmapped!r}")
        self.lang: str = resolve(lang)
        self.spec: LanguageSpec = get(self.lang) if spec is None else spec
        # User rescorer(s) first, then — as the post-lexical stage — the
        # allophone rescorer compiled from the spec's ``allophone_rules``.
        # A spec with no rules (every shipped spec bar the pilots) compiles
        # to ``None``, so the chain is exactly the user's rescorer(s) and the
        # default path is byte-identical.
        self.apply_allophony = apply_allophony
        user_rescorers: Tuple[LatticeRescorer, ...] = normalize_rescorers(
            rescorer)
        allophone_rescorer = (
            compile_allophone_rescorer(
                self.spec.allophone_rules,
                self.spec.doubled_letters_geminate)
            if apply_allophony else None
        )
        self._allophone_rescorer = allophone_rescorer
        # The allophone pass may run more than once (bounded), so a rule that
        # only fires on another rule's output can feed off it: each repeat
        # rebuilds the segment context from the previous pass. `allophone_passes`
        # is 1 for every spec that has not opted in, so the tuple holds exactly
        # one copy and behaviour is byte-identical.
        n_passes = max(1, self.spec.allophone_passes)
        self._allophone_chain: Tuple[LatticeRescorer, ...] = (
            (allophone_rescorer,) * n_passes
            if allophone_rescorer is not None else ()
        )

        # Rescorers come from DECLARED plugins only — named by the spec or by the
        # caller. Discovery alone never contributes phonology: a rescorer changes
        # the transcription, and `pip install` must not.
        #
        # The spec's own allophone rules run last and keep the last word: they are
        # declared data a language owner wrote, and a plugin refines that phonology
        # rather than overruling it.
        self._rescorers: Tuple[LatticeRescorer, ...] = (
            user_rescorers + self._allophone_chain
        )
        self._plugin_rescorers_resolved = False
        self.expand_allophones = expand_allophones
        self.dialect_profile = dialect_profile
        self.apply_sandhi = apply_sandhi
        self.apply_stress = apply_stress
        self.normalizer = normalizer

        # Which plugin this engine runs, per stage. The SPEC names the ones that
        # are intrinsic to the language; the CALLER overrides, which is how a
        # downstream engine composes its own pipeline — arbtok does not edit this
        # library's shipped ar.json to say it wants a diacritizer, it passes one.
        #
        # Either way it is a DECLARATION. What is never allowed is for discovery
        # alone to decide: `pip install` must not change a transcription.
        self.plugins = {**(self.spec.plugins or {}), **_as_names(plugins or {})}
        self._stage_plugins = _StagePlugins(self.spec, self.plugins)

        declared_rescorers = tuple(
            r
            for plugin in self._stage_plugins.get("rescore")
            for r in plugin.rescorers(self.lang)
        )
        if declared_rescorers:
            base = tuple(
                r for r in self._rescorers if r is not self._allophone_rescorer
            )
            self._rescorers = base + declared_rescorers + self._allophone_chain

        self.on_unmapped = on_unmapped
        self._warned_unmapped: Set[Tuple[str, str]] = set()
        self._tokenizer = PhonetokTokenizer(self.spec)
        self._sandhi = (
            SandhiEngine(self.spec.sandhi_rules)
            if self.spec.sandhi_rules else None
        )
        # Sentence-scope (cross-word) rescorers are opt-in and caller-supplied
        # only (no spec field): an empty tuple means the sentence seam never
        # runs and transcribe() is byte-identical to before this seam existed.
        self._sentence_rescorers: Tuple[SentenceRescorer, ...] = (
            normalize_sentence_rescorers(sentence_rescorer))
        # Per-engine memo of two pure, spec-only computations that the profiler
        # showed dominate the front-end path: syllabification (the silabificador
        # plugin is not cheap) and the rules-only pronunciation lattice the
        # confidence read rebuilds. Both are deterministic functions of the word
        # and this engine's immutable spec — they never consult the runtime-
        # mutable lexicon — so a fresh engine gets fresh caches and the results
        # are byte-identical to computing them each time. Real speech repeats
        # function words heavily, so the hit rate is high.
        self._syll_cache: Dict[str, List[str]] = {}
        self._lattice_cache: Dict[Tuple[str, int], List[SegmentSlot]] = {}
        #: Does any grapheme in this spec key on syllable APERTURE? If not,
        #: the aperture question is never asked: a stress-less spec skips
        #: syllabification altogether (the most expensive step of the front
        #: end), and a stress-declaring spec still skips the per-nucleus
        #: open/closed computation. The feature costs a spec that does not
        #: declare it nothing, which is what keeps it addable to the
        #: engine without a cross-language latency bill.
        self._uses_aperture: bool = any(
            not _APERTURE_POSITIONS.isdisjoint(entry)
            for entry in (self.spec.positional_graphemes or {}).values()
            if entry)
        #: Which beam the word path takes. The plain tokenizer beam carries no
        #: stress context, so a ``RescoreContext`` built on it has
        #: ``is_stressed is None`` and every ``stress`` allophone rule
        #: declines to fire. A spec that declares such a rule therefore needs
        #: the context-carrying beam just as a spec with positional overrides
        #: does — otherwise the rule is loaded, validated, documented, and
        #: silently dead. ``syllable_position`` rules read grapheme context,
        #: which is present on both beams, so they do not force the switch.
        self._needs_context_beam: bool = (
            self.spec.has_positional_data()
            or any(r.stress for r in self.spec.allophone_rules))
        #: Declared prosodic-clitic keys (see :meth:`_is_cliticless`), computed
        #: once per engine on first use; ``None`` until then.
        self._cliticless_cache: Optional[frozenset] = None
        #: Graphemes this spec declares as stress marks that emit nothing —
        #: a written accent whose only job is to say WHERE the stress is
        #: (the Russian combining acute). Stress detection reads them; every
        #: whole-word key is spelled without them (see :meth:`_unmarked`).
        self._silent_stress_marks: str = "".join(
            ch for ch in (self.spec.stress.marked_vowels if self.spec.stress
                          else ())
            if ch in self.spec.graphemes and not any(self.spec.graphemes[ch]))

    # ─── public API ──────────────────────────────────────────────────

    def _normalize(self, text: str) -> str:
        """What the input IS, canonically, before anything reads it.

        The declared `normalize` plugin runs first — diacritic restoration for an
        abjad, number expansion — and then the caller's own normalizer, which is
        the last word because the caller is closest to the text.
        """
        for plugin in self._stage_plugins.get("normalize"):
            text = plugin.normalize(text, self.lang)
        if self.normalizer is not None:
            text = self.normalizer(text)
        return text

    def transcribe(
        self,
        text: str,
        *,
        search: str = "greedy",
        beam_width: int = 8,
    ) -> str:
        """Transcribe *text* to IPA.

        ``search="greedy"`` takes the best candidate per word
        (equivalent to ``beam_width=1``); ``search="beam"`` runs a
        per-word beam of *beam_width* hypotheses and keeps the best
        path, with alternatives available via
        :meth:`transcribe_detailed`.
        """
        return self.transcribe_detailed(
            text, search=search, beam_width=beam_width).ipa

    def transcribe_detailed(
        self,
        text: str,
        *,
        search: str = "greedy",
        beam_width: int = 8,
    ) -> TranscriptionResult:
        """Transcribe *text*, returning per-word detail."""
        width = self._width(search, beam_width)
        words = self._split_words(text)
        if not words:
            return TranscriptionResult(ipa="", words=(), lang=self.lang)

        transcribed: List[WordTranscription] = [
            self._transcribe_word(w.surface, width, forced_ipa=w.forced_ipa)
            for w in words
        ]

        ipa_words = [wt.ipa for wt in transcribed]
        # Sentence-scope (cross-word) rescorers run first — they see the whole
        # utterance's word lattices, adjacency and phrase/utterance position —
        # then the spec's declarative sandhi pass runs exactly as before. When
        # no sentence rescorer is configured (the default) this branch is
        # skipped entirely, so the pipeline below is byte-identical.
        if self._sentence_rescorers:
            lattice = self._build_sentence_lattice(words, transcribed, width)
            ipa_words = apply_sentence_rescorers(
                lattice, self._sentence_rescorers)
        if self.apply_sandhi and self._sandhi is not None:
            # The pause flags go WITH the words: a sandhi rule applies inside
            # its prosodic domain, and the punctuation the tokenizer already
            # read is where the intonational phrase ends (Nespor & Vogel 1986,
            # *Prosodic Phonology*). Without them every rule crosses a comma.
            ipa_words = self._sandhi.apply(
                ipa_words, pausal=[w.pausal for w in words])

        # Cross-word phonology that needs code rather than a declarative rule: a
        # final /n/ that assimilates to the next onset, a case ending a pause
        # removes. The plugin sees each word's SPELLING as well as its IPA — whether
        # a word ends in a case ending is a fact about the page, and guessing it
        # from the last characters of the IPA confuses an ending with a stem.
        for plugin in self._stage_plugins.get("sandhi"):
            surfaces = [w.surface for w in words]
            # The pause has to be HANDED to the plugin: punctuation is stripped
            # during word splitting, so by now it is gone from the input — and a
            # pause is exactly what removes a case ending.
            pausal = [w.pausal for w in words]
            rewritten = plugin.apply(
                list(ipa_words), surfaces, pausal, self.lang)
            if len(rewritten) != len(ipa_words):
                raise ValueError(
                    f"the sandhi plugin {type(plugin).__name__} returned "
                    f"{len(rewritten)} words for {len(ipa_words)} — it rewrote the "
                    f"sentence, not its sandhi"
                )
            ipa_words = rewritten

        ipa = " ".join(w for w in ipa_words if w)
        if self.dialect_profile:
            # The spelling the transform reads is the words', normalized — which is
            # also the only spelling there is: a forced word contributes the text it
            # wrapped, and the markup itself is not part of the utterance.
            ipa = apply_transform(ipa, self.dialect_profile,
                                  ortho=" ".join(w.surface for w in words))
        # Cross-word stages (sandhi, dialect transforms) can splice
        # combining marks across a word boundary, so re-assert the NFC
        # output contract on the assembled sentence too — see the same
        # normalization in ``_transcribe_word``.
        if ipa:
            ipa = unicodedata.normalize("NFC", ipa)

        final_words = tuple(
            WordTranscription(
                word=wt.word,
                ipa=unicodedata.normalize("NFC", iw) if iw else iw,
                candidates=wt.candidates,
                unmapped=wt.unmapped, coverage=wt.coverage,
                confidence=wt.confidence)
            for wt, iw in zip(transcribed, ipa_words)
        )
        return TranscriptionResult(ipa=ipa, words=final_words,
                                   lang=self.lang)

    def sentence_lattice(
        self,
        text: str,
        *,
        search: str = "greedy",
        beam_width: int = 8,
    ) -> SentenceLattice:
        """The whole utterance as an ordered :class:`~orthography2ipa.sentence.SentenceLattice`.

        Unlike :meth:`transcribe_detailed` (which flattens to strings), this
        exposes every word's per-grapheme lattice
        (:meth:`ipa_lattice`) **in order**, with word boundaries and each
        word's phrase / utterance :class:`~orthography2ipa.sentence.Position`,
        so a downstream cross-word rule can see the entire utterance's ranked
        candidates and positional context — the object a
        :class:`~orthography2ipa.sentence.SentenceRescorer` consumes.

        This is a **read** method: it never applies sentence rescorers or the
        spec's sandhi pass, and never affects :meth:`transcribe`. Its
        :attr:`~orthography2ipa.sentence.SentenceLattice.ipa` is the
        per-word (post-stress, pre-cross-word) reading.
        """
        width = self._width(search, beam_width)
        words = self._split_words(text)
        if not words:
            return SentenceLattice(words=(), lang=self.lang)
        transcribed = [self._transcribe_word(w.surface, width,
                                             forced_ipa=w.forced_ipa)
                       for w in words]
        return self._build_sentence_lattice(words, transcribed, width)

    def _build_sentence_lattice(
        self,
        words: List["_Word"],
        transcribed: List[WordTranscription],
        width: int,
    ) -> SentenceLattice:
        """Assemble a :class:`SentenceLattice` from the split words and their
        per-word transcriptions, attaching each word's lattice and its
        phrase / utterance position."""
        phrase_pos, utt_pos = self._word_positions(words)
        word_slots = tuple(
            WordSlot(
                surface=w.surface,
                ipa=wt.ipa,
                slots=tuple(self.ipa_lattice(w.surface, beam_width=width)),
                index=i,
                phrase_position=phrase_pos[i],
                utterance_position=utt_pos[i],
                pausal=w.pausal,
            )
            for i, (w, wt) in enumerate(zip(words, transcribed))
        )
        return SentenceLattice(words=word_slots, lang=self.lang)

    @staticmethod
    def _word_positions(
        words: List["_Word"],
    ) -> Tuple[List[Position], List[Position]]:
        """Compute each word's (phrase_position, utterance_position).

        Phrases are the punctuation-bounded runs the tokenizer already marks:
        a word with ``pausal=True`` is phrase-final, and the word after it
        opens the next phrase. The utterance span is the whole word list.
        """
        n = len(words)
        # Phrase spans: split after every pausal word.
        phrase: List[Position] = [Position.MEDIAL] * n
        start = 0
        for i, w in enumerate(words):
            if w.pausal or i == n - 1:
                for j in range(start, i + 1):
                    phrase[j] = span_position(j, start, i + 1)
                start = i + 1
        utt = [span_position(i, 0, n) for i in range(n)]
        return phrase, utt

    def transcribe_word(
        self,
        word: str,
        *,
        search: str = "greedy",
        beam_width: int = 8,
    ) -> str:
        """Transcribe a single *word*."""
        ipa = self._transcribe_word(word, self._width(search, beam_width)).ipa
        # Output contract: NFC (see the note in _transcribe_word on why the
        # composition happens here, at the boundary, rather than inline).
        return unicodedata.normalize("NFC", ipa) if ipa else ipa

    def candidates(self, word: str, *, beam_width: int = 8) -> List[IPAPath]:
        """All beam candidates for a single *word*, best first."""
        return self._tokenizer.ipa_beam(
            word, beam_width=beam_width,
            expand_allophones=self.expand_allophones)

    def ipa_lattice(
        self, word: str, *, beam_width: int = 8
    ) -> List[SegmentSlot]:
        """Structured pronunciation lattice for a single *word*.

        Returns one :class:`~orthography2ipa.phonetok.SegmentSlot` per
        GRAPHEME token, in surface order, with ranked ``-log P``
        candidates. Unlike
        :meth:`PhonetokTokenizer.ipa_lattice`, the engine additionally
        supplies **stress/syllable context**, so the stress-conditioned
        nucleus positions fire — the slots reflect the same positional +
        weight scoring the engine uses to pick a pronunciation.

        The lattice is the *pre-lexical* phoneme lattice: it is built
        before stress-mark insertion and cross-word sandhi (which act on
        the whole utterance), and before any word-level override —
        ``word_exceptions`` or the ``grammatical_endings`` tail rewrite.
        Concatenating each slot's top candidate therefore matches the
        engine's chosen pronunciation up to those later stages — it is the
        object a downstream rescorer (B4) or confidence signal (B5) reads.
        """
        keep = 2 ** 31 if beam_width < 0 else beam_width
        cache_key = (word, keep)
        cached = self._lattice_cache.get(cache_key)
        if cached is not None:
            # SegmentSlot is frozen, so sharing the elements is safe; a fresh
            # list guards the cache against a caller that mutates the sequence.
            return list(cached)
        g_tokens = self._tokenizer.grapheme_tokens(word)
        if not g_tokens:
            self._lattice_cache[cache_key] = []
            return []
        contexts = flat_contexts(g_tokens, self.spec.vowel_graphemes)

        stressed_syll_idx: Optional[int] = None
        secondary_syll_idxs: frozenset = frozenset()
        # Syllabification is needed for TWO independent things: the stress
        # positions (which need the spec's stress rules) and the aperture
        # positions (which need only the syllable's own shape). It is
        # therefore computed unconditionally; a spec with no stress rules
        # still gets open/closed syllables, and still gets no
        # nucleus_stressed/unstressed because those stay gated on
        # ``stressed_syll_idx`` below.
        sylls: List[str] = (
            self._syllables_cached(word)
            if self.spec.stress is not None or self._uses_aperture else [])
        if self.spec.stress is not None:
            if len(sylls) > 1:
                stressed_syll_idx = detect_stress(
                    word, self.spec.stress, syllables=sylls)
            else:
                stressed_syll_idx = 0
            if self._is_cliticless(word):
                stressed_syll_idx = _CLITIC_NO_STRESS
            # Prominence LEVEL 2. Empty unless the spec declares
            # ``stress.secondary_stress``; a clitic has no main stress, so
            # nothing below it either (the sentinel is negative and
            # ``secondary_stress_positions`` returns the empty set).
            secondary_syll_idxs = secondary_stress_positions(
                len(sylls), stressed_syll_idx, self.spec.stress)
        syll_for_token = self._map_tokens_to_syllables(g_tokens, sylls)

        aperture = _ApertureView(sylls, self.spec,
                                 enabled=self._uses_aperture)

        allophone_map = (
            self.spec.allophones if self.expand_allophones else None)

        slots: List[SegmentSlot] = []
        for tok_idx, ctx in enumerate(contexts):
            branches = resolve_branches(
                self.spec, ctx,
                weights_for=self._tokenizer.weights_for,
                allophone_map=allophone_map,
                syll_idx=syll_for_token[tok_idx],
                stressed_syll_idx=stressed_syll_idx,
                secondary_syll_idxs=secondary_syll_idxs,
                syllable=aperture.syllable(syll_for_token[tok_idx]),
                syllable_final=aperture.is_final(syll_for_token[tok_idx]))
            tok = g_tokens[tok_idx]
            slots.append(SegmentSlot(
                grapheme=tok.grapheme,
                span=(tok.position, tok.position + tok.length),
                candidates=tuple(
                    Candidate(ipa=ipa, cost=cost) for ipa, cost in branches),
            ))

        if self._rescorers:
            # Re-cost with the engine's stress context, then truncate. A
            # rescorer that empties a slot deletes it from the lattice.
            slots = [
                s for s in apply_rescorers(
                    slots, contexts, self._rescorers,
                    syll_for_token=syll_for_token,
                    stressed_syll_idx=stressed_syll_idx)
                if s.candidates
            ]

        result = [
            SegmentSlot(grapheme=s.grapheme, span=s.span,
                        candidates=s.candidates[:keep])
            for s in slots
            # The lattice contract reserves empty candidates for deletion:
            # a silenced marker grapheme (preposed dependent vowel folded
            # into its consonant) is omitted here exactly as on the
            # rescorer path, keeping `slot.top` total and confidence
            # computed over sounding slots only.
            if s.candidates
        ]
        self._lattice_cache[cache_key] = result
        return list(result)

    def word_confidence(self, word: str, *, beam_width: int = 8) -> float:
        """Per-word confidence for *word*, in ``[0.0, 1.0]`` (Workstream B5).

        A pure, deterministic read off the pronunciation lattice: the
        weakest-link (minimum) per-slot confidence — combining each slot's
        top-1 vs top-2 ``cost`` margin (ambiguity) and its winner's absolute
        ``cost`` (rarity) — multiplied by the word's grapheme ``coverage``
        (OOV signal). ``1.0`` for an unambiguous, fully-mapped word; clearly
        lower for a known-ambiguous word; low when a character is OOV. This
        is the number surfaced as :attr:`WordTranscription.confidence`; a
        downstream engine uses it to decide where to spend effort. See
        :func:`orthography2ipa.phonetok.slot_confidence` and
        ``docs/lattice.md``.
        """
        return self.confidence_breakdown(word, beam_width=beam_width).value

    def confidence_breakdown(
        self, word: str, *, beam_width: int = 8
    ) -> ConfidenceBreakdown:
        """Full :class:`ConfidenceBreakdown` behind :meth:`word_confidence`.

        Exposes the per-slot confidences, the pre-coverage lattice
        confidence, and the coverage/unmapped OOV signal separately, for a
        downstream engine that wants to localise *which* position the base
        engine was unsure about. A lexicon-``word_exceptions`` override is a
        certain answer, so its lattice confidence is ``1.0`` (only coverage
        can lower it).
        """
        override = self._override_for(word)
        unmapped, coverage = self._unmapped_chars(word)
        if override is not None:
            slots: List[SegmentSlot] = []
            per_slot: Tuple[float, ...] = ()
            lattice = 1.0
        else:
            slots = self.ipa_lattice(word, beam_width=beam_width)
            per_slot = tuple(slot_confidence(s) for s in slots)
            lattice = lattice_confidence(slots)
        return ConfidenceBreakdown(
            value=lattice * coverage,
            lattice=lattice,
            per_slot=per_slot,
            coverage=coverage,
            unmapped=unmapped,
        )

    def features(self, text: str) -> List[WordFeatures]:
        """Per-word linguistic **feature view** for downstream ML / CRF G2P.

        A PURE READ over the shared pronunciation lattice and grapheme
        context — it never affects :meth:`transcribe`. Returns one
        :class:`~orthography2ipa.features.WordFeatures` per word (using the
        same normalizer + word split as :meth:`transcribe`), each holding a
        :class:`~orthography2ipa.features.GraphemeFeatures` per grapheme with
        phonological-class predicates, word-local neighbours, the ranked
        ``(ipa, cost)`` candidate lattice, top-1 / margin, and the per-word
        confidence signal (Workstream B5).

        It reuses :meth:`ipa_lattice` (candidates + stress context),
        :meth:`confidence_breakdown` (the confidence value) and
        :func:`~orthography2ipa.phonetok.flat_contexts` (predicates +
        neighbours) — no vowel logic is recomputed. Every record's
        :meth:`~orthography2ipa.features.GraphemeFeatures.as_dict` is a flat,
        JSON-able, CRF-consumable feature dict. See ``docs/features.md`` for
        the CRF-as-rescorer pattern and a worked example.
        """
        out: List[WordFeatures] = []
        for w in self._split_words(text):
            word = w.surface
            slots = self.ipa_lattice(word)
            confidence = self.confidence_breakdown(word).value
            g_tokens = self._tokenizer.grapheme_tokens(word)
            contexts = flat_contexts(g_tokens, self.spec.vowel_graphemes)
            out.append(build_word_features(
                word, slots, contexts, confidence,
                self.spec.code, self.spec.script))
        return out

    # ─── pipeline stages ─────────────────────────────────────────────

    @staticmethod
    def _width(search: str, beam_width: int) -> int:
        if search == "greedy":
            return 1
        if search == "beam":
            return beam_width
        raise ValueError(
            f"search must be 'greedy' or 'beam', got {search!r}")

    def _split_words(self, text: str) -> List[_Word]:
        """Parse the input into words, forced pronunciations included.

        Markup is read *before* normalization, so a ``normalize`` plugin — a
        diacritizer, a number expander — never sees a tag. It is handed the plain
        runs and nothing else, which is the only text it has any business
        rewriting: the caller who wrote ``ph`` has already said what that word is.
        """
        words: List[_Word] = []
        for chunk in parse_markup(text):
            if chunk.is_forced:
                words.append(_Word(surface=chunk.text.strip(),
                                   forced_ipa=self._check_forced(chunk.forced_ipa)))
            else:
                self._group_words(self._normalize(chunk.text), words)
        return self._flag(words)

    def _check_forced(self, ipa: str) -> str:
        """Hold forced IPA to the spec's declared inventory.

        A symbol the spec never declares has no vector in a TTS frontend's
        embedding table — it is built from the declared inventory before training
        — so a word carrying it is mispronounced permanently, and silently. Better
        to say so here, at the call site that asked for it.
        """
        ipa = ipa.strip()
        if self.allow_undeclared_phonemes:
            return ipa
        declared = phoneme_inventory(self.spec)
        outside = [t for t in inventory_tokenize(ipa, self.spec) if t not in declared]
        if outside:
            raise MarkupError(
                f"<phoneme ph={ipa!r}> uses {outside!r}, which the {self.spec.code} "
                f"spec does not declare.\n\n"
                f"A phoneme outside the inventory has no embedding at synthesis time, "
                f"so the word carrying it is mispronounced permanently and silently. "
                f"This is the usual shape of a loanword forced in its donor's "
                f"phonology: English 'meeting' is not [ˈmiːtɪŋ] in Arabic, it is "
                f"nativised, and /ɪ/ and /ŋ/ are not Arabic phonemes.\n\n"
                f"Give the nativised reading, or — if the phonology really does have "
                f"this sound — declare it in the spec, where it can be read, cited "
                f"and diffed."
            )
        return ipa

    def _flag(self, words: List[_Word]) -> List[_Word]:
        """Mark the edges of the utterance. The last word stands before a pause."""
        if not words:
            return []
        return [
            replace(w, pausal=w.pausal or i == len(words) - 1,
                    sentence_initial=i == 0,
                    sentence_final=i == len(words) - 1)
            for i, w in enumerate(words)
        ]

    def _group_words(self, text: str, words: List[_Word]) -> None:
        """Group a plain run's token stream into words, appending to *words*.

        It appends rather than returns because a pause is not confined to the run
        it is written in: punctuation opening a plain run falls *after* whatever
        preceded it, and what preceded it may be a forced word. Grouping each run
        in isolation would drop that pause, and a pause is exactly what strips a
        case ending.
        """
        tokens = self._tokenizer.tokenize(text)
        current: List[str] = []

        def flush():
            if current:
                words.append(_Word(surface="".join(current)))
                current.clear()

        for token in tokens:
            if token.kind in (TokenKind.BOS, TokenKind.EOS):
                continue
            if token.kind == TokenKind.WHITESPACE:
                flush()
            elif token.kind == TokenKind.PUNCTUATION:
                flush()
                if words and any(c in _PAUSE_PUNCTUATION
                                 for c in token.grapheme):
                    # ``replace``, not a fresh ``_Word``: rebuilding it from
                    # the surface alone DROPPED ``forced_ipa``, so a
                    # ``<phoneme>`` forcing standing before punctuation was
                    # silently discarded and the word was re-derived by the
                    # beam.
                    words[-1] = replace(words[-1], pausal=True)
            else:
                # Reconstruct the *surface* span, not just the grapheme key.
                # A token may consume more characters than its grapheme names:
                # an abugida consonant followed by a virama has a 1-character
                # grapheme but a 2-character span. Joining grapheme keys alone
                # would drop the virama from the rebuilt word, and the word is
                # re-tokenised downstream — so the suppressed inherent vowel
                # would silently come back. For every token whose span equals
                # its grapheme (i.e. every non-abugida token) the tail is empty
                # and the rebuilt word is unchanged.
                tail = token.text_span(text)[len(token.grapheme):]
                current.append(token.grapheme + tail)
        flush()

    def _unmarked(self, word: str) -> str:
        """*word* without the silent stress marks the spec declares.

        Whole-word data that supplies SEGMENTS — ``word_exceptions``, the
        sidecar lexicon, ``grammatical_endings`` — is keyed on bare
        orthography, because that is how the language is written. A caller
        who marks the stress is answering a different question (WHERE the
        accent falls), and must not thereby miss the lookup: его́ is его.
        Stress detection has already read the mark by the time any of these
        run, so removing it here loses nothing.

        ``cliticless_words`` is deliberately NOT keyed this way: it answers
        the where-is-the-accent question itself, by suppressing the stress
        entirely, so a stripped mark there would discard the caller's answer
        rather than preserve it (see :meth:`_is_cliticless`).
        """
        if not self._silent_stress_marks:
            return word
        return word.translate({ord(c): None for c in self._silent_stress_marks})

    def _override_for(self, word: str) -> Optional[str]:
        """Whole-word IPA override for *word*, or ``None`` to fall to rules.

        Precedence — inline ``spec.word_exceptions`` > sidecar lexicon
        (caller-registered; see :mod:`orthography2ipa.lexicon`) > ``None``. Both are matched on the same
        language-aware lowercased key, so a lexicon hit rejoins the *identical*
        override pathway an inline exception uses (stress-mark insertion,
        cross-word sandhi and ``confidence == 1.0`` all apply unchanged). The
        lexicon is read lazily on first use per language (see
        :mod:`orthography2ipa.lexicon`); a language with no sidecar gets an
        empty map here, so its behaviour is byte-identical to before E3.
        """
        key = lower_str(self._unmarked(word), self.spec.code)
        exceptions = self.spec.word_exceptions
        if exceptions:
            inline = exceptions.get(key)
            if inline is not None:
                return inline
        lex = get_lexicon(self.lang)
        if lex:
            hit = lex.get(unicodedata.normalize("NFC", key))
            if hit is not None:
                return hit
        return None

    def _syllables_cached(self, word: str) -> List[str]:
        """Syllabify *word* once per engine.

        Syllabification depends only on the word and this engine's fixed
        stress spec, yet the front-end asks for it several times per word
        (stress detection and the lattice each need it) and again for every
        repeat of a function word. The cache collapses all of that to one call;
        a copy is returned so callers that mutate the list in place (stress
        assembly appends onsets) never corrupt the cached value.
        """
        sylls = self._syll_cache.get(word)
        if sylls is None:
            diph = self.spec.stress.diphthongs if self.spec.stress else ()
            sylls = _syllables_for(word, self.lang, diph, spec=self.spec)
            self._syll_cache[word] = sylls
        return list(sylls)

    def _is_cliticless(self, word: str) -> bool:
        """Whether *word* is a declared prosodic clitic that takes no stress.

        Delegates to :func:`orthography2ipa.stress.is_cliticless` so the engine
        and every downstream assembler make the identical decision from one place
        (the keys are cached per engine on first use).
        """
        if self._cliticless_cache is None:
            self._cliticless_cache = cliticless_keys(self.spec)
        if not self._cliticless_cache:
            return False
        # A written stress mark outranks the class. The other whole-word
        # lookups are keyed on bare orthography because they supply SEGMENTS
        # and the mark only answers where the accent falls; this one answers
        # that same question, in the opposite direction, so stripping the mark
        # here would silently discard the caller's answer — во́ is the stressed
        # citation of a form that is unstressed as a clitic, and the retraction
        # spellings за́ городом and на́ пол write the mark on the preposition
        # itself. Matching on the raw word keeps this in step with
        # :func:`orthography2ipa.stress.is_cliticless`, which never strips.
        if any(m in word for m in self._silent_stress_marks):
            return False
        return unicodedata.normalize(
            "NFC", lower_str(word, self.spec.code)) in self._cliticless_cache

    def _transcribe_word(self, word: str, width: int,
                         forced_ipa: Optional[str] = None) -> WordTranscription:
        override = forced_ipa if forced_ipa is not None else self._override_for(word)
        paths: List[IPAPath] = []
        if override is not None:
            ipa = override
        else:
            if self._needs_context_beam:
                paths = self._positional_beam(word, width)
            else:
                paths = self._tokenizer.ipa_beam(
                    word, beam_width=width,
                    expand_allophones=self.expand_allophones,
                    rescorer=self._rescorers or None)
            paths = self._apply_grammatical_ending(word, paths)
            ipa = paths[0].ipa if paths else word
            ipa = self._finalize_word_ipa(
                word, ipa, forced_ipa=forced_ipa,
                path=paths[0] if paths else None)
        if override is not None:
            ipa = self._finalize_word_ipa(word, ipa, forced_ipa=forced_ipa,
                                          collapse_geminates=False)
        # NOTE: *not* NFC-composed here. Cross-word sandhi rules (see
        # transcribe_detailed) still need to run on this per-word IPA, and
        # at least one declared rule (pt-PT's PT_SCHWA_ELISION) matches a
        # nasal vowel by its DECOMPOSED shape (base vowel + combining
        # tilde U+0303) in its right_context regex — composing here first
        # would make that vowel invisible to the rule and silently disable
        # it. The NFC output contract is enforced once, at the true
        # emission boundary, after every cross-word stage has run (see
        # transcribe_detailed and transcribe_word).
        unmapped, coverage = self._unmapped_chars(word)
        if unmapped:
            self._handle_unmapped(word, unmapped)
        # Per-word confidence (B5): a lexicon override is a certain answer
        # (lattice_conf = 1.0); otherwise read the lattice's weakest-link
        # slot confidence. Coverage folds the OOV signal in either case.
        lattice_conf = (
            1.0 if override is not None
            else lattice_confidence(self.ipa_lattice(word))
        )
        return WordTranscription(
            word=word,
            ipa=ipa,
            candidates=tuple(paths) if width > 1 else (),
            unmapped=unmapped,
            coverage=coverage,
            confidence=lattice_conf * coverage,
        )

    def _finalize_word_ipa(self, word: str, ipa: str, *,
                           forced_ipa: Optional[str] = None,
                           path: Optional[IPAPath] = None,
                           collapse_geminates: bool = True) -> str:
        """Apply the per-path word-final stages to one beam path's *ipa*.

        These are the stages that turn a raw beam path into the string
        :meth:`transcribe_word` emits: geminate collapse and stress
        marking. They are factored out of :meth:`_transcribe_word` so
        that a caller wanting the top-*k* readings (see
        :meth:`word_candidates`) runs the SAME pipeline on every path
        instead of re-implementing it — a second implementation would
        make candidate 1 disagree with :meth:`transcribe_word`.

        Cross-word stages (sandhi, dialect transform) are NOT applied
        here: they act on the whole utterance, not on a word.
        """
        # Computed tone runs first, on the path's own slots: it is the
        # only stage that needs to see which grapheme produced which
        # segment, and every stage after it works on the string.
        if (self.spec.tone_rules is not None and path is not None
                and path.graphemes and ipa == path.ipa):
            ipa = assign_computed_tones(path.graphemes, path.segments,
                                        self.spec.tone_rules,
                                        self.spec.phonemes or ())
        if collapse_geminates and self.spec.collapse_geminates and ipa:
            ipa = _collapse_geminates(ipa)
        # Word-final virama: run AFTER geminate collapse so a doubled
        # letter that closes with a virama (Malayalam ⟨റ്റ⟩ + ് =
        # /tː/ + samvrutokaram) gets the vowel attached to the already-
        # collapsed geminate, not fused into one half of the pair where
        # the gemination allophone rule could no longer see a bare
        # consonant to match. See ``virama_final_vowel`` on LanguageSpec.
        if (self.spec.virama_final_vowel is not None and word and ipa
                and unicodedata.combining(word[-1]) == _VIRAMA_COMBINING_CLASS
                and not is_ipa_vowel(ipa[-1])):
            ipa = ipa + self.spec.virama_final_vowel
        if self.spec.tone_marks_syllable_final and ipa:
            ipa = dock_tone_marks(ipa, self.spec.phonemes or ())
        # A forced reading is not re-stressed: `ph` is the pronunciation, mark and
        # all. A caller who wrote a mark has placed the stress, and one who wrote
        # none has said this word carries none — re-deriving it from the spelling
        # would overrule the very thing being forced.
        if (forced_ipa is None and self.spec.stress is not None and ipa
                and self.spec.stress.iambic_length
                and not self._is_cliticless(word)):
            # Runs BEFORE the stress mark: it lengthens a nucleus by weight,
            # never moves the mark, and a forced reading has already stated
            # its own vowel length (see ``apply_iambic_length``).
            ipa = apply_iambic_length(ipa, self.spec.stress)
        if (forced_ipa is None
                and self.apply_stress and self.spec.stress is not None and ipa
                and not self._is_cliticless(word)):
            if self.spec.stress.quantity_sensitive:
                # Weight is a property of the transcription, not the spelling —
                # a syllable is heavy because its vowel is long or it has a
                # coda. So this system reads the IPA we just produced, and no
                # orthographic syllabification is involved.
                idx = detect_stress_by_weight(ipa, self.spec.stress)
                # Mark the mark against the SAME division the weights were read
                # off. The naive `syllabify` cuts `saːliq` as `sa|ːliq`, which
                # would drop the mark inside the long vowel: `saˈːliq`.
                ipa = apply_stress_mark(
                    ipa, self.spec.stress, idx,
                    ipa_syllables=syllabify_ipa(
                        ipa, self.spec.stress.max_onset),
                )
            else:
                sylls = self._syllables_cached(word)
                idx = detect_stress(word, self.spec.stress, syllables=sylls)
                mark = None
                rules = self.spec.stress
                if rules.accent2_mark and len(sylls) >= 2:
                    penult = (idx == len(sylls) - 2) if idx >= 0 else idx == -2
                    if penult and word and \
                            word[-1].lower() in rules.accent2_final_letters:
                        mark = rules.accent2_mark
                ipa = apply_stress_mark(
                    ipa, self.spec.stress, idx, syllables=sylls, mark=mark,
                    secondary_indices=sorted(secondary_stress_positions(
                        len(sylls), idx, self.spec.stress)))
        # NOT NFC-composed: see the note in _transcribe_word.
        return ipa

    def word_candidates(self, word: str, *, k: int = 5,
                        beam_width: Optional[int] = None) -> List[str]:
        """The top-*k* full transcriptions of *word*, best first.

        Unlike :meth:`candidates`, which exposes the RAW beam paths (no
        stress marks, no geminate collapse, no grammatical-ending
        rewrite, no lexicon override), every string returned here has
        been through the same word-final pipeline as
        :meth:`transcribe_word` — geminate collapse, grammatical-ending
        rewrite, stress marking, and the lexicon/``word_exceptions``
        override.

        Element 0 is normally ``transcribe_word(word)``, but that is an
        EMPIRICAL property, not a guarantee. :meth:`transcribe_word`
        defaults to ``search="greedy"``, which prunes to a single
        hypothesis at every step; this method runs a real beam of
        ``max(k, 8)``. A wider beam may reach a cheaper path that greedy
        pruning discarded, in which case element 0 is the BETTER reading
        and differs from :meth:`transcribe_word`. Pass
        ``beam_width=1`` to force the greedy path and make the identity
        hold by construction, at the cost of getting one candidate.

        The benchmark harness relies on the identity to make oracle@k
        comparable to the 1-best PER, so it re-checks it on every run
        and aborts on a mismatch rather than trusting it.

        Duplicates are collapsed (two beam paths often finalize to the
        same string once stress and geminate collapse have run), so the
        result may be shorter than *k*. A word with a lexicon or
        ``word_exceptions`` override has exactly ONE reading — the
        override — and the list has length 1: no beam is consulted.

        *beam_width* defaults to ``max(k, 8)``; a beam narrower than *k*
        cannot produce *k* readings.

        Returns an EMPTY list for a word with no pronounceable output
        (every path finalized to an empty string) — the caller decides
        what that means rather than receiving a fabricated reading.
        """
        if k < 1:
            raise ValueError(f"k must be >= 1, got {k}")
        width = max(k, 8) if beam_width is None else beam_width
        override = self._override_for(word)
        if override is not None:
            return [unicodedata.normalize(
                "NFC", self._finalize_word_ipa(word, override,
                                               collapse_geminates=False))]
        if self._needs_context_beam:
            paths = self._positional_beam(word, width)
        else:
            paths = self._tokenizer.ipa_beam(
                word, beam_width=width,
                expand_allophones=self.expand_allophones,
                rescorer=self._rescorers or None)
        paths = self._apply_grammatical_ending(word, paths)
        raw = list(paths[:k]) or [IPAPath(segments=(word,), score=0.0)]
        out: List[str] = []
        for candidate in raw:
            final = unicodedata.normalize(
                "NFC", self._finalize_word_ipa(word, candidate.ipa,
                                               path=candidate))
            if final and final not in out:
                out.append(final)
        return out

    def _apply_grammatical_ending(
        self, word: str, paths: List[IPAPath]
    ) -> List[IPAPath]:
        """Rewrite each path's tail when *word* ends in a declared
        ``grammatical_endings`` entry (suffix morphology — French mute
        ⟨-er⟩/⟨-ez⟩, English ⟨-tion⟩ palatalization; see
        :attr:`~orthography2ipa.types.LanguageSpec.grammatical_endings`).

        The word is tokenized and searched exactly as before: this stage
        only replaces the *emitted segments* of the trailing tokens the
        ending covers, so no interior grapheme sees a different
        neighbour and no digraph is re-cut. Paths shorter than the
        matched tail (a rescorer deleted a slot inside it) are left
        alone rather than mis-spliced.

        Precedence is a consequence of where this sits: whole-word
        overrides already returned above, so ``word_exceptions`` >
        ``grammatical_endings`` > the grapheme tables.

        **Ambiguous endings.** A spec may declare an ending's value as an
        ordered candidate list rather than one string (see
        :func:`~orthography2ipa.positional.normalize_ending_value`).
        Element 0 keeps rank 1 — either by rewriting the tail exactly as
        the string form does, or, when it is ``null``, by deferring to
        whatever the grapheme tables already produced. Every later
        element is appended as an ADDITIONAL costed reading of the same
        tail, ranked below rank 1 by the same rank cost the grapheme
        candidate lists use (``weights.candidate_base_costs``). So 1-best
        never moves and the lower readings become reachable to
        ``word_candidates``, oracle@k and any downstream rescorer — which
        is the whole point for French verbal ⟨-ent⟩.
        """
        if not paths or not self.spec.grammatical_endings:
            return paths
        tokens = [t.grapheme for t in self._tokenizer.grapheme_tokens(word)]
        marks = self._silent_stress_marks
        if not marks:
            match = match_grammatical_ending(tokens, self.spec)
        else:
            # Endings are declared in bare orthography, so a stress mark
            # anywhere in the tail must not hide the ending. Match on the
            # unmarked token sequence, then widen the span back over the
            # original tokens — the mark's own segment is empty, so it is
            # spliced away with the rest of the tail.
            kept = [i for i, g in enumerate(tokens)
                    if not (len(g) == 1 and g in marks)]
            match = match_grammatical_ending([tokens[i] for i in kept],
                                             self.spec)
            if match is not None and match.tokens:
                match = match._replace(
                    tokens=len(tokens) - kept[-match.tokens])
        if match is None:
            return paths
        rewritten: List[IPAPath] = []
        seen = set()

        def _rewrite(path: IPAPath, ipa: str, extra_cost: float) -> IPAPath:
            """*path* with its matched tail replaced by *ipa*. Paths too
            short for the tail (a rescorer deleted a slot inside it) are
            left alone rather than mis-spliced."""
            if len(path.segments) <= match.tokens:
                return path
            return IPAPath(
                segments=path.segments[:-match.tokens] + (ipa,),
                score=path.score + extra_cost,
                graphemes=(path.graphemes[:-match.tokens]
                           + ("".join(path.graphemes[-match.tokens:]),)
                           if path.graphemes else ()))

        for path in paths:
            new = path if match.ipa is None else _rewrite(path, match.ipa, 0.0)
            if new.ipa not in seen:
                seen.add(new.ipa)
                rewritten.append(new)
        if match.alternatives and rewritten and self.expose_ambiguous_endings:
            # Rank costs over the declared list, exactly as an ordered
            # grapheme candidate list is costed: element 0 is free,
            # element i pays `i`. The alternatives hang off the rank-1
            # path, so an alternative can never undercut it.
            costs = candidate_base_costs(
                (match.ipa if match.ipa is not None else "", *match.alternatives),
                grapheme=match.ending)
            # The UNrewritten rank-1 path: an alternative replaces the
            # same tail rank 1 replaced, so splicing it onto the already
            # rewritten path would eat the tail twice.
            base = paths[0]
            for alt, cost in zip(match.alternatives, costs[1:]):
                new = _rewrite(base, alt, cost)
                if new.ipa not in seen:
                    seen.add(new.ipa)
                    rewritten.append(new)
            # Stable sort: the alternatives take their cost-ordered place
            # among the existing readings, and ties keep beam order. The
            # rank-1 path is strictly cheapest, so element 0 cannot move.
            rewritten.sort(key=lambda p: p.score)
        return rewritten

    def _unmapped_chars(self, word: str) -> Tuple[Tuple[str, ...], float]:
        """Return (unmapped_chars, coverage) for *word*.

        ``unmapped_chars`` are the surface characters of any ``UNKNOWN``
        token the tokenizer produced for *word* — characters the spec's
        grapheme table does not cover. ``coverage`` is the fraction of
        ``GRAPHEME``/``UNKNOWN`` characters that mapped successfully.
        Punctuation/whitespace never reach this method (already stripped
        by :meth:`_split_words`), so it is not part of the calculation.
        """
        tokens = self._tokenizer.tokenize(word)
        unmapped: List[str] = []
        total_chars = 0
        for tok in tokens:
            if tok.kind == TokenKind.GRAPHEME:
                total_chars += tok.length
            elif tok.kind == TokenKind.UNKNOWN:
                unmapped.append(tok.grapheme)
                total_chars += tok.length
        if total_chars == 0:
            return (), 1.0
        coverage = (total_chars - len(unmapped)) / total_chars
        return tuple(unmapped), coverage

    def _handle_unmapped(self, word: str, unmapped: Tuple[str, ...]) -> None:
        if self.on_unmapped == "raise":
            raise UnmappedScriptError(word, unmapped, self.lang)
        if self.on_unmapped == "log":
            key = (self.lang, word)
            if key not in self._warned_unmapped:
                self._warned_unmapped.add(key)
                _log.warning(
                    "%s: word %r has unmapped characters %r not covered "
                    "by the grapheme table",
                    self.lang, word, "".join(unmapped),
                )

    # ─── positional beam search ──────────────────────────────────────────

    def _positional_beam(self, word: str, width: int) -> List[IPAPath]:
        """Beam search using positional grapheme overrides where available.

        For each grapheme token the positional context is computed from:
        - word boundary (first / last grapheme)
        - neighbour grapheme class (vowel / consonant)
        - intervocalic (vowel on both sides)
        - nucleus_stressed / nucleus_unstressed for vowel graphemes,
          derived from the spec's StressRules applied to the ortho word.

        Positional candidates are tried in priority order (most specific
        first).  For beam search the positional candidate is ranked first
        (score 0) and base-grapheme alternatives are appended at higher
        scores so the beam space is preserved.
        """
        g_tokens = self._tokenizer.grapheme_tokens(word)
        if not g_tokens:
            return self._tokenizer.ipa_beam(
                word, beam_width=width,
                expand_allophones=self.expand_allophones)

        # Flat-run context views: all grapheme tokens of the word stay
        # mutual neighbours (word-splitting already stripped punctuation),
        # so positional resolution matches the engine's neighbour rules.
        contexts = flat_contexts(g_tokens, self.spec.vowel_graphemes)

        # Determine stressed syllable index once (reuse for all vowels)
        stressed_syll_idx: Optional[int] = None
        secondary_syll_idxs: frozenset = frozenset()
        # Syllabification is needed for TWO independent things: the stress
        # positions (which need the spec's stress rules) and the aperture
        # positions (which need only the syllable's own shape). It is
        # therefore computed unconditionally; a spec with no stress rules
        # still gets open/closed syllables, and still gets no
        # nucleus_stressed/unstressed because those stay gated on
        # ``stressed_syll_idx`` below.
        sylls: List[str] = (
            self._syllables_cached(word)
            if self.spec.stress is not None or self._uses_aperture else [])
        if self.spec.stress is not None:
            if len(sylls) > 1:
                stressed_syll_idx = detect_stress(
                    word, self.spec.stress, syllables=sylls)
            else:
                stressed_syll_idx = 0  # monosyllable → always stressed
            if self._is_cliticless(word):
                stressed_syll_idx = _CLITIC_NO_STRESS
            # Prominence LEVEL 2. Empty unless the spec declares
            # ``stress.secondary_stress``; a clitic has no main stress, so
            # nothing below it either (the sentinel is negative and
            # ``secondary_stress_positions`` returns the empty set).
            secondary_syll_idxs = secondary_stress_positions(
                len(sylls), stressed_syll_idx, self.spec.stress)

        # Map each grapheme token index to its syllable index
        syll_for_token = self._map_tokens_to_syllables(g_tokens, sylls)

        aperture = _ApertureView(sylls, self.spec,
                                 enabled=self._uses_aperture)

        allophone_map = self.spec.allophones if self.expand_allophones else None
        beam: List[Tuple[List[str], float]] = [([], 0.0)]

        # Pre-resolve every slot's branches (with the engine's stress
        # context). When a rescorer is configured the slots are re-costed
        # through it — the engine path, unlike the standalone tokenizer,
        # supplies syllable/stress context to the RescoreContext.
        per_token_branches: List[List[Tuple[str, float]]] = [
            resolve_branches(
                self.spec, ctx,
                weights_for=self._tokenizer.weights_for,
                allophone_map=allophone_map,
                syll_idx=syll_for_token[tok_idx],
                stressed_syll_idx=stressed_syll_idx,
                secondary_syll_idxs=secondary_syll_idxs,
                syllable=aperture.syllable(syll_for_token[tok_idx]),
                syllable_final=aperture.is_final(syll_for_token[tok_idx]))
            for tok_idx, ctx in enumerate(contexts)
        ]
        if self._rescorers:
            slots = [
                SegmentSlot(
                    grapheme=g_tokens[i].grapheme,
                    span=(g_tokens[i].position,
                          g_tokens[i].position + g_tokens[i].length),
                    candidates=tuple(
                        Candidate(ipa=ipa, cost=cost) for ipa, cost in br))
                for i, br in enumerate(per_token_branches)
            ]
            rescored = apply_rescorers(
                slots, contexts, self._rescorers,
                syll_for_token=syll_for_token,
                stressed_syll_idx=stressed_syll_idx)
            per_token_branches = [
                [(c.ipa, c.cost) for c in s.candidates] for s in rescored
            ]

        constrain_nasal_carriers(per_token_branches)

        spelled: List[str] = []
        for i, branches in enumerate(per_token_branches):
            if not branches:
                # Rescorer deleted this slot: it contributes no segment.
                continue
            spelled.append(g_tokens[i].grapheme)
            beam = PhonetokTokenizer._expand_beam(beam, branches, width)

        graphemes = tuple(spelled)
        paths = [
            IPAPath(segments=tuple(segs), score=sc, graphemes=graphemes)
            for segs, sc in beam
        ]
        paths.sort(key=lambda p: (p.score, p.ipa))
        return paths

    @staticmethod
    def _map_tokens_to_syllables(
        tokens: List[Token], sylls: List[str]
    ) -> List[int]:
        """Map each grapheme token index to its 0-based syllable index.

        Each token is LOCATED in the syllabified word rather than counted
        into it. Counting assumed the token stream reconstructs the word
        character for character, and it does not: the tokenizer emits nothing
        for a character the spec has no grapheme for, so a word carrying a
        digit or a hyphen (``102-jährige``, ``1-pentanol``) desynchronised the
        two and drove every later token into the wrong syllable — which then
        read as the STRESSED one and gave *jährige* a final ɛ instead of ə.
        Searching forward from the last match cannot drift: an unmatched
        character is skipped over instead of shifting everything after it.

        A token that cannot be located at all keeps the syllable of the token
        before it, which is the nearest true answer available.
        """
        if not sylls:
            return [0] * len(tokens)
        joined = "".join(sylls)
        # syllable index of each CHARACTER position of the joined word
        owner: List[int] = []
        for idx, syll in enumerate(sylls):
            owner.extend([idx] * len(syll))
        # A LENGTH-PRESERVING fold: ``str.lower`` can change a string's length
        # (Turkish ⟨İ⟩ folds to two characters), which would slide every
        # offset after it against ``owner`` — the same desync this method
        # exists to fix. Casefolding per character keeps the indices aligned.
        fold = lambda text: "".join(
            c.lower() if len(c.lower()) == 1 else c for c in text)
        folded = fold(joined)
        result: List[int] = []
        cursor = 0
        for token in tokens:
            grapheme = token.grapheme
            at = folded.find(fold(grapheme), cursor) if grapheme else -1
            if at < 0:
                result.append(result[-1] if result else 0)
                continue
            result.append(owner[at] if at < len(owner) else len(sylls) - 1)
            cursor = at + len(grapheme)
        return result


def transcribe(
    text: str,
    lang: str,
    *,
    search: str = "greedy",
    beam_width: int = 8,
    dialect_profile: Optional[str] = None,
) -> str:
    """One-call convenience: transcribe *text* in *lang* to IPA.

    Equivalent to ``G2P(lang, ...).transcribe(text, ...)``; build a
    :class:`G2P` instance directly for repeated calls or the full
    option set.
    """
    engine = G2P(lang, dialect_profile=dialect_profile)
    return engine.transcribe(text, search=search, beam_width=beam_width)
