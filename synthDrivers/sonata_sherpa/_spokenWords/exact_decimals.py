"""Narrow decimal contracts for existing providers, without binary floats.

Italian/Welsh decimal separators and minus prefixes are the constants from
their bundled num2words providers. Kyrgyz's whole/denominator/minus wording
comes from the retained Unicode CLDR rbnf/ky.xml. Existing integer providers
still own every integer and digit; no new language or inferred vocabulary.
BN/VI sign and precision handling is adapted from First8e5a80f using identical
retained providers and Vietnamese CLDR; Bengali retains the mathematical sign.
"""
import re


# These retained providers actually use the base/HE/JA point-plus-digits
# algorithm for decimals. Other providers merely inherit an unused float
# method: do not infer their grammar from that inheritance.
POINT_LANGUAGES = frozenset(('am', 'ca', 'da', 'de', 'eo', 'es', 'fi', 'fr',
                            'he', 'is', 'ja', 'kn', 'ko', 'nl', 'no', 'pt',
                            'pt_BR', 'ro', 'sl', 'sv', 'tet', 'tg'))
# These custom providers render a positive fraction correctly but pass its
# signed integer part through int(-0.x), losing the sign below one. Their own
# explicit negword, not another language's vocabulary, repairs that omission.
SIGNED_FRACTION_LANGUAGES = frozenset(('be', 'cs', 'kz', 'pl', 'ru', 'sk',
                                      'sr', 'tr', 'uk'))


def render_point(raw, code, cardinal, converter):
    """Existing point/digit vocabulary with no float or integer sign loss."""
    match = re.fullmatch(r'([+-]?)([0-9]+)\.([0-9]+)', raw)
    if code not in POINT_LANGUAGES or not match or len(raw) > 16384:
        raise ValueError('Outside retained point-and-digit decimal contract')
    sign, whole, fraction = match.groups()
    joiner = '' if code == 'ja' else ' '
    point = converter.pointword[0] if code == 'ja' else converter.pointword
    result = joiner.join([cardinal(int(whole)), converter.title(point)] +
                         [cardinal(int(digit)) for digit in fraction])
    return (converter.negword.strip() + joiner if sign == '-' else '') + result


def sign_prefix(code):
    """Retained VI CLDR negative wording; preserve BN's untranslatable sign."""
    # vi.xml supplies 'âm →→'. BN supplies no verified negative-word rule.
    return {'vi': 'âm ', 'bn': '− '}[code]


_KY_DENOMINATORS = (
    'ондон', 'жүздөн', 'миңден', 'он миңден', 'жүз миңден',
    'миллиондон', 'он миллиондон', 'жүз миллиондон',
    'миллиарддан', 'он миллиарддан', 'жүз миллиарддан',
)


def render(raw, code, cardinal, converter=None):
    if len(raw) > 16384:
        raise ValueError('Decimal input exceeds the shared bounded text contract')
    match = re.fullmatch(r'([+-]?)(0|[1-9][0-9]*)\.([0-9]+)', raw)
    if not match:
        raise ValueError('Expected an exact finite decimal quantity')
    sign, whole, fraction = match.groups()
    if code in ('it', 'cy'):
        # Those providers branch on isinstance(float), silently coercing
        # Decimal to int. Use their sourced vocabulary with the original tail.
        if converter is None:
            raise ValueError('Missing decimal vocabulary provider')
        prefix = converter.MINUS_PREFIX_WORD if sign == '-' else ''
        return (prefix + cardinal(int(whole)) + converter.FLOAT_INFIX_WORD
                + ' '.join(cardinal(int(digit)) for digit in fraction))
    if code in ('bn', 'vi'):
        # Unchanged provider infixes: দশমিক / phẩy. Avoid BN's int(tail),
        # which discards zeros, and VI's %.2f. Keep VI's existing two-digit
        # group reading only when that exact authored group has no leading 0.
        prefix = sign_prefix(code) if sign == '-' else ''
        infix = ' দশমিক ' if code == 'bn' else ' phẩy '
        if code == 'vi' and len(fraction) == 2 and fraction[0] != '0':
            tail = cardinal(int(fraction))
        else:
            tail = ' '.join(cardinal(int(digit)) for digit in fraction)
        return prefix + cardinal(int(whole)) + infix + tail
    if code == 'ky':
        # This named fractional ruleset needs the complete numerator, not each
        # digit fed separately into the denominator's quotient substitution.
        # The next CLDR rule is an unreviewed numeric-format fallback; reject
        # it explicitly so the shared digit-preserving fallback owns the input.
        if len(whole) > 18 or len(fraction) > len(_KY_DENOMINATORS):
            raise ValueError('Outside retained Kyrgyz fractional word rules')
        return (('минус ' if sign == '-' else '') + cardinal(int(whole))
                + ' бүтүн ' + _KY_DENOMINATORS[len(fraction) - 1]
                + ' ' + cardinal(int(fraction)))
    raise ValueError('No exact decimal adaptation for this provider')
