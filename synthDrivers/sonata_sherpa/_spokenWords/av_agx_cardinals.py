"""Independent bounded Avar/Aghul rules from cited native lexical facts.

See sourced-lexical-data/av-agx-cardinal-facts.json. Positive counting forms
only; selected Aghul decimal counting below one trillion. Digits/zero stay independent.
"""
import json
from pathlib import Path
_DIGITS=json.loads(Path(__file__).with_name('digit-only.json').read_text(encoding='utf-8'))
_AV_HUNDREDS=['нусго', 'кӏинусго', 'лъабнусго', 'ункънусго', 'щунусго', 'анлънусго', 'анкьнусго', 'микьнусго', 'ичӏнусго']
_AV_CONNECTORS=['нусиялда', 'кӏинусиялда', 'лъабнусиялда', 'ункънусиялда', 'щунусиялда', 'анлънусиялда', 'анкьнусиялда', 'микьнусиялда', 'ичӏнусиялда']
_AV_THOUSAND_STEMS={2:'кӏи',3:'лъаб',4:'ункъ',5:'щу',6:'анлъ',7:'анкь',8:'микь',9:'ичӏ'}
_AGX_TENS=['йицӏуд', 'къад', 'хьибцӏур', 'ягъцӏур', 'гӏифцӏур', 'ехьцӏур', 'ерцӏур', 'майцӏур', 'ежчӏур']
def _avar_small(n):
    if n<10:return _DIGITS['av'][n]
    if n==10:return 'анцӏго'
    if n<20:return 'анцӏила '+_DIGITS['av'][n-10]
    if n==20:return 'къого'
    if n<30:return 'къоло '+_DIGITS['av'][n-20]
    if n==30:return 'лъеберго'
    if n<40:return 'лъебералда '+_DIGITS['av'][n-30]
    twenties,rest=divmod(n,20)
    stem={2:'кӏикъо',3:'лъабкъо',4:'ункъо'}[twenties]
    if not rest:return stem+'го'
    return stem+'ялда '+_avar_small(rest)
def _aghul_counted_coefficient(n):
    """Only the final numeral marker drops before a counted scale noun."""
    word=cardinal(n,'agx')
    return word[:-1]if word.endswith('д')else word


def _aghul_named_scales(n):
    for scale,head in ((10**9,'миллиард'),(10**6,'миллион'),(1000,'агъзур')):
        if n<scale:continue
        coefficient,remainder=divmod(n,scale)
        prefix=head if scale==1000 and coefficient==1 else _aghul_counted_coefficient(coefficient)+' '+head
        return prefix+('на '+cardinal(remainder,'agx')if remainder else '')
    raise ValueError('Named Aghul scale requires at least one thousand')


def _avar_higher(n):
    """Selected million register and final-component thousand root fusion."""
    if n >= 10**6:
        coefficient, remainder = divmod(n, 10**6)
        head = ('цо' if coefficient == 1 else cardinal(coefficient, 'av')) + ' миллион'
        return head + ('гин ' + cardinal(remainder, 'av') if remainder else '')
    coefficient, remainder = divmod(n, 1000)
    parts = cardinal(coefficient, 'av').split(' ')
    if parts[-1].endswith('го'):
        parts[-1] = parts[-1][:-2]
    parts[-1] += 'азаралда' if remainder else 'азарго'
    return ' '.join(parts) + (' ' + cardinal(remainder, 'av') if remainder else '')


def cardinal(n,code):
    if code=='av' and isinstance(n,int) and not isinstance(n,bool) and n in (10000,1000000):
        return {10000:'анцӏазарго',1000000:'миллион'}[n]
    if code=='agx' and isinstance(n,int) and not isinstance(n,bool) and n==1000:
        return 'агъзур'
    maximum=999999999 if code=='av' else 999999999999 if code=='agx' else 0
    if not isinstance(n,int)or isinstance(n,bool)or not 1<=n<=maximum:
        raise ValueError('Outside sourced Avar/Aghul positive cardinal scope')
    if code=='av' and n>=10000:
        return _avar_higher(n)
    if code=='av':
        if n>=2000:
            q,r=divmod(n,1000)
            stem=_AV_THOUSAND_STEMS[q]
            return stem+'азарго' if not r else stem+'азаралда '+cardinal(r,code)
        if n==1000:return 'азарго'
        if n>1000:return 'азаралда '+cardinal(n-1000,code)
        hundreds,rest=divmod(n,100)
        if not hundreds:return _avar_small(n)
        if not rest:return _AV_HUNDREDS[hundreds-1]
        return _AV_CONNECTORS[hundreds-1]+' '+_avar_small(rest)
    if n>=1000:return _aghul_named_scales(n)
    if n>=200:
        hundreds,remainder=divmod(n,100)
        prefix=_aghul_counted_coefficient(hundreds)+' верш'
        return prefix+('на '+cardinal(remainder,code)if remainder else '')
    if n==100:return 'верш'
    if n>100:return 'вершна '+cardinal(n-100,code)
    if n<10:return _DIGITS['agx'][n]
    tens,units=divmod(n,10)
    if not units:return _AGX_TENS[tens-1]
    if tens==1:return 'цӏе'+_DIGITS['agx'][units]
    head='къанна' if tens==2 else _AGX_TENS[tens-1]+'на'
    return head+' '+_DIGITS['agx'][units]
