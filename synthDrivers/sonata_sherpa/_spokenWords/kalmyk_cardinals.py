"""Primary Kalmyk decimal composition with a selected multiplicative million register.

Modern lexical forms and source rules: sourced-lexical-data/kalmyk-cardinal-facts.json.
One loses final n before a scale; ordinary final units retain it.
"""
LIMIT = 10**9
_UNITS = 'негн хойр һурвн дөрвн тавн зурһан долан нәәмн йисн'.split()
_TENS = 'арвн хөрн һучн дөчн тәвн җирн далн найн йирн'.split()


def _before_scale(text):
    return text[:-1] if text.endswith('негн') else text


def _group(n):
    if n < 10:
        return _UNITS[n - 1]
    if n < 100:
        q, r = divmod(n, 10)
        return _TENS[q - 1] + (' ' + _UNITS[r - 1] if r else '')
    q, r = divmod(n, 100)
    head = 'зун' if q == 1 else _before_scale(_group(q)) + ' зун'
    return head + (' ' + _group(r) if r else '')


def _kalmyk_millions(n):
    """Keep the old counting register and exact terminal-one scale form."""
    coefficient, remainder = divmod(n, 10**6)
    head = 'сай' if coefficient == 1 else _before_scale(_group(coefficient)) + ' сай'
    return head + (' ' + cardinal(remainder) if remainder else '')


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Kalmyk cardinal range')
    if n >= 10**6:
        return _kalmyk_millions(n)
    if n < 1000:
        return _group(n)
    q, r = divmod(n, 1000)
    head = 'миңһн' if q == 1 else _before_scale(_group(q)) + ' миңһн'
    return head + (' ' + _group(r) if r else '')
