"""Pinned Linnet 0.4 model contracts; no model loads or private voice lookup."""
import hashlib
import json
from pathlib import Path

DATA=json.loads((Path(__file__).resolve().parents[1]/'resources/linnet-models.json').read_text('utf8'))
REVISION=DATA['source']
PREFIX='linnet-04-'


def key(identity):
    language=str(identity or '').removeprefix(PREFIX)
    if identity!=PREFIX+language or language not in DATA['models']:
        raise ValueError('Unknown Linnet model identity')
    return language


def profile(language):
    if language not in DATA['models']:raise ValueError('Unknown Linnet language')
    banks=sorted(name for name in DATA['models'][language]if name.startswith('voices/'))
    return dict(id=PREFIX+language,catalog_id=PREFIX+language,catalog_engine='Linnet',
        name='Linnet '+{'en':'English','de':'German'}[language],engine='phoonnx',pipeline='linnet_native',
        language='en_US'if language=='en'else'de_DE',languages=['en_US']if language=='en'else['de_DE'],
        display_language={'en':'English','de':'German'}[language],quality='35M FP16',
        model='linnet-'+language+'-35m.fp16.safetensors',sample_rate=24000,
        speakers={str(i):Path(name).stem.removeprefix('linnet-'+language+'-').upper()for i,name in enumerate(banks)},
        speaker_files={str(i):name for i,name in enumerate(banks)},default_speaker=0,
        linnet_language=language,linnet_revision=REVISION,model_revision=REVISION+'+'+('weights-v2'if language=='en'else'weights-de-v1'),
        components={'linnet_native':1},license='Apache-2.0')


def validate(config):
    language=key(config.get('catalog_id'));expected=profile(language)
    for name,value in expected.items():
        if config.get(name)!=value:raise ValueError('Linnet contract mismatch: '+name)
    return language


def verify(root,language):
    root=Path(root).resolve()
    for name,row in DATA['models'][language].items():
        path=root/name
        if path.is_symlink()or not path.resolve().is_relative_to(root)or path.stat().st_size!=row['bytes']:
            raise ValueError('Linnet asset size/path mismatch: '+name)
        with path.open('rb')as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        if digest!=row['sha256']:raise ValueError('Linnet asset checksum mismatch: '+name)


def offers():
    result=[]
    for language,assets in DATA['models'].items():
        p=profile(language)
        result.append(dict(id=p['id'],name=p['name'],engine='Linnet',language=p['display_language'],
            languages=p['languages'],lang=p['language'].replace('_','-'),quality=p['quality'],
            speakers=len(p['speakers']),speaker_names=list(p['speakers'].values()),voice_cloning=False,
            linnet_native=True,model_revision=p['model_revision'],required_components=p['components'],
            required_files={**{n:r['bytes']for n,r in assets.items()},'voice.json':0},
            url='https://github.com/VoxRT/LinnetTTS/releases/tag/v0.4.0',license='Apache-2.0',
            source='VoxRT / Wiseport Ltd.; publisher-designed voices. Retained model card credits original training corpora and their terms.',
            notes='Separate English/German trained models; fixed designed speakers, no local voice encoder or cloning. Native CPU runtime; Sonata owns text preparation.'))
    return result
