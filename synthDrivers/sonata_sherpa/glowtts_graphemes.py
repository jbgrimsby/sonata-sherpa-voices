"""Grapheme handling shared by voice routing and the GlowTTS helper."""

import hashlib
import unicodedata


TURKISH_COMMON_VOICE = "glowtts-coqui-tr-common-voice-glow-tts"
_TURKISH_CONFIG_SHA256 = "c2430cb3607133cff3b4a3b042a5f22daf166e2e2060c13b1338b4ec015586a2"
_TURKISH_I = str.maketrans({"I": "ı", "İ": "i"})


def is_turkish_common_voice(catalog_id, model_config):
    return (catalog_id == TURKISH_COMMON_VOICE
            and hashlib.sha256(model_config).hexdigest() == _TURKISH_CONFIG_SHA256)


def turkish_graphemes(text):
    """Compose decomposed letters before mapping Turkish dotted/dotless I."""
    return unicodedata.normalize("NFC", text).translate(_TURKISH_I)
