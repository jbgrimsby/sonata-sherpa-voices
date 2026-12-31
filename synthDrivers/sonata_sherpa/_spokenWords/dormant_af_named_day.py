"""Standalone yearless Afrikaans Gregorian day/month; never imported by the driver.

Behavioral pin: First Essentials 31641b3c3a3f25c0a3e14112343f755efa2cce19.
Du Plessis/Potgieter, Afrikaans vir Engelssprekendes II, section 6, printed
p. 96 (PDF p. 100): cardinal in the plain frame, ordinal after the article.
Stellenbosch Taalsentrum Basiese Afrikaans vlak 1, printed/PDF p. 14:
full month names. No source text or assets bundled; no acoustic claim.
"""

from datetime import date
import re

from .unicode_rbnf.engine import NoRuleForNumberError


_MONTHS = (
    'Januarie', 'Februarie', 'Maart', 'April', 'Mei', 'Junie',
    'Julie', 'Augustus', 'September', 'Oktober', 'November', 'Desember',
)
_FIELD = re.compile(r'([1-9]|[12][0-9]|3[01]) (' + '|'.join(_MONTHS) + r')')
_TAG = re.compile(r'af(?:[-_]Latn)?', re.IGNORECASE | re.ASCII)
_CARDINAL_ERRORS = (
    ValueError, ArithmeticError, TypeError, KeyError, IndexError,
    NotImplementedError, AssertionError, NoRuleForNumberError,
)


def render_named_day(original, language, *, cardinal):
    """Render the exact complete field via Speech's supplied cardinal, or decline."""
    if not isinstance(original, str) or not isinstance(language, str) or not _TAG.fullmatch(language):
        return None
    field = _FIELD.fullmatch(original)
    if field is None:
        return None
    day, month = int(field[1]), field[2]
    try:
        # Leap-year validation admits 29 February without emitting/implying a year.
        date(2000, _MONTHS.index(month) + 1, day)
        word = cardinal(day, language)
    except _CARDINAL_ERRORS:
        return None
    if not isinstance(word, str) or not word or word != word.strip() or any(ch.isdecimal() for ch in word):
        return None
    return f'{word} {month}'
