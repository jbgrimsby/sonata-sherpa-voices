"""Bounded opt-in original-field Times contracts; never used by basic().

Independently scoped Speech implementation of First's 5f2dd1b6 contracts.
Short lexical facts and existing cardinal providers, not imported peer runtime.
Domains, sources, provenance and exact peer fixture pins are recorded in
doc/dev/language-speech-baseline.json and tests/data/nine-advanced-contracts1128b.json.
No normalization, model-specific gate, generic prose/time or noun inflector.
"""
import re
import unicodedata

_SPACE=' \t\u00a0\u202f'
_S='['+_SPACE+']*'
# primary: written script, admitted regions, colon labels, exact value pattern.
_DOMAINS={
 'kk':('Cyrl',('KZ',),'Clock|Time|Уақыт|Сағат',r'(?:00:00|00:10)'),
 'tg':('Cyrl',('TJ',),'Clock|Time|Вақт|Соат',r'(?:0?[1-9]|1[0-2]|16|19|20|23):00'),
 'ee':('Latn',(),'Clock|Time',r'(?:02:00|03:20|01:30|06:00|14:30)'),
 'pa':('Guru',(),None,None),
 'or':('Orya',(),None,None),
 'af':('Latn',(),None,None),
 'lb':('Latn',('LU',),'Clock|Time|Zäit|Auerzäit',r'00:00'),
 'mdf':('Cyrl',('RU',),'Clock|Time|Пингсь',r'(?:0?[2-9]|1[0-2]):(?:00|10)'),
 'myv':('Cyrl',('RU',),'Clock|Time|Шка',r'(?:(?:0?[2-9]|10):00|0?4:05|0?3:30)'),
 'xal':('Cyrl',('RU',),'Clock|Time|Цаг',r'0?[78]:00'),
 'tyv':('Cyrl',(),'Clock|Time',r'(?:1[3-9]|2[0-3]):(?:00|3[1-9]|[45][0-9])'),
 'oc':('Latn',('FR',),'Clock|Time|Ora',r'(?:0[0-9]|1[0-2]|[1-9]):00'),
 'ady':('Cyrl',(),'Duration|Elapsed|Time|Длительность',r'[1-9][0-9]{0,5}h'),
 'mni':('Mtei',(),'Duration|Elapsed|Elapsed time',r'(?:[1-9]|1[0-9]|2[0-4])[dh]'),
 'tab':('Cyrl',(),'Duration|Elapsed|Elapsed time',r'(?:1|2|3|6|10)d'),
 'raj':('Deva',(),'Duration|Elapsed|Elapsed time',r'(?:1h|2h|3h|1m|10m|20m|0\.5h)'),
 'tkr':('Cyrl',(),'Duration|Elapsed|Elapsed time',r'(?:1|2|3|4|6|7|9|10)d'),
 'inh':('Cyrl',(),'Clock|Time',r'(?:0?3:00|0?9:15)'),
 'crh':('Latn',(),'Clock|Time',r'(?:0?8:50|10:55)'),
 'kbd':('Cyrl',(),'Clock|Time|Сыхьэт',r'(?:0?3:10|0?5:55|0?7:30)'),
}
_FIELDS={code:re.compile(_S+r'(?:(?i:'+labels+')'+_S+':'+_S+r')?(?P<value>'+value+r')[.!?;]?'+_S,
    0 if code in ('ady','mni','tab','raj','tkr') else re.I)for code,(_,_,labels,value)in _DOMAINS.items() if value is not None}
_ADY_CLOCK=re.compile(_S+r'(?:(?:Clock|Time|Сыхьат)'+_S+':'+_S+r')?(?P<value>(?:0?[1-9]|1[01]):00)[.!?;]?'+_S,re.I)
_AF_HOURS=re.compile(r'([1-9][0-9]?)h')
# Exact point-clock spellings from Stellenbosch Taalsentrum, printed p.15.
_AF_LOW_CLOCK={
 '01:00':'eenuur',
 '02:00':'twee-uur',
 '03:00':'drie-uur',
 '04:00':'vieruur',
 '05:00':'vyfuur',
 '06:00':'sesuur',
 '07:00':'sewe-uur',
 '08:00':'agtuur',
 '09:00':'nege-uur',
 '10:00':'tienuur',
 '11:00':'elfuur',
 '12:00':'twaalfuur',
 # Exact source-qualified minute examples; no productive minute morphology.
 '02:15':'kwart oor twee',
 '02:30':'halfdrie',
 '06:09':'nege minute oor ses',
 '07:30':'halfagt',
 '09:30':'halftien',
 '05:30':'halfses',
 '09:45':'kwart voor tien',
}
_EE_ELAPSED=re.compile(_S+r'(?:(?:Duration|Elapsed|Elapsed time)'+_S+':'+_S+r')?(?P<value>3h|4mo)[.!?;]?'+_S)
_EE_TIMES={
 '02:00':'Éƒo ga eve','03:20':'Éƒo ga etɔ kple miniti blaeve',
 '01:30':'Éƒo ga ɖeka kple afã','06:00':'Éƒo ŋdi ga ade',
 '14:30':'Eƒo ŋdɔ ga eve kple afã','3h':'Gaƒoƒo etɔ','4mo':'ɣleti ene',
}
# Puri, Let Us Learn Gurmukhi III, printed 51. Bare pictured clock fields only.
_PA_PICTURED_HM={
 '06:00':'ਛੇ ਵੱਜੇ ਹਨ',
 '09:00':'ਨੌਂ ਵੱਜੇ ਹਨ',
 '12:00':'ਬਾਰਾਂ ਵੱਜੇ ਹਨ',
 '07:20':'ਸੱਤ ਵੱਜ ਕੇ ਵੀਹ ਮਿੰਟ',
 '09:50':'ਦਸ ਵੱਜਣ ਵਿਚ ਦਸ ਮਿੰਟ',
 '04:15':'ਸਵਾ ਚਾਰ',
 '08:30':'ਸਾਢੇ ਅੱਠ',
 '01:45':'ਪੌਣੇ ਦੋ',
 '03:30':'ਸਾਢੇ ਤਿੰਨ',
}
# Five individually source-qualified elapsed literals; not count grammar.
_PA_ELAPSED_HOURS={
 '0.5h':'ਅੱਧਾ ਘੰਟਾ',
 '1h':'ਇਕ ਘੰਟਾ',
 '2h':'ਦੋ ਘੰਟੇ',
 '3h':'ਤਿੰਨ ਘੰਟੇ',
 '3.5h':'ਸਾਢੇ ਤਿੰਨ ਘੰਟੇ',
}
# Exact SCERT Time headwords and Ministry curriculum answer; no grammar.
_OR_CLOCKS={'07:00': 'ସକାଳ ସାତଟା', '07:30': 'ସାଢେସାତଟା', '08:00': 'ଆଠଟା ବଜିଛି'}
_OR_HALF_HOUR='ଅଧଘଣ୍ଟା'
_TG_HIGH_HOURS={'16:00':'соат шонздаҳ','19:00':'соат нуздаҳ','20:00':'соат бист','23:00':'соат бисту се'}
_ADY_CLOCK_WORDS=('зы','тӏу','щы','плӏы','тфы','хы','блы','и','бгъу','пшӏы','пшӏыкӏузы')
_ELAPSED_LITERALS={
 'tab':{'1d':'сад йигъ','2d':'кьюд йигъ','3d':'шубуд йигъ','6d':'йирхьуд йигъ','10d':'йицӏуд йигъ'},
 'raj':{'1h':'अेक घंटा','2h':'दो घंटा','1m':'एक मिनट','10m':'दस मिनट','20m':'बीस मिनट','0.5h':'आध घंटा','3h':'तीन घंटा'},
 'tkr':{'1d':'са йигъ','2d':'кьоӏдле йигъ','3d':'хьебыдле йигъ','4d':'ёкьудле йигъ',
        '6d':'йихьыдле йигъ','7d':'йигӏыдле йигъ','9d':'ючӏуӏдле йигъ','10d':'йицӏыдле йигъ'},
}
_CLOCK_LITERALS={
 'inh':{(3,0):'Хӏанз кхо сахьат даьннад',(9,15):'Хӏанз ийс сахьат пхийтта минут яннай'},
 'crh':{(8,50):'On daqqadan doquz',(10,55):'Beş daqqadan on bir'},
 'kbd':{(3,10):'плӏым дакъикъипщӏкӏэ ежьащ',(5,55):'хым дакъикъитху иӏэжщ',(7,30):'им и ныкъуэщ'},
}
_TAG=re.compile(r'([A-Za-z]{2,3})(?:[-_]([A-Za-z]{4}))?(?:[-_]([A-Za-z]{2}|[0-9]{3}))?\Z')
_OC=('zèro','un','dos','tres','quatre','cinc','sièis','sèt','uèch','nòu','dètz','onze')
_ADY_SUFFIX={2:'итӏу',3:'ищ',4:'иплӏ',5:'итф',6:'их',7:'ибл',8:'ий',9:'ибгъу',10:'ипшӏ',100:'ишъ'}
_ERRORS=(ValueError,ArithmeticError,TypeError,RuntimeError,NotImplementedError,AssertionError,IndexError,KeyError)


def profile(language):
    """Only reviewed primary/script/region; aliases cannot license extras."""
    if not isinstance(language,str):return None
    match=_TAG.fullmatch(language)
    if match is None:return None
    code=match[1].lower();domain=_DOMAINS.get(code)
    if domain is None:return None
    script,regions,_,_=domain
    if match[2] is not None and match[2].title()!=script:return None
    if match[3] is not None and match[3].upper()not in regions:return None
    return code


def supports(language):
    return profile(language)is not None


def written_script(language):
    code=profile(language)
    return _DOMAINS[code][0] if code else None


def _quantity(value,language,quantity,script):
    word=quantity(value,language)
    if script=='Mtei':
        if (not isinstance(word,str) or not word or word!=word.strip()
                or not any('\uabc0'<=c<='\uabff' and c.isalpha() for c in word)
                or any(c!=' ' and not ('\uabc0'<=c<='\uabff' and unicodedata.category(c)[0] in 'LM') for c in word)):
            raise ValueError('Incomplete retained Mayek numeral')
        return word
    if (not isinstance(word,str)or not re.fullmatch(r'[^\W\d_]+(?: [^\W\d_]+)*',word)
            or any(not unicodedata.name(c,'').startswith({'Cyrl':'CYRILLIC ','Latn':'LATIN '}[script])for c in word if c.isalpha())):
        raise ValueError('Incomplete qualified clock/duration cardinal')
    return word


def prepare(text,language,quantity):
    """Complete authored Times field or None. Caller owns option/fallback."""
    code=profile(language)
    if code is None or not isinstance(text,str)or len(text)>16384:return None
    if code=='pa':
        return _PA_PICTURED_HM.get(text, _PA_ELAPSED_HOURS.get(text))
    if code=='or':
        return _OR_HALF_HOUR if text=='0.5h' else _OR_CLOCKS.get(text)
    if code=='af':
        clock=_AF_LOW_CLOCK.get(text)
        if clock is not None:
            return clock
        match=_AF_HOURS.fullmatch(text)
        if match is None:
            return None
        from .unicode_rbnf.engine import NoRuleForNumberError
        try:
            word=quantity(int(match[1]),language)
        except _ERRORS+(NoRuleForNumberError,):
            return None
        if not isinstance(word,str) or not word or word!=word.strip() or any(ch.isdecimal() for ch in word):
            return None
        return word+' uur'
    extra={'ady':_ADY_CLOCK,'ee':_EE_ELAPSED}.get(code)
    match=(extra.fullmatch(text) if extra is not None else None) or _FIELDS[code].fullmatch(text)
    if match is None:return None
    raw=match['value']
    try:
        if code=='kk':spoken='түн ортасы' if raw=='00:00' else 'сағат түнгі он екіден он минут кеткен'
        elif code=='lb':spoken='Mëtternuecht'
        elif code=='ee':spoken=_EE_TIMES[raw]
        elif code=='tg' and raw in _TG_HIGH_HOURS:spoken=_TG_HIGH_HOURS[raw]
        elif code=='mni':
            head='ꯅꯨꯃꯤꯠ' if raw.endswith('d') else 'ꯄꯨꯡ'
            spoken=unicodedata.normalize('NFC',head+' '+_quantity(int(raw[:-1]),language,quantity,'Mtei'))
        elif code in _ELAPSED_LITERALS:spoken=_ELAPSED_LITERALS[code][raw]
        elif code in _CLOCK_LITERALS:
            spoken=_CLOCK_LITERALS[code][tuple(map(int,raw.split(':')))]
        elif code=='ady' and ':' in raw:
            hour=int(raw.split(':')[0]);word=_quantity(hour,language,quantity,'Cyrl')
            if word!=_ADY_CLOCK_WORDS[hour-1]:return None
            spoken='сыхьатыр '+word+' хъугъэ'
        elif code=='ady':
            value=int(raw[:-1]);word=_quantity(value,language,quantity,'Cyrl')
            if value==1:spoken=word+' сыхьат'
            elif value in _ADY_SUFFIX:spoken='сыхьат'+_ADY_SUFFIX[value]
            else:spoken='сыхьат '+word
            spoken=unicodedata.normalize('NFC',spoken)
        else:
            hour,minute=map(int,raw.split(':'))
            if code=='tg':spoken='соат '+_quantity(hour,language,quantity,'Cyrl')
            elif code=='mdf':
                spoken=_quantity(hour,language,quantity,'Cyrl')+(' частт'if hour<=10 else' част')
                if minute==10:spoken+=' кемонь минутат'
            elif code=='myv':
                if minute:spoken={(4,5):'ниле част, вете минутат',(3,30):'колмо пель марто част'}[(hour,minute)]
                else:spoken=_quantity(hour,language,quantity,'Cyrl')+' част'
            elif code=='xal':spoken={7:'долан час',8:'нәәмн час'}[hour]
            elif code=='tyv':
                spoken=_quantity(hour,language,quantity,'Cyrl')
                spoken+=(' шак '+_quantity(minute,language,quantity,'Cyrl')+' минут'if minute else' шак-тыр')
            else:
                spoken={0:'mièjanuèit',1:'una ora',2:'doas oras',12:'miègjorn'}.get(hour)
                if spoken is None:
                    word=_quantity(hour,language,quantity,'Latn')
                    if word!=_OC[hour]:return None
                    spoken=word+' oras'
    except _ERRORS:
        # A matched Mayek day field owns its failure atomically. Do not let
        # independent Numbers/Digits options partially consume that field.
        return text if code=='mni' else None
    start,end=match.span('value')
    return text[:start]+spoken+text[end:]
