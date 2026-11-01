"""Literary Akusha-based Dargin: positive1..99 and fourteen explicit anchors.

Nineties and900 are independently corroborated in the2017 dictionary,
2005/2009 textbooks and2021 dialect study. See finite lexical provenance.
"""
LIMIT = 100
EXACT_VALUES = {100: 'даршал', 101: 'даршим ца', 102: 'даршим кӏел', 200: 'кӏидарш', 201: 'кӏидаршим ца', 202: 'кӏидаршим кӏел', 300: 'хӏябдарш', 400: 'авдарш', 500: 'шударш', 600: 'урегдарш', 700: 'верхӏдарш', 800: 'гехӏдарш', 1000: 'азир'}
EXACT_VALUES[900] = 'урчӏемдарш'
_UNITS = 'ца кӏел хӏябал авал шел урегал верхӏел гехӏел урчӏемал'.split()
_COMBINING_UNITS = 'цара кӏира хӏябра авра шура урегра верхӏра гехӏра урчӏемра'.split()
_TENS = 'вецӏал гъал хӏябцӏали авцӏали шуцӏали урегцӏали верхӏцӏали гехӏцӏали'.split()
_LINKING_TENS = 'вецӏну гъану хӏябцӏанну авцӏанну шуцӏанну урегцӏанну верхӏцӏанну гехӏцӏанну'.split()

_TENS.append('урчӏемцӏали')
_LINKING_TENS.append('урчӏемцӏанну')


def cardinal(n):
    if not isinstance(n,int)or isinstance(n,bool):
        raise ValueError('Strict integer cardinal')
    if n in EXACT_VALUES:
        return EXACT_VALUES[n]
    if not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Dargin cardinal range')
    if n < 10:
        return _UNITS[n - 1]
    q, r = divmod(n, 10)
    return _LINKING_TENS[q - 1] + ' ' + _COMBINING_UNITS[r - 1] if r else _TENS[q - 1]
