"""Small primary-source numeral facts and independently written bounded rules.

See sourced-lexical-data/primary-turkic-cardinal-facts.json for per-language
sources, spelling choices and limits. These are not related-language guesses.
Zero remains in the independent digit fallback except selected ordinary Nogai.
"""

_UNITS = {
    'nog': 'бир эки уьш доьрт бес алты ети сегиз тогыз'.split(),
    'kjh': 'пір ікі ӱс тӧрт пис алты читі сигіс тоғыс'.split(),
    'tyv': 'бир ийи үш дөрт беш алды чеди сес тос'.split(),
    'crh': 'bir eki üç dört beş altı yedi sekiz doquz'.split(),
    'krc': 'бир эки юч тёрт беш алты жети сегиз тогъуз'.split(),
    'sty': 'пер ике өц түрт пиш алты йете сигес туғыс'.split(),
    'sah': 'биир икки үс түөрт биэс алта сэттэ аҕыс тоҕус'.split(),
}
_TENS = {
    'nog': 'он йырма отыз кырк элли алпыс етпис сексен токсан'.split(),
    'kjh': 'он чибіргі отыс хырых иліг алтон читон сигізон тоғызон'.split(),
    'tyv': 'он чээрби үжен дөртен бежен алдан чеден сезен тозан'.split(),
    'crh': 'on yigirmi otuz qırq elli altmış yetmiş seksen doqsan'.split(),
    'krc': 'он жыйырма отуз къыркъ элли алтмыш жетмиш сексен токъсан'.split(),
    'sty': 'ун йегермә утыс ҡырыҡ илле алтмыш йетмеш сиксән туҡсан'.split(),
    'sah': ['уон', 'сүүрбэ', 'отут', 'түөрт уон', 'биэс уон',
            'алта уон', 'сэттэ уон', 'аҕыс уон', 'тоҕус уон'],
}
_HUNDRED = {'nog': 'юз', 'kjh': 'чӱс', 'tyv': 'чүс', 'crh': 'yüz', 'sty': 'йөс', 'krc': 'жюз', 'sah': 'сүүс'}
_THOUSAND = {'nog': 'мынъ', 'kjh': 'муӊ', 'tyv': 'муң', 'crh': 'biñ', 'sty': 'мың', 'krc': 'минг', 'sah': 'тыһыынча'}
LIMITS = {code: 1000000 for code in _HUNDRED}
LIMITS['krc'] = 10**12
LIMITS['nog'] = 10**12
LIMITS['kjh'] = 10**15
LIMITS['tyv'] = 10**12
LIMITS['sah'] = 10**9
LIMITS['crh'] = LIMITS['sty'] = 10**12
_KRC_TEENS = 'онбир онеки онюч онтёрт онбеш оналты онжети онсегиз онтогъуз'.split()


def _group(n, code):
    units = _UNITS[code]
    parts = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        if hundreds != 1:
            parts.append(units[hundreds - 1])
        parts.append(_HUNDRED[code])
    tens, ones = divmod(rest, 10)
    if code == 'krc' and tens == 1 and ones:
        parts.append(_KRC_TEENS[ones - 1])
    elif code == 'sty' and tens == 1 and ones:
        parts.append(_TENS[code][0] + units[ones - 1])
    else:
        if tens:
            parts.append(_TENS[code][tens - 1])
        if ones:
            parts.append(units[ones - 1])
    return ' '.join(parts)


def _krc_named_scales(n):
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(_group(coefficient, 'krc') + ' ' + head)
    if n:
        lower = cardinal(n, 'krc')
        if 1000 <= n < 2000:
            lower = 'бир ' + lower
        parts.append(lower)
    return ' бла '.join(parts)


def _nogai_named_scales(n):
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион'), (1000, _THOUSAND['nog'])):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(('' if coefficient == 1 else _group(coefficient, 'nog') + ' ') + head)
    if n:
        parts.append(_group(n, 'nog'))
    return ' '.join(parts)


def _khakas_named_scales(n):
    parts = []
    for scale, head in ((10**12, 'триллион'), (10**9, 'миллиард'), (10**6, 'миллион')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(_group(coefficient, 'kjh') + ' ' + head)
    if n:
        parts.append(cardinal(n, 'kjh'))
    return ' '.join(parts)


def _tuvan_named_scales(n):
    """Selected native million head; keep the old lower count intact."""
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'сая')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(_group(coefficient, 'tyv') + ' ' + head)
    if n:
        parts.append(cardinal(n, 'tyv'))
    return ' '.join(parts)


def _sakha_millions(n):
    """Selected bare-one million register; preserve all lower cardinal forms."""
    coefficient, remainder = divmod(n, 10**6)
    head = ('' if coefficient == 1 else _group(coefficient, 'sah') + ' ') + 'мөлүйүөн'
    return head + (' ' + cardinal(remainder, 'sah') if remainder else '')


def _crimean_siberian_scales(n, code):
    """Selected own short coefficients, bare-one heads and spaced ranks."""
    parts = []
    for scale, head in ((10**9, 'milliard' if code == 'crh' else 'миллиард'),
                        (10**6, 'million' if code == 'crh' else 'миллион'),
                        (1000, _THOUSAND[code])):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(('' if coefficient == 1 else _group(coefficient, code) + ' ') + head)
    if n:
        parts.append(_group(n, code))
    return ' '.join(parts)


def cardinal(n, code):
    if (not isinstance(n, int) or isinstance(n, bool) or code not in LIMITS
            or not (1 <= n < LIMITS[code] or code == 'krc' and n == 1000000 or code == 'nog' and n == 0)):
        raise ValueError('Outside primary Turkic positive cardinal scope')
    if code == 'nog' and n == 0:return 'ноль'
    if code in ('crh', 'sty') and n >= 1000000:return _crimean_siberian_scales(n, code)
    if code == 'sah' and n >= 1000000:return _sakha_millions(n)
    if code == 'nog' and n >= 1000000:return _nogai_named_scales(n)
    if code == 'kjh' and n >= 1000000:return _khakas_named_scales(n)
    if code == 'tyv' and n >= 1000000:return _tuvan_named_scales(n)
    if code == 'krc' and n == 1000000:return 'миллион'
    if code == 'krc' and n > 1000000:return _krc_named_scales(n)
    thousands, rest = divmod(n, 1000)
    parts = []
    if thousands:
        # Bicheldey explicitly gives бир муң1000 and бир муң ...1988.
        if thousands != 1 or code == 'tyv':
            parts.append(_group(thousands, code))
        parts.append(_THOUSAND[code])
    if rest:
        parts.append(_group(rest, code))
    return ' '.join(parts)
