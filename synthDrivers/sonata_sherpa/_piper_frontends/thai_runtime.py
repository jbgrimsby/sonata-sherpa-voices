"""Bounded Thai work, following NVDATH's issue #3 latency findings.

No global re monkeypatch or dummy dependency modules. Only the private TLTK
core uses this cache. Text order is unchanged; bounded dictionary boundaries
replace guessed offsets and leading-vowel positions.
"""
from functools import lru_cache
import re
from text_boundaries import safe_cut, TextBoundaryError


class CachedRegex:
    @staticmethod
    @lru_cache(maxsize=4096)
    def compile(pattern, flags=0):
        return re.compile(pattern, flags)

    @classmethod
    def match(cls, pattern, string, flags=0):
        return cls.compile(pattern, flags).match(string)

    @classmethod
    def search(cls, pattern, string, flags=0):
        return cls.compile(pattern, flags).search(string)

    @classmethod
    def sub(cls, pattern, repl, string, count=0, flags=0):
        return cls.compile(pattern, flags).sub(repl, string, count)

    @classmethod
    def split(cls, pattern, string, maxsplit=0, flags=0):
        return cls.compile(pattern, flags).split(string, maxsplit)


def text_chunks(text, cancel_check=None):
    # Plan the complete bounded request before any frontend/inference output.
    # A later over-budget word must not cause prefix audio followed by replay.
    cancelled = cancel_check or (lambda: False)
    chunks = []
    start = 0
    number = 0
    while start < len(text):
        if cancelled():
            return []
        limit = (16, 32, 60)[min(number, 2)]
        try:
            end = start + safe_cut(text[start:start + 188], limit)
        except TextBoundaryError:
            # 16/32 are startup targets, not permission to sever a longer word.
            # The TLTK hard ceiling stays 60, never an unbounded whole run.
            if limit == 60:
                raise
            end = start + safe_cut(text[start:start + 188], 60)
        chunk = text[start:end]
        if chunk.strip():
            chunks.append(chunk)
        start = end
        number += 1
    return chunks
