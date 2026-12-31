"""Sourced, bounded unsigned-count preparation for qualified Africa selectors.

Independent linguistic-rule implementations except Rwanda/Rundi's attributed
GPL3-or-later structural adaptation and existing attributed Unicode Ewe data.
See validation-records/africa-number-research-20261112.json for exact sources,
variants and exclusions. No clocks, dates, money, units, signs or decimals.
No global spokenWords registration or changes to First's optional processors.
"""
from functools import lru_cache
import unicodedata
import regex

_FIELD = regex.compile(r'[+\-\u2212]?\p{Nd}+(?:[.,:/\u066b\u066c\u00a0\u202f\-]\p{Nd}+)*(?:[%‰])?')


def profile(metadata):
    if metadata.get('engine') != 'pocket_native' or metadata.get('pocket_family') != 'africa':return None
    bundle=metadata.get('pocket_bundle')
    if not isinstance(bundle,str) or not bundle.startswith('africa-tts-'):return None
    code=bundle[len('africa-tts-'):]
    return code if code in DIGITS or code in PARTIAL_DIGITS else None


def field_words(raw,metadata):
    code=profile(metadata)
    if code is None or not isinstance(raw,str) or not 1<=len(raw)<=256 or not raw.isdecimal():return None
    values=[unicodedata.decimal(ch) for ch in raw]
    if code in PARTIAL_DIGITS:
        table=PARTIAL_DIGITS[code]
        # Never emit a partial number or invent an unsourced zero. Existing
        # whole-field fallback owns any value outside this native subset.
        return None if any(table[n] is None for n in values) else ' '.join(table[n] for n in values)
    # An identifier's zeroes are semantic. No int coercion of leading-zero
    # fields, long values or languages with no sourced productive grammar.
    if code in LIMITS and (len(values)==1 or values[0]) and len(values)<=12:
        value=int(''.join(map(str,values)))
        if value<LIMITS[code]:return cardinal(value,code)
    return ' '.join(DIGITS[code][n] for n in values)


def field_at(text,start,end,metadata):
    # Inspect only adjacent characters, not a repeated whole-prose scan.
    before=text[start-1] if start else ''
    after=text[end] if end<len(text) else ''
    if any(c and (c.isalnum() or unicodedata.category(c).startswith('M') or c in '_$€£¥%‰\u200c\u200d') for c in (before,after)):
        return None
    return field_words(text[start:end],metadata)


def protected_number_positions(text):
    """Bounded lexical ownership before a numeric prepass; None declines scan.

    Shared by the unsigned-count prepass and numeric route planning. This is
    not digit suppression: the central basic processor still owns digit echo.
    """
    if __package__:
        from ._spokenWords import english
    else:
        from _spokenWords import english
    return english.protected_number_positions(text)


def prepare(text,metadata):
    if profile(metadata) is None:return text
    if __package__:
        from .africa_review_readings import standalone_eight
    else:
        from africa_review_readings import standalone_eight
    standalone = standalone_eight(text, metadata)
    if standalone is not None:
        return standalone
    protected=protected_number_positions(text)
    if protected is None:return text
    def replace(match):
        start,end=match.span()
        if any(protected[start:end]):return match[0]
        return field_at(text,start,end,metadata) or match[0]
    return _FIELD.sub(replace,text)

DIGITS={
 'fat':['hwee','kor','ebien','ebiasa','anan','enum','esia','esuon','awotwe','akron'],
 'gaa':['ekobɛ','ekome','enyɔ','etɛ','ejwɛ','enumɔ','ekpaa','kpawo','kpaanyɔ','nɛɛhu'],
 'twi':['hwee','baako','mmienu','mmiɛnsa','ɛnan','enum','nsia','nson','nwɔtwe','nkron'],
 'ewe':['ɖekeo','ɖeka','eve','etɔ̃','ene','atɔ̃','ade','adre','enyi','asieke'],
 'hau':['sifili','ɗaya','biyu','uku','huɗu','biyar','shida','bakwai','takwas','tara'],
 'ibo':['efu','otu','abụọ','atọ','anọ','ise','isii','asaa','asatọ','itoolu'],
 'kin':['zeru','rimwe','kabiri','gatatu','kane','gatanu','gatandatu','karindwi','umunani','icyenda'],
 'run':['ubusa','rimwe','kabiri','gatatu','kane','gatanu','gatandatu','indwi','umunani','icenda'],
 'lin':['libungutulu','mókó','míbalé','mísáto','mínei','mítáno','motóbá','nsambo','mwámbe','libwá'],
 'kri':['ziro','wan','tu','tri','fɔ','fayv','siks','sɛvin','et','nayn'],
 'yor':['òdo','ọ̀kan','méjì','mẹ́ta','mẹ́rin','márùn-ún','mẹ́fà','méje','mẹ́jọ','mẹ́sàn-án'],
 'zul':['iqanda','kunye','kubili','kuthathu','kune','kuhlanu','isithupha','isikhombisa','isishiyagalombili','isishiyagalolunye'],
 'wol':['zéro','benn','ñaar','ñett','ñeent','juróom','juróom benn','juróom ñaar','juróom ñett','juróom ñeent'],
 'nya':['ziro','chimodzi','ziwiri','zitatu','zinayi','zisanu','zisanu n’chimodzi','zisanu n’ziwiri','zisanu n’zitatu','zisanu n’zinayi'],
 'nso':['noto','tee','pedi','tharo','nne','hlano','tshela','šupa','seswai','senyane'],
 'xho':['uziro','inye','isibini','isithathu','isine','isihlanu','isithandathu','isixhenxe','isibhozo','ithoba'],
 'mlg':['aotra','iray','roa','telo','efatra','dimy','enina','fito','valo','sivy'],
 # Later source-qualified sets;see the explicit extension in the research
 # record. Venda is the coherent modern counting style,not mixed old forms.
 'ven':['gumba','thihi','mbili','raru','iṋa','ṱhanu','rathi','sumbe','malo','ṱahe'],
 'tso':['ziro',"n'we",'mbirhi','nharhu','mune','ntlhanu','tsevu','nkombo','nhungu','kaye'],
 'lug':['zeero','emu','bbiri','ssatu','nnya','ttaano','mukaaga','musanvu','munaana','mwenda'],
 'nzi':['hwee','ko','nwiɔ','nsa','nna','nnu','nsia','nsuu','mɔtwɛ','ngɔnla'],
 'ssw':['ziro','kunye','kubili','kutsatfu','kune','sihlanu','sitfupha','sikhombisa','siphohlongo','imfica'],
 'ndo':['owala','yimwe','mbali','ndatu','ne','ntano','hamano','heyali','hetatu','omugoyi'],
 'mfe':['zero','enn','de','trwa','kat','sink','sis','set','wit','nef'],
 'sag':['pärä','ôko','ûse','otâ','usïö','ukü','omënë','mbârâmbârâ','miombe','gümbâyä'],
 'her':['ouriri','imwe','imbari','indatu','ine','indano','hamboumwe','hambombari','hambondatu','imuvyu'],
 'kab':['ilem','yiwen','sin','tlata','rebɛa','xemsa','setta','sebɛa','tmanya','tesɛa'],
 'bem':['zero','umo','bili','tatu','ne','sano','mutanda','cine lubali','cine konse konse','pabula'],
 'sna':['zero','potsi','piri','tatu','ina','shanu','tanhatu','nomwe','sere','pfumbamwe'],
 'kik':['kībūgū','imwe','igīrī','ithatū','inya','ithano','ithathatū','mūgwanja','inyanya','kenda'],
 'tir':['ባዶ','ሓደ','ክልተ','ሰለስተ','ኣርባዕተ','ሓሙሽተ','ሽዱሽተ','ሸውዓተ','ሸሞንተ','ትሽዓተ'],
 'dga':['zero','yen','ayi','ata','anar','anuu','yuɔb','aywopwe','ani','awai'],
 'nba':['livunda','cimo','yivali','yitatu','yiuana','yitanu','pandu','panduvali','tjinana','tjela'],
 'umb':['zero','mosi','vali','tatu','kwala','talo','epandu','epanduvali','ecelala','ecea'],
 'mos':['zaalim','ayinne','ayi',"ata'",'anaasi','anu','ayoobu','ayopoi','anii','awai'],
 'kea':['zeru','un','dos','tres','kuátu','sinku','sax','séti','oitu','nóvi'],
 'urh':['odiodi','ọvo','ívẹ','érha','ẹne','íyorin','ésan','íghwrẹ','ẹrẹrẹ','írhirin'],
 'pov':['zeru','un','dus','tris','kwatru','sinku','seys','seti','oytu','novi'],
}
PARTIAL_DIGITS={
 'bin':['efu','owo','eva','eha','enẹ','isẹn',None,'ihinrọn','ehẹnrẹn','ihinrin'],
 'dyu':[None,'kelen','filà','sàbà','nàànìn','dùùrù','wɔ̀ɔ̀rɔ̀','wolon fìlà','sieɡi','kɔ̀nɔ̀ndon'],
 'kmb':[None,'moxi','yadi','tatu','wana','tanu','samanu','sambwadi','nake','yivwa'],
 'lub':[None,'kamo','ibindi','isatu','ina','itano','isamba','isambaibindi','mwanda','kitema'],
 'sop':[None,'umune','ibidi','isatu','inanka','itano','isamombo','musambobidi','muanda','kitema'],
 # Exact publisher counting-card editions,not neighboring language aliases.
 # Lomwe7/8lack complete printed labels;Makhuwa3/8remain acoustically held.
 'seh':[None,'posi','piri','tatu','nayi','xanu','tanthatu','cinomwe','sere','pfemba'],
 'ngl':[None,'emoha','piili','chaaru','sheshe','thanu','thanu namoha',None,None,'thanu nasheshe'],
 'vmw':[None,'emosa','piili',None,'xexe','thanu','thanuni emosa','thanu ni piili',None,'thanu ni xexe'],
 'mgh':[None,'imoca','piili','tthaaru','cese','thanu','siita','saapa','naane','khentta'],
 'yao':[None,None,None,None,'ncece','nsaano',None,None,None,'nsaaná ncece'],
 'bci':['zéro','kun','nnyɔn','nsan','nnan','nnun','nsiɛn','nso',None,None],
 'din':[None,'tók','rou','diäk','ŋuan','dhïec','detem','dhorou',None,'dhonuan'],
 # Coherent source styles: historical Nsenga class4 cardinals,Luvale's
 # published animate counting style,and the Ronga school counting table.
 'nse':[None,'chimo','viŵiri','vitatu','vine','visano','visano na chimo','visano na viŵiri','visano na vitatu','visano na vine'],
 'lue':[None,'umwe','vavali','vatatu','vawana','vatanu','vatanu-naumwe','vatanu-navavali','vatanu-navatatu','vatanu-navawana'],
 'rng':[None,'xinwe','svibidzi','svizazu','mune','ntlhanu','ntlhanu ni xinwe','ntlhanu ni svibidzi','ntlhanu ni svizazu','ntlhanu ni mune'],
 'tsc':[None,None,None,None,None,None,'tsévù','nkómbò','nhúnɡù',None],
}
LIMITS={'twi':10**9,'ewe':10**9,'hau':10**9,'ibo':10**12,
        'kin':10**12,'run':10**12,'lin':10**7,'kri':10**6}


def cardinal(n,code):
    if type(n) is not int or n<0 or code not in LIMITS or n>=LIMITS[code]:
        raise ValueError('Outside researched unsigned counting range')
    if n<10:return DIGITS[code][n]
    if code=='ewe':return _ewe().format_number(n).text
    if code in ('kin','run'):return _bantu(n,code)
    return globals()['_'+code](n)


@lru_cache(maxsize=1)
def _ewe():
    if __package__:
        from ._spokenWords.unicode_rbnf import RbnfEngine
    else:
        from _spokenWords.unicode_rbnf import RbnfEngine
    return RbnfEngine.for_language('ee')


_TWI_TENS=['','edu','aduonu','aduasa','aduanan','aduonum','aduosia','aduɔson','aduɔwɔtwe','aduɔkron']
_TWI_TEENS=['dubaako','dumienu','dumiɛnsa','dunan','dunum','dunsia','dunson','dunwɔtwe','dunkron']
_TWI_HUNDREDS=['','ɔha','ahanu','ahasa','ahanan','ahanum','ahansia','ahanson','ahanwɔtwe','ahankron']


def _twi(n,context=False):
    # LearnAkan's bound4/5 and10 are not the independent forms. Teens are
    # explicit lexical facts, not blindly concatenated mmienu/ɛnan/enum.
    if n<10:return {4:'nan',5:'num'}.get(n,DIGITS['twi'][n]) if context else DIGITS['twi'][n]
    if n==10:return 'du' if context else 'edu'
    if n<20:return _TWI_TEENS[n-11]
    if n<100:
        q,r=divmod(n,10)
        return _TWI_TENS[q]+(' '+_twi(r,True) if r else '')
    for scale,head in ((10**6,'ɔpepem'),(1000,'mpem'),(100,None)):
        if n>=scale:
            q,r=divmod(n,scale)
            if scale==100:part=_TWI_HUNDREDS[q]
            elif scale==1000 and q==1:part='apem'
            else:part=head+(' '+_twi(q,True) if q!=1 else '')
            return part+(' ne '+_twi(r,True) if r else '')
    raise AssertionError(n)


_HA_TENS=['','goma','ashirin','talatin',"arba'in",'hamsin','sittin',"saba'in",'tamanin',"casa'in"]


def _hau(n):
    if n<1000:
        if __package__:
            from ._spokenWords.hausa_cardinals import cardinal as low_cardinal
        else:
            from _spokenWords.hausa_cardinals import cardinal as low_cardinal
        return low_cardinal(n)
    for scale,head in ((10**6,'miliyan'),(1000,'dubu'),(100,'ɗari')):
        if n>=scale:
            q,r=divmod(n,scale)
            part=head+(' '+_hau(q) if q!=1 or scale==10**6 else '')
            return part+(' da '+_hau(r) if r else '')
    raise AssertionError(n)


def _ibo(n):
    if n<10:return DIGITS['ibo'][n]
    if n<20:return 'iri'+(' na '+DIGITS['ibo'][n-10] if n>10 else '')
    if n<100:
        q,r=divmod(n,10)
        return 'iri '+DIGITS['ibo'][q]+(' na '+DIGITS['ibo'][r] if r else '')
    for scale,head in ((10**9,'ijeri'),(10**6,'nde'),(1000,'puku'),(100,'narị')):
        if n>=scale:
            q,r=divmod(n,scale)
            part=head+(' '+_ibo(q) if q!=1 else '')
            return part+(' na '+_ibo(r) if r else '')
    raise AssertionError(n)


# Rwanda/Rundi renderer adapted from Imibare/kubara.
# Copyright (c) 2011 Rowan Seymour. GPL-3.0-or-later.
# https://github.com/rowanseymour/kubara/tree/96e5b76b92e20c87f884f2acb8d1bf6ee49e6388
# Preserve its file notices and the bundled GPL text on admission. Class0 is
# independent counting. Scale coefficients still agree with their scale heads;
# this is not a generic class0 substitution inside every component.
_BANTU_TENS={
 'kin':['','cumi','makumyabiri','mirongo itatu','mirongo ine','mirongo itanu','mirongo itandatu','mirongo irindwi','mirongo inani','mirongo icyenda'],
 'run':['','icumi','mirongo ibiri','mirongo itatu','mirongo ine','mirongo itanu','mirongo itandatu','mirongo irindwi','mirongo umunani','mirongo icenda'],
}
_BANTU_HUNDREDS={
 'kin':['','ijana','magana abiri','magana atatu','magana ane','magana atanu','magana atandatu','magana arindwi','magana inani','magana cyenda'],
 'run':['','ijana','amajana abiri','amajana atatu','amajana ane','amajana atanu','amajana atandatu','amajana indwi','amajana umunani','amajana icenda'],
}
_BANTU_ONES={
 'kin':{
  4:['','umwe','ibiri','itatu','ine','itanu','itandatu','irindwi','umunani','icyenda'],
  8:['','kimwe','bibiri','bitatu','bine','bitanu','bitandatu','birindwi','umunani','icyenda'],
  10:['','imwe','ebyiri','eshatu','enye','eshanu','esheshatu','irindwi','umunani','icyenda'],
 },
 'run':{
  4:['','umwe','ibiri','itatu','ine','itanu','itandatu','indwi','umunani','icenda'],
  8:['','kimwe','bibiri','bitatu','bine','bitanu','bitandatu','indwi','umunani','icenda'],
  10:['','imwe','zibiri','zitatu','zine','zitanu','zitandatu','indwi','umunani','icenda'],
 },
}


def _bantu(n,code,clazz=0):
    if not n:return DIGITS[code][0]
    units=_BANTU_ONES[code].get(clazz,DIGITS[code])
    parts=[]
    for scale,singular,plural,singular_one,plural_class in (
      (10**9,'miliyari' if code=='kin' else 'umuliyaridi','miliyari' if code=='kin' else 'imiliyaridi','imwe' if code=='kin' else 'umwe',10 if code=='kin' else 4),
      (10**6,'miliyoni' if code=='kin' else 'umuliyoni','miliyoni' if code=='kin' else 'imiliyoni','imwe' if code=='kin' else 'umwe',10 if code=='kin' else 4),
      (1000,'igihumbi','ibihumbi','kimwe',8)):
        q,n=divmod(n,scale)
        if q:parts.append(singular+' '+singular_one if q==1 else plural+' '+_bantu(q,code,plural_class))
    h,n=divmod(n,100);t,u=divmod(n,10)
    parts.extend((_BANTU_HUNDREDS[code][h],_BANTU_TENS[code][t],units[u] if u else ''))
    parts=[p for p in parts if p]
    return parts[0]+''.join((" n'" if p[0] in 'aeiou' else ' na ')+p for p in parts[1:])


def _lin(n):
    if not n:return DIGITS['lin'][0]
    parts=[]
    for scale,singular,plural in ((10**6,'efuku','bifuku'),(10**5,'elundu','bilundu'),
            (10**4,'monkoko','minkoko'),(1000,'nkóto','nkóto'),(100,'nkámá','nkámá')):
        q,n=divmod(n,scale)
        if q:parts.append((singular if q==1 else plural)+' '+DIGITS['lin'][q])
    q,u=divmod(n,10)
    if q:parts.append('zómi' if q==1 else 'ntúkú '+DIGITS['lin'][q])
    if u:parts.append(DIGITS['lin'][u])
    return ' na '.join(parts)


_KRIO_TEENS=['tɛn','ilɛvin','twɛlv','tɔtin','fɔtin','fiftin','sikstin','sɛvintin','etin','nayntin']
_KRIO_TENS=['','','twɛnti','tati','fɔti','fifti','siksti','sɛvinti','eti','naynti']


def _kri(n):
    if n<10:return DIGITS['kri'][n]
    if n<20:return _KRIO_TEENS[n-10]
    if n<100:
        q,r=divmod(n,10)
        return _KRIO_TENS[q]+(' '+DIGITS['kri'][r] if r else '')
    if n<1000:
        q,r=divmod(n,100)
        return DIGITS['kri'][q]+' ɔndrɛd'+(' ɛn '+_kri(r) if r else '')
    q,r=divmod(n,1000)
    return _kri(q)+' tawzin'+(' ɛn '+_kri(r) if r else '')
