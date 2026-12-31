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


def _script_allowed(record, language):
    """Optional per-record script bound; old unannotated data is unchanged."""
    expected=record.get('script')
    if expected is None:return True
    if not isinstance(expected,str) or len(expected)!=4 or not expected.isalpha():return False
    parts=str(language).replace('-','_').split('_')
    # A BCP47 script occupies the position immediately after the language;
    # later Unicode extension values such as u-nu-latn are not script tags.
    script=parts[1] if len(parts)>1 and len(parts[1])==4 and parts[1].isalpha() else None
    return script is None or script.casefold()==expected.casefold()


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
                        and isinstance(record.get('kind'), str) and _script_allowed(record,language)):
                    maximum = max(maximum, len(unit))
    return maximum


def _input_allowed(record, unit, key, language, original_text):
    """Optional narrow admission metadata; old records keep their behavior."""
    locales = record.get('exactLocales')
    if locales is not None:
        if not isinstance(locales, list) or not all(isinstance(v, str) for v in locales):
            return False
        tag = str(language).replace('-', '_').casefold()
        if tag not in {v.replace('-', '_').casefold() for v in locales}:
            return False
    if 'exactScalarOnly' in record and type(record['exactScalarOnly']) is not bool:
        return False
    if 'allowOuterSpaces' in record and type(record['allowOuterSpaces']) is not bool:
        return False
    if record.get('exactScalarOnly') is True:
        source = unit if original_text is None else original_text
        # Optional exact CharacterMode records may accept native symbol padding.
        # This is not a no-match witness; only ASCII edge spaces are ignored,
        # never another character, normalization difference or attached mark.
        if record.get('allowOuterSpaces') is True and isinstance(source,str):
            source = source.strip(' ')
        if not isinstance(source, str) or len(source) != 1 or source != unit or unit != key:
            return False
    return True


def lookup(unit, language, app_dir=None, *, original_text=None):
    """app_dir is an ignored compatibility argument; no external path is read."""
    key = unicodedata.normalize('NFC', unit)
    for candidate in _locale_candidates(language):
        for source in (_data, _primary_data, _supplemental_data, _coverage_data):
            entries = source().get(candidate, {})
            record = entries.get(key) if isinstance(entries, dict) else None
            if (isinstance(record, dict) and isinstance(record.get('words'), str) and record['words']
                    and isinstance(record.get('kind'), str) and _script_allowed(record,language)
                    and _input_allowed(record,unit,key,language,original_text)):
                return record['words'], candidate, record['kind']
    return None
