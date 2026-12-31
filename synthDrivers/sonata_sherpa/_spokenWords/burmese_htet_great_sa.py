"""Exact sourced great-SA review name,not a phonological substitution rule.

Readable native grammar printed12 linksဿ(သကြီး);author/date not established.
Corroborating native entries and ICANN scalar identity support the finite name
under the approved intelligible-local-description scope. Ordinary words stay
with the existing frontend;plainသand verticalသ္သare never replaced here.
"""
from .burmese_htet_marks import selected

NAME='သကြီး'


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return[(raw,NAME,'bundled_burmese_htet_explicit_great_sa_name')
           if raw=='ဿ'and words is None else(raw,words,kind)
           for raw,words,kind in packet]
