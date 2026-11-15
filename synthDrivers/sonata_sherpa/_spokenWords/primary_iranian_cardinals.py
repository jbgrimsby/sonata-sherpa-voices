"""Bounded primary Iron Ossetian and Kurmanji rules, not related-language guesses.

Exact source variants and exclusions: sourced-lexical-data/iranian-cardinal-facts.json.
Positive Ossetian1..999999999 and Kurmanji1..999999999. Independent accepted digit tables remain unchanged.
"""
LIMITS = {'os': 1000000000, 'ku': 10**9}
_UNITS = {
    'os': 'иу дыууӕ ӕртӕ цыппар фондз ӕхсӕз авд аст фӕраст'.split(),
    'ku': 'yek du sê çar pênc şeş hevt heyşt neh'.split(),
}
_TEENS = {
    'os': 'дӕс иуӕндӕс дыууадӕс ӕртындӕс цыппӕрдӕс фынддӕс ӕхсӕрдӕс ӕвддӕс ӕстдӕс нудӕс'.split(),
    'ku': 'deh yanzdeh donzdeh sêzdeh çardeh panzdeh şanzdeh hîvdeh hîjdeh nozdeh'.split(),
}
_TENS = {
    'os': 'ссӕдз ӕртын цыппор фындзай ӕхсай ӕвдай ӕстай нӕуӕдз'.split(),
    'ku': 'bîst sî çil pêncî şêst hevtê heyştê nod'.split(),
}


def _kurmanji_millions(n):
    """Selected native million head; preserve old low spelling and joins."""
    coefficient, remainder = divmod(n, 10**6)
    head = 'milyonek' if coefficient == 1 else cardinal(coefficient, 'ku') + ' milyon'
    return head + (' û ' + cardinal(remainder, 'ku') if remainder else '')


def cardinal(n, code):
    if code not in LIMITS or not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMITS[code]:
        raise ValueError('Outside primary positive Iranian cardinal range')
    if code=='os' and n>=1000000:
        q,r=divmod(n,1000000)
        head=cardinal(q,code)+(' милуан'if q==1 else' милуаны')
        return head+(' '+cardinal(r,code)if r else'')
    if code=='os' and n>=1000:
        q,r=divmod(n,1000)
        head='мин'if q==1 else cardinal(q,code)+' мины'
        return head+(' '+cardinal(r,code)if r else'')
    if code=='ku' and n>=1000000:return _kurmanji_millions(n)
    if code=='ku' and n>=1000:
        q,r=divmod(n,1000)
        return ('hezar'if q==1 else cardinal(q,code)+' hezar')+(' û '+cardinal(r,code)if r else'')
    if n>=100:
        q,r=divmod(n,100)
        if code=='ku':head=['sed','dused','sêsed','çarsed','pêncsed','şeşsed','heftsed','heştsed','nehsed'][q-1]
        else:head=(_UNITS[code][q-1]+' 'if q>1 else'')+'сӕдӕ'
        return head+((' û 'if code=='ku'else' ')+cardinal(r,code)if r else'')
    if n < 10:
        return _UNITS[code][n - 1]
    if n < 20:
        return _TEENS[code][n - 10]
    q, r = divmod(n, 10)
    return _TENS[code][q - 2] + ((' û ' if code == 'ku' else ' ') + _UNITS[code][r - 1] if r else '')
