"""Selected literary Adyghe ordinary positive counts below one trillion.

Retain the existing low decimal/vigesimal spellings. Scale coefficients follow
the selected Keskin2018/Doleva rules: preposed one, fused two..ten or exact100,
otherwise scale before coefficient. Coordination marks additive members, never
every whitespace token. Higher recursive cases and eight's ий are qualified
morphological inferences; not general noun case, semantics or acoustic approval.
"""
LIMIT = 1000000000000
EXACT_POINTS = {100: 'шъэ', 101: 'шъэрэ зырэ'}
_LOW = ('зы тӏу щы плӏы тфы хы блы и бгъу пшӏы '
        'пшӏыкӏузы пшӏыкӏутӏу пшӏыкӏущы пшӏыкӏуплӏы пшӏыкӏутфы '
        'пшӏыкӏухы пшӏыкӏублы пшӏыкӏуи пшӏыкӏубгъу').split()
_HEADS = {20:'тӏокӏы',30:'щэкӏы',40:'тӏокӏитӏу',50:'шъэныкъо',60:'тӏокӏищ',80:'тӏокӏиплӏ'}
_LINKS = {20:'тӏокӏырэ',30:'щэкӏырэ',40:'тӏокӏитӏурэ',50:'шъэныкъорэ',60:'тӏокӏищырэ',80:'тӏокӏиплӏырэ'}
_HUNDREDS = {200:'шъитӏу',300:'шъищ',400:'шъиплӏ',500:'шъитф',
             600:'шъих',700:'шъибл',800:'шъий',900:'шъибгъу'}
_HUNDRED_LINKS = {100:'шъэрэ',200:'шъитӏурэ',300:'шъищырэ',400:'шъиплӏырэ',
                  500:'шъитфырэ',600:'шъихырэ',700:'шъиблырэ',800:'шъийрэ',900:'шъибгъурэ'}
_THOUSANDS={1:'мин',2:'минитӏу',3:'минищ',4:'миниплӏ',5:'минитф',6:'миних',7:'минибл'}
_THOUSAND_LINKS={1:'минрэ',2:'минитӏурэ',3:'минищырэ',4:'миниплӏырэ',5:'минитфырэ',6:'минихырэ',7:'миниблырэ'}


# Explicit paired lexical forms preserve restored э vs ы and the ий boundary.
_FUSED = {
    2: ('итӏу', 'итӏурэ'), 3: ('ищ', 'ищырэ'),
    4: ('иплӏ', 'иплӏырэ'), 5: ('итф', 'итфырэ'),
    6: ('их', 'ихырэ'), 7: ('ибл', 'иблырэ'),
    8: ('ий', 'ийрэ'), 9: ('ибгъу', 'ибгъурэ'),
    10: ('ипшӏ', 'ипшӏырэ'), 100: ('ишъ', 'ишъэрэ'),
}


def _low(n, linked):
    if linked:
        if n < 20:
            return _LOW[n-1]+'рэ'
        if n in _LINKS:
            return _LINKS[n]
        if n in _HUNDRED_LINKS:
            return _HUNDRED_LINKS[n]
    # Already-compound low forms coordinate each additive member exactly once.
    return cardinal(n)


def _scale_block(head, coefficient, linked):
    if coefficient == 1:
        return ('' if head == 'мин' else 'зы ')+head+('рэ' if linked else '')
    if head == 'мин' and coefficient in _THOUSANDS:
        return (_THOUSAND_LINKS if linked else _THOUSANDS)[coefficient]
    if coefficient in _FUSED:
        return head+_FUSED[coefficient][bool(linked)]
    return head+' '+_low(coefficient, linked)


def _scales(n):
    groups=[]
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион'), (1000, 'мин')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            groups.append((head, coefficient))
    if n:
        groups.append(('', n))
    # Zero groups are omitted first. A terminal round group is still additive
    # when a higher group is present; no suffix pass over whitespace is valid.
    linked=len(groups)>1
    return ' '.join(_scale_block(h, q, linked) if h else _low(q, linked)
                    for h, q in groups)


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not (1 <= n < LIMIT or n in EXACT_POINTS):
        raise ValueError('Outside verified positive Adyghe cardinal range')
    if n>=1000:
        return _scales(n)
    if n in EXACT_POINTS:
        return EXACT_POINTS[n]
    if n > 100:
        hundreds, remainder = divmod(n, 100)
        if not remainder:return _HUNDREDS[n]
        if remainder < 20:
            tail = _LOW[remainder - 1] + 'рэ'
        elif remainder in _LINKS:
            tail = _LINKS[remainder]
        else:
            # Compound tails already coordinate every lexical word. Do not
            # append a second marker to the entire recursive block.
            tail = cardinal(remainder)
        return _HUNDRED_LINKS[hundreds * 100] + ' ' + tail
    if n < 20:
        return _LOW[n - 1]
    head = max(value for value in _HEADS if value <= n)
    return _HEADS[head] if n == head else _LINKS[head] + ' ' + _LOW[n - head - 1] + 'рэ'
