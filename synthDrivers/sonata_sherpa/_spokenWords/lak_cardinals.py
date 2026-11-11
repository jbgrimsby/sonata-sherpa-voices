"""Selected Lak 1..999 and exact1000; explicit head/link maps.

L.A. Digiev's authored phrasebook explicitly lists these standalone/compound
stems and worked 11..13,21..23,...,91..93,101..103,110..113,120..122,130..131.
See sourced-lexical-data/lak-cardinal-facts.json. Accepted digits are separate.
200..500 heads/200 joins are direct; higher short roots plus productive
hundred/full-form and compound-case rules are separately source-qualified.
No uniform full-unit suffix trimming or noun-class agreement is inferred.
"""
LIMIT = 10000
_UNITS = 'ца кӏива шамма мукьва ххюва ряхва арулва мяйва урчӏва'.split()
_TENS = 'ацӏва кьува зувива мукьцӏалла ххюцӏала ряхцӏала арулцӏала мяйцӏала урцӏала'.split()
_LINKING_TENS = 'ацӏния кьуния зувиллий мукьцӏаллий ххюцӏаллий ряхцӏаллий арулцӏаллий мяйцӏаллий урцӏаллий'.split()
_HUNDREDS = {200:'кӏиттуршва',300:'шанттуршва',400:'мукьттуршва',500:'ххюттуршва',
             600:'ряхттуршва',700:'арулттуршва',800:'мяйттуршва',900:'урчӏттуршва'}
_HUNDRED_LINKS = {200:'кӏиттуршлий',300:'шанттуршлий',400:'мукьттуршлий',500:'ххюттуршлий',
                  600:'ряхттуршлий',700:'арулттуршлий',800:'мяйттуршлий',900:'урчӏттуршлий'}


_THOUSAND_ROOTS = {2: 'кӏи', 3: 'шан', 4: 'мукь', 5: 'ххю', 6: 'рях', 7: 'арул', 8: 'мяй', 9: 'урчӏ'}


def _small(n, compound=False):
    if n < 10:
        return 'цава' if n == 1 and compound else _UNITS[n - 1]
    q, r = divmod(n, 10)
    if not r:
        return _TENS[q - 1]
    return _LINKING_TENS[q - 1] + ' ' + _small(r, True)


def _thousands(n):
    q,remainder=divmod(n,1000)
    root='' if q==1 else _THOUSAND_ROOTS[q]
    if not remainder:return 'азарна' if q==1 else root+'азарва'
    tail='цава' if remainder==1 else cardinal(remainder)
    return root+'азаллий '+tail


def cardinal(n):
    if isinstance(n,int) and not isinstance(n,bool) and n==10001:
        return 'ацӏазаллий цава'
    if isinstance(n,int) and not isinstance(n,bool) and n==10000:
        return 'ацӏазарва'
    if isinstance(n,int) and not isinstance(n,bool) and n==3000:
        return 'шаназарва'
    if isinstance(n,int) and not isinstance(n,bool) and n in (1001,1002,2000):
        return {1001:'азаллий цава',1002:'азаллий кӏива',2000:'кӏиазарва'}[n]
    if isinstance(n,int) and not isinstance(n,bool) and n==1000:
        return 'азарна'
    if isinstance(n,int) and not isinstance(n,bool) and 1000<n<10000:
        return _thousands(n)
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Lak cardinal range')
    if n >= 200:
        hundreds, remainder = divmod(n, 100)
        return _HUNDRED_LINKS[hundreds * 100] + ' ' + _small(remainder, True) if remainder else _HUNDREDS[n]
    if n < 100:
        return _small(n)
    if n == 100:
        return 'ттуршва'
    return 'ттуршлий ' + _small(n - 100, True)
