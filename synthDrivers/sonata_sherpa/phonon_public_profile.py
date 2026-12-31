"""Pinned finite public-bank profiles,no encoder/cloud/custom-bank support."""
import hashlib
import json
from pathlib import Path
import stat

DATA=json.loads((Path(__file__).resolve().parents[2]/'resources/phonon-public-models.json').read_text('utf8'))
KEYS=tuple(DATA['models'])


def model(key):
    if key not in KEYS:raise ValueError('Unsupported public Phonon model')
    return DATA['models'][key]


def assets(key):
    m=model(key)
    result={**m['assets'],**m['notices']}
    result.update({'voices/bank-'+r['sha256']+'.safetensors':{'size':r['size'],'sha256':r['sha256']} for r in DATA['banks']})
    return result


def profile(key):
    m=model(key)
    return dict(id=m['id'],catalog_id=m['id'],catalog_engine='Phonon',engine='phoonnx',
        pipeline='phonon_public_native',name=m['name'],language='en_US',display_language='English (US and UK)',
        quality='Q8 native streaming;30 public voices;no cloning',sample_rate=24000,model='model.q8.gguf',
        speakers={str(i):r['name'] for i,r in enumerate(DATA['banks'])},default_speaker=m['default_speaker'],
        native_voice_ids={str(i):'bank-'+r['sha256'] for i,r in enumerate(DATA['banks'])},
        model_revision=m['model_revision'],public_phonon_key=key,components={'phonon_public_native':1},
        license='CC BY-NC4.0 model/tokenizer (noncommercial);Apache2.0 public banks;MIT OR Apache2.0 runtime',
        source='Gradium Phonon;Pocket TTS and Mimi by Kyutai;Sonata finite public-bank adapter')


def validate_config(config):
    key=config.get('public_phonon_key');expected=profile(key)
    for name,value in expected.items():
        if config.get(name)!=value:raise ValueError('Public Phonon profile mismatch:'+name)
    return key


def verify(root,key):
    root=Path(root).resolve()
    expected=assets(key)
    for name,entry in expected.items():
        p=root/name
        info=p.lstat()
        if (not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400
                or info.st_size!=entry['size']):raise ValueError('Invalid public Phonon asset:'+name)
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=entry['sha256']:raise ValueError('Public Phonon checksum mismatch:'+name)
    voices=root/'voices'
    if voices.is_symlink() or getattr(voices.lstat(),'st_file_attributes',0)&0x400:raise ValueError('Linked voice directory refused')
    if {p.name for p in voices.iterdir()}!={n.split('/',1)[1] for n in expected if n.startswith('voices/')}:
        raise ValueError('Only the30exact public banks are supported')
    if (root/'embeddings').exists():raise ValueError('Additional/custom Phonon banks are not supported')


def catalog_entry(key,bundle=None):
    m=model(key);bundle=bundle or m['hosted_bundle']
    # Never expose a dead/unpublished download or a machine-specific cache path.
    if bundle is None:return None
    result=profile(key)
    result.update(engine='Phonon',language='English (US and UK)',lang='en-us',speakers=30,
        speaker_names=list(result['speakers'].values()),phonon_public_hosted=True,
        url='https://huggingface.co/'+m['repository'],model_archive=dict(bundle),
        required_components={'phonon_public_native':1},required_files={n:a['size'] for n,a in assets(key).items()},
        files=[dict(path=n,**a) for n,a in assets(key).items()])
    return result
