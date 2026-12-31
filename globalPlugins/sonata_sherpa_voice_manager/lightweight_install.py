"""Atomic pinned model/frontend downloads; never pip or an upstream installer."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from .provider_contracts import load
_contract=load('sonata_lightweight_tts')
DATA,profile=_contract.DATA,_contract.profile
from .model_updates import promote_model_staging

def install(item,voices,download,progress=lambda percent:None):
    identity=item.get('id')
    if not item.get('lightweight_native') or identity not in DATA:raise ValueError('Unknown lightweight model')
    spec=DATA[identity];voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+identity)
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,asset) in enumerate(spec['files'].items()):
            target=staging/name;target.parent.mkdir(parents=True,exist_ok=True)
            download(asset['url'],target,asset['sha256'])
            with target.open('rb') as source:
                if target.stat().st_size!=asset['size'] or hashlib.file_digest(source,'sha256').hexdigest()!=asset['sha256']:
                    raise ValueError('Lightweight upstream verification failed: '+name)
            progress(int(85*(index+1)/len(spec['files'])))
        language=next(iter(spec['languages']));config=profile(identity,language);config['id']=identity
        if len(spec['languages'])>1:
            config['primary_variant']=language;config['variants']={lang:dict(config='voice-'+lang+'.json') for lang in spec['languages']}
            for lang in spec['languages']:
                (staging/('voice-'+lang+'.json')).write_text(json.dumps(profile(identity,lang),ensure_ascii=False,indent=2),'utf8')
        (staging/'voice.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),'utf8')
        (staging/'SONATA-SOURCE-NOTICES.txt').write_text(spec['source']+'\n\n'+spec['license']+'\n','utf8')
        promote_model_staging(staging,destination);progress(100);return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
