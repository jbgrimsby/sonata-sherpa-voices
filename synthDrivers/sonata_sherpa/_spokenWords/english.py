"""Speech-only English number normalization. No provider reads or synth hooks.

Written for Speech Presentation; num2words_nvda informed the feature design,
not this implementation. Keep commands and original document text untouched.
"""
import re
import unicodedata
from datetime import date
from .temporal_spans import OPAQUE_TEMPORAL, OPAQUE_CLOCK_OFFSET, WINDOWS_RESOURCE, QUOTED_ROOTED_RESOURCE

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = ("", "thousand", "million", "billion", "trillion", "quadrillion", "quintillion")
MONTHS = "January February March April May June July August September October November December".split()
OPTIONS = ("digits", "numbers", "ordinals", "years", "dates", "times", "phones", "currency", "percentages")
MAX_TEXT = 16384
MAX_MATCHES = 256


def cardinal(value):
    value = int(value)
    if abs(value) >= 10 ** 21:
        raise ValueError("Number beyond supported scale")
    if value < 0:
        return "minus " + cardinal(-value)
    if value < 20:
        return ONES[value]
    if value < 100:
        return TENS[value // 10] + ("-" + ONES[value % 10] if value % 10 else "")
    if value < 1000:
        return ONES[value // 100] + " hundred" + (" " + cardinal(value % 100) if value % 100 else "")
    parts = []
    for scale in range(6, -1, -1):
        unit = 1000 ** scale
        chunk, value = divmod(value, unit)
        if chunk:
            parts.append(cardinal(chunk) + (" " + SCALES[scale] if scale else ""))
    return " ".join(parts)


def digits(value):
    return " ".join(ONES[int(ch)] for ch in value)


def ordinal(value):
    irregular = {"one":"first", "two":"second", "three":"third", "five":"fifth", "eight":"eighth", "nine":"ninth", "twelve":"twelfth"}
    words = cardinal(value)
    match = re.search(r"[a-z]+$", words)
    last = match.group()
    replacement = irregular.get(last, last[:-1]+"ieth" if last.endswith("y") else last+"th")
    return words[:match.start()] + replacement


def year(value):
    n = int(value)
    if 1100 <= n <= 1999 or 2010 <= n <= 2099:
        first, last = divmod(n, 100)
        return cardinal(first) + (" hundred" if not last else " " + ("oh " + cardinal(last) if last < 10 else cardinal(last)))
    return cardinal(n)


def number(raw, decimal="."):
    sign = "minus " if raw.startswith("-") else "plus " if raw.startswith("+") else ""
    raw = raw.lstrip("+-")
    grouping = "," if decimal == "." else "."
    parts = raw.split(decimal)
    if len(parts) > 2:
        raise ValueError("Multiple decimal marks")
    integer = parts[0] or ("0" if len(parts) == 2 else "")
    for separator in (grouping, " ", "\u00a0", "\u202f"):
        if separator in integer:
            groups = integer.split(separator)
            if not (1 <= len(groups[0]) <= 3 and all(len(g) == 3 and g.isdigit() for g in groups[1:])):
                raise ValueError("Invalid grouping")
            integer = "".join(groups)
    if not integer or not integer.isascii() or not integer.isdigit():
        raise ValueError("Invalid number")
    # Preserve identifier-like leading zeros rather than silently dropping them.
    spoken = digits(integer) if len(integer) > 1 and integer.startswith("0") else cardinal(integer)
    if len(parts) == 2:
        if not parts[1] or not parts[1].isascii() or not parts[1].isdigit():
            raise ValueError("Invalid decimal")
        spoken += " point " + digits(parts[1])
    return sign + spoken


def date_words(raw, order):
    parts = re.split(r"[-/]", raw)
    if len(parts[0]) == 4:
        y, m, d = map(int, parts)
    else:
        if len(parts[2]) != 4:
            raise ValueError("Ambiguous short year")
        if order == "dmy":
            d, m, y = map(int, parts)
        elif order == "mdy":
            m, d, y = map(int, parts)
        else:
            raise ValueError("Expected year first")
    date(y, m, d)
    return MONTHS[m-1] + " " + ordinal(d) + ", " + year(y)


def named_date_words(raw):
    match = re.fullmatch(r"([A-Za-z]+)\.[ ]?([0-9]{4}|[0-9]{1,2}(?:,? [0-9]{4})?)", raw)
    month = "jan feb mar apr may jun jul aug sep oct nov dec".split().index(match[1][:3].lower()) + 1
    rest = match[2]
    if len(rest) == 4 and rest.isdigit():
        return MONTHS[month - 1] + " " + year(rest)
    parts = rest.replace(",", "").split()
    day = int(parts[0])
    date(int(parts[1]) if len(parts) == 2 else 2000, month, day)
    return MONTHS[month - 1] + " " + ordinal(day) + (", " + year(parts[1]) if len(parts) == 2 else "")


def duration_words(raw):
    match = re.fullmatch(r"([0-9]{1,6}):([0-9]{2})(?::([0-9]{2}))?[.,]([0-9]{1,9})", raw)
    if not match:
        raise ValueError("Invalid duration")
    first, second, third, fraction = match.groups()
    if int(second) > 59 or (third is not None and int(third) > 59):
        raise ValueError("Invalid duration component")
    hours, minutes, seconds = (0, int(first), int(second)) if third is None else (int(first), int(second), int(third))
    def unit(value, label):
        return cardinal(value) + " " + label + ("s" if value != 1 else "")
    parts = []
    if hours:
        parts.append(unit(hours, "hour"))
    if minutes:
        parts.append(unit(minutes, "minute"))
    if not int(fraction):
        if seconds:
            parts.append(unit(seconds, "second"))
    elif len(fraction) <= 3:
        if seconds:
            parts.append(unit(seconds, "second"))
        parts.append(unit(int(fraction.ljust(3, "0")), "millisecond"))
    else:
        # Do not round away precision beyond milliseconds.
        parts.append(cardinal(seconds) + " point " + digits(fraction) + " seconds")
    return ", ".join(parts) or "zero seconds"


def compact_duration_words(raw, options, decimal, *, source_raw=None):
    match = re.fullmatch(r"(" + COMPACT_DURATION + r")(" + NUM + r"[ ]?%)?", raw)
    if not match:
        raise ValueError("Invalid compact duration")
    body, percent = match.groups()
    source_raw = raw if source_raw is None else source_raw
    components = re.findall(r"([0-9]{1,6})([dhms])", body)
    ranks = ["dhms".index(unit) for value, unit in components]
    if ranks != sorted(set(ranks)):
        raise ValueError("Repeated or out-of-order duration units")
    if options.get("times"):
        labels = dict(d="day", h="hour", m="minute", s="second")
        parts = [cardinal(int(value)) + " " + labels[unit] + ("s" if int(value) != 1 else "")
                 for value, unit in components if int(value)]
        result = ", ".join(parts) or "zero seconds"
    else:
        result = digit_fallback(source_raw[:len(body)], options)
    if percent:
        spoken = (number(percent.rstrip("% "), decimal) + " percent"
                  if options.get("percentages") else digit_fallback(source_raw[len(body):], options))
        # A UI can concatenate a duration and percentage without whitespace.
        result += ", " + spoken
    return result


def time_words(raw):
    # Filename-safe clock spelling requires AM/PM; a bare 6-45 remains a range.
    if re.fullmatch(r"[0-9]{1,2}-[0-9]{2}\s*[ap]\.?m\.?", raw, re.I):
        raw = raw.replace("-", ":", 1)
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([ap]\.?m\.?)?", raw, re.I)
    if not match:
        raise ValueError("Invalid time")
    h, m = int(match[1]), int(match[2])
    sec, period = match[3], match[4]
    if h > 23 or m > 59 or (period and not 1 <= h <= 12) or (sec is not None and int(sec) > 59):
        raise ValueError("Invalid time")
    if not period:
        parts = [cardinal(value) + " " + label + ("s" if value != 1 else "")
                 for value, label in ((h, "hour"), (m, "minute"), (int(sec or "0"), "second"))
                 if value]
        return ", ".join(parts) or "zero hours"
    result = cardinal(h)
    if m:
        result += " " + ("oh " if m < 10 else "") + cardinal(m)
    elif sec is not None and int(sec):
        result += " zero zero"
    if sec is not None and int(sec):
        result += " and " + cardinal(int(sec)) + (" second" if int(sec) == 1 else " seconds")
    if period:
        result += " " + period[0].lower() + " m"
    return result


CURRENCY_MARKER = r"[$\u00a3\u20ac]|USD|GBP|EUR"


def money(raw, decimal):
    suffix = re.fullmatch(r"(.+?)\s*(" + CURRENCY_MARKER + r")",raw,re.I)
    if suffix:
        amount, unit = suffix.groups()
        raw = unit + amount
    match = re.fullmatch(r"([+-]?)(" + CURRENCY_MARKER + r")\s*(.+)", raw, re.I)
    if not match:
        raise ValueError("Unsupported currency")
    sign, symbol, amount = match.groups()
    if amount.startswith(("+", "-")):
        if sign:
            raise ValueError("Conflicting currency signs")
        sign, amount = amount[0], amount[1:]
    if amount.startswith(("+", "-")):
        raise ValueError("Multiple currency signs")
    grouping = "," if decimal == "." else "."
    number(amount, decimal)  # validate grouping and decimal syntax
    whole, *fraction = amount.split(decimal)
    if fraction and len(fraction[0]) > 2:
        raise ValueError("Sub-cent amount")
    whole_digits = (whole or "0").replace(grouping, "").replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if len(whole_digits) > 1 and whole_digits.startswith("0"):
        raise ValueError("Identifier-like currency")
    major = int(whole_digits)
    minor = int(fraction[0].ljust(2, "0")) if fraction else 0
    names = {"$":("dollar","cent"),"USD":("dollar","cent"),"\u00a3":("pound","penny"),"GBP":("pound","penny"),"\u20ac":("euro","cent"),"EUR":("euro","cent")}
    unit, small = names[symbol.upper()]
    result = cardinal(major) + " " + unit + ("s" if major != 1 else "")
    if fraction:
        minor_unit = ("pence" if small == "penny" else small+"s") if minor != 1 else small
        result += " and " + cardinal(minor) + " " + minor_unit
    return ("minus " if sign == "-" else "plus " if sign == "+" else "") + result


# Fixed, bounded token patterns. Composite candidates are consumed whole even
# when invalid/disabled, so generic number conversion cannot reinterpret pieces.
NUM = r"[+-]?(?:[.,][0-9]{1,30}|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3}){1,6}(?:[.,][0-9]{1,30})?|[0-9]{1,30}(?:[.,][0-9]{1,30}){0,6})"
COMPACT_DURATION = r"[0-9]{1,6}[dhms](?:[ \u00a0\u202f]{0,3}[0-9]{1,6}[dhms]){0,3}"
TOKEN = re.compile(
    QUOTED_ROOTED_RESOURCE + "|" +
    WINDOWS_RESOURCE + "|" +
    OPAQUE_CLOCK_OFFSET + "|" +
    OPAQUE_TEMPORAL + "|" +
    r"(?P<namedDate>(?<![\w./\\])(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.[ ]?(?:[0-9]{4}|[0-9]{1,2}(?:,? [0-9]{4})?))(?!\w|\.[A-Za-z0-9])"
    r"|(?P<protected>(?<![A-Za-z0-9_])(?:(?:https?://|www\.)[^\s]{1,1024}|[\w.+-]{1,64}@[\w.-]{1,255}|[A-Za-z_][A-Za-z_0-9]{0,255}(?:[./][A-Za-z_0-9]{1,255}){1,8}|[0-9]{1,30}(?:\.[0-9]{1,30}){2,8}))"
    r"|(?P<compactDuration>(?<![\w./+-])(?-i:"+COMPACT_DURATION+r")(?:(?:"+NUM+r")[ ]?%)?)(?![\w/]|\.[A-Za-z0-9])"
    r"|(?P<date>[0-9]{1,4}[-/][0-9]{1,2}[-/][0-9]{2,4})(?![0-9])"
    r"|(?P<duration>[0-9]{1,6}:[0-9]{2}(?::[0-9]{2})?[.,][0-9]{1,9}(?:[ ]?[ap]\.?m\.?)?)(?![0-9])"
    r"|(?P<time>[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?(?:[ ]?[ap]\.?m\.?)?)(?![0-9])"
    r"|(?P<filenameTime>(?<![\w:+/-])[0-9]{1,2}-[0-9]{2}[ ]?[ap]\.?m\.?)(?![A-Za-z0-9])"
    r"|(?P<phone>(?:\+[0-9]{1,3}(?:[ -][0-9]{2,5}){2,4}|(?:\+?[0-9]{1,3}[ -])?(?:\([0-9]{3}\)[ ]?|[0-9]{3}[ -])[0-9]{3}[ -][0-9]{4}|[0-9]{3}-[0-9]{4})(?:[ ]?(?:ext\.?|x)[ ]?[0-9]{1,6})?)(?![0-9])"
    r"|(?P<currency>[+-]{0,30}(?:"+CURRENCY_MARKER+r")[ ]?[+-]{0,30}"+NUM+r"|[+-]{0,30}"+NUM+r"[ ]?(?:"+CURRENCY_MARKER+r"))"
    r"|(?P<percent>"+NUM+r"[ ]?%)"
    r"|(?P<ordinal>[0-9]{1,21}(?:st|nd|rd|th))(?:(?![A-Za-z0-9])|(?=(?-i:[A-Z][a-z])))"
    r"|(?P<number>"+NUM+r")", re.I)


def decimal_projection(text):
    """One code point per digit; offsets still address the untouched source."""
    if text.isascii():
        return text
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)


def digit_fallback(raw, options):
    if not options.get("digits"):
        return raw
    return re.sub(r"\d+", lambda m: (" " if m.start() and raw[m.start()-1].isalnum() else "") + digits(m[0]) + (" " if m.end()<len(raw) and raw[m.end()].isalnum() else ""), raw)


def protected_number_positions(text):
    """Existing bounded numeric-prepass lexical mask, without text changes.

    Shared by ordinary Hausa and the Africa/routing boundary. This adds no
    English grammar or policy; digit pronunciation remains caller-owned.
    """
    import regex
    if len(text)>MAX_TEXT:return None
    protected=bytearray(len(text))
    for index,match in enumerate(TOKEN.finditer(decimal_projection(text))):
        if index>=MAX_MATCHES:return None
        if match.lastgroup!='number':
            start,end=match.span();protected[start:end]=b'\1'*(end-start)
    for match in regex.finditer(r'[\p{L}\p{M}\p{Nd}_\u200c\u200d]+',text):
        raw=match[0]
        if any(c.isalpha() or c=='_' for c in raw) and any(c.isdecimal() for c in raw):
            start,end=match.span();protected[start:end]=b'\1'*(end-start)
    # Keep opaque resource lexemes whole past tokenizer URL/filename limits.
    for match in regex.finditer(r'\S+',text):
        raw=match[0]
        if any(c in raw for c in '/\\@') or any(
                c=='.' and raw[i+1].isalpha() for i,c in enumerate(raw[:-1])):
            start,end=match.span();protected[start:end]=b'\1'*(end-start)
    return protected


def convert(text, options, decimal=".", date_order="mdy"):
    if len(text) > MAX_TEXT or not any(options.get(k) for k in OPTIONS):
        return text
    source_text = text
    text = decimal_projection(text)
    from .temporal_spans import explicit_composite_tokenizer
    tokenizer=explicit_composite_tokenizer(TOKEN,times=bool(options.get('times')),
                                         phones=bool(options.get('phones')))
    from .ordinary_signs import project_unicode_minus
    if decimal == ',':
        text = project_unicode_minus(text, options, tokenizer, MAX_MATCHES,
                                     decimal_comma=True)
    else:
        text = project_unicode_minus(text, options, tokenizer, MAX_MATCHES)
    def replace(match):
        raw, kind = match[0], match.lastgroup
        source_raw = source_text[match.start():match.end()]
        if kind in ("opaqueWindowsResource","opaqueQuotedResource","opaqueExplicitComposite"):
            return digit_fallback(source_raw, options)
        # A complete ISO-prefixed amount is currency, even without a space.
        # Dotted identifiers/extensions still belong to the protected branch.
        if kind == "protected" and re.fullmatch(r"(?:USD|GBP|EUR)" + NUM, raw, re.I):
            kind = "currency"
        # A word followed by a full stop and digits can be joined prose from
        # adjacent accessibility text runs. Keep dotted versions/paths protected.
        sentence = re.fullmatch(r"([A-Za-z]{2,})\.([0-9]{1,21})", raw) if kind == "protected" else None
        if sentence and options.get("numbers"):
            try:
                return sentence[1] + ". " + number(sentence[2], decimal)
            except (ValueError, OverflowError):
                pass
        if kind == "protected" and options.get("numbers"):
            filename = re.fullmatch(r"([A-Za-z]{2,})([0-9]{1,21})(\.[A-Za-z][A-Za-z0-9-]{0,15})", raw)
            if filename:
                return filename[1] + " " + number(filename[2], decimal) + filename[3]
        # Camel-case names may start with an ordinal: 1stEssentials. Do not
        # reinterpret embedded identifiers or lowercase suffixes such as 21street.
        attached_ordinal = (kind == "ordinal" and match.end() < len(text)
            and text[match.end()].isupper()
            and not (match.start() and text[match.start()-1].isalnum()))
        if attached_ordinal and options.get("ordinals"):
            n = int(raw[:-2])
            suffix = "th" if n%100 in (11,12,13) else {1:"st",2:"nd",3:"rd"}.get(n%10,"th")
            if raw[-2:].lower() == suffix:
                return ordinal(n) + " "
        # Read a trailing integer on a word as a quantity: test58, build125.
        # Single-letter codes, internal digits, underscores and dotted versions
        # retain identifier handling. A filename extension may follow the suffix.
        if kind == "number" and raw.isascii() and raw.isdigit() and options.get("numbers"):
            before = text[:match.start()]
            label = re.search(r"(?<![\w./\\])[A-Za-z]{2,64}$", before)
            after = text[match.end():]
            if label and not (after and (after[0].isalnum() or after[0] == "_")):
                try:
                    return " " + number(raw, decimal)
                except (ValueError, OverflowError):
                    pass
        # Other embedded digits retain explicit digit-word fallback.
        if (match.start() and (text[match.start()-1].isalnum() or text[match.start()-1] == "_")) or (match.end()<len(text) and (text[match.end()].isalnum() or text[match.end()] == "_")):
            if not options.get("digits"):
                return source_raw
            prefix = " " if match.start() and text[match.start()-1].isalnum() and raw[0].isdigit() else ""
            suffix = " " if match.end()<len(text) and text[match.end()].isalnum() and raw[-1].isdigit() else ""
            return prefix + digit_fallback(source_raw, options) + suffix
        try:
            if kind == "namedDate" and options.get("dates"):
                return named_date_words(raw)
            if kind == "compactDuration" and (options.get("times") or options.get("percentages")):
                return compact_duration_words(raw, options, decimal, source_raw=source_raw)
            if kind == "date" and options.get("dates"):
                return date_words(raw, date_order)
            if kind == "duration" and options.get("times"):
                return duration_words(raw)
            if kind in ("time", "filenameTime") and options.get("times"):
                return time_words(raw)
            if kind == "phone" and options.get("phones"):
                ext = re.split(r"[ ]?(?:ext\.?|x)[ ]?",raw,flags=re.I)
                if not 7 <= len(re.sub(r"[^0-9]", "", ext[0])) <= 15:
                    raise ValueError("Invalid phone length")
                result = ("plus " if raw.startswith("+") else "") + ", ".join(digits(part) for part in re.findall(r"[0-9]+",ext[0]))
                if len(ext)>1:result += " extension " + digits(ext[1])
                return result
            if kind == "currency" and options.get("currency"):
                return money(raw, decimal)
            if kind == "percent" and options.get("percentages"):
                return number(raw.rstrip("% "),decimal) + " percent"
            if kind == "ordinal" and options.get("ordinals"):
                n = int(raw[:-2])
                suffix = "th" if n%100 in (11,12,13) else {1:"st",2:"nd",3:"rd"}.get(n%10,"th")
                if raw[-2:].lower() != suffix:raise ValueError("Invalid ordinal")
                return ordinal(n)
            if kind == "number":
                if options.get("years") and re.fullmatch(r"(?:1[1-9]|20)[0-9]{2}",raw):
                    return year(raw)
                if options.get("numbers"):
                    return number(raw,decimal)
        except (ValueError, OverflowError, IndexError):
            pass
        return digit_fallback(source_raw,options)
    # Preserve unconsumed source gaps and the over-budget tail too. A blanket
    # substitution on the private projection would leak ASCII digit changes.
    pieces = []
    end = 0
    for count, match in enumerate(tokenizer.finditer(text)):
        if count >= MAX_MATCHES:
            break
        pieces.extend((source_text[end:match.start()], replace(match)))
        end = match.end()
    pieces.append(source_text[end:])
    return ''.join(pieces)


