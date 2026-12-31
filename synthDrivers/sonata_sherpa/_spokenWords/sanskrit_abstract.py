"""Qualified exact standalone abstract counts,not Sanskrit noun agreement."""
import json
from pathlib import Path
import re

_DATA=json.loads((Path(__file__).parent/'sourced-lexical-data/sanskrit-abstract-points1129.json').read_text(encoding='utf8'))
WORDS=_DATA['words']
_TAG=re.compile(r'sa(?:[-_]Deva)?\Z',re.I)


def native_field(raw):
    return (isinstance(raw,str) and 1<=len(raw)<=3
            and all('\u0966'<=c<='\u096f' for c in raw)
            and ''.join(str(ord(c)-0x966) for c in raw) in WORDS)


def supports(language):
    return isinstance(language,str) and _TAG.fullmatch(language)is not None


def cardinal(value,language):
    if not supports(language):raise NotImplementedError('Only qualified Sanskrit Devanagari abstract points')
    if type(value)is not int or str(value)not in WORDS:raise ValueError('Unqualified Sanskrit abstract point')
    return WORDS[str(value)]


def number_words(raw,language):
    if not supports(language):raise NotImplementedError('Unqualified Sanskrit script/tag')
    key=raw
    # A separate whole-field gate owns only Devanagari Nd0..9,never mixed
    # scripts/ASCII,leading-zero fields or general digit/spelling fallback.
    if isinstance(raw,str) and 1<=len(raw)<=3 and all('\u0966'<=c<='\u096f' for c in raw):
        key=''.join(str(ord(c)-0x966)for c in raw)
    if key not in WORDS:raise ValueError('Only canonical bare qualified points')
    return WORDS[key]


def convert(text,language,options):
    if supports(language) and options.get('numbers'):
        try:return number_words(text,language)
        except (ValueError,TypeError):return text
    return text
