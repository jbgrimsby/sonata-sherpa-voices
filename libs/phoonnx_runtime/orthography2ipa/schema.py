"""Pydantic v2 validation models for orthography2ipa language specs.

These models mirror the JSON spec schema documented in ``data/SCHEMA.md`` and
the runtime dataclasses in :mod:`orthography2ipa.types`. They exist purely as a
validation layer: the runtime loader (:mod:`orthography2ipa.json_loader`) still
parses specs into the frozen dataclasses. The models here let tests and the
``orthography2ipa validate`` CLI assert that every ``data/*.json`` file is
structurally sound and free of unknown keys.

Validation is strict: every model sets ``extra='forbid'`` so unknown keys are
reported rather than silently ignored. Field validators enforce the constraints
the schema implies (non-empty codes/identifiers, ancestor weights in ``[0, 1]``,
plausible publication years).

Notes on intentional permissiveness:

- Grapheme and allophone IPA candidate lists may contain the empty string ``""``.
  An empty candidate is a meaningful value: a silent grapheme (silent ⟨h⟩,
  French word-final liaison consonants, the Indic virama deleting an inherent
  vowel). It is therefore allowed.
- A grapheme/allophone value of ``None`` is a deletion marker used during
  ``*_base`` inheritance and is allowed.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from orthography2ipa.positional import normalize_ending_value
from orthography2ipa.types import (
    OrthographyKind,
    AncestorRole,
    AuditConclusion,
    GraphemePosition,
    QualityTier,
    ScriptType,
)

# Grapheme / allophone candidate lists. ``None`` is the inheritance deletion
# marker; individual candidates may be empty strings (silent realisations).
IPACandidates = Optional[List[str]]


class _Strict(BaseModel):
    """Base config: forbid unknown keys, validate on assignment, use enum values."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        use_enum_values=True,
    )


class WeightedGraphemeModel(_Strict):
    """The weighted-object form of a grapheme value:
    ``{"ipa": [...], "weights": [...]}`` (see ``docs/candidate_scoring.md``).

    ``weights`` are candidate frequencies, one per ``ipa`` entry, and must
    be non-negative and sum to a positive value; the model enforces the
    length match so a malformed weighted spec fails validation rather than
    silently falling back to rank ordering at runtime."""

    ipa: List[str]
    weights: List[float]

    @field_validator("weights")
    @classmethod
    def _weights_valid(cls, v: List[float]) -> List[float]:
        if any(w < 0 for w in v):
            raise ValueError("candidate weights must be non-negative")
        if sum(v) <= 0:
            raise ValueError("candidate weights must sum to a positive value")
        return v

    @model_validator(mode="after")
    def _lengths_match(self) -> "WeightedGraphemeModel":
        if len(self.ipa) != len(self.weights):
            raise ValueError(
                f"weights length ({len(self.weights)}) must equal ipa "
                f"length ({len(self.ipa)})")
        return self


# A grapheme value is either a plain candidate list or the weighted object.
GraphemeValue = Optional[Union[List[str], WeightedGraphemeModel]]


class SourceModel(_Strict):
    """A bibliographic reference (``sources[]``). Mirrors ``LinguisticSource``."""

    id: str = Field(min_length=1)
    author: str = Field(min_length=1)
    year: int
    title: str = Field(min_length=1)
    publisher: Optional[str] = None
    url: Optional[str] = None
    doi: Optional[str] = None
    wikipedia_url: Optional[str] = None
    pages: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("year")
    @classmethod
    def _plausible_year(cls, v: int) -> int:
        # Earliest modern descriptive phonologies + a generous future margin.
        if not (1500 <= v <= 2100):
            raise ValueError(f"implausible publication year: {v!r}")
        return v

    @field_validator("doi")
    @classmethod
    def _doi_shape(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not (v.startswith("10.") and "/" in v):
            raise ValueError(f"doi does not look like a DOI: {v!r}")
        return v


class AncestorModel(_Strict):
    """A single ancestry link (``ancestors[]``). Mirrors ``Ancestor``."""

    code: str = Field(min_length=1)
    role: AncestorRole
    weight: float = 0.5
    notes: str = ""

    @field_validator("weight")
    @classmethod
    def _weight_in_range(cls, v: float) -> float:
        if not (0.0 <= v <= 1.0):
            raise ValueError(f"ancestor weight must be in [0.0, 1.0], got {v!r}")
        return v


class SandhiRuleModel(_Strict):
    """A cross-word-boundary phonological rule (``sandhi_rules[]``)."""

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    left_context: str
    right_context: str
    transform: Optional[str] = None
    right_transform: Optional[str] = None
    obligatory: bool = True
    notes: str = ""

    @model_validator(mode="after")
    def _at_least_one_transform(self) -> "SandhiRuleModel":
        """A rule must rewrite at least one side of the boundary.

        ``transform`` targets the left word and ``right_transform`` the right
        one; both are optional so a rule can act on one side only. With
        neither, the rule matches a boundary and then does nothing — a
        silently inert rule that no amount of testing distinguishes from a
        typo in its contexts.
        """
        if self.transform is None and self.right_transform is None:
            raise ValueError(
                f"sandhi rule '{self.id}' declares neither 'transform' nor "
                "'right_transform', so it can never change anything; give it "
                "at least one"
            )
        return self


class AllophoneRuleModel(_Strict):
    """A post-lexical phoneme→surface rewrite (``allophone_rules[]``).

    Mirrors :class:`~orthography2ipa.types.AllophoneRule`. Conditions are
    optional and ANDed; a bare-string ``phonemes`` is accepted."""

    id: str = Field(min_length=1)
    phonemes: Union[str, List[str]]
    surface: str = ""
    append: str = ""
    word_initial: Optional[bool] = None
    word_final: Optional[bool] = None
    stress: Optional[Literal["stressed", "unstressed", "pretonic", "posttonic"]] = None
    syllable_position: Optional[Literal["onset", "coda", "nucleus"]] = None
    preceded_by: Optional[Literal[
        "vowel", "consonant", "consonant_cluster", "coda", "coda_nasal", "front_vowel",
        "back_vowel", "palatal", "emphatic", "word_boundary", "any"]] = None
    followed_by: Optional[Literal[
        "vowel", "consonant", "consonant_cluster", "coda", "coda_nasal", "front_vowel",
        "back_vowel", "palatal", "emphatic", "word_boundary", "any"]] = None
    preceded_by_2: Optional[Literal[
        "vowel", "consonant", "consonant_cluster", "coda", "coda_nasal",
        "front_vowel", "back_vowel", "palatal", "emphatic", "word_boundary", "any"]] = None
    followed_by_2: Optional[Literal[
        "vowel", "consonant", "consonant_cluster", "coda", "coda_nasal",
        "front_vowel", "back_vowel", "palatal", "emphatic", "word_boundary", "any"]] = None
    preceded_by_3: Optional[Literal[
        "vowel", "consonant", "consonant_cluster", "coda", "coda_nasal",
        "front_vowel", "back_vowel", "palatal", "emphatic", "word_boundary", "any"]] = None
    preceded_by_phoneme_2: Optional[List[str]] = None
    followed_by_phoneme_2: Optional[List[str]] = None
    preceded_by_surface_phoneme_2: Optional[List[str]] = None
    requires_other_nucleus: Optional[bool] = None
    followed_by_nucleus: Optional[bool] = None
    preceded_by_phoneme: Optional[List[str]] = None
    followed_by_phoneme: Optional[List[str]] = None
    preceded_by_grapheme: Optional[List[str]] = None
    followed_by_grapheme: Optional[List[str]] = None
    followed_by_grapheme_not: Optional[List[str]] = None
    word_contains_grapheme: Optional[List[str]] = None
    word_contains_grapheme_not: Optional[List[str]] = None
    grapheme: Optional[List[str]] = None
    word: Optional[List[str]] = None
    notes: str = ""
    mutates_neighbor: Optional[str] = None
    mutates_neighbor_side: Optional[Literal["preceding", "following"]] = None

    @model_validator(mode="after")
    def _surface_or_append(self) -> "AllophoneRuleModel":
        if self.surface and self.append:
            raise ValueError(
                f"allophone rule '{self.id}': surface and append are "
                "mutually exclusive"
            )
        return self

    @model_validator(mode="after")
    def _mutation_pair(self) -> "AllophoneRuleModel":
        if (self.mutates_neighbor is None) != (self.mutates_neighbor_side is None):
            raise ValueError(
                f"allophone rule '{self.id}': mutates_neighbor and "
                "mutates_neighbor_side must be set together (both or neither)"
            )
        return self


class OrthographyStandardModel(_Strict):
    """Official published spelling norm (``orthography_standard``).
    Mirrors ``OrthographyStandard``."""

    name: str = Field(min_length=1)
    authority: Optional[str] = None
    year: Optional[int] = None
    url: Optional[str] = None
    notes: Optional[str] = None


class ValidCeilingModel(_Strict):
    """Measured PER floor after folding an unwritten contrast, for ONE gold
    dataset (one entry of ``valid_ceiling``'s dataset-keyed mapping).
    Mirrors ``ValidCeiling``."""

    per: float = Field(ge=0.0, le=1.0)
    folded: str = Field(min_length=1)
    citation: str = Field(min_length=1)


class AuditRecordModel(_Strict):
    """Machine-readable audit verdict for ONE gold dataset (one entry of
    ``audit``'s dataset-keyed mapping). Mirrors ``AuditRecord``. ``conclusion``
    is validated against the closed ``AuditConclusion`` enum — a value outside
    it is rejected rather than silently accepted as free text, since a
    screenable enum is the entire point of the field (issue #1369)."""

    conclusion: AuditConclusion
    measured: str = Field(min_length=1)
    reference: str = Field(min_length=1)


class LocationModel(_Strict):
    """Representative point for where a language is spoken (``location``)."""

    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    source: Optional[str] = None
    notes: Optional[str] = None


class TimeSpanModel(_Strict):
    """Attestation period (``timespan``). Mirrors ``TimeSpan``."""

    start_year: int
    end_year: Optional[int] = None

    @field_validator("end_year")
    @classmethod
    def _end_after_start(cls, v: Optional[int], info) -> Optional[int]:
        start = info.data.get("start_year")
        if v is not None and start is not None and v < start:
            raise ValueError(f"end_year {v} precedes start_year {start}")
        return v


class ToneRulesModel(_Strict):
    """Computed-tone system (``tone_rules``). Mirrors ``ToneRules``."""

    classes: Dict[str, str] = Field(default_factory=dict)
    marks: Dict[str, str] = Field(default_factory=dict)
    tones: Dict[str, str] = Field(default_factory=dict)
    table: Dict[str, Dict[str, Dict[str, str]]] = Field(default_factory=dict)
    dead_codas: List[str] = Field(default_factory=list)
    no_mark: str = "none"
    notes: Optional[str] = None

    @field_validator("table")
    @classmethod
    def _tones_are_named(cls, v, info):
        names = set(info.data.get("tones") or ())
        for klass, shapes in v.items():
            for shape, marks in shapes.items():
                if shape not in ("live", "dead_short", "dead_long", "any"):
                    raise ValueError(
                        f"table[{klass!r}]: {shape!r} is not a syllable shape "
                        f"(live, dead_short, dead_long, any)")
                for mark, tone in marks.items():
                    if tone not in names:
                        raise ValueError(
                            f"table[{klass!r}][{shape!r}][{mark!r}]: {tone!r} "
                            f"is not one of the declared tones {sorted(names)}")
        return v


class StressRulesModel(_Strict):
    """Declarative stress placement (``stress``). Mirrors ``StressRules``."""

    default_position: int = -2
    final_stress_endings: Optional[List[str]] = None
    penult_stress_endings: Optional[List[str]] = None
    antepenult_stress_endings: Optional[List[str]] = None
    marked_vowels: Optional[List[str]] = None
    stress_mark: str = "ˈ"
    accent2_mark: str = ""
    accent2_final_letters: Optional[List[str]] = None
    diphthongs: Optional[List[str]] = None
    vowel_letters: Optional[List[str]] = None
    quantity_sensitive: bool = False
    superheavy_final_attracts: bool = True
    max_onset: int = Field(default=1, ge=1, le=3)
    onset_clusters: Optional[List[str]] = None
    constrain_mark_onsets: bool = True
    cliticless_words: Optional[List[str]] = None
    coda_liquid_capture: bool = False
    secondary_stress: Literal["", "alternating"] = ""
    iambic_length: bool = False
    source: Literal["rules", "plugin"] = "rules"
    notes: Optional[str] = None

    @field_validator("default_position")
    @classmethod
    def _position_from_end(cls, v: int) -> int:
        if v == 0 or not (-4 <= v <= 2):
            raise ValueError(
                f"default_position: negative values -1..-4 count from the end "
                f"(oxytone..4th-from-last); positive values 1..2 count from the "
                f"start (1=first syllable, 2=second); 0 is not valid; got {v!r}"
            )
        return v

    @field_validator("final_stress_endings", "penult_stress_endings",
                     "antepenult_stress_endings",
                     "marked_vowels", "cliticless_words")
    @classmethod
    def _non_empty_entries(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is not None and any(not entry for entry in v):
            raise ValueError("stress rule entries must be non-empty strings")
        return v


class LanguageSpecModel(_Strict):
    """A complete language specification — one ``data/{code}.json`` file."""

    # ─── required ───────────────────────────────────────────────────
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    script: str = Field(min_length=1)

    # ─── classification ─────────────────────────────────────────────
    # ``family`` is DERIVED from the clade nodes on the ancestry chain and is
    # not authored per spec. It stays accepted (optional) as an override for
    # groupings that are not genetic clades — creoles, constructed languages,
    # isolates, unclassified languages.
    family: Optional[str] = Field(default=None, min_length=1)
    # ``clade``: this spec is a classification-only node, never a data source.
    clade: bool = False

    # ─── core mappings (required per SCHEMA.md, but optional when a
    #     ``*_base`` inheritance key supplies them) ──────────────────
    graphemes: Optional[Dict[str, GraphemeValue]] = None
    allophones: Optional[Dict[str, IPACandidates]] = None

    # The phoneme inventory, stated directly. Independent of `graphemes`: an
    # unwritten language has sounds and no spelling, and a logographic script
    # spells no sounds. Derived from `graphemes` when absent.
    phonemes: Optional[List[str]] = None
    orthography_kind: OrthographyKind = OrthographyKind.NATIVE

    # ─── positional overrides ───────────────────────────────────────
    positional_graphemes: Optional[
        Dict[str, Optional[Dict[GraphemePosition, List[str]]]]
    ] = None

    # ─── inheritance keys ───────────────────────────────────────────
    graphemes_base: Optional[str] = None
    allophones_base: Optional[str] = None
    positional_graphemes_base: Optional[str] = None
    word_exceptions_base: Optional[str] = None
    grammatical_endings_base: Optional[str] = None

    # ─── ancestry ───────────────────────────────────────────────────
    parent: Optional[str] = None
    ancestors: Optional[List[AncestorModel]] = None

    # ─── metadata ───────────────────────────────────────────────────
    notes: Optional[str] = None
    quality: QualityTier = QualityTier.RESEARCH
    script_type: ScriptType = ScriptType.ALPHABET
    inherent_vowel: Optional[str] = None
    optional_marks: Optional[List[str]] = None
    fold_diacritics: Optional[List[str]] = None
    vowel_graphemes: Optional[List[str]] = None
    dependent_vowels: Optional[List[str]] = None
    preposed_vowels: Optional[List[str]] = None
    trailing_vowel_axis_digraphs: Optional[List[str]] = None
    coda_no_inherent_vowel: Optional[bool] = None
    inherent_vowel_final: Optional[str] = None
    virama_final_vowel: Optional[str] = None
    collapse_geminates: Optional[bool] = None
    doubled_letters_geminate: Optional[bool] = None
    constrain_onsets: Optional[bool] = None
    iso639_3: Optional[str] = Field(default=None, pattern=r"^[a-z]{3}$")
    glottolog_code: Optional[str] = Field(default=None, pattern=r"^[a-z0-9]{4}\d{4}$")
    wikidata_qid: Optional[str] = Field(default=None, pattern=r"^Q[1-9]\d*$")
    phoible_id: Optional[str] = Field(default=None, min_length=1)
    wals_code: Optional[str] = Field(default=None, min_length=1)

    # ─── extended structures ────────────────────────────────────────
    sandhi_rules: Optional[List[SandhiRuleModel]] = None
    allophone_rules: Optional[List[AllophoneRuleModel]] = None
    allophone_passes: int = Field(default=1, ge=1, le=4)
    stress: Optional[StressRulesModel] = None
    tone_rules: Optional[ToneRulesModel] = None
    tone_inventory: Optional[Dict[str, str]] = None
    tone_marks_syllable_final: Optional[bool] = None
    sources: Optional[List[SourceModel]] = None
    wikipedia: Optional[List[str]] = None
    urls: Optional[List[str]] = None
    timespan: Optional[TimeSpanModel] = None
    orthography_standard: Optional[OrthographyStandardModel] = None
    location: Optional[LocationModel] = None
    valid_ceiling: Optional[Dict[str, ValidCeilingModel]] = None
    audit: Optional[Dict[str, AuditRecordModel]] = None


    # ─── whole-word overrides for a closed irregular set ─────────────
    word_exceptions: Optional[Dict[str, str]] = None

    # ─── suffix morphology: ending → IPA at the effective word end ────
    # Ending → realisation. A string is one realisation (today's shape);
    # a list is an ordered candidate list whose element 0 may be ``null``
    # to defer rank 1 to the grapheme tables. Full contract:
    # LanguageSpec.grammatical_endings in types.py.
    grammatical_endings: Optional[Dict[str, Union[str, List[Optional[str]]]]] = None

    @field_validator("grammatical_endings")
    @classmethod
    def _ending_values(cls, v):
        """Reject list shapes the engine cannot mean.

        ``null`` is only meaningful as element 0 ("rank 1 comes from the
        grapheme tables"); as an *alternative* it would have to mean "and
        this ending may also be silent", which is spelled ``""``. An
        empty list declares an ending with no realisation at all."""
        if v is not None:
            for ending, value in v.items():
                if not ending:
                    raise ValueError("grammatical_endings keys must be non-empty")
                try:
                    normalize_ending_value(value)
                except ValueError as e:
                    raise ValueError(f"{ending!r}: {e}") from e
        return v

    @field_validator("graphemes", "allophones")
    @classmethod
    def _non_empty_keys(cls, v):
        if v is not None:
            for key in v:
                if not key:
                    raise ValueError("grapheme/allophone keys must be non-empty")
        return v


# ═══════════════════════════════════════════════════════════════════════════
# Validation helpers
# ═══════════════════════════════════════════════════════════════════════════

DATA_DIR = Path(__file__).parent / "data"


def validate_spec_file(path: Path) -> LanguageSpecModel:
    """Parse and validate a single spec JSON file.

    Raises
    ------
    json.JSONDecodeError
        If the file is not valid JSON.
    pydantic.ValidationError
        If the document violates the schema.
    """
    with Path(path).open(encoding="utf-8") as f:
        data = json.load(f)
    return LanguageSpecModel.model_validate(data)


def iter_spec_files() -> List[Path]:
    """Return all ``data/*.json`` spec files, sorted by code."""
    return sorted(DATA_DIR.glob("*.json"))


def validate_all(
    code: Optional[str] = None,
) -> Tuple[List[str], List[Tuple[str, Exception]]]:
    """Validate every spec (or one ``code``) against the schema.

    Returns
    -------
    (ok, failures)
        ``ok`` is the list of codes that validated. ``failures`` pairs each
        failing code with the raised exception.
    """
    if code is not None:
        files = [DATA_DIR / f"{code}.json"]
    else:
        files = iter_spec_files()

    ok: List[str] = []
    failures: List[Tuple[str, Exception]] = []
    for path in files:
        spec_code = path.name[: -len(".json")]
        try:
            validate_spec_file(path)
            ok.append(spec_code)
        except (ValidationError, json.JSONDecodeError, OSError) as exc:
            failures.append((spec_code, exc))
    return ok, failures


def format_failure(code: str, exc: Exception) -> str:
    """Render a validation failure as ``code.json: field.path — message`` lines."""
    lines: List[str] = []
    if isinstance(exc, ValidationError):
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "<root>"
            lines.append(f"{code}.json: {loc} — {err['msg']} [{err['type']}]")
    else:
        lines.append(f"{code}.json: {exc}")
    return "\n".join(lines)
