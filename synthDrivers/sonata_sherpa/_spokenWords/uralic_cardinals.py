"""Independently written bounded cardinal composition from cited numeric facts.

No GiellaLT state graph, parser or implementation is bundled. Scope and
observed source notices: sourced-lexical-data/uralic-cardinal-facts.json.
"""
import json
from pathlib import Path

_DIGITS = json.loads(Path(__file__).with_name("digit-only.json").read_text(encoding="utf-8"))
ENABLED = frozenset({"kv", "udm", "mhr", "mrj", "mdf", "myv"})
LIMITS = {"kv": 10**12, "udm": 10**12, "mhr": 10**15, "mrj": 10**15, "mdf": 10**9, "myv": 10**9}
_TENS = {
    "kv": "дас кызь комын нелямын ветымын квайтымын сизимдас кӧкъямысдас ӧкмысдас".split(),
    "udm": "дас кызь куамын ньыльдон витьтон куатьтон сизьымдон тямыстон укмыстон".split(),
}


def _group(n, language):
    units = _DIGITS[language]
    if n < 10:
        return units[n]
    parts = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        hundred = "сё" if language == "kv" else "сю"
        joiner = "" if language == "kv" else " "
        parts.append(hundred if hundreds == 1 else units[hundreds] + joiner + hundred)
    tens, ones = divmod(rest, 10)
    if tens:
        parts.append(_TENS[language][tens - 1])
    if ones:
        parts.append(units[ones])
    return " ".join(parts)


def _udm_higher(number):
    """Selected ordinary Udmurt scales; old lower groups stay unchanged."""
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион')):
        coefficient, number = divmod(number, scale)
        if coefficient:
            parts.append(head if coefficient == 1 else _group(coefficient, 'udm') + ' ' + head)
    if number:
        parts.append(cardinal(number, 'udm'))
    return ' '.join(parts)


def _moksha_millions(number):
    """Bare counting coefficient agreement; keep every old lower branch."""
    coefficient, remainder = divmod(number, 10**6)
    head = 'миллион' if coefficient == 1 else (
        _mordvin_group(coefficient, 'mdf', higher=True) +
        (' миллиотт' if coefficient <= 10 else ' миллион'))
    return head + (' ' + cardinal(remainder, 'mdf') if remainder else '')


def _erzya_higher(number):
    """Selected optional thousand form and permitted plural million noun."""
    if number >= 10**6:
        coefficient, remainder = divmod(number, 10**6)
        head = ('миллион' if coefficient == 1 else
                _mordvin_group(coefficient, 'myv') + ' миллионт')
        # Reuse the full cardinal, including its retained exact 10,000 form.
        return head + (' ' + cardinal(remainder, 'myv') if remainder else '')
    coefficient, remainder = divmod(number, 1000)
    head = _mordvin_group(coefficient, 'myv') + ' тёжень'
    return head + (' ' + _mordvin_group(remainder, 'myv') if remainder else '')


def _komi_higher(number):
    """Selected formal space register; preserve every old lower Komi form."""
    parts = []
    for scale, head in ((10**9, 'милярд'), (10**6, 'миллион')):
        coefficient, number = divmod(number, scale)
        if coefficient:
            parts.append(head if coefficient == 1 else _group(coefficient, 'kv') + ' ' + head)
    if number:
        parts.append(cardinal(number, 'kv'))
    return ' '.join(parts)


def cardinal(number, language):
    if language=='myv' and isinstance(number,int) and not isinstance(number,bool) and number==10000:
        return 'кемень тёженть'
    if language=='mdf' and isinstance(number,int) and not isinstance(number,bool) and number in (1000000,2000000):
        return {1000000:'миллион',2000000:'кафта миллиотт'}[number]
    if (not isinstance(number, int) or isinstance(number, bool)
            or language not in LIMITS or not 0 <= number < LIMITS[language]):
        raise ValueError("Outside independently sourced Uralic cardinal scope")
    if language == 'kv' and number >= 1000000:
        return _komi_higher(number)
    if language == 'myv' and number >= 10000:
        return _erzya_higher(number)
    if language == 'mdf' and number >= 1000000:
        return _moksha_millions(number)
    if language == 'udm' and number >= 1000000:
        return _udm_higher(number)
    if language in _MARI:
        if number >= 1000000:return _mari_higher(number, language)
        if number < 1000:
            return _mari_group(number, language)
        thousands, rest = divmod(number, 1000)
        head = _MARI[language]["thousand"] if thousands == 1 else _mari_group(thousands, language, independent=False) + " " + _MARI[language]["thousand"]
        return head + (" " + _mari_group(rest, language) if rest else "")
    if language in _MORDVIN:
        if language == "mdf" and number >= 10000:
            # Default bare-number composition: the full coefficient, not its
            # final digit, determines the reviewed thousand head. Preserve
            # all delivered branches below10000, including spelling variants.
            thousands, rest = divmod(number, 1000)
            data = _MORDVIN[language]
            noun = data["multipliedThousand"] if thousands == 10 else data["thousand"]
            head = _mordvin_group(thousands, language, higher=True) + " " + noun
            return head + (" " + _mordvin_group(rest, language, higher=True) if rest else "")
        if language == "mdf" and number >= 1000:
            thousands, rest = divmod(number, 1000)
            if thousands == 1:
                # Preserve the delivered single-thousand selection exactly.
                head = _MORDVIN[language]["thousand"]
            else:
                # Sedova/Ivanova2012 printed99/101: unit2..9 plus plural
                # thousand; no connective or switch before a remainder.
                head = _mordvin_group(thousands, language) + " " + _MORDVIN[language]["multipliedThousand"]
            return head + (" " + _mordvin_group(rest, language, higher=thousands == 1) if rest else "")
        if language == "myv" and number >= 1000:
            thousands, rest = divmod(number, 1000)
            # Aasmae2015 printed39: independent versus combining thousand.
            # Only one-digit coefficients are enabled; lower groups stay unchanged.
            head = 'тёжа' if thousands == 1 and not rest else (
                'тёжень' if thousands == 1 else
                _mordvin_group(thousands, language) + " " + 'тёжень')
            return head + (" " + _mordvin_group(rest, language) if rest else "")
        return _mordvin_group(number, language)
    if number < 1000:
        return _group(number, language)
    thousands, rest = divmod(number, 1000)
    head = "сюрс" if thousands == 1 else _group(thousands, language) + " сюрс"
    return head + (" " + _group(rest, language) if rest else "")


# Independent counting forms, with short forms reserved for coefficients.
_MARI = {
    "mhr": {
        "short": "ик кок кум ныл вич куд шым кандаш индеш".split(),
        "long": "икте кокыт кумыт нылыт визыт кудыт шымыт кандаше индеше".split(),
        "tens": "лу коло кумло нылле витле кудло шымле кандашле индешле".split(),
        "teen": "лат", "hundred": "шӱдӧ", "thousand": "тӱжем",
    },
    "mrj": {
        "short": "ик кок кым нӹл вӹц куд шӹм кӓндӓкш ӹндекш".split(),
        "long": "иктӹ кокты кымыт нӹлӹт вӹзӹт кудыт шӹмӹт кӓндӓкшӹ ӹндекшӹ".split(),
        "tens": "лу коклы кымлы нӹллӹ вӹцлӹ кудлу шӹмлу кӓндӓкшлу ӹндекшлу".split(),
        "teen": "луат", "hundred": "шӱдӹ", "thousand": "тӹжем",
    },
}
_MORDVIN = {
    "mdf": {
        "multipliedThousand": 'тёжятть',
        "thousand": 'тёжянь', "higherNinety": 'вейхксогемонь',
        "teens": "кемонь кефкие кемгафтува кемголмува кемнилие кеветие кемготува кемзисемге кемгафксува кевейхксые".split(),
        "twenty": "комсь", "twentyJoiner": " ",
        "twentyUnits": "фкие кафтува колмува нилие ветие котува сисемге кафксува вейхксые".split(),
        "tens": "колмогемонь нильгемонь ведьгемонь кодгемонь сизьгемонь кафксогемонь вейксогемонь".split(),
        "hundred": "сяда", "hundreds": "сятт",
    },
    "myv": {
        "teens": "кемень кевейкее кемгавтово кемголмово кемнилее кеветее кемготово кемзисемге кемгавксово кевейксэе".split(),
        "twenty": "комсь", "twentyJoiner": "",
        "twentyUnits": "вейкее кавтово колмово нилее ветее котово сисемге кавксово вейксэе".split(),
        "tens": "колоньгемень ниленьгемень ведьгемень кодгемень сизьгемень кавксоньгемень вейксэньгемень".split(),
        "hundred": "сядо", "hundreds": "сядт",
    },
}


def _mari_group(number, language, independent=True):
    data = _MARI[language]
    if number == 0:
        return _DIGITS[language][0]
    hundreds, rest = divmod(number, 100)
    parts = []
    if hundreds:
        prefix = "" if hundreds == 1 else data["short"][hundreds - 1]
        # Both Mari orthographies join hundred compounds. Hill Mari's native
        # orthographic rules71/73 explicitly retain doubled ш after ш-final stems.
        parts.append(prefix + data["hundred"])
    units = data["long"] if independent else data["short"]
    if 10 < rest < 20:
        parts.append(data["teen"] + units[rest - 11])
    else:
        tens, ones = divmod(rest, 10)
        if tens:
            parts.append(data["tens"][tens - 1])
        if ones:
            parts.append(units[ones - 1])
    return " ".join(parts)


def _mordvin_group(number, language, higher=False):
    if number < 10:
        return _DIGITS[language][number]
    data = _MORDVIN[language]
    hundreds, rest = divmod(number, 100)
    parts = []
    if hundreds:
        parts.append(data["hundred"] if hundreds == 1 else _DIGITS[language][hundreds] + " " + data["hundreds"])
    if 10 <= rest < 20:
        parts.append(data["teens"][rest - 10])
    elif 20 <= rest < 30:
        tail = data["twentyJoiner"] + data["twentyUnits"][rest - 21] if rest > 20 else ""
        parts.append(data["twenty"] + tail)
    elif rest >= 30:
        tens, ones = divmod(rest, 10)
        parts.append(data["higherNinety"] if higher and language == "mdf" and tens == 9 else data["tens"][tens - 3])
        if ones:
            parts.append(_DIGITS[language][ones])
    elif rest:
        parts.append(_DIGITS[language][rest])
    return " ".join(parts)


def _mari_higher(number, language):
    """Bare count classes: short coefficients, independent terminal remainder."""
    parts=[]
    for scale,noun in ((10**12,'триллион'),(10**9,'миллиард'),(10**6,'миллион'),(1000,_MARI[language]['thousand'])):
        coefficient,number=divmod(number,scale)
        if coefficient:
            parts.append((''if coefficient==1 else _mari_group(coefficient,language,independent=False)+' ')+noun)
    if number:parts.append(_mari_group(number,language))
    return ' '.join(parts)
