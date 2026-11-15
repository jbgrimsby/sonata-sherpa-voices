"""The frozen 62-symbol vocabulary and the phoneme-string -> id helper.

The vocabulary maps IPA symbols (as produced by the G2P in `g2p/`) to the ids
the three student networks were trained on. `<bos>` and `<eos>` bracket each
sequence; `<pad>` is reserved.
"""

from __future__ import annotations

from typing import Any

DEFAULT_VOCABULARY: dict[str, int] = {
    "<pad>": 0, "<bos>": 1, "<eos>": 2,
    " ": 3, "!": 4, '"': 5, "(": 6, ")": 7, ",": 8, ".": 9, ":": 10, ";": 11,
    "?": 12, "A": 13, "I": 14, "O": 15, "T": 16, "W": 17, "Y": 18, "b": 19,
    "d": 20, "f": 21, "h": 22, "i": 23, "j": 24, "k": 25, "l": 26, "m": 27,
    "n": 28, "p": 29, "s": 30, "t": 31, "u": 32, "v": 33, "w": 34, "z": 35,
    "æ": 36, "ð": 37, "ŋ": 38, "ɐ": 39, "ɑ": 40,
    "ɔ": 41, "ə": 42, "ɛ": 43, "ɜ": 44, "ɡ": 45,
    "ɪ": 46, "ɹ": 47, "ʃ": 48, "ʊ": 49, "ʌ": 50,
    "ʒ": 51, "ʤ": 52, "ʧ": 53, "ˈ": 54, "ˌ": 55,
    "θ": 56, "ᵊ": 57, "ᵻ": 58, "—": 59, "“": 60,
    "”": 61,
}

SPECIAL_IDS = {"<pad>": 0, "<bos>": 1, "<eos>": 2}
DEFAULT_MAX_TOKENS = 207  # the sequence length the students were trained on


class FrontendError(RuntimeError):
    """`kind` separates an expected rejection (empty / too_long) from a bug."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def phonemes_to_token_ids(phonemes: str, vocabulary: dict[str, int] | None = None,
                          max_tokens: int = DEFAULT_MAX_TOKENS) -> tuple[list[int], str]:
    """IPA string -> (ids, dropped). Unknown symbols are dropped, not fatal."""
    vocab = vocabulary or DEFAULT_VOCABULARY
    if max_tokens < 2:
        raise FrontendError("config", "max_tokens must allow BOS and EOS")
    kept: list[str] = []
    dropped: list[str] = []
    for ch in phonemes:
        if ch in vocab:
            if ch not in SPECIAL_IDS:
                kept.append(ch)
        else:
            dropped.append(ch)
    if not kept:
        raise FrontendError("empty", "phonemization produced no symbols in the packaged vocabulary")
    ids = [SPECIAL_IDS["<bos>"], *(int(vocab[c]) for c in kept), SPECIAL_IDS["<eos>"]]
    if len(ids) > max_tokens:
        raise FrontendError(
            "too_long",
            f"phoneme sequence has {len(ids)} tokens including BOS/EOS; maximum is {max_tokens}",
        )
    return ids, "".join(dropped)


def vocabulary_for(meta: dict[str, Any]) -> dict[str, int]:  # pragma: no cover
    """Compatibility shim: the packaged vocabulary is the only one this model uses."""
    expected = int(meta.get("vocab_size", len(DEFAULT_VOCABULARY)))
    if expected != len(DEFAULT_VOCABULARY):
        raise FrontendError(
            "frontend",
            f"package declares vocab_size {expected} but the built-in table has "
            f"{len(DEFAULT_VOCABULARY)} symbols",
        )
    return dict(DEFAULT_VOCABULARY)
