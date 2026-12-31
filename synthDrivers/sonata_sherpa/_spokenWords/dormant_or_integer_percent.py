"""Staged standalone Odia integer percentage, deliberately unregistered.

Source facts and exact range follow First Essentials 755cecdf and 674b0ccc.
No runtime import of First, normalization, provider policy or API.
"""

import re

from .unicode_rbnf.engine import NoRuleForNumberError


_PERCENT = re.compile(r'(100|[1-9][0-9]?|0)%')
_ODIA = re.compile(r'or(?:[-_]Orya)?', re.ASCII | re.IGNORECASE)
_UNIT = 'ପ୍ରତିଶତ'
_CARDINAL_ERRORS = (
    ValueError, ArithmeticError, TypeError, NotImplementedError,
    AssertionError, IndexError, KeyError, NoRuleForNumberError,
)


def render_integer_percent(original, language, *, cardinal):
    """Use the retained Speech cardinal for one original qualified field."""
    if not isinstance(original, str) or not isinstance(language, str) or not _ODIA.fullmatch(language):
        return None
    match = _PERCENT.fullmatch(original)
    if match is None:
        return None
    try:
        quantity = cardinal(int(match[1]), language)
    except _CARDINAL_ERRORS:
        return None
    if (not isinstance(quantity, str) or not quantity or quantity.strip() != quantity
            or any(ch.isdecimal() for ch in quantity)):
        return None
    return f'{quantity} {_UNIT}'
