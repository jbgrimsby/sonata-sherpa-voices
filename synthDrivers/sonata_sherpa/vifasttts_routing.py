"""Bounded ViFastTts-only English admission, before shared speech planning.

No model/session/native imports. Reuses the pinned Vietnamese frontend and the
already bundled Apache-2.0 Misaki English dictionaries; no new language model.
Native Vietnamese syllables and marked/unknown words always retain their voice.
"""
from functools import lru_cache
import importlib
import importlib.util
import json
from pathlib import Path
import sys

import regex

BASE = Path(__file__).resolve().parent
_WORD = regex.compile(r"\p{L}[\p{L}\p{M}]*(?:['’]\p{L}[\p{L}\p{M}]*)*")
_LEXICAL = regex.compile(r"[\p{L}\p{M}\p{Nd}]")
_BETWEEN = regex.compile(r"[\s.,;:!?…\"'()\[\]{}\-–—/]*")
_TRAILING = '.,;:!?…\"\'’”)]}»›'


@lru_cache(maxsize=1)
def _frontend():
    # The vendored frontend already uses this private absolute namespace in
    # the helper. Register only its exact local package, never alter sys.path.
    root = BASE / '_vifasttts'
    package = sys.modules.get('_vifasttts')
    if package is not None and Path(package.__file__).resolve() != root / '__init__.py':
        raise ImportError('Unexpected private ViFastTts frontend origin')
    if package is None:
        spec = importlib.util.spec_from_file_location('_vifasttts', root / '__init__.py',
                                                      submodule_search_locations=[str(root)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = package
        spec.loader.exec_module(package)
    pipeline = importlib.import_module('_vifasttts.frontend.pipeline')
    syllables = importlib.import_module('_vifasttts.frontend.syllable')
    normalizer = importlib.import_module('_vifasttts.frontend.normalizer')
    overrides = json.loads((root / 'overrides_tech_vi.json').read_text(encoding='utf-8'))
    phrases = {k: v for k, v in overrides.items() if not regex.fullmatch(r'[A-Za-zÀ-ỹĐđ]+', k)}
    options = normalizer.NormalizerOptions(dialect='north', exact_overrides=phrases, english_overrides=overrides)
    return syllables.safe_parse_syllable, pipeline.parse_text, options


@lru_cache(maxsize=1)
def _english_words():
    words = set()
    data = BASE.parents[1] / 'libs/sanotts/g2p_data'
    for name in ('us_gold.json',):
        path = data / name
        if path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('English admission dictionary exceeds its bound')
        mapping = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(mapping, dict) or len(mapping) > 200_000:
            raise ValueError('Invalid English admission dictionary')
        words.update(k.casefold() for k in mapping if isinstance(k, str))
    return frozenset(words)


@lru_cache(maxsize=2048)
def _kind(token):
    if not token.isascii() or len(token) > 64:
        return 0  # Do not reinterpret accented/combining-mark Vietnamese.
    native, parse, options = _frontend()
    if native(token) is not None:
        return 0  # An ordinary Vietnamese syllable wins, including ASCII ones.
    word = token.casefold().replace('’', "'")
    known = _english_words()
    candidates = {word}
    # Only dictionary-backed regular forms, not an unrestricted suffix guess.
    if word.endswith('ed') and len(word) > 4:
        candidates.update((word[:-1], word[:-2]))
    if word.endswith('ing') and len(word) > 5:
        candidates.update((word[:-3], word[:-3] + 'e'))
    if word.endswith('s') and len(word) > 3:
        candidates.add(word[:-1])
    if not candidates.intersection(known):
        return 0  # Unknown/proper/invalid Vietnamese keeps ordinary safe recovery.
    parsed = parse(token, options=options, resolve_oov=True)
    return 2 if any(p.status.value != 'VALID' for p in parsed) else 1


def english_spans(text):
    """Return exact (English, text) spans outside native Vietnamese syllables.

    A dictionary word is supporting evidence, not a general language detector.
    Never move a valid Vietnamese syllable, split a marked word, replace text,
    run a native engine, or scan the page. Oversized/missing-data inputs retain
    the existing request-level eSpeak recovery rather than guessed boundaries.
    """
    if not text or len(text) > 16_384:
        return [(False, text)]
    matches = list(_WORD.finditer(text))
    if len(matches) > 512:
        return [(False, text)]
    try:
        kinds = [_kind(m[0]) for m in matches]
    except (OSError, ValueError, ImportError):
        return [(False, text)]
    ranges = []
    i = 0
    while i < len(matches):
        if not kinds[i]:
            i += 1
            continue
        end = i + 1
        while end < len(matches) and kinds[end] and _BETWEEN.fullmatch(text[matches[end - 1].end():matches[end].start()]):
            end += 1
        # Route supported English respellings too. Otherwise NVDA splitting
        # 'Support for' from 'modern Windows' at an index changes the policy,
        # and the same English phrase is unnecessarily voiced by two models.
        if any(kinds[i:end]):
            start, stop = matches[i].start(), matches[end - 1].end()
            if not ranges and not _LEXICAL.search(text[:start]):
                start = 0
            while stop < len(text) and text[stop] in _TRAILING:
                stop += 1
            if not _LEXICAL.search(text[stop:]):
                stop = len(text)
            ranges.append((start, stop))
        i = end
    parts = []
    cursor = 0
    for start, stop in ranges:
        if start > cursor:
            parts.append((False, text[cursor:start]))
        parts.append((True, text[start:stop]))
        cursor = stop
    if cursor < len(text):
        parts.append((False, text[cursor:]))
    return parts or [(False, text)]
