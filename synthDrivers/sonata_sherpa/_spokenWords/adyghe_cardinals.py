"""Literary Adyghe positive 1..99, Rogava/Kerasheva1966pp77-79.

Thirty and fifty are independent heads; seventy and ninety use twenty groups.
The conjunction attaches to both parts. No Kabardian decimal substitution.
"""
LIMIT = 100
_LOW = ('зы тӏу щы плӏы тфы хы блы и бгъу пшӏы '
        'пшӏыкӏузы пшӏыкӏутӏу пшӏыкӏущы пшӏыкӏуплӏы пшӏыкӏутфы '
        'пшӏыкӏухы пшӏыкӏублы пшӏыкӏуи пшӏыкӏубгъу').split()
_HEADS = {20:'тӏокӏы',30:'щэкӏы',40:'тӏокӏитӏу',50:'шъэныкъо',60:'тӏокӏищ',80:'тӏокӏиплӏ'}
_LINKS = {20:'тӏокӏырэ',30:'щэкӏырэ',40:'тӏокӏитӏурэ',50:'шъэныкъорэ',60:'тӏокӏищырэ',80:'тӏокӏиплӏырэ'}


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside verified positive Adyghe cardinal range')
    if n < 20:
        return _LOW[n - 1]
    head = max(value for value in _HEADS if value <= n)
    return _HEADS[head] if n == head else _LINKS[head] + ' ' + _LOW[n - head - 1] + 'рэ'
