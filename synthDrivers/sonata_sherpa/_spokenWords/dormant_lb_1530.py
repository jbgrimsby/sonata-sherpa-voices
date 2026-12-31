"""One formal Luxembourgish clock field, deliberately not imported by the driver.

First Essentials source pin: 8d8a0fe6b19600f3ba953976afd92c70770b76eb.
The exact formal reading is attested in Speak.lu chapter 16; the register
is corroborated by Le Luxembourgeois section 13.8 and the clock noun by
LOD AUER 1. No general clock grammar or acoustic claim.
"""

import re


_TAG = re.compile(r'lb(?:[-_]Latn)?', re.IGNORECASE | re.ASCII)


def render_1530(original, language):
    """Return the sourced reading for exactly 15:30 and the reviewed locale."""
    if (not isinstance(original, str) or original != '15:30'
            or not isinstance(language, str) or not _TAG.fullmatch(language)):
        return None
    return 'fofz\u00e9ng Auer dr\u00ebsseg'
