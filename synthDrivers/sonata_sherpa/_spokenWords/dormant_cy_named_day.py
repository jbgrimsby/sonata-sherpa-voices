"""Plain yearless Welsh Gregorian dates; not imported by the driver.

Source pin: First Essentials 3282fc180dfa056ba9943dbbd9395dea5fbbfb39.
Only the qualified article/ordinal and input/post-o month facts are retained.
Bangor and Canolfan Peniarth corroborate the spoken forms; Welsh Government
style guidance and CLDR 45 wide Gregorian months support the written frame.
No year renderer, source assets, or acoustic claim.
"""

from datetime import date
import re


_DAYS = (
    'y cyntaf', 'yr ail', 'y trydydd', 'y pedwerydd', 'y pumed', 'y chweched',
    'y seithfed', 'yr wythfed', 'y nawfed', 'y degfed', 'yr unfed ar ddeg',
    'y deuddegfed', 'y trydydd ar ddeg', 'y pedwerydd ar ddeg', 'y pymthegfed',
    'yr unfed ar bymtheg', 'yr ail ar bymtheg', 'y deunawfed', 'y pedwerydd ar bymtheg',
    'yr ugeinfed', 'yr unfed ar hugain', 'yr ail ar hugain', 'y trydydd ar hugain',
    'y pedwerydd ar hugain', 'y pumed ar hugain', 'y chweched ar hugain',
    'y seithfed ar hugain', 'yr wythfed ar hugain', 'y nawfed ar hugain',
    'y degfed ar hugain', 'yr unfed ar ddeg ar hugain',
)
_MONTHS = (
    ('Ionawr', 'Ionawr'), ('Chwefror', 'Chwefror'), ('Mawrth', 'Fawrth'),
    ('Ebrill', 'Ebrill'), ('Mai', 'Fai'), ('Mehefin', 'Fehefin'),
    ('Gorffennaf', 'Orffennaf'), ('Awst', 'Awst'), ('Medi', 'Fedi'),
    ('Hydref', 'Hydref'), ('Tachwedd', 'Dachwedd'), ('Rhagfyr', 'Ragfyr'),
)
_POST_O = {original: (index, spoken) for index, (original, spoken) in enumerate(_MONTHS, 1)}
_FIELD = re.compile(r'([1-9]|[12][0-9]|3[01]) (' + '|'.join(map(re.escape, _POST_O)) + r')')
_TAG = re.compile(r'cy(?:[-_]Latn)?', re.IGNORECASE | re.ASCII)


def render_named_day(original, language):
    """Render only a complete, exact, unmutated day/month input or decline."""
    if not isinstance(original, str) or not isinstance(language, str) or not _TAG.fullmatch(language):
        return None
    field = _FIELD.fullmatch(original)
    if field is None:
        return None
    day = int(field[1])
    month, spoken = _POST_O[field[2]]
    try:
        # Admit yearless 29 February as conditional, without conveying 2000.
        date(2000, month, day)
    except ValueError:
        return None
    return f'{_DAYS[day - 1]} o {spoken}'
