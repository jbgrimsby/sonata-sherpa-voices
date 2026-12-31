"""Latin Hausa canonical unsigned counts, 0..999; not a digit/hau alias.

FSI Unit24 note24.1.1 and DLI Lesson3 qualify the existing low-count register.
Only lexical facts/independent rules, not source prose or tables. Provenance:
sourced-lexical-data/bounded-cardinal-provenance.json -> hausaLow20261128.
"""
import re
import unicodedata
from . import english

_LANGUAGE=re.compile(r'ha(?:[-_]Latn)?(?:[-_](?:NG|NE))?\Z',re.I)
_CANONICAL=re.compile(r'(?:0|[1-9][0-9]{0,2})\Z')
_ONES=('sifili','ɗaya','biyu','uku','huɗu','biyar','shida','bakwai','takwas','tara')
_TENS=('','goma','ashirin','talatin',"arba'in",'hamsin','sittin',"saba'in",'tamanin',"casa'in")
_OPERATORS=frozenset('+-−±*/=<>$€£¥%‰#')
_ID_LABEL=re.compile(r'(?i)(?:^|\s)ID\s*[:#=]\s*\Z')


def supports(language):
    return isinstance(language,str) and _LANGUAGE.fullmatch(language) is not None


def cardinal(value):
    if type(value) is not int or not 0<=value<1000:
        raise ValueError('Outside qualified ordinary Hausa unsigned range')
    if value<10:return _ONES[value]
    if value<20:return 'goma'+(' sha '+_ONES[value-10] if value>10 else '')
    if value<100:
        tens,unit=divmod(value,10)
        return _TENS[tens]+(' da '+_ONES[unit] if unit else '')
    hundreds,remainder=divmod(value,100)
    return 'ɗari'+(' '+_ONES[hundreds] if hundreds!=1 else '')+(
        ' da '+cardinal(remainder) if remainder else '')


def number_words(raw,language):
    if not supports(language):raise NotImplementedError('Hausa Latin count locale not admitted')
    if not isinstance(raw,str) or not _CANONICAL.fullmatch(raw):
        raise ValueError('Hausa count requires canonical unsigned ASCII0..999')
    return cardinal(int(raw))


def convert(text,language,options):
    if not supports(language) or not options.get('numbers') or len(text)>english.MAX_TEXT:
        return text
    protected=english.protected_number_positions(text)
    if protected is None:return text
    if options.get('times')or options.get('phones'):
        # The ordinary Hausa path returns before the generic rich tokenizer.
        # Preserve exactly the same explicit rejected spans in its existing
        # lexical mask;do not split text or change fixed-Africa ownership.
        from .temporal_spans import explicit_composite_tokenizer
        tokenizer=explicit_composite_tokenizer(english.TOKEN,
            times=bool(options.get('times')),phones=bool(options.get('phones')))
        for match in tokenizer.finditer(text):
            if match.lastgroup=='opaqueExplicitComposite':
                start,end=match.span();protected[start:end]=b'\1'*(end-start)
    def replace(match):
        raw=match[0];start,end=match.span()
        if match.lastgroup!='number' or not _CANONICAL.fullmatch(raw) or any(protected[start:end]):
            return raw
        def edge(c):return c in '_\u200c\u200d' or c.isalnum() or unicodedata.category(c).startswith('M')
        if (start and edge(text[start-1])) or (end<len(text) and edge(text[end])):
            return raw
        before=text[:start].rstrip();after=text[end:].lstrip()
        # Detached signs/operators/currency and machine-ID fields remain raw.
        if ((before and before[-1] in _OPERATORS) or (after and after[0] in _OPERATORS)
                or _ID_LABEL.search(before)):
            return raw
        try:return cardinal(int(raw))
        except (ValueError,TypeError,LookupError,OverflowError,NotImplementedError):return raw
    return english.TOKEN.sub(replace,text,count=english.MAX_MATCHES)
