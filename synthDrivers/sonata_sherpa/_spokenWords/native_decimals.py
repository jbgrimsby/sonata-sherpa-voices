"""Source-owned positive decimal quantities; no float or unit/currency guessing."""
import re
from decimal import Decimal

PROFILES={
 'az':('tam',('onda','yüzdə','mində','on mində')),
 'kz':('бүтін',('оннан','жүзден','мыңнан','он мыңнан','жүз мыңнан')),
}

def render(raw,code,cardinal):
 match=re.fullmatch(r'(0|[1-9][0-9]{0,5})\.([0-9]{1,5})',raw)
 if code not in PROFILES or not match or len(match[2])>len(PROFILES[code][1]) or Decimal(raw)>999999:
  raise ValueError('Outside reviewed unsigned decimal quantity profile')
 whole,fraction=match.groups();word,denominators=PROFILES[code]
 return cardinal(int(whole))+' '+word+' '+denominators[len(fraction)-1]+' '+cardinal(int(fraction))
