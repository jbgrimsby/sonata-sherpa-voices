"""Exact separate Kale Tiny graph/data contract;Nano is never repinned."""
import hashlib,json
from pathlib import Path

MODEL_ID='kale-tts-1-tiny-en-int8'
REVISION='ceb608294c99428dafb093b4a12613415b215720'
MODEL_REVISION='kale-tiny-'+REVISION[:8]+'-sonata1'
BASE='https://huggingface.co/KaleComputer/kale-tts-1-tiny/resolve/'+REVISION
_DATA=json.loads((Path(__file__).resolve().parents[2]/'resources/kale-tiny.json').read_text('utf8'))
if _DATA['revision']!=REVISION:raise ValueError('Kale Tiny asset revision mismatch')
ASSETS={name:(row['size'],row['sha256'],BASE+'/'+name) for name,row in _DATA['assets'].items()}
NAMES=['Kenzie','Simone','Amy','Frankie','Darlene','Owen','Toby','Jack','Earl','Magnus']
NATIVE_IDS=['s057b','f06','d03','w165','w602','m3','t071','d13','x328','h013f']
VARIANTS={'us':('en_US',[0,1,3,4,5,6,8,9]),'gb':('en_GB',[2,7])}
TERMS=('Kale Tiny by KaleComputer;model and supplied frontend Apache-2.0. '
       'Ten fixed synthetic English voices designed with Maya-1 training audio, '
       'not people or voice cloning. Preserve licences,attribution and change '
       'notices. Dataset CC BY4.0;Ettin MIT,CMUdict BSD-style,Britfone MIT, '
       'dizione Apache-2.0;see LICENSE and THIRD_PARTY_NOTICES.md. '
       'Bundled QuickJS-NG MIT. This is a separate Tiny model with Ettin text '
       'conditioning,not a Nano update. It was slower than Nano on the test '
       'host;speed alone is not a quality judgment. No all-speaker listening, '
       'naturalness or live NVDA acceptance implied. First PCM is not '
       'necessarily first heard speech. No endorsement or warranty.')


def profile(variant='us'):
    if variant not in VARIANTS:raise ValueError('Unknown Kale Tiny language variant')
    language,ids=VARIANTS[variant]
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Kale',name='Kale Tiny',
        engine='phoonnx',pipeline='kale_tiny_onnx',model='kale-tts-1-tiny.onnx',
        model_revision=MODEL_REVISION,language=language,languages=[language],
        display_language='English (United States)' if variant=='us' else 'English (United Kingdom)',
        quality='Tiny CPU with Ettin',sample_rate=24000,kale_variant=variant,
        speakers={str(i):NAMES[i] for i in ids},native_voice_ids={str(i):NATIVE_IDS[i] for i in ids},
        default_speaker=ids[0],components={'kale_tiny':1},license=TERMS,source='KaleComputer;synthetic Maya-1 voices')


def catalog_entry():
    data=profile()
    data.update(engine='Kale',language='English (United States and United Kingdom)',lang='en-us',
        languages=['en_US','en_GB'],speakers=10,speaker_names=NAMES[:],kale_tiny_native=True,
        url='https://huggingface.co/KaleComputer/kale-tts-1-tiny',required_components={'kale_tiny':1},
        required_files={**{name:size for name,(size,_,_) in ASSETS.items()},'voice-us.json':0,'voice-gb.json':0},
        download_size=sum(size for size,_,_ in ASSETS.values()))
    return data


def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing/invalid Kale Tiny asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                raise ValueError('Kale Tiny checksum mismatch: '+name)
