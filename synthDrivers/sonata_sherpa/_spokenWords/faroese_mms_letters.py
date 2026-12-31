"""Sourced finite Faroese names on the exact qualified MMS spelling route.

Lockwood printedp6 names each letter; modern Málráðið confirms29letters and
Henriksen corroborates fyrra/seinna distinctions. Existing eth stays separate.
Only actual received single scalars acquire a name; no NFD reconstruction.
"""
from .faroese_mms_eth import selected

NAMES={
    'a':'fyrra a','á':'á','b':'be','d':'de','e':'e','f':'eff','g':'ge',
    'h':'há','i':'fyrra i','í':'fyrra í','j':'jodd','k':'ká','l':'ell',
    'm':'emm','n':'enn','o':'o','ó':'ó','p':'pe','r':'err','s':'ess',
    't':'te','u':'u','ú':'ú','v':'ve','y':'seinna i','ý':'seinna í',
    'æ':'seinna a','ø':'ø',
}
ALIASES={letter:letter for letter in NAMES}
ALIASES.update({letter.upper():letter for letter in NAMES})


def repair(packet,text,language,metadata,declared_language=None):
    if not selected(metadata,language,declared_language):return packet
    return[(raw,NAMES[ALIASES[raw]],'bundled_faroese_mms_explicit_letter_name')
           if words is None and isinstance(raw,str)and raw in ALIASES
           else(raw,words,kind)for raw,words,kind in packet]
