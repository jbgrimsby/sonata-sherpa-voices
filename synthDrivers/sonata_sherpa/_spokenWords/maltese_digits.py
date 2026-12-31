"""Maltese model-safety digit names,not a cardinal/counting grammar.

Written names0..9 match the retained Unicode CLDR mt.xml private
spellout-cardinal-type-b-masculine rules. Saliba's Maltese as a Foreign Language,
A1 juniors(2025),p11 independently lists1..9;Ministry's bilingual mathematics
glossary(2022),p12 corroborates0..8. Its extracted9 is ambiguous,not copied.
No PDF/corpus/model is bundled or relicensed by these lexical facts.
"""
import re
import unicodedata

DIGITS=('żero','wieħed','tnejn','tlieta','erbgħa','ħamsa','sitta','sebgħa','tmienja','disgħa')

def supports(language):
    return(isinstance(language,str)and language.isascii()and
           re.fullmatch(r'mt(?:[-_]Latn)?(?:[-_]MT)?',language,re.I)is not None)

def words(raw,language):
    if not supports(language)or not isinstance(raw,str)or not 1<=len(raw)<=16384 or not all(ch.isdecimal()for ch in raw):
        raise ValueError('Unqualified Maltese digit input or locale')
    return' '.join(DIGITS[unicodedata.decimal(ch)]for ch in raw)
