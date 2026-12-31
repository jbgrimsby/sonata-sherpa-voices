"""Exact Greek export rendering repair,not number/dictionary interpretation."""
import hashlib
import re
import unicodedata
from pathlib import Path

MODEL_ID = "vits-coqui-el-cv"
REVISION = "207946a45838cf506ba5aff5bf52a2464e10186a"
CONFIG_SHA256 = "4d639daface40a64e42a9cd5df4c45db723f3d2badc23435a90cbed755614bb9"
_JOINED_WORD_COMMA = re.compile(r"(?<=[^\W\d_]),(?=[^\W\d_])", re.UNICODE)


def configure(voice, profile, model_config_path):
    """Apply once to one qualified frontend instance;all others stay unchanged."""
    if (profile.get("catalog_id") != MODEL_ID
            or profile.get("model_revision") != REVISION
            or profile.get("language") not in ("el_GR", "el-GR")
            or profile.get("phoneme_type") != "espeak"
            or profile.get("alphabet") != "ipa"
            or hashlib.sha256(Path(model_config_path).read_bytes()).hexdigest() != CONFIG_SHA256):
        return False
    phonemizer = voice.phonemizer
    if getattr(phonemizer, "_sonata_greek_coqui", False):
        return True
    previous = phonemizer.normalizer

    def normalize(text, lang):
        if previous is not None:
            text = previous(text, lang)
        # NFC is canonical composition only,not accent stripping,case folding,
        # spelling expansion or compatibility normalization. A bare mark stays
        # bare. Preserve existing words,including prior producer/dictionary text.
        text = unicodedata.normalize("NFC", text)
        return _JOINED_WORD_COMMA.sub(", ", text)

    phonemizer.normalizer = normalize
    phonemizer._sonata_greek_coqui = True
    return True
