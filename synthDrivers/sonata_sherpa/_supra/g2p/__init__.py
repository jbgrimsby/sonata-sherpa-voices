"""English grapheme-to-phoneme for MicroTTS.

    from microtts.g2p import phonemize
    ids, dropped = phonemize("Hello world")

Needs numpy only: no espeak-ng, no torch, no network.
"""

from .english import EnglishG2P, phonemize, phonemize_to_string, shared_g2p

__all__ = ["phonemize", "phonemize_to_string", "shared_g2p", "EnglishG2P"]
