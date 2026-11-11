"""Bounded Kumyk cardinals from primary linguistic facts,not another language.

See sourced-lexical-data/kumyk-cardinal-facts.json. No grammar implementation
or full source text copied; unsigned Cyrillic counting forms only.
"""
import json
from pathlib import Path
_UNITS=json.loads(Path(__file__).with_name('digit-only.json').read_text(encoding='utf-8'))['kum']
_TENS='он йигирма отуз къыркъ элли алтмыш етмиш сексен токъсан'.split()
def _group(n):
    parts=[]
    hundreds,rest=divmod(n,100)
    if hundreds:
        if hundreds!=1:parts.append(_UNITS[hundreds])
        parts.append('юз')
    tens,units=divmod(rest,10)
    if tens:parts.append(_TENS[tens-1])
    if units:parts.append(_UNITS[units])
    return ' '.join(parts)
def _kumyk_named_scales(n):
    parts=[]
    for scale,head in ((10**9,'миллиард'),(10**6,'миллион')):
        coefficient,n=divmod(n,scale)
        if coefficient:parts.append(_group(coefficient)+' '+head)
    if n:parts.append(cardinal(n))
    return ' '.join(parts)

def cardinal(n):
    if not isinstance(n,int) or isinstance(n,bool) or not 0<=n<10**12:
        raise ValueError('Outside sourced Kumyk unsigned cardinal range')
    if n==1000000:return 'миллион'
    if n>1000000:return _kumyk_named_scales(n)
    if not n:return _UNITS[0]
    thousands,rest=divmod(n,1000)
    parts=[]
    if thousands:
        if thousands!=1:parts.append(_group(thousands))
        parts.append('минг')
    if rest:parts.append(_group(rest))
    return ' '.join(parts)
