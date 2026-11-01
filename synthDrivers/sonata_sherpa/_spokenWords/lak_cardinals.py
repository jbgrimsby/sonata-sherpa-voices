"""Primary Lak compound stems, positive 1..199 only; no suffix guessing.

L.A. Digiev's authored phrasebook explicitly lists these standalone/compound
stems and worked 11..13,21..23,...,91..93,101..103,110..113,120..122,130..131.
See sourced-lexical-data/lak-cardinal-facts.json. Accepted digits are separate.
"""
LIMIT = 200
_UNITS = 'ца кӏива шамма мукьва ххюва ряхва арулва мяйва урчӏва'.split()
_TENS = 'ацӏва кьува зувива мукьцӏалла ххюцӏала ряхцӏала арулцӏала мяйцӏала урцӏала'.split()
_LINKING_TENS = 'ацӏния кьуния зувиллий мукьцӏаллий ххюцӏаллий ряхцӏаллий арулцӏаллий мяйцӏаллий урцӏаллий'.split()


def _small(n, compound=False):
    if n < 10:
        return 'цава' if n == 1 and compound else _UNITS[n - 1]
    q, r = divmod(n, 10)
    if not r:
        return _TENS[q - 1]
    return _LINKING_TENS[q - 1] + ' ' + _small(r, True)


def cardinal(n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n < LIMIT:
        raise ValueError('Outside primary positive Lak cardinal range')
    if n < 100:
        return _small(n)
    if n == 100:
        return 'ттуршва'
    return 'ттуршлий ' + _small(n - 100, True)
