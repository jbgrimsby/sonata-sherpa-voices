"""Literal primary-source low counting tables; no inferred higher composition.

Manipuri CIIL/NCERT2024pp52-53; Kabardian attributed2008phrasebook table;
Tsakhur Isaev2004pp8-9. See primary-low-cardinal-facts.json for source limits.
Independent digit tables are deliberately separate and unchanged.
"""
TABLES = {
 'mni': ('ꯑꯃ ꯑꯅꯤ ꯑꯍꯨꯝ ꯃꯔꯤ ꯃꯉꯥ ꯇꯔꯨꯛ ꯇꯔꯦꯠ ꯅꯤꯄꯥꯟ ꯃꯥꯄꯟ ꯇꯔꯥ '
         'ꯇꯔꯥꯃꯥꯊꯣꯏ ꯇꯔꯥꯅꯤꯊꯣꯏ ꯇꯔꯥꯍꯨꯝꯗꯣꯏ ꯇꯔꯥꯃꯔꯤ ꯇꯔꯥꯃꯉꯥ '
         'ꯇꯔꯥꯇꯔꯨꯛ ꯇꯔꯥꯇꯔꯦꯠ ꯇꯔꯥꯅꯤꯄꯥꯟ ꯇꯔꯥꯃꯥꯄꯟ ꯀꯨꯟ').split(),
 'kbd': ('зы тӏу щы плӏы тху хы блы и бгъу пщӏы пщыкӏуз пщыкӏутӏ '
         'пщыкӏущ пщыкӏуплӏ пщыкӏутху пщыкӏух пщыкӏубл пщыкӏуий пщыкӏубгъу тӏощӏ').split()
         + ['тӏощӏрэ зырэ', 'тӏощӏрэ тӏурэ'],
 'tkr': ('са кьоӏд хьебыд ёкьуд хъод йихьыд йигӏыд молед ючӏуӏд йицӏыд '
         'йицӏысад йицӏыкъваӏд йицӏыхьебад йицӏыёкъад йицӏыхъод йицӏыйихьыд '
         'йицӏыйигӏад йицӏымолед йицӏыючӏаӏд къад').split(),
}


def cardinal(n, language):
    values = TABLES[language]
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(values):
        raise ValueError('Outside literal primary cardinal table')
    return values[n - 1]
