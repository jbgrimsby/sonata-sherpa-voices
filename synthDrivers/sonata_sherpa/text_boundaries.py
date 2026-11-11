"""Bounded speech text admission, not NVDA indexes or playback.

Windows ICU supplies dictionary breaks for unspaced scripts; the already bundled
regex library supplies Unicode extended grapheme boundaries. ICU only sees a
small lookahead window, never a whole Say All document. Ordinary spaced text
takes the existing inexpensive path. No arbitrary character-offset fallback.
"""
import ctypes
from functools import lru_cache
import unicodedata

import regex


_GRAPHEME = regex.compile(r"\X")
_DICTIONARY_SCRIPT = regex.compile(
    r"[\p{Line_Break=SA}\p{Han}\p{Hiragana}\p{Katakana}]"
)
_WORD_BOUNDARY = regex.compile(r"\b", regex.WORD)
_LOOKAHEAD = 128


class TextBoundaryError(ValueError):
    """A lexical unit cannot fit this model's bounded work contract safely."""


@lru_cache(maxsize=1)
def _icu():
    try:
        # System32 only: no PATH/current-directory DLL or model-supplied code.
        lib = ctypes.CDLL("icu.dll", winmode=0x800)
        lib.ubrk_open.argtypes = [ctypes.c_int32, ctypes.c_char_p,
                                 ctypes.c_void_p, ctypes.c_int32,
                                 ctypes.POINTER(ctypes.c_int32)]
        lib.ubrk_open.restype = ctypes.c_void_p
        lib.ubrk_next.argtypes = [ctypes.c_void_p]
        lib.ubrk_next.restype = ctypes.c_int32
        lib.ubrk_close.argtypes = [ctypes.c_void_p]
        lib.ubrk_close.restype = None
        return lib
    except (OSError, AttributeError):
        return None


def word_boundaries(text):
    """Python offsets, not ICU UTF-16 offsets; input must already be bounded.

    No iterator is shared between threads. Without ICU, spaced text still works;
    complex unspaced text fails explicitly instead of being severed mid-word.
    """
    if len(text) > 1024:
        raise TextBoundaryError("Word segmentation requires bounded input")
    lib = _icu()
    if lib is None:
        if _DICTIONARY_SCRIPT.search(text):
            raise TextBoundaryError("System Unicode dictionary segmentation is unavailable")
        return [m.start() for m in _WORD_BOUNDARY.finditer(text) if m.start() > 0]
    raw = text.encode("utf-16-le")
    buf = ctypes.create_string_buffer(raw)
    status = ctypes.c_int32(0)
    handle = lib.ubrk_open(1, b"root", buf, len(raw) // 2, ctypes.byref(status))
    if not handle or status.value > 0:  # Negative ICU statuses are warnings.
        if handle:
            lib.ubrk_close(handle)
        raise TextBoundaryError("System Unicode word segmentation failed")
    offsets = {0: 0}
    units = 0
    for index, char in enumerate(text, 1):
        units += 2 if ord(char) > 0xFFFF else 1
        offsets[units] = index
    result = []
    try:
        while True:
            end = lib.ubrk_next(handle)
            if end == -1:
                return result
            if end not in offsets:
                raise TextBoundaryError("Unicode boundary bisects a surrogate pair")
            result.append(offsets[end])
    finally:
        lib.ubrk_close(handle)


def _attached(text, cut):
    # Repetition suffixes stay with the preceding word, even when spaced.
    tail = text[cut:].lstrip()
    return bool(tail) and tail[0] in "ๆໆ"


def safe_cut(text, maximum):
    """Last whole-word/grapheme boundary at or before maximum, or fail clearly.

    The artificial end of our lookahead is never used as a dictionary break.
    A huge word/combining sequence does not authorize unbounded inference.
    """
    if maximum < 1:
        raise ValueError("A positive text budget is required")
    if len(text) <= maximum:
        return len(text)
    window = text[:maximum + _LOOKAHEAD]
    graphemes = {m.end() for m in _GRAPHEME.finditer(window)}

    def valid(cut):
        return (0 < cut <= maximum and cut in graphemes
                and not _attached(window, cut)
                and not unicodedata.category(window[cut]).startswith("M"))

    spaces = [i for i in range(1, maximum + 1)
              if window[i].isspace() and valid(i)]
    if spaces:
        return spaces[-1]
    candidates = [i for i in word_boundaries(window) if valid(i)]
    if candidates:
        return candidates[-1]
    raise TextBoundaryError("One word or grapheme exceeds the model's text budget; text was not cut")
