"""Finite received signs named in Mesher printed18/20,not ordinary syllables.

The source explicitly labels short/tall AA with the same name. Preserve their
distinct raw units;do not infer virama,independent vowels or an original parent.
"""
from .burmese_htet_marks import selected

NAMES={'ါ':'ရေးချ','ာ':'ရေးချ','ိ':'လုံးကြီးတင်','ီ':'လုံးကြီးတင်ဆန်ခတ်',
       'ု':'တစ်ချောင်းငင်','ူ':'နှစ်ချောင်းငင်','ေ':'သဝေထိုး','ဲ':'နောက်ပစ်',
       'ံ':'သေးသေးတင်','့':'အောက်မြစ်','း':'ဝစ္စနှစ်လုံးပေါက်'}


def repair(packet,text,language,metadata):
    if not selected(metadata,language):return packet
    return[(raw,NAMES[raw],'bundled_burmese_htet_explicit_vowel_tone_name')
           if words is None and raw in NAMES else(raw,words,kind)
           for raw,words,kind in packet]
