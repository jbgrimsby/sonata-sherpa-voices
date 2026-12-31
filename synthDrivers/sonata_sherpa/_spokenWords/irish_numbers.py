"""Bounded abstract Irish number reading from the existing Unicode rules.

This is numbering, not attributive/personal counting or temporal grammar.
No new rule data or third-party dependency is loaded.
"""
from decimal import Decimal
from functools import lru_cache
import re

def supports(language):
    return isinstance(language,str) and re.fullmatch(r'ga(?:[-_]Latn)?(?:[-_]IE)?',language,re.I) is not None

@lru_cache(maxsize=1)
def _engine():
    from .unicode_rbnf import RbnfEngine
    return RbnfEngine.for_language('ga')

def cardinal(value,language):
    if not supports(language):raise NotImplementedError('Irish Latin numbering locale not qualified')
    if isinstance(value,bool) or value!=int(value) or not 0<=value<=999:
        raise ValueError('Irish abstract cardinal qualified only for0..999')
    result=_engine().format_number(Decimal(int(value)),ruleset_names=['spellout-numbering']).text
    if not result.strip() or any(ch.isdecimal() for ch in result):
        raise ValueError('Irish numbering did not produce complete words')
    return result

def number_words(raw,language):
    if not re.fullmatch(r'(?:0|[1-9][0-9]{0,2})',raw):
        raise ValueError('Irish numbering requires canonical unsigned0..999')
    return cardinal(int(raw),language)
