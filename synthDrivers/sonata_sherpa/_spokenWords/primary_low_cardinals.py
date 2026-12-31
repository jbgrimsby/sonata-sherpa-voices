"""Retained low tables plus separately sourced Kabardian decimal counting.

Manipuri CIIL/NCERT2024pp52-53; Kabardian attributed2008phrasebook table;
Tsakhur Isaev2004pp8-9. See primary-low-cardinal-facts.json for source limits.
Independent digit tables are deliberately separate and unchanged.
Kabardian23..9999 uses Kumakhov-edited2013 grammar's ordinary coordination.
Named thousand/million/billion composition extends Kabardian below1e12.
This is ordinary abstract counting, not noun/case/ordinal coverage.
Existing lower variants remain unchanged.
"""
TABLES = {
 'mni': ('ꯑꯃ ꯑꯅꯤ ꯑꯍꯨꯝ ꯃꯔꯤ ꯃꯉꯥ ꯇꯔꯨꯛ ꯇꯔꯦꯠ ꯅꯤꯄꯥꯟ ꯃꯥꯄꯟ ꯇꯔꯥ '
         'ꯇꯔꯥꯃꯥꯊꯣꯏ ꯇꯔꯥꯅꯤꯊꯣꯏ ꯇꯔꯥꯍꯨꯝꯗꯣꯏ ꯇꯔꯥꯃꯔꯤ ꯇꯔꯥꯃꯉꯥ '
         'ꯇꯔꯥꯇꯔꯨꯛ ꯇꯔꯥꯇꯔꯦꯠ ꯇꯔꯥꯅꯤꯄꯥꯟ ꯇꯔꯥꯃꯥꯄꯟ ꯀꯨꯟ').split(),
 'kbd': ('зы тӏу щы плӏы тху хы блы и бгъу пщӏы пщыкӏуз пщыкӏутӏ '
         'пщыкӏущ пщыкӏуплӏ пщыкӏутху пщыкӏух пщыкӏубл пщыкӏуий пщыкӏубгъу тӏощӏ').split()
         + ['тӏощӏрэ зырэ', 'тӏощӏрэ тӏурэ'],
 'tkr': ('са кьоӏд хьебыд ёкьуд хъод йихьыд йигӏыд молед ючӏуӏд йицӏыд '
         'йицӏысад йицӏыкъваӏд йицӏыхьебад йицӏыёкъад йицӏыхъод йицӏыйихьыд '
         'йицӏыйигӏад йицӏымолед йицӏыючӏаӏд къад').split(),
}

_MNI_THIRTY = 'ꯀꯨꯟꯊ꯭ꯔꯥ'

_MNI_TENS = {40: 'ꯅꯤꯐꯨ', 50: 'ꯌꯥꯡꯈꯩ', 60: 'ꯍꯨꯝꯐꯨ', 70: 'ꯍꯨꯝꯐꯨꯇꯔꯥ', 80: 'ꯃꯔꯤꯐꯨ', 90: 'ꯃꯔꯤꯐꯨꯇꯔꯥ'}

_MNI_HUNDREDS = {1: 'ꯆꯥꯃ', 2: 'ꯆꯥꯅꯤ', 3: 'ꯆꯥꯍꯨꯝ', 4: 'ꯆꯥꯃꯔꯤ', 5: 'ꯆꯥꯃꯉꯥ', 6: 'ꯆꯥꯇꯔꯨꯛ', 7: 'ꯆꯥꯇꯔꯦꯠ', 8: 'ꯆꯥꯅꯤꯄꯥꯟ', 9: 'ꯆꯥꯃꯥꯄꯟ'}

_KBD_TENS = {20: 'тӏощӏ', 30: 'щэщӏ', 40: 'плӏыщӏ', 50: 'тхущӏ',
             60: 'хыщӏ', 70: 'блыщӏ', 80: 'ищӏ', 90: 'бгъущӏ'}
_KBD_HUNDREDS={200:'щитӏ',300:'щищ',400:'щиплӏ',500:'щитху',600:'щих',700:'щибл',800:'щий',900:'щибгъу'}
_KBD_THOUSANDS={1: 'мин', 2: 'минитӏ', 3: 'минищ', 4: 'миниплӏ', 5: 'минитху', 6: 'миних', 7: 'минибл', 8: 'миний', 9: 'минибгъу'}


def _kbd_named_scales(n):
    """Selected ordinary decimal scales; multiplication is not coordination."""
    suffixes={1:'',2:'итӏ',3:'ищ',4:'иплӏ',5:'итху',6:'их',7:'ибл',8:'ий',9:'ибгъу',10:'ипщӏ',100:'ищэ'}
    blocks=[]
    for scale,head in ((1000000000,'мелард'),(1000000,'мелуан'),(1000,'мин')):
        q,n=divmod(n,scale)
        if q:blocks.append((head,q))
    if n:blocks.append(('',n))
    linked=len(blocks)>1
    result=[]
    for head,q in blocks:
        if head and q in suffixes:
            value=head+suffixes[q]
            if linked:value+='рэ'
        else:
            tail=cardinal(q,'kbd')
            if linked and (q<20 or (q<100 and q%10==0) or q%100==0):tail+='рэ'
            value=(head+' 'if head else'')+tail
        result.append(value)
    return ' '.join(result)


_TKR_TENS = {30: 'хьебцӏал', 40: 'ёкьцӏал', 50: 'хьоцӏал', 60: 'йихьцӏал', 70: 'йигӏцӏал', 80: 'молцӏал', 90: 'ючӏаӏл'}


def _tkr_tens(n):
    """Selected IV/d counting; twenties retain the sourced dependent tails."""
    tens, unit = divmod(n, 10)
    if tens == 2:
        prefix = 'йицӏы'
        tail = TABLES['tkr'][unit + 9]
        if not tail.startswith(prefix):
            raise ValueError('Outside qualified Tsakhur dependent-tail mapping')
        return 'къайи ' + tail[len(prefix):]
    head = _TKR_TENS[tens * 10]
    return head + ('е ' + TABLES['tkr'][unit - 1] if unit else '')


def _tkr_hundreds(n):
    """Isaev2004 citation head; linked-e is explicit productive inference."""
    hundreds, remainder = divmod(n, 100)
    head = 'ваӏш'
    if hundreds != 1:
        head = TABLES['tkr'][hundreds - 1] + ' ' + head
    return head + ('е ' + cardinal(remainder, 'tkr') if remainder else '')


def _mni_hundreds(n):
    """Selected full-coefficient register; optional ga omitted for r>=10."""
    hundreds, remainder = divmod(n, 100)
    head = _MNI_HUNDREDS[hundreds]
    if not remainder:
        return head
    link = ' ꯁꯨꯞꯅ ' if remainder < 10 else ' '
    return head + link + cardinal(remainder, 'mni')


def _mni_thousands(n):
    """Full independent coefficients; modern optional-link omission is selected."""
    coefficient, remainder = divmod(n, 1000)
    head = 'ꯂꯤꯁꯤꯡ ' + cardinal(coefficient, 'mni')
    if not remainder:
        return head
    link = ' ꯁꯨꯞꯅ ' if remainder < 10 else ' '
    return head + link + cardinal(remainder, 'mni')


def _mni_borrowed_places(n):
    """Selected lakh/koti register; preserve the complete old lower family."""
    parts = []
    for scale, head in ((10000000, 'ꯀꯣꯇꯤ'), (100000, 'ꯂꯥꯈ'), (1000, 'ꯂꯤꯁꯤꯡ')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            parts.append(head + ' ' + cardinal(coefficient, 'mni'))
    if n:
        if n < 10:
            parts.append('ꯁꯨꯞꯅ')
        parts.append(cardinal(n, 'mni'))
    return ' '.join(parts)


def cardinal(n, language):
    # Jim-approved zero: published phul and verified selected Meitei frontend
    # spelling. Reuse the digit table's same numeral,not a separate quantity
    # name or an extension of signs/fractions/identifier grammar.
    if language=='mni' and type(n) is int and n==0:
        return 'ꯐꯨꯜ'
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 100000<=n<1000000000:
        return _mni_borrowed_places(n)
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 1000<=n<100000:
        return _mni_thousands(n)
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 100<=n<1000:
        return _mni_hundreds(n)
    if language=='tkr' and isinstance(n,int) and not isinstance(n,bool) and 100<=n<1000:
        return _tkr_hundreds(n)
    if language=='tkr' and isinstance(n,int) and not isinstance(n,bool) and 21<=n<100:
        return _tkr_tens(n)
    if language=='kbd' and isinstance(n,int) and not isinstance(n,bool) and 10000<=n<1000000000000:
        return _kbd_named_scales(n)
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 21<=n<30:
        prefix=TABLES['mni'][9]
        word=TABLES['mni'][n-11]
        if not word.startswith(prefix):raise ValueError('Outside qualified Manipuri morpheme mapping')
        return TABLES['mni'][19]+word[len(prefix):]
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 30<=n<40:
        if n==30:return _MNI_THIRTY
        prefix=TABLES['mni'][9]
        word=TABLES['mni'][n-21]
        if not word.startswith(prefix):raise ValueError('Outside qualified Manipuri morpheme mapping')
        return _MNI_THIRTY+word[len(prefix):]
    if language=='mni' and isinstance(n,int) and not isinstance(n,bool) and 40<=n<100:
        tens,unit=divmod(n,10)
        head=_MNI_TENS[tens*10]
        if not unit:return head
        prefix=TABLES['mni'][9]
        word=TABLES['mni'][unit+9]
        if not word.startswith(prefix):raise ValueError('Outside qualified Manipuri morpheme mapping')
        return head+word[len(prefix):]
    if language == 'kbd' and isinstance(n, int) and not isinstance(n, bool) and n in (1000, 1000000):
        return {1000:'мин',1000000:'мелуан'}[n]
    if language=='kbd' and isinstance(n,int) and not isinstance(n,bool) and 1001<=n<10000:
        q,remainder=divmod(n,1000)
        head=_KBD_THOUSANDS[q]
        if not remainder:return head
        tail=cardinal(remainder,language)
        if remainder<20 or (remainder<100 and remainder%10==0) or remainder%100==0:tail+='рэ'
        return head+'рэ '+tail
    if language=='kbd' and isinstance(n,int) and not isinstance(n,bool) and 401<=n<1000 and n%100!=0:
        hundreds,remainder=divmod(n,100)
        tail=cardinal(remainder,language)
        if remainder<20 or remainder%10==0:tail+='рэ'
        return _KBD_HUNDREDS[hundreds*100]+'рэ '+tail
    if language=='kbd' and isinstance(n,int) and not isinstance(n,bool) and 301<=n<400:
        remainder=n-300
        tail=cardinal(remainder,language)
        if remainder<20 or remainder%10==0:tail+='рэ'
        return 'щищрэ '+tail
    if language=='kbd' and isinstance(n,int) and not isinstance(n,bool) and (200<=n<300 or n in _KBD_HUNDREDS):
        if n in _KBD_HUNDREDS:return _KBD_HUNDREDS[n]
        remainder=n-200
        tail=cardinal(remainder,language)
        if remainder<20 or remainder%10==0:tail+='рэ'
        return 'щитӏрэ '+tail
    if language == 'kbd' and isinstance(n, int) and not isinstance(n, bool) and 23 <= n < 200:
        if n == 100:return 'щэ'
        if n > 100:
            remainder = n - 100
            tail = cardinal(remainder, language)
            if remainder < 20 or remainder % 10 == 0:tail += 'рэ'
            return 'щэрэ ' + tail
        tens, unit = divmod(n, 10)
        return _KBD_TENS[tens * 10] + ('рэ ' + TABLES['kbd'][unit - 1] + 'рэ' if unit else '')
    values = TABLES[language]
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(values):
        raise ValueError('Outside literal primary cardinal table')
    return values[n - 1]
