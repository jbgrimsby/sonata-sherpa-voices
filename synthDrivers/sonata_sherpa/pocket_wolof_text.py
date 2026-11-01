"""Speech-only input contract for abdazizsall's Wolof Pocket v2.1.

Linguistic tables/rules: wolof_text/numbers.py at upstream ad1de52 (CC BY-SA
4.0). Independent bounded implementation; retains unknown Unicode instead of
copying the upstream training filter's character deletion. Model notices retain
the source, attribution, terms and adaptation declaration. No English defaults.
"""
import re
import unicodedata

_FR = ('zéro','un','deux','trois','quatre','cinq','six','sept','huit','neuf',
       'dix','onze','douze','treize','quatorze','quinze','seize')
_TENS = ('','','vingt','trente','quarante','cinquante','soixante')
_WO = ('zéro','benn','ñaar','ñett','ñeent','juróom','juróom benn',
       'juróom ñaar','juróom ñett','juróom ñeent','fukk')
_BOUND = ('zéro','benn','ñaari','ñetti','ñeenti','juróomi','juróom benni',
          'juróom ñaari','juróom ñetti','juróom ñeenti','fukki')
_PARTICLES = frozenset('ak ci ca la na a yi ya ñi ña bi ba te rekk rek mu ñu nga ngir walla mbaa ñépp yépp nekk lañu laa'.split())
_YEAR = frozenset('atum atu at ca ci ba dale bu ak juge'.split())
_MONTHS = frozenset('saawiyee zamwiyee feewiryee feewiriyee fewriyee mars awril afril mee suwe sulet ut aut sàttumbar satumbar oktoobar nowàmbar desàmbar janvier février avril mai juin juillet août septembre octobre novembre décembre'.split())
_MONEY = frozenset('ëro euro euros dollar dollars francs franc milyong milyongi milyaar milliard million millions dërëm'.split())
_UNITS = {'%':'pour cent','m':'mètres','km':'kilomètres','kg':'kilos',
          'fcfa':'francs','cfa':'francs','f':'francs','€':'euros','$':'dollars'}
_PHONETIC = dict(zip(
    'un une deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize vingt vingts trente quarante cinquante soixante cent cents mille million millions francs franc heure heures virgule pour et'.split(),
    'ëŋ ëŋ dë tarwa kat sëŋk sis set wit nëf dis oŋs duus tarees katoors keens sees veŋ veŋ taraŋt karaŋt sëŋkaŋt suwaasaŋt saŋ saŋ mil miliyoŋ miliyoŋ faraŋ faraŋ ër ër virgil pur e'.split()))
_TIME = re.compile(r'(?<![\w/])(\d{1,2})\s?[hH:]\s?(\d{2})?(?![\w/])')
_NUMBER = re.compile(r'(?<![\w/,.-])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:,(\d+))?(?:\s?(%|€|\$|km|kg|fcfa|cfa|m|f)(?!\w))?(?![\w/-]|[.,]\d)',re.I)
_REPLACE = str.maketrans({'’':"'",'‘':"'",'ʼ':"'",'“':'','”':'','„':'','«':'','»':'',
                        '"':'','(':' ',')':' ','[':' ',']':' ','{':' ','}':' ',
                        ':':',',';':',','–':',','—':',','…':'.'})


def _french(n):
    if not 0 <= n < 10**12:
        raise ValueError('Outside bounded Wolof quantity contract')
    if n < 17:return _FR[n]
    if n < 20:return 'dix '+_FR[n-10]
    if n < 70:
        tens,ones=divmod(n,10)
        return _TENS[tens]+('' if not ones else ' et un' if ones==1 else ' '+_FR[ones])
    if n < 80:return 'soixante et onze' if n==71 else 'soixante '+_french(n-60)
    if n < 100:return 'quatre vingt'+('' if n==80 else ' '+_french(n-80))
    if n < 1000:
        hundreds,rest=divmod(n,100)
        return ('' if hundreds==1 else _FR[hundreds]+' ')+'cent'+(' '+_french(rest) if rest else '')
    for scale,name in ((10**9,'milliard'),(10**6,'million'),(1000,'mille')):
        if n>=scale:
            whole,rest=divmod(n,scale)
            prefix=name if scale==1000 and whole==1 else _french(whole)+' '+name
            return prefix+(' '+_french(rest) if rest else '')
    raise ValueError('Invalid Wolof quantity')


def _phonetic(words):
    parts=words.replace('-',' ').split()
    out=[]
    for i,word in enumerate(parts):
        before=parts[i-1] if i else ''
        after=parts[i+1] if i+1<len(parts) else ''
        if word=='et' and before=='vingt':word='te'
        elif word=='vingt' and after in _FR[1:10] and (before!='quatre' or after=='un'):word='veŋt'
        elif word=='dix' and after in ('sept','mille'):word='di'
        elif word=='dix' and after in ('huit','neuf'):word='diz'
        elif word=='six' and after=='mille':word='si'
        elif word=='huit' and after in ('cent','cents','mille'):word='wi'
        else:word=_PHONETIC.get(word,word)
        out.append(word)
    return ' '.join(out)


def _digits(raw):
    return ' '.join(_WO[unicodedata.decimal(ch)] for ch in raw if ch.isdecimal())


def prepare(text):
    """Idempotent on its output; numbers never reach the acoustic tokenizer."""
    text=unicodedata.normalize('NFC',str(text))
    if len(text)>16384:
        # The driver normally provides short chunks; retain bounded work for
        # direct helper/preview callers instead of silently truncating text.
        raise ValueError('Wolof text exceeds bounded input length')
    text=''.join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in text)
    def clock(match):
        hours=int(match[1]);minutes=int(match[2] or 0)
        if hours>23 or minutes>59:return match[0]
        return _phonetic(_french(hours)+' heure'+(' '+_french(minutes) if minutes else ''))
    text=_TIME.sub(clock,text)
    def number(match):
        raw,fraction,unit=match[1],match[2],match[3]
        digits=''.join(ch for ch in raw if ch.isdecimal())
        if len(digits)>12 or (len(digits)>1 and digits.startswith('0')):
            return _digits(digits)+(' virgil '+_digits(fraction) if fraction else '')+(' '+_phonetic(_UNITS[unit.lower()]) if unit else '')
        value=int(digits)
        left=re.findall(r'[^\W\d_]+',text[max(0,match.start()-96):match.start()].lower())
        right=re.match(r'\s*([^\W\d_]+)',text[match.end():match.end()+96])
        previous=left[-1] if left else ''
        following=right[1].lower() if right else ''
        if fraction is not None:
            tail=' '.join(_french(int(ch)) for ch in fraction) if fraction.startswith('0') or len(fraction)>11 else _french(int(fraction))
            words=_phonetic(_french(value)+' virgule '+tail)
        elif not unit and 1<=value<=10 and following not in _MONTHS|_MONEY:
            words=(_BOUND if following and following not in _PARTICLES else _WO)[value]
        elif not unit and len(digits)==4 and 1000<=value<=2099 and (previous in _YEAR|_MONTHS or not previous):
            words=_phonetic(_french(value))
        elif not unit and following in _MONTHS and value==1:
            words='premier'
        else:
            words=_phonetic(_french(value))
        return words+(' '+_phonetic(_UNITS[unit.lower()]) if unit else '')
    text=_NUMBER.sub(number,text)
    text=re.sub(r'(?<!\w)([-−+])(?=\d)',lambda m:' moins ' if m[1] in '-−' else ' plus ',text)
    # Addresses, versions, list markers and unsupported number syntax retain
    # separators and speak every residual digit rather than drop or guess it.
    text=re.sub(r'\d+',lambda m:' '+_digits(m[0])+' ',text)
    text=text.translate(_REPLACE)
    text=re.sub(r'\s+([.,?!])',r'\1',text)
    text=re.sub(r'([.!?])\s*[,;:]',r'\1',text)
    text=' '.join(text.split())
    if text and text[0].islower():text=text[0].upper()+text[1:]
    return text
