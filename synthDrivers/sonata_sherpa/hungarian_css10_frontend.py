"""Canonical graphemes and source-faithful rendering for the exact HU export.

This is a per-voice frontend adapter, not number interpretation or a dictionary
pass. The existing normalizer remains the sole owner of its current expansion.
No received driver text, CharacterMode/capital command or other model changes.
"""
import hashlib
import re
import unicodedata
from pathlib import Path

MODEL_ID = "vits-coqui-hu-css10"
REVISION = "edb1c16076789c628cf60d3d734fc07fb6aebf54"
CONFIG_SHA256 = "a55379a429c40b31c319316db90eb9e297cadc9072575005a05e90bcd56b5e13"
# The original unchanged Hungarian model declares both inference noises as .3;
# the converted sidecar instead contains generic VITS .667/.8 defaults.
ORIGINAL_INFERENCE_NOISE = 0.3
# Only the reproduced comma between letters. Already-spaced commas, numeric
# separators, terminal punctuation and all other punctuation stay untouched.
_JOINED_WORD_COMMA = re.compile(r"(?<=[^\W\d_]),(?=[^\W\d_])", re.UNICODE)
MAX_INFERENCE_CHARACTERS = 220


def text_chunks(text):
    """Bound this model's uncancellable native work,without losing source bytes.

    Missing sentence separators must not put an entire reader paragraph into
    one long VITS call. Reuse existing lexical/grapheme admission;never invent
    a character cut. Small requests remain exactly one unchanged request.
    """
    if len(text) <= MAX_INFERENCE_CHARACTERS:
        yield text
        return
    from text_boundaries import safe_cut
    while len(text) > MAX_INFERENCE_CHARACTERS:
        cut = safe_cut(text, MAX_INFERENCE_CHARACTERS)
        yield text[:cut]
        text = text[cut:]
    if text:
        yield text


def configure(voice, profile, model_config_path):
    """Install once on this instance only;unknown identities/configs are no-op."""
    if (profile.get("catalog_id") != MODEL_ID
            or profile.get("model_revision") != REVISION
            or profile.get("phoneme_type") != "graphemes"
            or profile.get("alphabet") != "unicode"
            or profile.get("language") not in ("hu_HU", "hu-HU")
            or hashlib.sha256(Path(model_config_path).read_bytes()).hexdigest() != CONFIG_SHA256):
        return False
    phonemizer = voice.phonemizer
    if getattr(phonemizer, "_sonata_hungarian_css10", False):
        return True
    previous = phonemizer.normalizer

    def normalize(text, lang):
        if previous is not None:
            text = previous(text, lang)
        # Canonical composition,not compatibility folding,case changes or
        # accent naming. Bare unsupported marks are not assigned invented names.
        text = unicodedata.normalize("NFC", text)
        return _JOINED_WORD_COMMA.sub(", ", text)

    def phonemize_lazy(text, lang):
        if not text:
            return
        # This grapheme model was trained with multilingual_cleaners, whose
        # lower/replace-symbols/aux-symbol/whitespace transformations match the
        # existing GraphemePhonemizer.phonemize_string. BasePhonemizer's generic
        # remove_punctuation would discard trained comma/stop IDs before that
        # cleaner. Keep them here;sentence/work bounds are already owned by the
        # voice and this exact model's text_chunks. Do not expand numbers twice.
        cleaned = phonemizer.phonemize_string(phonemizer.normalizer(text, lang), lang)
        # Preserve the former punctuation-only decline. Trained punctuation
        # belongs beside speech,not a new neural request for a bare stop.
        if cleaned and any(not c.isspace() and not unicodedata.category(c).startswith("P")
                           for c in cleaned):
            yield list(cleaned)

    phonemizer.normalizer = normalize
    phonemizer.phonemize_lazy = phonemize_lazy
    if getattr(voice, "config", None) is not None:
        voice.config.noise_scale = ORIGINAL_INFERENCE_NOISE
        voice.config.noise_w_scale = ORIGINAL_INFERENCE_NOISE
    phonemizer._sonata_hungarian_css10 = True
    return True
