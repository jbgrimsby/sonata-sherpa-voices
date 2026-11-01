"""Small primary-source numeral facts and independently written bounded rules.

See sourced-lexical-data/primary-turkic-cardinal-facts.json for per-language
sources, spelling choices and limits. These are not related-language guesses.
Zero remains in the independently validated digit fallback.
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


def cardinal(n, code):
    if (not isinstance(n, int) or isinstance(n, bool) or code not in LIMITS
            or not 1 <= n < LIMITS[code]):
        raise ValueError('Outside primary Turkic positive cardinal scope')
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
