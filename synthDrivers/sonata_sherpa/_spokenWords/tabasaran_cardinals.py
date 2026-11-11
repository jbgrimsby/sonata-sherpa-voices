"""Selected literary decimal citation counts, positive 1..999999999999.

Facts: sourced-lexical-data/tabasaran-cardinal-facts.json. Ordinary low forms
use the source's b-series. A counted thousand selects d-sensitive coefficient
forms, unlike million/billion; invariant decades/hundreds stay invariant.
The double-n million link follows independent publisher rule/usage; the
teacher's single-n variant remains documented. q1 bare scales/coefficients extend
the cited own-language rule. This is not general noun/class agreement.
Existing digit spelling is deliberately independent.
"""

LIMIT = 10**12
_B = ('', 'саб', 'кьюб', 'шубуб', 'юкьуб', 'хьуб', 'йирхьуб', 'ургуб',
      'миржиб', 'урчӏвуб', 'йицӏуб')
_D = ('', 'сад', 'кьюд', 'шубуд', 'юкьуд', 'хьуд', 'йирхьуд', 'ургуд',
      'миржид', 'урчӏвуд', 'йицӏуд')
_TENS = ('', 'йицӏуб', 'къаб', 'сумчӏур', 'ягъчӏвур', 'хьуцӏур',
         'йирхьцӏур', 'ургцӏур', 'миржцӏур', 'урчӏвцӏур')
_HUNDREDS = ('', 'варж', 'кьюдварж', 'шубудварж', 'юкьудварж',
             'хьудварж', 'йирхьудварж', 'ургудварж', 'миржидварж', 'урчӏвудварж')
_SCALES = ((10**9, 'миллиард', 'миллиардна'),
           (10**6, 'миллион', 'миллионна'),
           (1000, 'агъзур', 'агъзурна'))


def _group(n, thousand_coefficient=False):
    """One nonzero three-place block, with its terminal class choice only."""
    units = _D if thousand_coefficient else _B
    if n <= 10:
        return units[n]
    if n < 20:
        return 'йицӏи' + units[n - 10]
    if n < 100:
        q, r = divmod(n, 10)
        head = _TENS[q]
        if not r:
            return 'къад' if q == 2 and thousand_coefficient else head
        link = 'къанна' if q == 2 else head + 'на'
        return link + ' ' + units[r]
    q, r = divmod(n, 100)
    head = _HUNDREDS[q]
    return head + ('на ' + _group(r, thousand_coefficient) if r else '')


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside selected positive Tabasaran counting range')
    parts = []
    for scale, head, linked in _SCALES:
        q, n = divmod(n, scale)
        if q:
            coefficient = '' if q == 1 else _group(q, scale == 1000) + ' '
            parts.append(coefficient + (linked if n else head))
    if n:
        parts.append(_group(n))
    return ' '.join(parts)
