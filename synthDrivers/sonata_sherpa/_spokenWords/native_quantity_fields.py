"""Explicit whole-field Nd identity,not new number grammar.

Independently encoded UCD15.1.0 scalar identities;exact source/hash and scope
in doc/dev/language-speech-baseline.json#indicNativeFields1129. No Unicode
source table copied. Ordinary basic() intentionally does not activate this.
"""
import re

# Written numeric script and existing locale territories,not model capability.
PROFILES={
 'hi':('Deva',0x0966,('IN',)), 'mr':('Deva',0x0966,('IN',)),
 'ne':('Deva',0x0966,('NP',)), 'bn':('Beng',0x09E6,('BD','IN')),
 'gu':('Gujr',0x0AE6,('IN',)), 'kn':('Knda',0x0CE6,('IN',)),
 'ml':('Mlym',0x0D66,('IN',)), 'or':('Orya',0x0B66,('IN',)),
 'te':('Telu',0x0C66,('IN',)),
 'ta':('Taml',0x0BE6,('IN','LK')), 'ar':('Arab',0x0660,('JO',)),
 'fa':('Arab',0x06F0,('IR','AF')), 'ur':('Arab',0x06F0,('PK','IN')),
 'th':('Thai',0x0E50,('TH',)), 'mni':('Mtei',0xABF0,()),
 'raj':('Deva',0x0966,()),
}
_TAG=re.compile(r'([A-Za-z]{2,3})(?:[-_]([A-Za-z]{4}))?(?:[-_]([A-Za-z]{2}))?\Z')


def profile(language):
    if not isinstance(language,str):return None
    m=_TAG.fullmatch(language)
    if m is None:return None
    item=PROFILES.get(m[1].lower())
    if item is None:return None
    script,_,regions=item
    if m[2]is not None and m[2].title()!=script:return None
    if m[3]is not None and m[3].upper()not in regions:return None
    return item


def ascii_quantity(text,language):
    """Unmixed,unpadded canonical whole original max9digit field,else None.

    This only identifies a numeric input. Caller must still require complete
    output from the existing ASCII provider;no larger grammar is inferred.
    """
    item=profile(language)
    if item is None or not isinstance(text,str)or not 1<=len(text)<=9:return None
    _,start,_=item
    if not all(start<=ord(ch)<=start+9 for ch in text):return None
    key=''.join(str(ord(ch)-start)for ch in text)
    return key if len(key)==1 or key[0]!='0'else None
