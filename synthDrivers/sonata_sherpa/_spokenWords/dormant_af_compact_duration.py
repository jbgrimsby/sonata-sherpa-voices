"""Afrikaans counted HhMm, staged and deliberately not registered.

Independent implementation of the bounded behavior pinned in First Essentials
2e09baa01c0512cb724627fd69f3ad600d541951. The caller must supply the original
complete field and the existing Speech cardinal provider; no normalization,
text routing, default activation, or dependency on First at runtime.
"""

import re

from .unicode_rbnf.engine import NoRuleForNumberError


_FIELD = re.compile(r'(?P<hours>[1-9][0-9]?)h(?P<mins>[1-9]|[1-5][0-9])m')
_TAG = re.compile(r'af(?:[-_]Latn)?', re.IGNORECASE | re.ASCII)
_CARDINAL_ERRORS = (
    ValueError, ArithmeticError, TypeError, NotImplementedError,
    AssertionError, IndexError, KeyError, NoRuleForNumberError,
)


def render_compact_duration(original, language, *, cardinal):
    """Return the counted elapsed phrase, or decline without touching input."""
    if not isinstance(original, str) or not isinstance(language, str) or not _TAG.fullmatch(language):
        return None
    field = _FIELD.fullmatch(original)
    if field is None:
        return None
    hours, minutes = int(field['hours']), int(field['mins'])
    try:
        hour_word = cardinal(hours, language)
        minute_word = cardinal(minutes, language)
    except _CARDINAL_ERRORS:
        return None
    if not all(isinstance(term, str) and term and term == term.strip()
               and not any(ch.isdecimal() for ch in term)
               for term in (hour_word, minute_word)):
        return None
    minute_unit = 'minuut' if minutes == 1 else 'minute'
    return f'{hour_word} uur en {minute_word} {minute_unit}'
