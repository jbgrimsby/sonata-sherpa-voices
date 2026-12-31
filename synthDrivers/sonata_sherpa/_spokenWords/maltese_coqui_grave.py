"""Native school description for actual received Maltese grave spelling mark.

The primary school page labels the written accent aċċent grafiku;DMS200:2009
identifies Maltese's written accent as grave. Not an acute/backtick rule or a
reconstruction of an original vowel/digraph from separately indexed children.
"""
from .maltese_coqui_accents import selected


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return[(raw,'aċċent grafiku','bundled_maltese_coqui_explicit_grave_description')
           if raw=='\u0300'and words is None else(raw,words,kind)
           for raw,words,kind in packet]
