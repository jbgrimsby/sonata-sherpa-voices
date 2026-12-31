"""Exact public Kale Nano model/voice contract; no inference imports."""
import hashlib
import json
from pathlib import Path

MODEL_ID='kale-tts-1-nano-en-int8'
REVISION='5421c973389b50a0100f91070157a3879e7a3889'
MODEL_REVISION='kale-nano-'+REVISION[:8]+'-sonata1'
BASE='https://huggingface.co/KaleComputer/kale-tts-1-nano/resolve/'+REVISION
_DATA=json.loads((Path(__file__).resolve().parents[2]/'resources/kale-nano.json').read_text('utf-8'))
if _DATA['revision']!=REVISION:raise ValueError('Kale asset revision mismatch')
ASSETS={n:(v['size'],v['sha256'],BASE+'/'+n) for n,v in _DATA['assets'].items()}
NAMES=['Kenzie','Simone','Amy','Frankie','Darlene','Owen','Toby','Jack','Earl','Magnus']
NATIVE_IDS=['s057b','f06','d03','w165','w602','m3','t071','d13','x328','h013f']
VARIANTS={'us':('en_US',[0,1,3,4,5,6,8,9]),'gb':('en_GB',[2,7])}
TERMS=('Kale Nano by KaleComputer; model and supplied frontend Apache-2.0. '
       'Ten fixed synthetic English voices generated from Maya-1 training audio, '
       'not recordings of real speakers and not voice cloning. Preserve attribution, '
       'licences and change notices; do not impersonate people or present generated '
       'audio as human recordings. Kokoro teacher Apache-2.0; CMUdict BSD-style, '
       'Britfone MIT, dizione/homograph tables Apache-2.0; see downloaded '
       'THIRD_PARTY_NOTICES.md and LICENSE. Embedded QuickJS-NG is MIT. '
       'Preset sound and clarity can vary; a listening check of one preset '
       'does not certify every preset. No endorsement or warranty.')

def profile(variant='us'):
    if variant not in VARIANTS:raise ValueError('Unknown Kale language variant')
    language,ids=VARIANTS[variant]
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Kale',name='Kale Nano',
        engine='phoonnx',pipeline='kale_nano_onnx',model='kale-tts-1-nano.onnx',
        model_revision=MODEL_REVISION,language=language,languages=[language],
        display_language='English (United States)' if variant=='us' else 'English (United Kingdom)',
        quality='Nano INT8 fixed synthetic voices',sample_rate=24000,kale_variant=variant,
        speakers={str(i):NAMES[i] for i in ids},native_voice_ids={str(i):NATIVE_IDS[i] for i in ids},
        default_speaker=ids[0],components={'kale_nano':1},license=TERMS,source='KaleComputer; based on Maya')

def catalog_entry():
    data=profile()
    data.update(engine='Kale',language='English (United States and United Kingdom)',lang='en-us',
        languages=['en_US','en_GB'],speakers=10,speaker_names=NAMES[:],kale_native=True,
        url='https://huggingface.co/KaleComputer/kale-tts-1-nano',
        required_components={'kale_nano':1},
        required_files={**{n:s for n,(s,_,_) in ASSETS.items()},'voice-us.json':0,'voice-gb.json':0},
        download_size=sum(s for s,_,_ in ASSETS.values()))
    return data

def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        p=(root/name).resolve()
        if not p.is_relative_to(root) or not p.is_file() or p.stat().st_size!=size:
            raise ValueError('Missing/invalid Kale asset: '+name)
        with p.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                raise ValueError('Kale checksum mismatch: '+name)
