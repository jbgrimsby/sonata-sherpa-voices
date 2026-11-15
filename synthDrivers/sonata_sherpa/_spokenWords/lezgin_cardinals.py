"""Primary literary Lezgin positive cardinals with sourced named scales.

Lexical teens are explicit dictionary facts, not guessed from ten+unit.
Phrasebook pp17-18 supplies vigesimal links, scale forms and worked compounds.
See sourced-lexical-data/lezgin-cardinal-facts.json; independent digits unchanged.
"""
LIMIT = 10**12
_LOW = ('сад кьвед пуд кьуд вад ругуд ирид муьжуьд кӏуьд цӏуд '
        'цӏусад цӏикьвед цӏипуд цӏукьуд цӏувад цӏуругуд цӏерид цӏемуьжуьд цӏекӏуьд').split()
_TWENTIES = ['къад', 'яхцӏур', 'пудкъад', 'кьудкъад']
_LINKS = ['къанни', 'яхцӏурни', 'пудкъанни', 'кьудкъанни']


def _coefficient(n):
    return 'кьве' if n == 2 else _LOW[n - 1]


def _group(n):
    if n < 20:
        return _LOW[n - 1]
    if n < 100:
        q, r = divmod(n, 20)
        return _LINKS[q - 1] + ' ' + _LOW[r - 1] if r else _TWENTIES[q - 1]
    q, r = divmod(n, 100)
    head = 'виш' if q == 1 else _coefficient(q) + ' виш'
    return head + ('ни ' + _group(r) if r else '')


def _named_scale_coefficient(n):
    parts = _group(n).split(' ')
    parts[-1] = {'сад': 'са', 'кьвед': 'кьве'}.get(parts[-1], parts[-1])
    return ' '.join(parts)


def _lezgin_named_scales(n):
    parts = []
    for scale, head in ((10**9, 'миллиард'), (10**6, 'миллион'), (1000, 'агъзур')):
        coefficient, n = divmod(n, scale)
        if coefficient:
            prefix = '' if scale == 1000 and coefficient == 1 else _named_scale_coefficient(coefficient) + ' '
            parts.append(prefix + head + ('ни' if n else ''))
    if n:
        parts.append(_group(n))
    return ' '.join(parts)


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Lezgin cardinal range')
    if n >= 10000:
        return _lezgin_named_scales(n)
    if n < 1000:
        return _group(n)
    q, r = divmod(n, 1000)
    head = 'агъзур' if q == 1 else _coefficient(q) + ' агъзур'
    return head + ('ни ' + _group(r) if r else '')
