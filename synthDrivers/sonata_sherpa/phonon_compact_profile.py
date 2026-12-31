"""Pure exact compact Phonon contract; no runtime import or acquisition."""
import hashlib
import json
from pathlib import Path

REVISION='36894c6cb669fb9ee6cd6c733a019f0263dd7962'
MODEL_ID='phonon-4p5m-english-q8'
MODEL_REVISION='phonon-4p5m-36894c6-q8-v1'
_DATA=json.loads((Path(__file__).resolve().parents[2]/'resources/phonon-compact.json').read_text('utf-8'))
assert _DATA['revision']==REVISION
ASSETS={a['path']:(a['size'],a['sha256']) for a in _DATA['files']}
SPEAKERS=['Tilly','Reuben','Sterling','Russell','Toby','Harper','Marlowe','Brooklyn','Freya']
VOICE_IDS=['4rdlkbxRv4m3UQTW.ba7a5a45@300','CF0NgaMwHMMrHZn0.ba7a5a45@300',
 '6MFfc37kq0sBjBjy.ba7a5a45@300','_6Aslh2DxfmnRLmP.ba7a5a45@300',
 'dME3IWyZBvmh1n1q.ba7a5a45@300','4SZHfMpw-p46Ywgs.ba7a5a45@300',
 'Bla6SbVMczYnOhfK.ba7a5a45@300','D6COLz20Hw7uh3UK.ba7a5a45@300','GgfEkEJtxZR7gnpy.ba7a5a45@300']

def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Phonon',engine='phoonnx',
        pipeline='phonon_compact_native',name='Phonon 4.5M English',language='en_US',display_language='English',
        quality='4.5M Q8 native streaming; nine built-in voices',sample_rate=24000,model='model.q8.gguf',
        speakers={str(i):s for i,s in enumerate(SPEAKERS)},default_speaker=0,
        native_voice_ids={str(i):s for i,s in enumerate(VOICE_IDS)},model_revision=MODEL_REVISION,
        components={'phonon_compact_native':1},
        license='CC BY-NC 4.0 model, tokenizer and built-in voices (noncommercial); MIT OR Apache-2.0 runtime',
        source='Gradium Phonon; Pocket TTS and Mimi by Kyutai; Sonata native adapter')

def catalog_entry(bundle):
    data=profile()
    data.update(bundle,engine='Phonon',language='English',lang='en-us',speakers=9,speaker_names=list(SPEAKERS),
        phonon_compact_hosted=True,url='https://huggingface.co/gradium/phonon-4.5m-en-9voices',
        required_components={'phonon_compact_native':1},required_files={n:s for n,(s,_) in ASSETS.items()})
    data['quality']+='; Tilly default. Noncommercial use only; Gradium attribution retained. Synthetic voices; no impersonation. Ordinary isolated I/i can be weak; existing English spelling uses eye. Jim auditioned Tilly only; remaining presets have delivery checks, not listening approval.'
    return data

def verify(root):
    root=Path(root).resolve()
    for name,(size,expected) in ASSETS.items():
        target=root/name
        if target.is_symlink() or not target.is_file() or target.stat().st_size!=size:
            raise ValueError('Missing or invalid compact Phonon asset: '+name)
        with target.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
                raise ValueError('Compact Phonon checksum mismatch: '+name)

def validate_config(config):
    expected=profile()
    for key in ('id','catalog_id','engine','pipeline','model','sample_rate','native_voice_ids','speakers','default_speaker','model_revision','components','language'):
        if config.get(key)!=expected[key]:raise ValueError('Compact Phonon profile mismatch: '+key)

