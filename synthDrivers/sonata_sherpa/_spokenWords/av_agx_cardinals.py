"""Independent bounded Avar/Aghul rules from cited native lexical facts.

See sourced-lexical-data/av-agx-cardinal-facts.json. Positive counting forms
only; existing digit tables and zero fallback stay independent.
"""
import json
from pathlib import Path
_DIGITS=json.loads(Path(__file__).with_name('digit-only.json').read_text(encoding='utf-8'))
_AV_HUNDREDS=['нусго', 'кӏинусго', 'лъабнусго', 'ункънусго', 'щунусго', 'анлънусго', 'анкьнусго', 'микьнусго', 'ичӏнусго']
_AV_CONNECTORS=['нусиялда', 'кӏинусиялда', 'лъабнусиялда', 'ункънусиялда', 'щунусиялда', 'анлънусиялда', 'анкьнусиялда', 'микьнусиялда', 'ичӏнусиялда']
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
def cardinal(n,code):
    maximum=999 if code=='av' else 99 if code=='agx' else 0
    if not isinstance(n,int)or isinstance(n,bool)or not 1<=n<=maximum:
        raise ValueError('Outside sourced Avar/Aghul positive cardinal scope')
    if code=='av':
        hundreds,rest=divmod(n,100)
        if not hundreds:return _avar_small(n)
        if not rest:return _AV_HUNDREDS[hundreds-1]
        return _AV_CONNECTORS[hundreds-1]+' '+_avar_small(rest)
    if n<10:return _DIGITS['agx'][n]
    tens,units=divmod(n,10)
    if not units:return _AGX_TENS[tens-1]
    if tens==1:return 'цӏе'+_DIGITS['agx'][units]
    head='къанна' if tens==2 else _AGX_TENS[tens-1]+'на'
    return head+' '+_DIGITS['agx'][units]
