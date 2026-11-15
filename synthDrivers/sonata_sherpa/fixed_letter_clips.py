"""Explicit character-mode native names, never ordinary one-letter words.

Partial qualification is intentional. An unavailable letter retains the existing
fallback; no English label or example word is relabelled as a native sound.
Uses the existing fixed-audio transport and normal helper playback ownership.
"""
from array import array
from functools import lru_cache
import hashlib
import io
import json
from pathlib import Path
import sys
import unicodedata
import wave

ROOT=Path(__file__).resolve().parents[2]/'resources'/'pocket_fixed_letters'
UNITS={'hau':frozenset('aefghlmn stu'.replace(' ','')),
       'yor':frozenset('ahik lmnoprw'.replace(' ',''))}
MAX_UNITS=256


def _units(source,language):
    if not isinstance(source,str) or not 1<=len(source)<=MAX_UNITS:return None
    units=[]
    for unit in unicodedata.normalize('NFC',source):
        lower=unit.lower()
        if len(lower)!=1 or lower not in UNITS.get(language,()):return None
        units.append(lower)
    return tuple(units) if units else None


def request_token(text,metadata,*,character_mode=False):
    if not character_mode or not isinstance(text,str):return None
    if metadata.get('engine')!='pocket_native' or metadata.get('pocket_family')!='africa':return None
    bundle=metadata.get('pocket_bundle')
    if not isinstance(bundle,str) or not bundle.startswith('africa-tts-'):return None
    language=bundle[len('africa-tts-'):];source=text.strip();units=_units(source,language)
    if units is None:return None
    return dict(schema=3,kind='letter_names',language=language,units=list(units),source=source)


def validate_token(token,text,language,african_model):
    if (not african_model or not isinstance(language,str) or language not in UNITS or not isinstance(token,dict)
            or set(token)!={'schema','kind','language','units','source'}
            or type(token['schema']) is not int or token['schema']!=3
            or token['kind']!='letter_names' or token['language']!=language
            or not isinstance(text,str) or not isinstance(token['source'],str)
            or text.strip()!=token['source'] or type(token['units']) is not list
            or _units(token['source'],language) is None
            or token['units']!=list(_units(token['source'],language))):
        raise ValueError('Invalid native fixed-letter request')
    return tuple(token['units'])


@lru_cache(maxsize=2)
def _manifest(language):
    if language not in UNITS:raise ValueError('Unqualified letter language')
    with (ROOT/language/'manifest.json').open('rb') as stream:raw=stream.read(16385)
    if len(raw)>16384:raise ValueError('Native letter manifest exceeds its bound')
    data=json.loads(raw)
    if (data.get('schema')!=1 or data.get('selector')!='africa-tts-'+language
            or data.get('sample_rate')!=24000 or set(data.get('letters',{}))!=UNITS[language]):
        raise ValueError('Native letter manifest does not match qualified units')
    return data['letters']


@lru_cache(maxsize=32)
def load_pcm(language,unit):
    if language not in UNITS or unit not in UNITS[language]:raise ValueError('Unqualified native letter')
    try:
        entry=_manifest(language)[unit];size=entry['bytes']
        if type(size) is not int or not 44<size<192000:raise ValueError('Native letter audio exceeds its bound')
        # The fixed allowlist, not IPC, owns every filename.
        with (ROOT/language/(unit+'.wav')).open('rb') as stream:raw=stream.read(size+1)
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('Native letter integrity check failed')
        with wave.open(io.BytesIO(raw),'rb') as source:
            if (source.getnchannels(),source.getsampwidth(),source.getframerate(),source.getcomptype())!=(2,2,24000,'NONE'):
                raise ValueError('Unexpected native letter format')
            if not 2400<=source.getnframes()<=48000:raise ValueError('Unexpected native letter duration')
            samples=array('h',source.readframes(source.getnframes()))
        if sys.byteorder!='little':samples.byteswap()
        mono=samples[::2]
        if mono!=samples[1::2] or not any(mono):raise ValueError('Native letter channels must be equal and nonempty')
        if sys.byteorder!='little':mono.byteswap()
        return mono.tobytes(),entry['sha256']
    except (OSError,ValueError,KeyError,TypeError,wave.Error) as error:
        raise ValueError('Verified native letter audio is unavailable; reinstall the add-on') from error
