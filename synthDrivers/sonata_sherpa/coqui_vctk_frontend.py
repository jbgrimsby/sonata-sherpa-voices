"""Exact Coqui VCTK109 selection;no display-label-to-ID inference."""
import hashlib
import ctypes
from pathlib import Path
import re

IDENTITY='phoonnx-coqui-en-vctk'
REVISION='1047121ad8bf4c6139cee0646f999f92b0310c94'
MODEL_SHA='34a137aa802fe45173aac90fcd8fa1ad0b7cbea9ef7b6826a5ca7057603c88d2'
CONFIG_SHA='a31af57d7c0eb94b3031792db90a4398bc0f0deab89bfc35fba793a7faa35b2e'
SOURCE_MAP_SHA='da4a2ecf091625a5e061e8e87c5e6032cc26f40ea7fa1981085a830a924d2887'
# Verbatim original v0.6.1_models speaker_ids.json mapping. ED's terminal
# newline is original data;display cleanup never changes its numeric ID.
SPEAKER_IDS={
  "ED\n": 0,
  "p225": 1,
  "p226": 2,
  "p227": 3,
  "p228": 4,
  "p229": 5,
  "p230": 6,
  "p231": 7,
  "p232": 8,
  "p233": 9,
  "p234": 10,
  "p236": 11,
  "p237": 12,
  "p238": 13,
  "p239": 14,
  "p240": 15,
  "p241": 16,
  "p243": 17,
  "p244": 18,
  "p245": 19,
  "p246": 20,
  "p247": 21,
  "p248": 22,
  "p249": 23,
  "p250": 24,
  "p251": 25,
  "p252": 26,
  "p253": 27,
  "p254": 28,
  "p255": 29,
  "p256": 30,
  "p257": 31,
  "p258": 32,
  "p259": 33,
  "p260": 34,
  "p261": 35,
  "p262": 36,
  "p263": 37,
  "p264": 38,
  "p265": 39,
  "p266": 40,
  "p267": 41,
  "p268": 42,
  "p269": 43,
  "p270": 44,
  "p271": 45,
  "p272": 46,
  "p273": 47,
  "p274": 48,
  "p275": 49,
  "p276": 50,
  "p277": 51,
  "p278": 52,
  "p279": 53,
  "p280": 54,
  "p281": 55,
  "p282": 56,
  "p283": 57,
  "p284": 58,
  "p285": 59,
  "p286": 60,
  "p287": 61,
  "p288": 62,
  "p292": 63,
  "p293": 64,
  "p294": 65,
  "p295": 66,
  "p297": 67,
  "p298": 68,
  "p299": 69,
  "p300": 70,
  "p301": 71,
  "p302": 72,
  "p303": 73,
  "p304": 74,
  "p305": 75,
  "p306": 76,
  "p307": 77,
  "p308": 78,
  "p310": 79,
  "p311": 80,
  "p312": 81,
  "p313": 82,
  "p314": 83,
  "p316": 84,
  "p317": 85,
  "p318": 86,
  "p323": 87,
  "p326": 88,
  "p329": 89,
  "p330": 90,
  "p333": 91,
  "p334": 92,
  "p335": 93,
  "p336": 94,
  "p339": 95,
  "p340": 96,
  "p341": 97,
  "p343": 98,
  "p345": 99,
  "p347": 100,
  "p351": 101,
  "p360": 102,
  "p361": 103,
  "p362": 104,
  "p363": 105,
  "p364": 106,
  "p374": 107,
  "p376": 108
}


def speakers():
    return {str(number):label.rstrip('\n')for label,number in SPEAKER_IDS.items()}


def validate_offer(item):
    if not(item.get('id')==IDENTITY and item.get('model_revision')==REVISION
            and item.get('speakers')==109 and item.get('phoneme_type')=='espeak'
            and item.get('alphabet')=='ipa'and item.get('lang')=='en-US'
            and item.get('model_sha256')==MODEL_SHA and item.get('model_config_sha256')==CONFIG_SHA):
        raise ValueError('Unqualified VCTK model/speaker map pair')


def configure(voice,profile,root,espeak_data_parent=None):
    if profile.get('catalog_id')!=IDENTITY or profile.get('model_revision')!=REVISION:
        raise ValueError('Unqualified VCTK revision')
    if profile.get('language')!='en_US'or profile.get('speakers')!=speakers()or profile.get('default_speaker')!=0:
        raise ValueError('VCTK installed speaker identity mismatch')
    if profile.get('speaker_map_source_sha256')!=SOURCE_MAP_SHA:
        raise ValueError('VCTK original speaker-map witness mismatch')
    if profile.get('phoneme_type')!='espeak'or profile.get('alphabet')!='ipa'or voice.config.num_speakers!=109:
        raise ValueError('VCTK frontend/speaker count mismatch')
    for field,expected in (('model',MODEL_SHA),('model_config',CONFIG_SHA)):
        with (Path(root)/profile[field]).open('rb')as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
                raise ValueError('VCTK model identity mismatch')
    if espeak_data_parent is None:raise ValueError('VCTK requires the owned native eSpeak data path')
    voice.phonemizer=NativePhonemizer(espeak_data_parent)
    from functools import partial
    from coqui_work_bounds import text_chunks
    return partial(text_chunks,limit=64)


_PUNCTUATION=re.compile(r'(\s*[;:,.!?¡¿—…"«»“”]+\s*)+')
# Facts from exact Coqui0cf3265a phoneme_cleaners/English abbreviation table.
# Number preparation belongs to Sonata,not a second model normalizer.
_ABBREVIATIONS=dict(mrs='misess',mr='mister',dr='doctor',st='saint',co='company',jr='junior',
    maj='major',gen='general',drs='doctors',rev='reverend',lt='lieutenant',hon='honorable',
    sgt='sergeant',capt='captain',esq='esquire',ltd='limited',col='colonel',ft='fort')


def clean(text):
    if any(c.isdecimal()for c in text):raise ValueError('VCTK requires existing Sonata number preparation')
    for short,long in _ABBREVIATIONS.items():text=re.sub(r'\b'+short+r'\.',long,text,flags=re.I)
    text=text.replace(';',',').replace('-',' ').replace(':',',').replace('&',' and ')
    return re.sub(r'\s+',' ',re.sub(r'[\<\>\(\)\[\]\"]+','',text)).strip()


class NativePhonemizer:
    """Original en->en-us/IPA/punctuation contract via existing owned DLL lease.

    Never uses scriptconv's approximate espyak fallback or changes global classes.
    Native mode2 emits compact IPA,the original --ipa=1 after separator removal.
    """
    def __init__(self,parent):
        from espeak_runtime import EspeakClient
        from scriptconv.phonemizers.enums import Alphabet
        parent=Path(parent);self.client=EspeakClient(parent/'espeak.dll',parent)
        self.alphabet=Alphabet.IPA;self.normalizer=None
    def close(self):self.client.close()
    def part(self,text):
        with self.client.operation('en-us')as dll:
            storage=ctypes.create_string_buffer(text.encode('utf8')+b'\0')
            pointer=ctypes.c_void_p(ctypes.addressof(storage));parts=[]
            while pointer.value:
                raw=dll.espeak_TextToPhonemes(ctypes.byref(pointer),1,2)
                if raw:parts.append(raw.decode('utf8'))
            return ''.join(parts).strip()
    def phonemize_string(self,text,lang):
        if lang.replace('_','-').lower()not in ('en','en-us'):raise ValueError('VCTK received an unqualified language')
        text=clean(text);parts=[];offset=0
        for match in _PUNCTUATION.finditer(text):
            if match.start()>offset:parts.append(self.part(text[offset:match.start()]))
            parts.append(match[0]);offset=match.end()
        if offset<len(text):parts.append(self.part(text[offset:]))
        return ''.join(parts)
    def phonemize(self,text,lang):
        phones=self.phonemize_string(text,lang)
        return [list(phones)]if phones else[]
    def phonemize_lazy(self,text,lang):yield from self.phonemize(text,lang)


def synthesis_config(profile,speaker):
    from phoonnx.config import SynthesisConfig
    key=str(profile['default_speaker']if speaker is None else speaker)
    if isinstance(speaker,bool)or key not in speakers():
        raise ValueError('Unknown explicit VCTK speaker ID')
    return SynthesisConfig(speaker_id=int(key))

