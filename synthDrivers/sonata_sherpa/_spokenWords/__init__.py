"""Bounded speech-only words; bundled independently by both add-ons.

Never reads documents, changes braille, or imports the other add-on. A capability
report is intentional: an unavailable language must not borrow English rules.
"""
import re
import unicodedata
from decimal import Decimal, localcontext
from functools import lru_cache
import json
from pathlib import Path
from . import english
from .provider_corrections import correct_spelling
from .unicode_rbnf.engine import NoRuleForNumberError

MAX_TEXT = 16384
MAX_MATCHES = 256
ALIASES = {"kk": "kz", "nb": "no", "nn": "no"}
_vendor = None
_rbnf = {}
_INDIC = frozenset({"gu", "mr"})
_CLDR = frozenset({"sq", "hy", "bg", "zh", "ka", "el", "hi", "lb", "ne", "sw", "et", "hr", "ky", "ta", "ur", "ml", "te", "af", "ee", "pa", "or"})
# Newly enabled CLDR rule sets stop before their numeric fallback.
# See sourced-lexical-data/cldr-{af-ee,pa-or}-1128b.json; no Akan/Twi alias.
_CLDR_FINITE = frozenset({"af", "ee", "pa", "or"})
# Exact Decimal selection fixes the retained interpreter's integer-to-float
# rule lookup, not its grammar. Nepali/Chinese retain their separate failures.
_CLDR_EXACT_INTEGER = frozenset({'af','bg','ee','el','et','hi','hr','hy','ka',
    'ky','lb','ml','or','pa','sq','sw','te'})
# Maintained CLDR morphology replaces older literal hundred concatenations.
# Keep the vendored libraries intact; Telugu also needs explicit priority over
# its older num2words converter, including decimal rendering.
_CLDR_PREFERRED = frozenset({"ml", "te"})
# English A uses the tested /eI/ respelling: DECtalk reads "ay" as /aI/.
# This table is used only for explicit character packets, never prose articles.
_LETTERS = {
    "en": dict(zip("abcdefghijklmnopqrstuvwxyz", (
        "eigh", "bee", "see", "dee", "ee", "ef", "gee", "aitch", "eye",
        "jay", "kay", "el", "em", "en", "oh", "pee", "cue", "ar", "ess",
        "tee", "you", "vee", "double you", "ex", "why", "zee"))),
}
_LETTER_DATA = Path(__file__).with_name("letter-names.json")
if _LETTER_DATA.is_file():
    _LETTERS.update(json.loads(_LETTER_DATA.read_text(encoding="utf-8")))
_DIGIT_DATA = Path(__file__).with_name("digit-only.json")
_DIGITS = json.loads(_DIGIT_DATA.read_text(encoding="utf-8")) if _DIGIT_DATA.is_file() else {}
_PARTIAL_DIGITS = json.loads(Path(__file__).with_name("partial-digit-only.json").read_text(encoding="utf-8"))
_NATIVE_GRAPHEME_LANGUAGES = frozenset({"gu", "hi", "ja", "kn", "ko", "ml", "mr", "ne", "raj", "ta", "te", "zh"})
_galician = None


def locale_code(language):
    parts = str(language or "").replace("-", "_").split("_")
    base = parts[0].lower()
    if base == "pt" and any(part.upper() == "BR" for part in parts[1:]):
        return "pt_BR"
    return ALIASES.get(base, base)


def _converters():
    global _vendor
    if _vendor is None:
        from . import num2words
        _vendor = num2words.CONVERTER_CLASSES
    return _vendor


def _letter_profile_allowed(language):
    # These source tables and retained phonetic identities own Latin only.
    if locale_code(language)=='mt':
        from .maltese_digits import supports
        return supports(language)
    return not(locale_code(language)in('fy','ku','af')and any(
        len(tag)==4 and tag.title()!='Latn'
        for tag in str(language).replace('-','_').split('_')[1:]))


def _cldr_profile_allowed(language):
    """New rule sets qualify their written script, not every locale subtag."""
    code=locale_code(language)
    if code=='pa':
        if not isinstance(language,str) or not language.isascii():return False
        match=re.fullmatch(r'pa(?:[-_](?P<script>[A-Za-z]{4}))?(?:[-_](?P<region>IN|PK))?',language,re.I)
        if match is None:return False
        script,region=match['script'],match['region']
        return ((script is None or script.lower()=='guru')
                and (script is not None or region is None or region.lower()!='pk'))
    expected = {'af':'latn','ee':'latn','pa':'guru','or':'orya'}.get(code)
    if expected is None:return True
    tags=str(language).replace('-','_').split('_')[1:]
    scripts=[tag.lower() for tag in tags if len(tag)==4 and tag.isalpha()]
    if any(script!=expected for script in scripts):return False
    # Punjabi without an explicit script is Shahmukhi in Pakistan. Explicit
    # Guru overrides that territory inference;explicit Arab always declines,
    # including pa-Arab-IN. Do not borrow Gurmukhi rules for Shahmukhi.
    return not(code=='pa' and not scripts and any(tag.lower()=='pk' for tag in tags))


def _punjabi_native_field(text):
    """Canonical whole Guru quantity below1e18;not mixed/padded/digit mode."""
    if not isinstance(text,str) or not 1<=len(text)<=18:
        return None
    if not all('\u0a66'<=ch<='\u0a6f' for ch in text):return None
    key=''.join(str(ord(ch)-0xA66)for ch in text)
    return key if len(key)==1 or not key.startswith('0') else None


def _letter_names(language):
    if not _letter_profile_allowed(language):
        return {}
    code = locale_code(language)
    # Regional number rules still use pt_BR. Only the established Portuguese
    # letter-name table is shared; do not collapse the number-processing locale.
    return _LETTERS.get(code, _LETTERS.get('pt', {}) if code == 'pt_BR' else {})


def capability(language):
    from .bounded_cardinals import supports as bounded_supports
    code = locale_code(language)
    if code=='mt':
        from .maltese_digits import supports
        return {"numbers":False,"digits":supports(language),"partialDigits":False,
                "letterNames":bool(_letter_names(language)),"richEnglishForms":False}
    if code=='ga':
        from .irish_numbers import supports
        return {"numbers":supports(language),"digits":supports(language),"partialDigits":False,
                "letterNames":bool(_letter_names(language)),"richEnglishForms":False}
    if code=='sa':
        from .sanskrit_abstract import supports
        return {"numbers":supports(language),"digits":False,"partialDigits":False,
                "letterNames":bool(_letter_names(language)),"richEnglishForms":False}
    if code=='ha':
        from .hausa_cardinals import supports
        # Cardinal qualification does not silently activate digit fallback.
        return {"numbers":supports(language),"digits":False,"partialDigits":False,
                "letterNames":bool(_letter_names(language)),"richEnglishForms":False}
    numbers = (_cldr_profile_allowed(language) and
        (code in _converters() or code in _CLDR or code in _INDIC or code == "gl" or bounded_supports(language, code)))
    return {"numbers": numbers, "digits": (numbers and code not in _PARTIAL_DIGITS) or code in _DIGITS, "partialDigits": code in _PARTIAL_DIGITS, "letterNames": bool(_letter_names(language)),
            "richEnglishForms": code == "en"}


def numeric_context_language(selected_language, declared_language):
    """A same-family source decline may veto quantities,never enable grammar.

    Compatible locales retain the selected renderer (including its qualified
    decimal frame). No family allowlist or model/backend identity is involved.
    Symbol policy is separately owned by basic's symbol_language argument.
    """
    if (not isinstance(declared_language, str) or not declared_language
            or declared_language == selected_language or not locale_code(selected_language)
            or locale_code(declared_language) != locale_code(selected_language)):
        return selected_language
    return declared_language if not capability(declared_language)["numbers"] else selected_language


def _galician_engine():
    """Reuse the pinned Galician rules for both integer and decimal fields."""
    global _galician
    if _galician is None:
        from .numbertext import Soros
        _galician = Soros.compile(Path(__file__).with_name("numbertext").joinpath("gl.sor").read_text(encoding="utf-8"), "gl")
    return _galician


def _galician_decimal(clean, decimal, ordinary_negative):
    # The public validator already owns grouping, identifiers and whole bounds.
    # Limit recursive tail work, not the language's mathematical precision.
    if not re.fullmatch(r'[+-]?(?:0|[1-9][0-9]*)\.[0-9]{1,64}', clean):
        raise ValueError('Outside bounded Galician decimal rendering')
    if clean.startswith('-') and not ordinary_negative:
        raise ValueError('Preserve a non-unary Galician minus')
    source = clean.lstrip('+').replace('.', decimal)
    engine = _galician_engine()
    try:
        result = engine.run(source)
        whole = engine.run(source.split(decimal, 1)[0])
        positive = engine.run(source[1:]) if source.startswith('-') else None
        unsigned_whole = engine.run(source[1:].split(decimal, 1)[0]) if source.startswith('-') else whole
    except RecursionError as error:
        raise ValueError('Galician decimal recursion exceeded its boundary') from error
    if (not isinstance(result, str) or not result.strip()
            or any(character.isdecimal() for character in result)
            or result == whole or result == positive or result == unsigned_whole):
        raise ValueError('Galician decimal renderer lost quantity information')
    return ('+ ' if clean.startswith('+') else '') + result


@lru_cache(maxsize=1024, typed=True)
def cardinal(value, language):
    global _galician
    code = locale_code(language)
    if code=='ga':
        from .irish_numbers import cardinal as irish_cardinal
        return irish_cardinal(value,language)
    if code=='sa':
        from .sanskrit_abstract import cardinal as abstract_cardinal
        return abstract_cardinal(value,language)
    if code=='ha':
        from .hausa_cardinals import cardinal as hausa_cardinal, supports
        if not supports(language):raise NotImplementedError('Hausa Latin count locale not admitted')
        return hausa_cardinal(value)
    if not _cldr_profile_allowed(language):
        raise NotImplementedError('CLDR number script not qualified for ' + str(language))
    if code in ('bn', 'vi') and int(value) < 0:
        # These providers lose/misindex negatives. Reuse positive words and
        # the sourced sign contract rather than passing them a negative value.
        from .exact_decimals import sign_prefix
        return sign_prefix(code) + cardinal(abs(int(value)), language)
    from .bounded_cardinals import supports as bounded_supports, cardinal as bounded_cardinal, EXACT_ONLY_CARDINALS
    if bounded_supports(language, code):
        return bounded_cardinal(value if code in EXACT_ONLY_CARDINALS else int(value), code)
    if (abs(int(value)) >= 10 ** 21 or (code == "ur" and abs(int(value)) >= 10 ** 15)
            or (code in (_CLDR_PREFERRED | _CLDR_FINITE) and abs(int(value)) >= 10 ** 18)):
        raise ValueError("Quantity beyond validated language scale")
    if code=='ta':
        from .tamil_cardinals import cardinal as modern_tamil
        return modern_tamil(int(value))
    converter = None if code in _CLDR_PREFERRED else _converters().get(code)
    if converter is not None:
        if code == 'tr' and int(float(value)) != int(value):
            # The retained Turkish integer path coerces through float. Refuse
            # changed values into the existing exact digit fallback instead.
            raise ValueError('Number converter would round an integer')
        # VI's public wrapper formats even integers through %.2f. Its existing
        # integer formatter avoids binary-float rounding for large quantities.
        result = str(converter.vietnam_number(int(value)) if code == 'vi'
                     else converter.to_cardinal(int(value)))
    elif code in _CLDR:
        from .unicode_rbnf import RbnfEngine
        if code not in _rbnf:
            _rbnf[code] = RbnfEngine.for_language(code)
        try:
            if code in _CLDR_EXACT_INTEGER:
                with localcontext() as context:
                    context.prec=max(context.prec,40)
                    result=_rbnf[code].format_number(Decimal(int(value))).text
            else:
                result = _rbnf[code].format_number(int(value)).text
        except RecursionError as error:
            # A retained high-scale rule may recurse without reducing its
            # remainder. Decline this cardinal into the existing exact-digit
            # or raw fallback;do not broaden grammar or abort the speech queue.
            raise ValueError('Retained CLDR cardinal recursion exceeded its boundary') from error
    elif code == "gl":
        result = _galician_engine().run(str(int(value)))
    elif code in _INDIC:
        from .num_to_words import num_to_word
        if not 0 <= int(value) < 10 ** 9:
            raise ValueError("Indic quantity beyond validated scale")
        result = num_to_word(int(value), lang=code, separator=" ")
    else:
        raise NotImplementedError("Number words unavailable for " + str(language))
    if not result.strip() or any(ch.isdecimal() for ch in result):
        raise ValueError("Number converter did not return complete words")
    return correct_spelling(code,result)



def digit_words(raw, language):
    if locale_code(language)=='mt':
        from .maltese_digits import words
        return words(raw,language)
    table = _DIGITS.get(locale_code(language)) or _PARTIAL_DIGITS.get(locale_code(language))
    if table:
        return " ".join((table[unicodedata.decimal(ch)] or ch) for ch in raw)
    return " ".join(cardinal(unicodedata.decimal(ch), language) for ch in raw)


def number_words(raw, language, decimal, *, _ordinary_negative=True):
    if len(raw) > MAX_TEXT:
        raise ValueError('Number input exceeds bounded text contract')
    # Scope exact arithmetic across all retained providers, including CLDR;
    # never mutate the caller's process/thread-wide Decimal configuration.
    with localcontext() as context:
        context.prec = max(context.prec, len(raw) + 10)
        return _number_words(raw, language, decimal, _ordinary_negative=_ordinary_negative)


def _retain_existing_zero_point_frame(clean, value, result, converter):
    """Exact zero count ONLY inside a complete retained all-zero point frame.

    Do not infer a point from bare whole words or reinterpret fractional
    denominator grammar. No new language vocabulary or separator admission.
    """
    if '.' not in clean or set(clean.split('.')[1]) != {'0'}:
        return result
    point = getattr(converter, 'pointword', None)
    if not isinstance(point, str) or not point:
        return result
    zero = str(converter.to_cardinal(0))
    if not zero.strip() or any(ch.isdecimal() for ch in zero):
        return result
    prefix = str(converter.to_cardinal(int(value))) + ' ' + point + ' '
    if not result.startswith(prefix):
        return result
    suffix = result[len(prefix):]
    if re.fullmatch(re.escape(zero) + '(?: ' + re.escape(zero) + ')*', suffix) is None:
        return result
    return prefix + ' '.join([zero] * len(clean.split('.')[1]))


def _number_words(raw, language, decimal, *, _ordinary_negative=True):
    code = locale_code(language)
    if code=='ga':
        from .irish_numbers import number_words as irish_number_words
        return irish_number_words(raw,language)
    if code=='sa':
        from .sanskrit_abstract import number_words as abstract_words
        return abstract_words(raw,language)
    if code=='ha':
        from .hausa_cardinals import number_words as hausa_number_words
        return hausa_number_words(raw,language)
    if not _cldr_profile_allowed(language):
        raise NotImplementedError('CLDR number script not qualified for ' + str(language))
    from .bounded_cardinals import EXACT_ONLY_CARDINALS
    if code in EXACT_ONLY_CARDINALS:
        # A lexical point does not license signs, grouping, fractions or IDs.
        if not re.fullmatch(r'(?:0|[1-9][0-9]*)',raw):
            raise ValueError('Exact cardinal requires a canonical unsigned integer')
        return cardinal(int(raw),language)
    # Reuse accepted grouping validation; no ambiguous separator guessing.
    english.number(raw, decimal)
    grouping = "," if decimal == "." else "."
    clean = raw.replace(grouping, "").replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    clean = clean.replace(decimal, ".")
    # NUM already accepts .05/-.05. Exact provider helpers need its equivalent
    # explicit whole0; this is internal only, never a rewrite of fallback text.
    clean = re.sub(r'^([+-]?)\.', r'\g<1>0.', clean)
    value = Decimal(clean)
    if (value.copy_abs() >= 10 ** 21 or (locale_code(language) == "ur" and value.copy_abs() >= 10 ** 15)
            or (code in (_CLDR_PREFERRED | _CLDR_FINITE) and value.copy_abs() >= 10 ** 18)):
        raise ValueError("Quantity beyond validated bound")
    integer = clean.lstrip("+-").split(".")[0]
    if len(integer) > 1 and integer.startswith("0"):
        if code=='pa':raise ValueError('Punjabi padding belongs to explicit digits')
        if raw.isdecimal():
            return digit_words(raw, language)
        raise ValueError("Preserve identifier-like leading zeros")
    from .exact_decimals import POINT_LANGUAGES, render_point
    exact_zero = '.' in clean and code in (POINT_LANGUAGES | {'it', 'cy', 'ky', 'bn', 'vi'})
    if value.is_signed() and value.is_zero() and code not in ('bn', 'vi') and not exact_zero:
        # int(-0) loses the written sign before any provider can inspect it.
        # Keep it in the existing raw/digit fallback rather than invent words.
        raise ValueError('Preserve written negative zero')
    if code == 'gl' and '.' in clean:
        return _galician_decimal(clean, decimal, _ordinary_negative)
    if clean.startswith('+'):
        # Retain the authored sign without borrowing a foreign sign word.
        # basic's existing symbol policy still decides whether to name it.
        return '+ ' + number_words(clean[1:], language, '.')
    if code in ('bn', 'vi') and value.is_signed() and '.' not in clean:
        # Preserve written negative zero as well as negative nonzero values.
        from .exact_decimals import sign_prefix
        return sign_prefix(code) + cardinal(abs(int(value)), language)
    if _ordinary_negative and value < 0 and '.' not in clean:
        from .ordinary_signs import negative_integer
        repaired = negative_integer(int(value), code, language, cardinal, _converters())
        if repaired is not None:
            return repaired
    if code in ('it', 'cy', 'ky', 'bn', 'vi') and '.' in clean:
        from .exact_decimals import render as exact_decimal
        return exact_decimal(clean, code, lambda n: cardinal(n, language),
                             _converters().get(code))
    if code in ('az','kz') and re.fullmatch(r'(0|[1-9][0-9]{0,5})\.[0-9]{1,'+str(4 if code=='az'else 5)+'}',clean) and value<=999999:
        from .native_decimals import render as sourced_decimal
        return sourced_decimal(clean,code,lambda n:digit_words('0',language)if n==0 else cardinal(n,language))
    if code=='ta':
        from .tamil_cardinals import number as modern_tamil_number
        return modern_tamil_number(clean)
    if value == int(value) and "." not in clean:
        return cardinal(int(value), language)
    code = locale_code(language)
    converter = None if code in _CLDR_PREFERRED else _converters().get(code)
    if converter is not None:
        if code in POINT_LANGUAGES and '.' in clean:
            return correct_spelling(code, render_point(
                clean, code, lambda n: cardinal(n, language), converter))
        if code == 'tr' and '.' in clean:
            # This provider always extracts two places, even when an exactly
            # representable binary fraction passes its float-equality guard.
            if any(digit != '0' for digit in clean.split('.')[1][converter.precision:]):
                raise ValueError('Number converter discarded a nonzero fractional part')
        if code == 'fa' and '.' in clean:
            fraction = clean.split('.')[1]
            # The retained provider special-cases numerator5 as "one half"
            # at EVERY denominator. Only5tenths is half; keep other scales
            # in the exact fallback, without inventing Persian grammar.
            if len(fraction) != 1 and fraction.lstrip('0') == '5':
                raise ValueError('Number converter changed fractional denominator')
        if code == 'ar' and '.' in clean:
            # The identical donor/provider path rounds at nine places, then
            # slices to partPrecision. Decline nonzero loss into our existing
            # exact fallback, including partial tails and upward rounding.
            places = min(int(converter.partPrecision), 9)
            if places < 1 or any(digit != '0' for digit in clean.split('.')[1][places:]):
                raise ValueError("Number converter discarded a nonzero fractional part")
        # ID/TH and several other providers perform Decimal arithmetic. The
        # process-wide context (normally 28 digits) must not round our authored
        # quantity or change another caller's context/rounding configuration.
        # HU's integral Decimal branch counts len(str(value)), including
        # '.00', when choosing its integer scale. Pass the exact integer to
        # that existing branch; otherwise e.g.1000000.00 recurses unchanged.
        # The authored zero-tail collision guard below still owns fallback.
        converter_value = int(value) if code == 'hu' and value == value.to_integral_value() else value
        result = str(converter.to_cardinal(converter_value))
        if code in ('sr', 'uk', 'lt', 'lv', 'kz') and '.' in clean and set(clean.split('.')[1]) == {'0'}:
            # These retained providers prepend every leading zero, then also
            # render int(tail)==0. Remove ONLY that proven duplicate zero;
            # keep their point/whole/sign vocabulary and nonzero tail grammar.
            # KZ reaches this only after its earlier qualified unsigned low
            # fractional route has returned; that denominator grammar stays.
            zero = str(converter.to_cardinal(0))
            frame = str(converter.to_cardinal(int(value))) + ' ' + converter.pointword + ' '
            expected = frame + ' '.join([zero] * (len(clean.split('.')[1]) + 1))
            if result != expected:
                raise ValueError('Unexpected retained all-zero decimal frame')
            result = result[:-(len(zero) + 1)]
        result = _retain_existing_zero_point_frame(clean, value, result, converter)
        if code == 'tr' and not result.strip():
            # Float/Decimal rejection is an empty magnitude, not a successful
            # unsigned reading to which the sign adapter may prepend eksi.
            raise ValueError('Converter returned empty Turkish magnitude')
        if value.is_signed() and result == str(converter.to_cardinal(abs(converter_value) if code == 'hu' else value.copy_abs())):
            from .exact_decimals import SIGNED_FRACTION_LANGUAGES
            if code not in SIGNED_FRACTION_LANGUAGES:
                raise ValueError('Number converter discarded a negative sign')
            result = converter.negword.strip() + ' ' + result
    elif code in _CLDR:
        cardinal(0, language)  # Ensure the per-language rule engine exists.
        if code in ('pa','or','af','ee') and '.' in clean:
            from .cldr_decimal_fields import render_cldr_point
            result=render_cldr_point(clean,code,lambda n:cardinal(n,language),
                lambda tail:digit_words(tail,language),
                lambda n:correct_spelling(code,_rbnf[code].format_number(n).text))
        else:
            from .cldr_decimal_fields import allows_extended_point, render_extended_point
            if allows_extended_point(clean, code, language):
                result = render_extended_point(
                    clean, code, language, lambda n: cardinal(n, language),
                    lambda tail: digit_words(tail, language), _rbnf[code].format_number,
                    lambda text: correct_spelling(code, text))
            else:
                try:
                    result = _rbnf[code].format_number(value).text
                except RecursionError as error:
                    raise ValueError('Retained CLDR decimal recursion exceeded its boundary') from error
    else:
        raise NotImplementedError("Decimal rules unavailable for " + str(language))
    if not result.strip() or any(ch.isdecimal() for ch in result):
        raise ValueError("Converter returned numeric characters")
    result = correct_spelling(code,result)
    if '.' in clean and value == value.to_integral_value() and result == cardinal(int(value), language):
        # Any retained renderer's whole-only answer erases an authored zero
        # tail. Keep the existing exact digit fallback: this is a result
        # collision guard, not a locale list or a new decimal/separator rule.
        raise ValueError('Number converter discarded an authored zero tail')
    if value != value.to_integral_value() and result == cardinal(int(value), language):
        # Some providers round small fractions away internally. A plausible
        # integer-only answer is still data loss: let the existing exact digit
        # fallback preserve the input rather than inventing decimal vocabulary.
        raise ValueError("Number converter discarded a nonzero fractional part")
    return result



def _letter_key(character, language):
    # Python's default casing is not Turkish casing. Preserve the distinct
    # dotless/dotted letter identities before consulting the sourced table.
    if locale_code(language) in ("tr", "az"):
        return {"I": "ı", "İ": "i"}.get(character, character.lower())
    return character.lower()


def _serbian_spelling_units(text):
    """The native Latin alphabet has three two-codepoint letters."""
    text = unicodedata.normalize("NFC", text)
    index = 0
    while index < len(text):
        pair = text[index:index + 2]
        size = 2 if pair.lower() in ("dž", "lj", "nj") else 1
        yield text[index:index + size]
        index += size


def _swahili_spelling_units(text):
    """CH is one attested native alphabet unit; do not invent a bare C name."""
    index = 0
    while index < len(text):
        size = 2 if text[index:index + 2].lower() == "ch" else 1
        yield text[index:index + size]
        index += size


def _ingush_spelling_units(text):
    """Only the twelve two-codepoint units named by Kodzoev2016, page4."""
    pairs = ("аь", "гӏ", "кх", "къ", "кӏ", "пӏ", "тӏ", "хь", "хӏ", "цӏ", "чӏ", "яь")
    index = 0
    while index < len(text):
        size = 2 if text[index:index + 2].lower() in pairs else 1
        yield text[index:index + size]
        index += size


def _karakalpak_spelling_units(text):
    """Only the SH/CH units named by the 2016 orthography, page 5."""
    index = 0
    while index < len(text):
        size = 2 if text[index:index + 2].lower() in ("sh", "ch") else 1
        yield text[index:index + size]
        index += size


def unresolved_spelling_units(text, language):
    """Unmapped alphabetic units; native grapheme-reading policies stay explicit."""
    code = locale_code(language)
    if code in _NATIVE_GRAPHEME_LANGUAGES:
        return ()
    text = unicodedata.normalize("NFC", text)
    units = (_serbian_spelling_units(text) if code == 'sr' else
             _swahili_spelling_units(text) if code == 'sw' else
             _ingush_spelling_units(text) if code == 'inh' else
             _karakalpak_spelling_units(text) if code == 'kaa' else text)
    names = _letter_names(language)
    return tuple(dict.fromkeys(unit for unit in units
                               if any(ch.isalpha() for ch in unit) and _letter_key(unit, language) not in names))


def spell(text, language, digits=True):
    """Expand only a spelling packet, never letters inside normal prose.

    Already expanded native names and phonetic descriptions stay intact. This
    table deliberately has no made-up international/English fallback.
    """
    text = unicodedata.normalize("NFC", text)
    names = _letter_names(language)
    pieces = []
    # Explicit native character packets must preserve combining vowels,
    # conjuncts, kana marks and conjoining Hangul Jamo within a Unicode unit.
    # This changes boundaries only; it supplies no invented name or reading.
    if locale_code(language) in _NATIVE_GRAPHEME_LANGUAGES:
        from .uniseg.graphemecluster import grapheme_clusters
        units = grapheme_clusters(text)
    elif locale_code(language) == "sr":
        units = _serbian_spelling_units(text)
    elif locale_code(language) == "sw":
        units = _swahili_spelling_units(text)
    elif locale_code(language) == "inh":
        units = _ingush_spelling_units(text)
    elif locale_code(language) == "kaa":
        units = _karakalpak_spelling_units(text)
    else:
        units = text
    for ch in units:
        if locale_code(language) in _NATIVE_GRAPHEME_LANGUAGES:
            ch = unicodedata.normalize("NFC", ch)
        key = _letter_key(ch, language)
        if key in names:
            pieces.append(names[key])
        elif digits and ch.isdecimal() and (capability(language)["digits"] or capability(language)["partialDigits"]):
            pieces.append(digit_words(ch, language))
        else:
            pieces.append(symbols(language).get(ch, ch))
    # Natural pauses keep adjacent English letter names distinguishable.
    spoken = (", " if locale_code(language) == "en" else " ").join(pieces)
    # A sentence boundary gives isolated vowel names normal prosody without
    # speaking explanatory words. Inside a spelling sequence use commas only.
    if locale_code(language) == "en" and len(text) == 1 and text.lower() in ("a", "e"):
        return spoken + "."
    return spoken


@lru_cache(maxsize=64)
def symbols(language):
    data = json.loads(Path(__file__).with_name("symbols.json").read_text(encoding="utf-8"))
    normalized = str(language or "").replace("-", "_")
    return data.get(normalized, data.get(normalized.split("_")[0].lower(), {}))


_GEORGIAN_MONEY_AMOUNT = r"(?:[\d.,/:+eE\-\u2212][\d.,/:+eE\-\u2212 \t\u00a0\u202f]*\d|\d)"
_GEORGIAN_MONEY_PREFIX_AMOUNT = _GEORGIAN_MONEY_AMOUNT + r"(?:[ \t\u00a0\u202f]*[/:+eE\-\u2212]|[.,]{2,})*"
_GEORGIAN_MONEY_SUFFIX_AMOUNT = _GEORGIAN_MONEY_AMOUNT + r"[\d.,/:+eE\-\u2212 \t\u00a0\u202f]*"
_GEORGIAN_MONEY_MARKER = r"[+\-\u2212]*(?:GEL|\u20be)"


def _georgian_money_expression():
    # Own malformed numeric fields too. Ending at a digit leaves sentence
    # punctuation outside the field; existing resource/identifier guards win.
    return (r"(?<!\w)(?:" + _GEORGIAN_MONEY_MARKER + r"[ \t\u00a0\u202f]*" + _GEORGIAN_MONEY_PREFIX_AMOUNT +
            "|" + _GEORGIAN_MONEY_SUFFIX_AMOUNT + r"[ \t\u00a0\u202f]*" +
            _GEORGIAN_MONEY_MARKER + r"(?![ \t\u00a0\u202f]*" + _GEORGIAN_MONEY_PREFIX_AMOUNT + r"))(?!\w)")


@lru_cache(maxsize=1)
def _georgian_money_tokenizer():
    anchor = "|(?P<currency>"
    source = english.TOKEN.pattern
    assert source.count(anchor) == 1
    return re.compile(source.replace(anchor, "|(?P<georgianMoney>" +
                      _georgian_money_expression() + ")" + anchor, 1), english.TOKEN.flags)


@lru_cache(maxsize=1)
def _clock_offset_tokenizer():
    # First cab5d554's opaque span, not its semantic clock/zone formatter.
    # Without whole-field ownership the tail after an offset colon can become
    # a separate ordinary quantity. Preserve original text or spell its digits.
    offset = (r'(?<!\d)\d{1,2}:\d{2}(?::\d{2})?'
              r'[+\-\u2212]\d{1,6}(?::\d{1,6}){0,2}(?![\w:])')
    return re.compile(r'(?P<opaqueClockOffset>' + offset + ')|' +
                      english.TOKEN.pattern, english.TOKEN.flags)


def _georgian_single_money_scalar(raw, decimal):
    match = re.fullmatch(
        r"(?P<prefix>" + _GEORGIAN_MONEY_MARKER + r")[ \t\u00a0\u202f]*(?P<amount>" + _GEORGIAN_MONEY_PREFIX_AMOUNT +
        r")|(?P<suffixAmount>" + _GEORGIAN_MONEY_SUFFIX_AMOUNT + r")[ \t\u00a0\u202f]*(?P<suffix>" +
        _GEORGIAN_MONEY_MARKER + ")", raw)
    if not match:
        return False
    marker = match["prefix"] or match["suffix"]
    amount = (match["amount"] or match["suffixAmount"]).strip()
    signs = re.match(r"[+\-\u2212]*", marker)[0]
    if len(signs) > 1 or signs and amount.startswith(("+", "-", "\u2212")):
        return False
    if not re.fullmatch(english.NUM, amount):
        return False
    try:
        english.number(amount, decimal)
    except (ValueError, OverflowError, TypeError, AssertionError, IndexError, KeyError):
        return False
    return True



def convert(text, language, options, decimal=".", date_order="mdy", *, _georgian_money_guard=True, _native_quantity_guard=True):
    """Retain English semantic precedence; foreign forms are capability bounded.

    Unsupported foreign dates/times/currencies remain intact rather than being
    reinterpreted as unrelated quantities. Explicit digit mode may name their
    digits. The driver can use that basic fallback without claiming rich forms.
    """
    if not text or len(text) > MAX_TEXT:
        return text
    if options.get('times'):
        from .advanced_time_fields import prepare
        prepared=prepare(text,language,cardinal)
        if prepared is not None:
            return prepared
    code = locale_code(language)
    if _native_quantity_guard and options.get('numbers'):
        from .native_quantity_fields import ascii_quantity
        key=ascii_quantity(text,language)
        if key is not None:
            # Reuse the exact old ASCII route/options,not a second grammar.
            result=convert(key,language,options,decimal,date_order,
                           _georgian_money_guard=_georgian_money_guard,
                           _native_quantity_guard=False)
            return result if isinstance(result,str)and result and not any(ch.isdecimal()for ch in result)else text
    if code=='sa':
        from .sanskrit_abstract import convert as abstract_convert
        return abstract_convert(text,language,options)
    if code=='pa' and options.get('numbers') and _cldr_profile_allowed(language):
        key=_punjabi_native_field(text)
        if key is not None:
            try:return cardinal(int(key),language)
            except (ValueError,TypeError,ArithmeticError,NotImplementedError,NoRuleForNumberError):return text
    if code=='ha':
        from .hausa_cardinals import convert as hausa_convert
        return hausa_convert(text,language,options)
    if code == "en":
        # English owns token-local Unicode digit projection. Do not normalize
        # disabled/identifier text before its semantic precedence decisions.
        return english.convert(text, options, decimal, date_order)
    if not (capability(language)["digits"] or capability(language)["partialDigits"]):
        return text

    source_text = text

    def word_edge(ch):
        return ch == '_' or ch.isalnum() or unicodedata.category(ch).startswith('M')

    def expand_digits(match, source):
        raw = match[0]
        words = digit_words(raw, language)
        if words == raw:
            return raw
        prefix = ' ' if match.start() and word_edge(source[match.start()-1]) and not words[0].isdecimal() else ''
        suffix = ' ' if match.end() < len(source) and word_edge(source[match.end()]) and not words[-1].isdecimal() else ''
        return prefix + words + suffix

    def fallback(raw, preserve_separator=False, span=None):
        if not options.get("digits"):
            return raw
        result = re.sub(r"\d+", lambda m: expand_digits(m, raw), raw)
        # A number-only match cannot see the identifier letters outside it.
        # Preserve those original speech boundaries, not merely raw's interior.
        if span and result:
            start, end = span
            if raw[0].isdecimal() and not result[0].isdecimal() and start and word_edge(source_text[start-1]):
                result = ' ' + result
            if raw[-1].isdecimal() and not result[-1].isdecimal() and end < len(source_text) and word_edge(source_text[end]):
                result += ' '
        if not preserve_separator and raw.startswith("-") and raw[1:].replace(decimal, "").isdigit() and "-" not in symbols(language):
            # Preserve the numeric minus as a math symbol. An unreviewed minus
            # word must not become a disposable punctuation hyphen downstream.
            result = "−" + result[1:]
        return result

    def replace(match):
        raw = match[0]
        source_raw = source_text[match.start():match.end()]
        def raw_fallback(preserve_separator=False):
            return fallback(source_raw, preserve_separator, match.span())
        kind = match.lastgroup
        if kind=='opaqueExplicitComposite':
            # First's qualified opaque fallback retains the established basic
            # Digits route,including locale-specific numeric-minus spelling.
            # Drop all advanced/quantity flags so recursion cannot reclaim it.
            return convert(source_raw,language,{'numbers':False,'digits':bool(options.get('digits'))},decimal,date_order)
        if kind == "georgianMoney":
            if _georgian_single_money_scalar(raw, decimal):
                # Preserve the existing complete scalar reading, including its
                # identifier/compact-token and explicit digit-mode decisions.
                return convert(raw, language, options, decimal, date_order, _georgian_money_guard=False)
            return raw_fallback()
        if kind == "protected":
            return raw_fallback()
        if kind != "number" or not options.get("numbers") or not capability(language)["numbers"]:
            return raw_fallback()
        start, end = match.span()
        if code in ('pa','ga') and re.search(r'(?i)(?:^|\s)ID\s*[:#=]\s*$',text[:start]):
            return raw_fallback()
        if code=='ga' and re.fullmatch(r'[1-9][0-9]{2}',raw) and text.strip()!=raw:
            # This addition qualifies standalone abstract100..999 only. Keep
            # noun/personal counts,labels and series on their prior digit/raw
            # route;the existing0..99 reading remains independently qualified.
            return raw_fallback()
        if (code == 'gl' and start and text[start - 1] == '−' and decimal in raw):
            # An unprojected sign belongs to a zero, identifier or non-unary
            # field. Do not expand only its unsigned decimal operand.
            return raw_fallback()
        if ((start and word_edge(text[start-1])) or
                (end < len(text) and word_edge(text[end]))):
            # A retained, unverified zero next to already-spelled identifier/date
            # pieces must not turn a separator into a unary minus on pass two.
            return raw_fallback(preserve_separator=code in _PARTIAL_DIGITS and raw.startswith('-0'))
        try:
            from .bounded_cardinals import EXACT_ONLY_CARDINALS
            if code in EXACT_ONLY_CARDINALS and text.strip()!=raw:
                return raw_fallback()
            from .ordinary_signs import unary_context
            return number_words(raw, language, decimal, _ordinary_negative=unary_context(text, start, end))
        except (ValueError, OverflowError, TypeError, NotImplementedError, AssertionError, IndexError, KeyError, NoRuleForNumberError):
            return raw_fallback()

    # Use exactly the established bounded composite tokenizer. Decimal digits
    # outside ASCII are handled separately as explicit digit words only.
    tokenizer = _georgian_money_tokenizer() if code == "ka" and _georgian_money_guard and ("GEL" in text or "\u20be" in text) else english.TOKEN
    if code in ('ta', 'te', 'crh', 'sah', 'os', 'lb', 'tyv') and ':' in text:
        tokenizer = _clock_offset_tokenizer()
    from .temporal_spans import explicit_composite_tokenizer
    tokenizer=explicit_composite_tokenizer(tokenizer,times=bool(options.get('times')),
                                         phones=bool(options.get('phones')))
    from .ordinary_signs import project_unicode_minus
    def can_project(raw):
        try:
            return bool(number_words(raw, language, decimal))
        except (ValueError, OverflowError, TypeError, NotImplementedError, AssertionError, IndexError, KeyError, NoRuleForNumberError):
            return False
    if decimal == ',':
        text = project_unicode_minus(text, options, tokenizer, MAX_MATCHES,
                                     can_render=can_project, decimal_comma=True)
    else:
        text = project_unicode_minus(text, options, tokenizer, MAX_MATCHES,
                                     can_render=can_project)
    result = tokenizer.sub(replace, text, count=MAX_MATCHES)
    if options.get("digits"):
        source_result = result
        result = re.sub(r"\d+", lambda m: expand_digits(m, source_result), result, count=MAX_MATCHES)
    return result


@lru_cache(maxsize=512)
def _grapheme_property(character):
    from .uniseg.graphemecluster import grapheme_cluster_break
    return grapheme_cluster_break(character).value


def _attached_native_mark(text, index):
    """Local GB4/5, GB9/9a/9b attachment test; no whole-prose segmentation."""
    character = text[index]
    if not index or not (unicodedata.category(character).startswith("M") or character in "\u200c\u200d"):
        return False
    previous = _grapheme_property(text[index - 1])
    current = _grapheme_property(character)
    controls = ("Control", "CR", "LF")
    return (previous not in controls and current not in controls and
            (current in ("Extend", "SpacingMark", "ZWJ") or previous == "Prepend"))


def _word_internal_joiner(text, index):
    """An orthographic joiner between letters is not a symbol-name request."""
    if text[index] not in "\u200c\u200d":
        return False
    before, after = index - 1, index + 1
    while before >= 0 and unicodedata.category(text[before]).startswith("M"):
        before -= 1
    while after < len(text) and unicodedata.category(text[after]).startswith("M"):
        after += 1
    return before >= 0 and after < len(text) and text[before].isalpha() and text[after].isalpha()


def _word_internal_composing_mark(text, index, language=None):
    """Preserve received composing letters in bounded literal words.

    Existing internal-letter cases stay exact. New word-edge cases require
    one decomposition in a <=64-codepoint multi-letter word with ordinary
    boundaries AND an existing locale-qualified composed identity. Lookup
    receives the actual text;standalone-only records cannot grant word scope.
    Singletons,extra marks,identifiers/math boundaries and unknown letters
    keep the symbol path. No names or normalized text are substituted here.
    """
    if (index < 1
            or not unicodedata.category(text[index]).startswith('M')
            or not text[index-1].isalpha()):
        return False
    composed = unicodedata.normalize('NFC', text[index - 1:index + 1])
    if len(composed) != 1 or not composed.isalpha():
        return False
    if index>=2 and index+1<len(text) and text[index-2].isalpha() and text[index+1].isalpha():
        return True
    if not language or not _letter_profile_allowed(language):return False
    key=_letter_key(composed,language)
    if key not in _letter_names(language):
        from .localized_character_words import lookup
        if not (lookup(composed,language,original_text=text) or lookup(key,language,original_text=text)):
            return False
    start,end=index-1,index+1
    while start and text[start-1].isalpha():
        start-=1
        if end-start>64:return False
    while end<len(text) and text[end].isalpha():
        end+=1
        if end-start>64:return False
    if end-start<3:return False  # At least two letters,not a naked glyph.
    before=text[start-1]if start else ''
    after=text[end]if end<len(text)else ''
    boundaries="!,-.:?;'\"()[]{}«»“”‘’…"
    return ((not before or before.isspace() or before in boundaries)
            and (not after or after.isspace() or after in boundaries))


def _basic_number_text(text, language, *, numbers=True):
    """The existing numeric safety pass,also used by recovery context checks."""
    expanded = convert(text, language, {"numbers": numbers, "digits": True}, _native_quantity_guard=False)
    # The richer optional parser is bounded. The safety net must also cover
    # residual digits beyond its match/text limits, using a deterministic pass.
    # A long identifier is digit-spelled rather than guessed as a huge quantity.
    if (capability(language)["digits"] or capability(language)["partialDigits"]):
        pieces=[]
        index=0
        while index < len(expanded):
            if not expanded[index].isdecimal():
                pieces.append(expanded[index]); index += 1
                continue
            end=index+1
            while end < len(expanded) and expanded[end].isdecimal():
                end += 1
            raw = expanded[index:end]
            converted = digit_words(raw,language)
            pieces.extend((" ",converted," ") if converted != raw else (raw,))
            index=end
        expanded="".join(pieces)
    return expanded


def basic(text, language, *, name_symbols=True, numbers=True, symbol_language=None,
          preserve_word_marks=True):
    """Standalone driver safety net, idempotent on already expanded words."""
    expanded = _basic_number_text(text, language, numbers=numbers)
    symbol_language = language if symbol_language is None else symbol_language
    # Number expansion must not manufacture a word/grapheme origin. Without
    # an unchanged literal carrier,retain the established naming policy.
    literal_word_context = preserve_word_marks and expanded == text
    names = symbols(symbol_language)
    native_marks = locale_code(symbol_language) in _NATIVE_GRAPHEME_LANGUAGES
    # Preserve normal sentence punctuation accepted by the model frontend.
    # Name surviving meaningful symbols; never erase unknown characters.
    spoken = []
    # Persian uses these inside ordinary words, not only ordinal lexemes.
    # Explicit character inspection still goes through character_packet.
    persian = locale_code(symbol_language) == 'fa'
    for index, character in enumerate(expanded):
        if persian and _word_internal_joiner(expanded, index):
            spoken.append(character)
            continue
        if literal_word_context and name_symbols and character in names and _word_internal_composing_mark(expanded, index, symbol_language):
            spoken.append(character)
            continue
        if native_marks and _attached_native_mark(expanded, index):
            spoken.append(character)
            continue
        if character in "'\u2019":
            # NVDA preserves in-word apostrophes below punctuation ALL. Keep
            # that decision, including trailing possessives, and use the
            # ASCII form actually supported by the English Silero frontend.
            previous = index - 1
            while previous >= 0 and unicodedata.category(expanded[previous]).startswith("M"):
                previous -= 1
            if previous >= 0 and expanded[previous].isalnum():
                spoken.append("'")
                continue
        if name_symbols and character in names and character not in "!,-.:?;'\"()" and not character.isspace():
            spoken.append(" " + names[character] + " ")
        else:
            spoken.append(character)
    return "".join(spoken)


def character_packet(text, language, digits=True, app_dir=None, *, model_metadata=None, declared_language=None, selected_speaker=None):
    """Native names or bundled licensed identities; preserve raw units."""
    from .uniseg.graphemecluster import grapheme_clusters
    from .localized_character_words import lookup as bundled_lookup, maximum_unit_length
    def lookup(unit,language,app_dir=None):
        return bundled_lookup(unit,language,app_dir,original_text=text)if _letter_profile_allowed(language)else None
    units = list(grapheme_clusters(text))
    names = _letter_names(language)
    # Ninada's Odia/Punjabi frontends accept whole native syllables. New
    # standalone mark descriptions must not spell those syllables apart.
    # Keep this explicit-character policy separate from basic/prose rules.
    native_cluster_language = locale_code(language) in _NATIVE_GRAPHEME_LANGUAGES
    maximum = max(max((len(key) for key in names), default=1), maximum_unit_length(language))
    result = [];index = 0
    while index < len(units):
        raw = units[index];consumed = 1
        for size in range(min(maximum, len(units) - index), 1, -1):
            candidate = ''.join(units[index:index + size])
            key = _letter_key(unicodedata.normalize("NFC", candidate), language)
            if key in names or lookup(unicodedata.normalize('NFC', candidate), language, app_dir) or lookup(key, language, app_dir):
                raw = candidate;consumed = size;break
        normalized = unicodedata.normalize("NFC", raw)
        cluster_range = {'or': (0x0b00, 0x0b7f), 'pa': (0x0a00, 0x0a7f)}.get(locale_code(language))
        additional_native_cluster = bool(cluster_range and len(normalized) > 1
            and any(unicodedata.category(ch).startswith('M') for ch in normalized)
            and all(cluster_range[0] <= ord(ch) <= cluster_range[1] or ch in '\u200c\u200d'
                    for ch in normalized))
        key = _letter_key(normalized, language)
        words = names.get(key);kind = 'sourced_name'
        if words is None and normalized.isdecimal():
            supported = capability(language)
            # Lith decimal VALUE, not a historic glyph name. The selected
            # Sinhala frontend already speaks ASCII digits. Admit one exact
            # incoming numeric unit only; do not normalize prose, clusters or
            # archaic nondecimal numerals. Native/custom symbol choices reach
            # this branch only when NVDA explicitly requests CharacterMode.
            if (digits and text == raw and len(raw) == 1
                    and '\u0de6' <= raw <= '\u0def'
                    and re.fullmatch(r'si(?:[_-]Sinh)?(?:[_-]LK)?', str(language or ''), re.I)):
                words = str(unicodedata.decimal(raw))
                kind = 'bundled_explicit_character_decimal_value'
            elif digits and not (supported['digits'] or supported['partialDigits']):
                words = normalized;kind = 'unexpanded_digit'
            else:
                words = digit_words(normalized, language) if digits else normalized;kind = 'digit'
        if words is None:
            words = symbols(language).get(normalized);kind = 'sourced_symbol'
        if words is None and raw.isspace() and not text.isspace():
            words = raw;kind = 'boundary'
        if words is None:
            found = lookup(normalized, language, app_dir) or lookup(key, language, app_dir)
            if found:
                words = found[0];kind = 'bundled_' + found[2]
            elif len(normalized) > 1:
                # Keep the grapheme intact while naming each constituent only
                # when every part has a bundled description in this locale.
                constituents = [lookup(ch, language, app_dir) for ch in normalized]
                # Some newly qualified names identify an isolated written
                # sign only. Do not promote them to cluster/word-ending rules.
                constituents = [None if value and value[2].startswith('standalone_')
                                else value for value in constituents]
                new_explicit = any(value and 'explicit_character_' in value[2] for value in constituents)
                preserve_native_cluster = (new_explicit
                    and (native_cluster_language or additional_native_cluster)
                    and any(ch.isalpha() for ch in normalized))
                if all(constituents) and not preserve_native_cluster:
                    words = ' '.join(value[0] for value in constituents)
                    kind = ('bundled_explicit_character_constituents'
                            if new_explicit
                            else 'bundled_constituent_descriptions')
        if words is None and (native_cluster_language or additional_native_cluster) and any(ch.isalpha() for ch in normalized):
            words = normalized;kind = 'native_reading_policy'
        if words is None and locale_code(language) in ('tw','ak') and len(normalized)==1 and normalized.casefold() in 'abdeɛfghiklmnoɔprstuwy':
            # Bounded Twi alphabet phonetic readings, not invented letter names.
            words = normalized;kind = 'native_reading_policy'
        result.append((raw, words, kind if words is not None else 'unresolved'))
        index += consumed
    if model_metadata is not None:
        try:
            from ..africa_review_readings import repair as africa_review_repair
        except ImportError:
            from africa_review_readings import repair as africa_review_repair
        result = africa_review_repair(result, text, language, model_metadata, digits=digits)
        if digits and model_metadata.get('pipeline')=='vekol_onnx':
            try:
                from ..vekol_text import repair_digit as vekol_digit_repair
            except ImportError:
                from vekol_text import repair_digit as vekol_digit_repair
            result=vekol_digit_repair(result,text,language,model_metadata,declared_language,selected_speaker)
        from .serbski_dsb_spelling import repair as serbski_repair
        result = serbski_repair(result, text, language, model_metadata, selected_speaker)
        from .dutch_coqui_spelling import repair
        result = repair(result, text, language, model_metadata, declared_language)
        from .spanish_coqui_spelling import repair as spanish_repair
        result = spanish_repair(result, text, language, model_metadata, declared_language)
        from .kale_nano_spelling import repair as kale_repair
        result = kale_repair(result, text, language, model_metadata, declared_language)
        from .kale_tiny_spelling import repair as kale_tiny_repair
        result = kale_tiny_repair(result, text, language, model_metadata, declared_language)
        from .acholi_mms_digits import repair as acholi_digit_repair
        result = acholi_digit_repair(result, text, language, model_metadata, declared_language)
        from .achi_mms_digit_one import repair as achi_one_repair
        result = achi_one_repair(result, text, language, model_metadata, declared_language)
        from .achuar_mms_digits import repair as achuar_digit_repair
        result = achuar_digit_repair(result, text, language, model_metadata, declared_language)
        from .ace_mms_digits import repair as ace_digit_repair
        result = ace_digit_repair(result, text, language, model_metadata, declared_language)
        from .faroese_mms_eth import repair as faroese_eth_repair
        result = faroese_eth_repair(result, text, language, model_metadata, declared_language)
        from .faroese_mms_letters import repair as faroese_letter_repair
        result = faroese_letter_repair(result, text, language, model_metadata, declared_language)
        from .faroese_mms_acute import repair as faroese_acute_repair
        result = faroese_acute_repair(result, text, language, model_metadata, declared_language)
        if locale_code(language) == 'az':
            from .azerbaijani_cis_dot import repair as azeri_dot_repair
            result = azeri_dot_repair(result, text, language, model_metadata)
        if locale_code(language) == 'si':
            from .sinhala_google_components import repair as sinhala_component_repair
            result = sinhala_component_repair(result, text, language, model_metadata)
        if locale_code(language) == 'ur':
            from .urdu_aegis_hamza import repair as urdu_hamza_repair
            result = urdu_hamza_repair(result, text, language, model_metadata)
        if locale_code(language) == 'af':
            from .afrikaans_google_accents import repair as afrikaans_accent_repair
            result = afrikaans_accent_repair(result, text, language, model_metadata)
        if locale_code(language) == 'ga':
            from .irish_coqui_acute import repair as irish_acute_repair
            result = irish_acute_repair(result, text, language, model_metadata)
        if locale_code(language) == 'mt':
            from .maltese_coqui_accents import repair as maltese_accent_repair
            result = maltese_accent_repair(result, text, language, model_metadata)
            from .maltese_coqui_grave import repair as maltese_grave_repair
            result = maltese_grave_repair(result, text, language, model_metadata)
        if locale_code(language) == 'my':
            from .burmese_htet_marks import repair as burmese_mark_repair
            result = burmese_mark_repair(result, text, language, model_metadata)
            from .burmese_htet_remaining import repair as burmese_remaining_repair
            result = burmese_remaining_repair(result, text, language, model_metadata)
            from .burmese_htet_great_sa import repair as burmese_great_sa_repair
            result = burmese_great_sa_repair(result, text, language, model_metadata)
            from .burmese_htet_vowels import repair as burmese_vowel_repair
            result = burmese_vowel_repair(result, text, language, model_metadata)
        if locale_code(language) == 'gu':
            from .gujarati_google_marks import repair as gujarati_sign_repair
            result = gujarati_sign_repair(result, text, language, model_metadata)
        if locale_code(language) == 'lt':
            from .lithuanian_coqui_marks import repair as lithuanian_mark_repair
            result = lithuanian_mark_repair(result, text, language, model_metadata)
        if locale_code(language) == 'el':
            from .greek_coqui_marks import repair as greek_mark_repair
            result = greek_mark_repair(result, text, language, model_metadata)
        if locale_code(language) == 'am':
            try:
                from ..amharic_character_readings import repair as amharic_repair
            except ImportError:
                from amharic_character_readings import repair as amharic_repair
            result = amharic_repair(result, text, language, model_metadata)
    return result


def join_character_packet(packet, language):
    """Preserve established spelling output unless a bundled verified identity adds words."""
    numeric=[(raw,spoken,kind) for raw,spoken,kind in packet if raw.isdecimal()]
    # All numeric units explicitly retained as raw digit packets carry OFF.
    # A mixed partial-digit packet with any expanded digit is still enabled;
    # do not lose its known readings merely because another digit stays raw.
    preserve_digits=bool(numeric) and all(spoken==raw for raw,spoken,_ in numeric) and any(
        kind=='digit' for _,_,kind in numeric)
    additional_native_cluster = (locale_code(language) in ('or', 'pa')
        and any(kind == 'native_reading_policy' and len(raw) > 1 for raw, _, kind in packet))
    if not additional_native_cluster and not any(kind.startswith('bundled_') for _, _, kind in packet):
        return spell(''.join(raw for raw, _, _ in packet), language,digits=not preserve_digits)
    joined=(', ' if locale_code(language) == 'en' else ' ').join(words for _, words, _ in packet)
    if preserve_digits:return joined
    return basic(joined, language,
                 **({'numbers':False} if locale_code(language) in ('ha','sa') else {}))


def isolated_character_words(text, language, digits=True):
    """Resolve one explicit bundled unit; never spell letters inside prose."""
    if not text or len(text) > MAX_TEXT:
        return None
    if locale_code(language) == 'th':
        # A Thai grapheme can be a complete word (ก็/กำ); even a bare consonant
        # such as ณ can be a prose word. Only explicit spelling packets own the
        # new Thai names. Do not turn word/line reading into character echo.
        return None
    from .uniseg.graphemecluster import grapheme_clusters
    from .localized_character_words import maximum_unit_length
    units = iter(grapheme_clusters(text.strip()))
    raw = next(units, None)
    if raw is None:
        return None
    if next(units, None) is not None:
        raw = text.strip()
        if len(raw) > maximum_unit_length(language):return None
    packet = character_packet(raw, language, digits=digits)
    if any('explicit_character_' in kind for _, _, kind in packet):
        # New descriptions of dependent marks and syllables belong to actual
        # character echo/review, not ordinary one-grapheme words or syllables.
        return None
    if len(packet) == 1 and (packet[0][2].startswith('bundled_')or
            locale_code(language)in('fy','ku')and packet[0][2]=='sourced_name'):
        return basic(packet[0][1], language)
    return None
