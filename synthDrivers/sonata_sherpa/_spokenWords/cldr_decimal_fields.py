"""Exact retained CLDR decimal frames; no rule-engine change."""
import re
from decimal import Decimal


_EXTENDED_PROFILES = {
    'bg': ('Cyrl', 'BG'), 'el': ('Grek', 'GR'), 'et': ('Latn', 'EE'),
    'hi': ('Deva', 'IN'), 'hy': ('Armn', 'AM'), 'ka': ('Geor', 'GE'),
    'lb': ('Latn', 'LU'), 'ml': ('Mlym', 'IN'), 'sw': ('Latn', 'TZ'),
    'te': ('Telu', 'IN'), 'hr': ('Latn', 'HR'), 'sq': ('Latn', 'AL'),
}
_SELECTED_RULESETS = {'hr': 'spellout-cardinal-neuter', 'sq': 'spellout-cardinal-feminine'}
_EXTENDED_FIELD = re.compile(r'-?(?:0|[1-9][0-9]{0,17})\.[0-9]+')
_BASE_POINT_PROFILES = frozenset(('pa', 'or', 'af', 'ee'))


def allows_extended_point(raw, code, language):
    """Migrate only the proven locale/scale intersection, not old fallback."""
    profile = _EXTENDED_PROFILES.get(code)
    if not profile or not isinstance(language, str) or not language.isascii():
        return False
    script, region = profile
    return (len(raw) <= 16384 and _EXTENDED_FIELD.fullmatch(raw) is not None
            and re.fullmatch(rf'{code}(?:[-_]{script})?(?:[-_]{region})?', language, re.I) is not None)


def render_extended_point(raw, code, language, cardinal, digits, format_number, correct):
    if not allows_extended_point(raw, code, language):
        raise ValueError('Outside qualified extended CLDR decimal contract')
    if code not in _SELECTED_RULESETS:
        return render_cldr_point(raw, code, cardinal, digits,
                                 lambda n: correct(format_number(n).text))
    # Reuse the exact existing fractional selector on the whole AND each digit.
    # Normal HR/SQ cardinal words do not own the gender of decimal expressions.
    ruleset = _SELECTED_RULESETS[code]

    def checked(output):
        text = getattr(output, 'text', None)
        if (getattr(output, 'text_ruleset', None) != ruleset or not isinstance(text, str)
                or not text.strip() or any(ch.isdecimal() for ch in text)):
            raise ValueError('Retained fractional selector changed')
        return correct(text)

    def selected(n):
        return checked(format_number(Decimal(n), ruleset_names=[ruleset]))

    def selected_digits(raw):
        names = {ch: selected(int(ch)) for ch in set(raw)}
        return ' '.join(names[ch] for ch in raw)

    return render_cldr_point(raw, code, selected, selected_digits,
                             lambda n: checked(format_number(n)))


def render_cldr_point(raw, code, cardinal, digits, format_number):
    """Preserve authored tails, scoped from First c2607938/aa72a488 contracts.

    No new word constants, range/sign admission or cross-add-on dependency.
    A changed retained rule frame fails closed to the existing fallback.
    """
    match=re.fullmatch(r'(-?)(0|[1-9][0-9]*)\.([0-9]+)',raw)
    if (not match or len(raw) > 16384 or
            (code not in _BASE_POINT_PROFILES and
             (code not in _EXTENDED_PROFILES or len(match[2]) > 18))):
        raise ValueError('Outside retained CLDR point-and-digit contract')
    sign,whole,tail=match.groups()
    one=cardinal(1)
    probe=format_number(Decimal('1.1'))
    if not probe.startswith(one+' ')or not probe.endswith(' '+one)or len(probe)<=2*len(one)+1:
        raise ValueError('Unexpected retained CLDR decimal frame')
    infix=probe[len(one):-len(one)]
    result=cardinal(int(whole))+infix+digits(tail)
    if code=='ee' and int(whole)==0:
        # Retained ee.xml spellout-cardinal 0.x is `kakɛ →→`; the
        # interpreter incorrectly chooses its general x.x frame below one.
        result='kakɛ '+digits(tail)
    if sign:
        negative=format_number(Decimal('-1.1'))
        if negative!=probe and negative.endswith(probe):
            result=negative[:-len(probe)]+result
        elif negative!=probe and negative.startswith(probe):
            result+=negative[len(probe):]
        else:raise ValueError('Unexpected retained CLDR negative frame')
    return result
