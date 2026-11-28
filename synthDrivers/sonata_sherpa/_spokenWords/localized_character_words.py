"""Self-contained licensed character identities, independent of NVDA dictionaries.

See LICENSE-localized-character-words.txt and the bundled provenance/source JSON.
"""
from functools import lru_cache
from pathlib import Path
import json
import re
import unicodedata


@lru_cache(maxsize=1)
def _data():
    try:
        data = json.loads(Path(__file__).with_name('localized-character-words.json').read_text(encoding='utf8'))
        return data['locales'] if isinstance(data, dict) and data.get('schema') == 1 and isinstance(data.get('locales'), dict) else {}
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        # Corrupt/missing add-on data must not crash speech. Package validation
        # requires the file; the existing unsupported-input path remains safe.
        return {}


@lru_cache(maxsize=1)
def _primary_data():
    try:
        data = json.loads(Path(__file__).with_name('primary-character-words.json').read_text(encoding='utf8'))
        return data['locales'] if isinstance(data, dict) and data.get('schema') == 1 and isinstance(data.get('locales'), dict) else {}
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return {}


@lru_cache(maxsize=1)
def _supplemental_data():
    """Pinned NVDA descriptions for previously unresolved alphabetic units."""
    try:
        data = json.loads(Path(__file__).with_name('supplemental-character-words.json').read_text(encoding='utf8'))
        return data['locales'] if isinstance(data, dict) and data.get('schema') == 1 and isinstance(data.get('locales'), dict) else {}
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return {}


@lru_cache(maxsize=1)
def _coverage_data():
    """Reviewed explicit-character repairs; no installed dictionary reads."""
    try:
        data = json.loads(Path(__file__).with_name('coverage-character-words.json').read_text(encoding='utf8'))
        return data['locales'] if isinstance(data, dict) and data.get('schema') == 1 and isinstance(data.get('locales'), dict) else {}
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return {}


def _locale_candidates(language):
    locale = str(language or '').replace('-', '_')
    if not re.fullmatch(r'[A-Za-z]{2,3}(?:_[A-Za-z0-9]{2,8})*', locale):
        return ()
    parts = locale.split('_');parts[0] = parts[0].lower()
    if len(parts) > 1 and len(parts[-1]) == 2:parts[-1] = parts[-1].upper()
    return tuple(dict.fromkeys(('_'.join(parts), parts[0])))


def maximum_unit_length(language):
    """Bound matching to explicit bundled units, including native multigraphs."""
    maximum = 1
    for candidate in _locale_candidates(language):
        for source in (_data, _primary_data, _supplemental_data, _coverage_data):
            entries = source().get(candidate, {})
            if not isinstance(entries, dict):continue
            for unit, record in entries.items():
                if (isinstance(unit, str) and 1 < len(unit) <= 16
                        and isinstance(record, dict)
                        and isinstance(record.get('words'), str) and record['words']
                        and isinstance(record.get('kind'), str)):
                    maximum = max(maximum, len(unit))
    return maximum


def lookup(unit, language, app_dir=None):
    """app_dir is an ignored compatibility argument; no external path is read."""
    key = unicodedata.normalize('NFC', unit)
    for candidate in _locale_candidates(language):
        for source in (_data, _primary_data, _supplemental_data, _coverage_data):
            entries = source().get(candidate, {})
            record = entries.get(key) if isinstance(entries, dict) else None
            if isinstance(record, dict) and isinstance(record.get('words'), str) and record['words'] and isinstance(record.get('kind'), str):
                return record['words'], candidate, record['kind']
    return None
