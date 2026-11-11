"""Abaza abstract/socially-passive ordinary1..20999.

1956 Russian-Abaza dictionary grammar appendix, printed616-618.
Explicit class series and vigesimal composition; no human-class inference.
"""
LIMIT = 21000
_LOW = ('закӏы гӏвба хпа пщба хвба цба быжьба агӏба жвба жваба '
        'жвиз жвыгӏв жвах жвипщ жвыхв жвиц жвибыжь жвагӏ жвежв').split()
_HEADS = ('гӏважва', 'гӏвынгӏважва', 'хынгӏважва', 'пщынгӏважва')
_LINKS = ('гӏважви', 'гӏвынгӏважви', 'хынгӏважви', 'пщынгӏважви')


_HUNDRED_LINKS = {1: 'шви', 2: 'гӏвышви', 3: 'хышви', 4: 'пщышви', 5: 'хвышви', 6: 'цышви', 7: 'быжьшви', 8: 'агӏшви', 9: 'жвшви'}


_UPPER_HUNDREDS = {400: 'пщышв', 500: 'хвышв', 600: 'цышв', 700: 'быжьшвы', 800: 'агӏшвы', 900: 'жвшвы'}


_THOUSAND_HEADS = {1: 'зкьы', 2: 'гӏвынзыкь', 3: 'хынзыкь', 4: 'пщынзыкь', 5: 'хвынзыкь', 6: 'цынзыкь', 7: 'быжьнзыкь', 8: 'агӏнызыкь', 9: 'жвнызыкь', 10: 'жванзыкь', 11: 'жвизнызыкь', 12: 'жвыгӏвынзыкь', 13: 'жвахынзыкь', 14: 'жвипщынзыкь', 15: 'жвыхвынзыкь', 16: 'жвицынзыкь', 17: 'жвибыжьнызыкь', 18: 'жвагӏнызыкь', 19: 'жвежвнызыкь', 20: 'гӏважванызыкь'}
_THOUSAND_LINKS = {1: 'зкьи', 2: 'гӏвынзыкьи', 3: 'хынзыкьи', 4: 'пщынзыкьи', 5: 'хвынзыкьи', 6: 'цынзыкьи', 7: 'быжьнзыкьи', 8: 'агӏнызыкьи', 9: 'жвнызыкьи', 10: 'жванзыкьи', 11: 'жвизнызыкьи', 12: 'жвыгӏвынзыкьи', 13: 'жвахынзыкьи', 14: 'жвипщынзыкьи', 15: 'жвыхвынзыкьи', 16: 'жвицынзыкьи', 17: 'жвибыжьнызыкьи', 18: 'жвагӏнызыкьи', 19: 'жвежвнызыкьи', 20: 'гӏважванызыкьи'}


def cardinal(n):
    if isinstance(n,int) and not isinstance(n,bool) and 1000<=n<21000:
        q,r=divmod(n,1000)
        return _THOUSAND_HEADS[q] if not r else _THOUSAND_LINKS[q]+' '+('закӏ' if r==1 else cardinal(r))
    if isinstance(n,int) and not isinstance(n,bool) and n in _UPPER_HUNDREDS:
        return _UPPER_HUNDREDS[n]
    if isinstance(n,int) and not isinstance(n,bool) and n in (200,300):
        return {200:'гӏвышв',300:'хышв'}[n]
    if isinstance(n,int) and not isinstance(n,bool) and n==1000:
        return 'зкьы'
    if isinstance(n,int) and not isinstance(n,bool) and 100<n<1000 and n%100:
        q,r=divmod(n,100)
        return _HUNDRED_LINKS[q]+' '+('закӏ' if r==1 else cardinal(r))
    if not isinstance(n, int) or isinstance(n, bool) or not (1 <= n < LIMIT or n == 100):
        raise ValueError('Outside verified positive Abaza cardinal range')
    if n == 100:return 'швкӏы'
    if n < 20:
        return _LOW[n - 1]
    q, r = divmod(n, 20)
    if not r:
        return _HEADS[q - 1]
    return _LINKS[q - 1] + ' ' + ('закӏ' if r == 1 else _LOW[r - 1])
