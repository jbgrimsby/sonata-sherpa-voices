"""Bounded Ingush counting: positive 1..999999999999.

The modern lesson explicitly gives all 1..20 and twenty-plus composition.
Do not substitute older 1963 spellings, particularly seventeen/eighteen.
40..59 selects the 2009 dictionary's explicit rule/worked55 linking form;
the lesson's a/e variation is retained in ingush-cardinal-facts.json.
60..99 uses explicit university/school joins with the retained dictionary
independent-tail rule.100..199 adds the explicit hundred head under2011
compound/independent-form rules, corroborated by137/110. Higher ordinary scales
use final dependent coefficients and preserve old exceptions, not noun/case agreement.
Digits unchanged; derivations are
not individual attestations.
"""
LIMIT = 1000000000000
_LOW = ('цаӏ шиъ кхоъ диъ пхиъ ялх ворхӏ бархӏ ийс итт '
        'цхьайтта шийтта кхойтта дийтта пхийтта ялхайтта вурийтта барайтта ткъеста ткъо').split()


def _named_scales(n):
    """Selected plain counting; final dependent forms, not global stripping."""
    dependent={'цаӏ':'цхьа','шиъ':'ши','кхоъ':'кхо','пхиъ':'пхи'}
    parts=[]
    for scale,head in ((1000000000,'миллиард'),(1000000,'миллион'),(1000,'эзар')):
        q,n=divmod(n,scale)
        if not q:continue
        # School §41: mark additive joining before a bare lower scale.
        # Higher-scale analogues of its1130 example are structural inference.
        if parts and (q==1 or 100<=q<200):parts[-1]+='и'
        if q==1:parts.append(head);continue
        tokens=cardinal(q).split(' ')
        tokens[-1]=dependent.get(tokens[-1],tokens[-1])
        parts.append(' '.join(tokens)+' '+head)
    if parts and 100<=n<200:parts[-1]+='и'
    if n:parts.append(cardinal(n))
    return ' '.join(parts)


def _hundreds(n):
    coefficients={2:'ши',3:'кхо',4:'диъ',5:'пхи',6:'ялх',7:'ворхӏ',8:'бархӏ',9:'ийс'}
    q,r=divmod(n,100)
    return coefficients[q]+' бӏаь'+(' '+cardinal(r)if r else'')


def cardinal(n):
    if isinstance(n,int) and not isinstance(n,bool) and n==2000:
        return 'ши эзар'
    if isinstance(n,int) and not isinstance(n,bool) and n==1000000000:
        return 'миллиард'
    if isinstance(n,int) and not isinstance(n,bool) and n==1000000:
        return 'миллион'
    if isinstance(n,int) and not isinstance(n,bool) and n in (200,400,555):
        return {200:'ши бӏаь',400:'диъ бӏаь',555:'пхи бӏаьи шовзткъе пхийтта'}[n]
    if isinstance(n,int) and not isinstance(n,bool) and n==1000:
        return 'эзар'
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside verified positive Ingush cardinal range')
    if n>=1000:return _named_scales(n)
    if n>=200:return _hundreds(n)
    if n == 100:return 'бӏаь'
    if n > 100:return 'бӏаь ' + cardinal(n - 100)
    if n <= 20:return _LOW[n - 1]
    if n < 40:return 'ткъаь ' + _LOW[n - 21]
    if n == 40:return 'шовзткъа'
    if n < 60:return 'шовзткъе ' + _LOW[n - 41]
    if n == 60:return 'кховзткъа'
    if n < 80:return 'кховзткъе ' + _LOW[n - 61]
    if n == 80:return 'дезткъа'
    return 'дезткъе ' + _LOW[n - 81]
