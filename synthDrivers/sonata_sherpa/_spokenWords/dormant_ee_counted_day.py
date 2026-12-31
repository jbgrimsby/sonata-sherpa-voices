"""Exact counted plural Ewe days; intentionally not imported by the driver.

Source pin: First Essentials 41da1f9082a426ea63c6827bdf26a18415c8b6b8.
CLDR 45 short duration-day, other/nominative form; counted-day context
cross-checked with Biblica OECS Daniel 1:12/14. The compact d suffix is a
project notation, not Ewe morphology. No singular, new lexicon, or acoustic claim.
"""

import re

from .unicode_rbnf.engine import NoRuleForNumberError


_FIELD = re.compile(r'([2-9]|[1-3][0-9]|40)d')
_TAG = re.compile(r'ee(?:[-_]Latn)?', re.IGNORECASE | re.ASCII)
_CARDINAL_ERRORS = (
    ValueError, ArithmeticError, TypeError, NotImplementedError,
    AssertionError, IndexError, KeyError, NoRuleForNumberError,
)


def render_counted_day(original, language, *, cardinal):
    """Decline outside the exact original field or with an incomplete cardinal."""
    if not isinstance(original, str) or not isinstance(language, str) or not _TAG.fullmatch(language):
        return None
    field = _FIELD.fullmatch(original)
    if field is None:
        return None
    try:
        word = cardinal(int(field[1]), language)
    except _CARDINAL_ERRORS:
        return None
    if not isinstance(word, str) or not word or word != word.strip() or any(ch.isdecimal() for ch in word):
        return None
    return '\u014bkeke ' + word
