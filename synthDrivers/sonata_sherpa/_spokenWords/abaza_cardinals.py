"""Abaza abstract/socially-passive counting, positive 1..99.

1956 Russian-Abaza dictionary grammar appendix, printed616-618.
Explicit class series and vigesimal composition; no human-class inference.
"""
LIMIT = 100
_LOW = ('закӏы гӏвба хпа пщба хвба цба быжьба агӏба жвба жваба '
        'жвиз жвыгӏв жвах жвипщ жвыхв жвиц жвибыжь жвагӏ жвежв').split()
_HEADS = ('гӏважва', 'гӏвынгӏважва', 'хынгӏважва', 'пщынгӏважва')
_LINKS = ('гӏважви', 'гӏвынгӏважви', 'хынгӏважви', 'пщынгӏважви')


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside verified positive Abaza cardinal range')
    if n < 20:
        return _LOW[n - 1]
    q, r = divmod(n, 20)
    if not r:
        return _HEADS[q - 1]
    return _LINKS[q - 1] + ' ' + ('закӏ' if r == 1 else _LOW[r - 1])
