"""Finite Tamil numbering grammar from pinned Unicode CLDR, independently bundled."""
from pathlib import Path
from functools import lru_cache
import json,re

DATA=json.loads(Path(__file__).with_name('tamil-numbering.json').read_text(encoding='utf-8'))
LIMIT=DATA['upperExclusive']

@lru_cache(maxsize=4096)
def _positive(value,style='numbering'):
    rules=DATA[style]
    rule=next((rule for rule in reversed(rules)if rule['base']<=value),None)
    if rule is None:raise ValueError('No Tamil source recipe')
    quotient,remainder=divmod(value,rule['divisor'])
    left=_positive(quotient,rule['left'])if rule['left']else''
    tail=rule['nonzero']if remainder else rule['zero']
    if '>%%spellout-prefix>'in tail:tail=tail.replace('>%%spellout-prefix>',_positive(remainder,'prefix'))
    if '>>'in tail:tail=tail.replace('>>',_positive(remainder,style))
    return left+rule['stem']+tail+rule['suffix']

def cardinal(value):
    if not isinstance(value,int)or isinstance(value,bool)or abs(value)>=LIMIT:raise ValueError('Tamil numbering outside source range')
    return (DATA['minus']+' 'if value<0 else'')+_positive(abs(value))

def number(clean):
    if not re.fullmatch(r'-?\d*(?:\.\d+)?',clean)or not any(c.isdecimal()for c in clean):raise ValueError('Unsupported Tamil numeric spelling')
    negative=clean.startswith('-');unsigned=clean.lstrip('-');whole,dot,fraction=unsigned.partition('.')
    value=int(whole or'0')
    if value>=LIMIT:raise ValueError('Tamil numbering outside source range')
    result=(DATA['minus']+' 'if negative else'')+_positive(value)
    if dot:result+=' '+DATA['point']+' '+' '.join(_positive(int(digit))for digit in fraction)
    return result
