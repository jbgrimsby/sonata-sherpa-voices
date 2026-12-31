"""Finite source-backed received-unit descriptions on the exact Htet route.

Seven category+vowel labels derive from MLC2005 grammar's transcription tables;
SIL corroborates exactဥ/ဩ. Genitive is a technical collation-name description;
virama uses SIL's explicit stacking-key description,not a conventional-name
claim. MOI's MLC excerpt distinguishes tall/round AA. Ordinary text untouched.
"""
from .burmese_htet_marks import selected

NAMES={'ဣ':'သရအက္ခရာ အိ','ဤ':'သရအက္ခရာ အီ','ဥ':'သရအက္ခရာ အု',
       'ဦ':'သရအက္ခရာ အူ','ဧ':'သရအက္ခရာ အေ','ဩ':'သရအက္ခရာ အော',
       'ဪ':'သရအက္ခရာ အော်','၏':'အက္ခရာ အိ','္':'အဆင့်ခလုတ်',
       'ါ':'မောက်ချ','ာ':'ဝိုက်ချ'}


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return[(raw,NAMES[raw],'bundled_burmese_htet_explicit_remaining_name')
           if words is None and raw in NAMES else(raw,words,kind)
           for raw,words,kind in packet]
