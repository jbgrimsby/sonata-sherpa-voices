"""Literary Akusha-based Dargin: selected higher scales with retained explicit anchors.

Nineties and900 are independently corroborated in the2017 dictionary,
2005/2009 textbooks and2021 dialect study. See finite lexical provenance.
"""
LIMIT = 10**12
EXACT_VALUES = {100: 'даршал', 101: 'даршлим ца', 102: 'даршлим кӏел', 200: 'кӏидарш', 201: 'кӏидаршлим ца', 202: 'кӏидаршлим кӏел', 300: 'хӏябдарш', 400: 'авдарш', 500: 'шударш', 600: 'урегдарш', 700: 'верхӏдарш', 800: 'гехӏдарш', 1000: 'азир'}
EXACT_VALUES[900] = 'урчӏемдарш'
_UNITS = 'ца кӏел хӏябал авал шел урегал верхӏел гехӏел урчӏемал'.split()
_COMBINING_UNITS = 'цара кӏира хӏябра авра шура урегра верхӏра гехӏра урчӏемра'.split()
_TENS = 'вецӏал гъал хӏябцӏали авцӏали шуцӏали урегцӏали верхӏцӏали гехӏцӏали'.split()
_LINKING_TENS = 'вецӏну гъану хӏябцӏанну авцӏанну шуцӏанну урегцӏанну верхӏцӏанну гехӏцӏанну'.split()

_TENS.append('урчӏемцӏали')
_LINKING_TENS.append('урчӏемцӏанну')


def _dargin_higher(n):
    """Full coefficients and selected analogical high-loan lim joins."""
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион'), (1000, 'азир')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            prefix = '' if coefficient == 1 else cardinal(coefficient) + ' '
            parts.append(prefix + head + ('лим' if n else ''))
    if n:
        parts.append(cardinal(n))
    return ' '.join(parts)


def cardinal(n):
    if not isinstance(n,int)or isinstance(n,bool):
        raise ValueError('Strict integer cardinal')
    if n==100000:
        return 'даршал азир'
    if n in EXACT_VALUES:
        return EXACT_VALUES[n]
    if not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Dargin cardinal range')
    if n >= 10000:
        return _dargin_higher(n)
    if n>=1000:
        q,r=divmod(n,1000)
        head=('' if q==1 else cardinal(q)+' ')+'азир'
        return head+('лим '+cardinal(r) if r else '')
    if n>=100:
        q,r=divmod(n,100)
        head=EXACT_VALUES[q*100]
        return head if not r else ('дарш' if q==1 else head)+'лим '+cardinal(r)
    if n < 10:
        return _UNITS[n - 1]
    q, r = divmod(n, 10)
    return _LINKING_TENS[q - 1] + ' ' + _COMBINING_UNITS[r - 1] if r else _TENS[q - 1]
