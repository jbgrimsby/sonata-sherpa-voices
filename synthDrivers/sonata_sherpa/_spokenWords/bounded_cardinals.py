"""Independently authored, unsigned cardinal rules from cited linguistic facts.

Scope and citations: sourced-lexical-data/bounded-cardinal-provenance.json.
ba/cv delegate to structurally adapted, attributed Unicode CLDR data.
Other rules are independently authored. Bounded integer inputs only. Unsupported
signs, decimal fractions and unresearched scales raise for the existing fallback.
"""

ENABLED = frozenset({'eu', 'fy', 'tt', 'uz', 'tk', 'ast', 'an', 'oc', 'ba', 'cv', 'kv', 'udm', 'mhr', 'mrj', 'mdf', 'myv', 'kum', 'gag', 'kaa', 'av', 'agx', 'nog', 'kjh', 'tyv', 'crh', 'krc', 'sty', 'sah', 'os', 'ku', 'xal', 'lbe', 'lez', 'dar', 'inh', 'abq', 'ady', 'kbd', 'tkr', 'mni', 'tab'})
LIMITS = {'eu': 10**12, 'fy': 10**15, 'tt': 10**12, 'uz': 10**12, 'tk': 10**12,
          'ast': 10**12, 'an': 10**12, 'oc': 10**9, 'ba': 10**12, 'cv': 10**12, 'kv': 10**12, 'udm': 10**12, 'mhr': 10**15, 'mrj': 10**15, 'mdf': 10**9, 'myv': 10**9, 'kum': 10**12, 'gag': 10**9, 'kaa': 10**12, 'av': 10**9, 'agx': 1000000000000, 'nog': 10**12, 'kjh': 10**15, 'tyv': 10**12, 'crh': 10**12, 'krc': 10**12, 'sty': 10**12, 'sah': 10**9, 'os': 1000000000, 'ku': 10**9, 'xal': 10**9, 'lbe': 10000, 'lez': 10**12, 'dar': 10**12, 'inh': 1000000000000, 'abq': 21000, 'ady': 1000000000000, 'kbd': 1000000000000, 'tkr': 1000, 'mni': 1000000000, 'tab': 10**12}
# Discrete primary anchors do not widen the contiguous range or enable composition.
EXACT_POINTS = {'dar':frozenset((100, 101, 102, 200, 201, 202, 300, 400, 500, 600, 700, 800, 900, 1000, 100000)),
                'ady':frozenset((100, 101)), 'abq':frozenset((100,200,300,1000)),
                'lbe':frozenset((1000,1001,1002,2000,3000,10000,10001)), 'inh':frozenset((200,400,555,1000,1000000,1000000000,2000)), 'agx':frozenset((1000,)),
                'av':frozenset((10000,1000000)), 'myv':frozenset((10000,)), 'mdf':frozenset((1000000,2000000)),
                'kum':frozenset((1000000,)), 'krc':frozenset((1000000,)),
                'kbd':frozenset((300,400,500,600,700,800,900,1000,1000000))}
# Whole-field lexical seeds do not license ordinary-prose processing.
EXACT_ONLY_CARDINALS = {'raj': {1: 'एक', 2: 'दो', 3: 'तीन', 4: 'चार', 5: 'पांच', 6: 'छे', 7: 'सात', 8: 'आठ', 9: 'नो', 10: 'दस', 11: 'इग्यारा', 12: 'बारा', 13: 'तेरा', 14: 'चौदा', 15: 'पंदरा', 16: 'सोळा', 17: 'सतरा', 18: 'अठारा', 19: 'उघणीस', 20: 'बीस', 21: 'ईक्कीस', 22: 'बाईस', 23: 'तेईस', 24: 'चोबीस', 25: 'पच्चीस', 26: 'छबीस', 27: 'सत्ताईस', 28: 'अठाईस', 29: 'ऊण्तीस', 30: 'तीस', 31: 'ईक्तीस', 32: 'बत्तीस', 33: 'तेतीस', 34: 'चोंतीस', 35: 'पँतीस', 36: 'छत्तीस', 37: 'सैंतीस', 38: 'अड़्तीस', 39: 'ऊण्चालीस', 40: 'चालीस', 41: 'ईक्तालीस', 42: 'बीयालीस', 43: 'तीयालीस', 44: 'चवालीस', 45: 'पँतालीस', 46: 'छीयालीस', 47: 'सैंतालीस', 48: 'अड़्तालीस', 49: 'ऊन्चास', 50: 'पच्चास', 51: 'ईकावन', 52: 'बावन', 53: 'तीरेपन', 54: 'चोवन', 55: 'पच्पन', 56: 'छप्पन', 57: 'सत्तावन', 58: 'अठावन', 59: 'ऊण्सठ', 60: 'साठ', 61: 'ईक्सठ', 62: 'बासठ', 63: 'तीरेसठ', 64: 'चोंसठ', 65: 'पैंसठ', 66: 'छीयासठ', 67: 'सड़्सठ', 68: 'अड़्सठ', 69: 'ऊणैतर', 70: 'सत्तर', 71: 'ईकेतर', 72: 'बहतर', 73: 'तीहतर', 74: 'चोहतर', 75: 'पीचैतर', 76: 'छीएतर', 77: 'सतेतर', 78: 'अठेतर', 79: 'ऊणीयासी', 80: 'अस्सी', 81: 'ईक्यासी', 82: 'बीयासी', 83: 'तीयाँसी', 84: 'चोरासी', 85: 'पीच्यासी', 86: 'छीयाँसी', 87: 'सीत्यासी', 88: 'ईठ्यासी', 89: 'नेवासी', 90: 'नब्बै', 91: 'ईकाण्वै', 92: 'बाण्वै', 93: 'तरेण्वै', 94: 'चोराण्वै', 95: 'पीच्याण्वै', 96: 'छीयाण्वै', 97: 'सीताण्वै', 98: 'अठाण्वै', 99: 'नीन्याण्वै'}}
_SCRIPTS = {code: 'latn' for code in ENABLED}
for _code in ('tt', 'ba', 'cv', 'kv', 'udm', 'mhr', 'mrj', 'mdf', 'myv', 'kum', 'gag', 'kaa', 'av', 'agx', 'nog', 'kjh', 'tyv', 'krc', 'sty', 'sah', 'os', 'xal', 'lbe', 'lez', 'dar', 'inh', 'abq', 'ady', 'kbd', 'tkr', 'tab'):
    _SCRIPTS[_code] = 'cyrl'
_SCRIPTS['mni'] = 'mtei'
_SCRIPTS['raj'] = 'deva'
_CLDR_ENGINES = {}


def supports(language, code):
    """Do not silently advertise rules for explicitly requested other scripts."""
    if code not in ENABLED and code not in EXACT_ONLY_CARDINALS:
        return False
    scripts = [part.lower() for part in str(language).replace('-', '_').split('_')[1:]
               if len(part) == 4 and part.isalpha()]
    return all(script == _SCRIPTS[code] for script in scripts)


_TURKIC = {
    'tt': ('нуль бер ике өч дүрт биш алты җиде сигез тугыз'.split(),
           'ун егерме утыз кырык илле алтмыш җитмеш сиксән туксан'.split(),
           'йөз', ['мең', 'миллион', 'миллиард']),
    'uz': ('nol bir ikki uch toʻrt besh olti yetti sakkiz toʻqqiz'.split(),
           'oʻn yigirma oʻttiz qirq ellik oltmish yetmish sakson toʻqson'.split(),
           'yuz', ['ming', 'million', 'milliard']),
    # Primary native journal verifies nol; the earlier nul proposal is superseded.
    'tk': ('nol bir iki üç dört bäş alty ýedi sekiz dokuz'.split(),
           'on ýigrimi otuz kyrk elli altmyş ýetmiş segsen togsan'.split(),
           'ýüz', ['müň', 'million', 'milliard']),
}
_TT_TEENS = 'унбер унике унөч ундүрт унбиш уналты унҗиде унсигез унтугыз'.split()
_EU_LOW = 'zero bat bi hiru lau bost sei zazpi zortzi bederatzi hamar hamaika hamabi hamahiru hamalau hamabost hamasei hamazazpi hemezortzi hemeretzi'.split()
_EU_TWENTIES = ['hogei', 'berrogei', 'hirurogei', 'laurogei']
_EU_HUNDREDS = 'ehun berrehun hirurehun laurehun bostehun seiehun zazpiehun zortziehun bederatziehun'.split()
_FY_LOW = 'nul ien twa trije fjouwer fiif seis sân acht njoggen tsien alve tolve trettjin fjirtjin fyftjin sechtjin santjin achttjin njoggentjin'.split()
_FY_TENS = 'tweintich tritich fjirtich fyftich sechtich santich tachtich njoggentich'.split()
_AST_LOW = 'cero un dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete dieciocho diecinueve'.split()
_AST_TWENTIES = 'venti ventiún ventidós ventitrés venticuatro venticinco ventiséis ventisiete ventiocho ventinueve'.split()
_AST_TENS = 'trenta cuarenta cincuenta sesenta setenta ochenta noventa'.split()
_AST_HUNDREDS = 'cien doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos novecientos'.split()
# EFA proposal variant, explicitly scoped in provenance; not advertised as the
#2023 Academy orthography. uno/quatro retain already-used, source-listed variants.
_AN_LOW = 'zero un dos tres quatro cinco seis siet ueito nueu diez once dotze tretze catorce quince deciséis decisiet deciueito decinueu'.split()
_AN_TWENTIES = 'vint vintiun vintidós vintitrés ventiquatro vinticinco vintiséis vintisiet vintiueito vintinueu'.split()
_AN_TENS = 'trenta quaranta cinquanta sixanta setanta uitanta novanta'.split()
_AN_HUNDREDS = 'cient docientos trecientos quatrocientos cincocientos seicientos sietecientos uitcientos noucientos'.split()
_OC_LOW = 'zèro un dos tres quatre cinc sièis sèt uèch nòu dètz onze dotze tretze catòrze quinze setze dètz-e-sèt dètz-e-uèch dètz-e-nòu'.split()
_OC_TENS = 'vint trenta quaranta cinquanta seissanta setanta ochanta nonanta'.split()


def _turkic_group(n, code):
    units, tens, hundred, _ = _TURKIC[code]
    parts = []
    h, n = divmod(n, 100)
    if h:
        if h != 1 or code == 'uz':
            parts.append(units[h])
        parts.append(hundred)
    if code == 'tt' and 10 < n < 20:
        parts.append(_TT_TEENS[n - 11])
    else:
        t, u = divmod(n, 10)
        if t:
            parts.append(tens[t - 1])
        if u:
            parts.append(units[u])
    return ' '.join(parts)


def _turkic(n, code):
    units, _, _, scales = _TURKIC[code]
    if not n:
        return units[0]
    parts = []
    for exponent in (3, 2, 1):
        count, n = divmod(n, 1000**exponent)
        if count:
            if count != 1 or exponent != 1 or code == 'uz':
                parts.append(_turkic_group(count, code))
            parts.append(scales[exponent - 1])
    if n:
        parts.append(_turkic_group(n, code))
    return ' '.join(parts)


def _basque(n):
    if n < 20:
        return _EU_LOW[n]
    if n < 100:
        q, r = divmod(n, 20)
        return _EU_TWENTIES[q - 1] + ('ta ' + _EU_LOW[r] if r else '')
    if n < 1000:
        q, r = divmod(n, 100)
        return _EU_HUNDREDS[q - 1] + (' eta ' + _basque(r) if r else '')
    q, r = divmod(n, 1000)
    head = 'mila' if q == 1 else _basque(q) + ' mila'
    if not r:
        return head
    return head + (' eta ' if r < 100 or r % 100 == 0 else ' ') + _basque(r)


def _basque_large(n):
    """Selected million family; the lower remainder owns the eta boundary."""
    coefficient, remainder = divmod(n, 10**6)
    head = 'milioi bat' if coefficient == 1 else _basque(coefficient) + ' milioi'
    if not remainder:
        return head
    lower = _basque(remainder)
    return head + (' ' if 'eta' in lower.split() else ' eta ') + lower


def _frisian_group(n):
    if n < 20:
        return _FY_LOW[n]
    if n < 100:
        q, r = divmod(n, 10)
        return (_FY_LOW[r] + 'en' if r else '') + _FY_TENS[q - 2]
    q, r = divmod(n, 100)
    head = ('' if q == 1 else _FY_LOW[q]) + 'hûndert'
    return head + (' ' + _frisian_group(r) if r else '')


def _frisian(n):
    if n < 1000:
        return _frisian_group(n)
    q, r = divmod(n, 1000)
    head = 'tûzen' if q == 1 else _frisian_group(q) + 'tûzen'
    return head + (' ' + _frisian_group(r) if r else '')


def _frisian_large(n):
    """Ordinary long-scale heads; keep existing low/thousand style unchanged."""
    parts = []
    for scale, head in ((10**12, 'biljoen'), (10**9, 'miljard'), (10**6, 'miljoen')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(_frisian_group(coefficient) + ' ' + head)
    if n:
        parts.append(_frisian(n))
    return ' '.join(parts)


def _iberian_group(n, code):
    low, twenties, tens, hundreds = ((_AST_LOW, _AST_TWENTIES, _AST_TENS, _AST_HUNDREDS)
                                   if code == 'ast' else
                                   (_AN_LOW, _AN_TWENTIES, _AN_TENS, _AN_HUNDREDS))
    if n < 20:
        return low[n]
    if n < 30:
        return twenties[n - 20]
    if n < 100:
        q, r = divmod(n, 10)
        return tens[q - 3] + (' y ' + low[r] if r else '')
    q, r = divmod(n, 100)
    head = ('cientu' if code == 'ast' else 'ciento') if q == 1 and r else hundreds[q - 1]
    return head + (' ' + _iberian_group(r, code) if r else '')


def _iberian(n, code):
    if n == 1:
        return 'unu' if code == 'ast' else 'uno'
    if n < 1000:
        return _iberian_group(n, code)
    q, r = divmod(n, 1000)
    head = 'mil' if q == 1 else _iberian_group(q, code) + ' mil'
    return head + (' ' + _iberian_group(r, code) if r else '')


def _asturian_millions(n):
    """Use the native million noun without changing old low-number style."""
    coefficient, remainder = divmod(n, 10**6)
    # Only standalone unu changes before this masculine noun. Compound un,
    # ventiún, once, etc. already have their own retained low-number rules.
    head = ('un millón' if coefficient == 1 else
            _iberian(coefficient, 'ast') + ' millones')
    return head + (' ' + _iberian(remainder, 'ast') if remainder else '')


def _aragonese_millions(n):
    """Selected EFA million noun; preserve the old numeral register."""
    coefficient, remainder = divmod(n, 10**6)
    head = ('un millón' if coefficient == 1 else
            _iberian(coefficient, 'an') + ' millons')
    return head + (' ' + _iberian(remainder, 'an') if remainder else '')


def _occitan_group(n, before_mila=False):
    if n < 20:
        return _OC_LOW[n]
    if n < 100:
        q, r = divmod(n, 10)
        return _OC_TENS[q - 2] + (('-e-' if q == 2 else ' ') + _OC_LOW[r] if r else '')
    q, r = divmod(n, 100)
    # Cantalausa explicitly distinguishes dos cents200 and dos cent mila200000.
    head = 'cent' if q == 1 else _OC_LOW[q] + (' cent' if before_mila and not r else ' cents')
    return head + (' ' + _occitan_group(r) if r else '')


def _occitan(n):
    if n < 1000:
        return _occitan_group(n)
    q, r = divmod(n, 1000)
    head = 'mila' if q == 1 else _occitan_group(q, before_mila=True) + ' mila'
    return head + (' ' + _occitan_group(r) if r else '')


def _occitan_large(n):
    """Ordinary million noun; coefficients are not in the mila context."""
    coefficient, remainder = divmod(n, 10**6)
    head = _occitan_group(coefficient) + (' milion' if coefficient == 1 else ' milions')
    return head + (' ' + _occitan(remainder) if remainder else '')


def _raj_places(n):
    """Selected ordinary Indian blocks; whole-field ownership stays external."""
    if not isinstance(n, int) or isinstance(n, bool) or not 100 <= n < 10**9:
        raise ValueError('Outside selected Rajasthani place-value range')
    low = EXACT_ONLY_CARDINALS['raj']
    parts = []
    for scale, head in ((10**7, 'करोड़'), (10**5, 'लाख'), (1000, 'हजार')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            if scale != 1000 or coefficient != 1:
                parts.append(low[coefficient])
            parts.append(head)
    hundreds, remainder = divmod(n, 100)
    if hundreds:
        if hundreds != 1 or remainder:
            parts.append(low[hundreds])
        parts.append('सो')
    if remainder:
        parts.append(low[remainder])
    return ' '.join(parts)


def cardinal(n, code):
    if not isinstance(n, int) or isinstance(n, bool) or (code not in LIMITS and code not in EXACT_ONLY_CARDINALS):
        raise ValueError('Unsupported bounded cardinal input')
    if code in EXACT_ONLY_CARDINALS:
        if code == 'raj' and 100 <= n < 10**9:
            return _raj_places(n)
        if n not in EXACT_ONLY_CARDINALS[code]:
            raise ValueError('Outside sourced exact cardinal points')
        return EXACT_ONLY_CARDINALS[code][n]
    if not 0 <= n < LIMITS[code] and n not in EXACT_POINTS.get(code,()):
        raise ValueError('Outside sourced unsigned cardinal range')
    if code == 'tab':
        from .tabasaran_cardinals import cardinal as tabasaran_cardinal
        return tabasaran_cardinal(n)
    if code in ('kbd', 'tkr', 'mni'):
        from .primary_low_cardinals import cardinal as primary_low_cardinal
        return primary_low_cardinal(n, code)
    if code == 'abq':
        from .abaza_cardinals import cardinal as abaza_cardinal
        return abaza_cardinal(n)
    if code == 'ady':
        from .adyghe_cardinals import cardinal as adyghe_cardinal
        return adyghe_cardinal(n)
    if code == 'inh':
        from .ingush_cardinals import cardinal as ingush_cardinal
        return ingush_cardinal(n)
    if code == 'dar':
        from .dargin_cardinals import cardinal as dargin_cardinal
        return dargin_cardinal(n)
    if code == 'lez':
        from .lezgin_cardinals import cardinal as lezgin_cardinal
        return lezgin_cardinal(n)
    if code == 'lbe':
        from .lak_cardinals import cardinal as lak_cardinal
        return lak_cardinal(n)
    if code == 'xal':
        from .kalmyk_cardinals import cardinal as kalmyk_cardinal
        return kalmyk_cardinal(n)
    if code in ('os', 'ku'):
        from .primary_iranian_cardinals import cardinal as iranian_cardinal
        return iranian_cardinal(n, code)
    if code in ('nog', 'kjh', 'tyv', 'crh', 'krc', 'sty', 'sah'):
        from .primary_turkic_cardinals import cardinal as primary_cardinal
        return primary_cardinal(n, code)
    if code in ('av', 'agx'):
        from .av_agx_cardinals import cardinal as caucasian_cardinal
        return caucasian_cardinal(n, code)
    if code in ('gag', 'kaa'):
        from .gag_kaa_cardinals import cardinal as primary_cardinal
        return primary_cardinal(n, code)
    if code == 'kum':
        from .kumyk_cardinals import cardinal as kumyk_cardinal
        return kumyk_cardinal(n)
    if code in ('kv', 'udm', 'mhr', 'mrj', 'mdf', 'myv'):
        from .uralic_cardinals import cardinal as uralic_cardinal
        return uralic_cardinal(n, code)
    if code in ('ba', 'cv'):
        from .unicode_rbnf import RbnfEngine
        if code not in _CLDR_ENGINES:
            _CLDR_ENGINES[code] = RbnfEngine.for_language(code)
        return _CLDR_ENGINES[code].format_number(n, ruleset_names=['spellout-numbering']).text
    if code in _TURKIC:
        return _turkic(n, code)
    if code == 'eu':
        return _basque_large(n) if n >= 10**6 else _basque(n)
    if code == 'fy':
        return _frisian_large(n) if n >= 10**6 else _frisian(n)
    if code == 'ast' and n >= 10**6:
        return _asturian_millions(n)
    if code == 'an' and n >= 10**6:
        return _aragonese_millions(n)
    if code in ('ast', 'an'):
        return _iberian(n, code)
    return _occitan_large(n) if n >= 10**6 else _occitan(n)
