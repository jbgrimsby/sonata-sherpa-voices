"""Atomic, pinned model-only installs; no hosting, wheels or model code download."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from .provider_contracts import load
_contract=load('sonata_compact_tts')
PARADEE_ID,JUNCO_ID,PARADEE_BASE,JUNCO_BASE=(_contract.PARADEE_ID,_contract.JUNCO_ID,_contract.PARADEE_BASE,_contract.JUNCO_BASE)
PARADEE_ASSETS,JUNCO_ASSETS,PARADEE_NAMES,PARADEE_LANGUAGES=(_contract.PARADEE_ASSETS,_contract.JUNCO_ASSETS,_contract.PARADEE_NAMES,_contract.PARADEE_LANGUAGES)
paradee_profile,junco_profile=_contract.paradee_profile,_contract.junco_profile
from .model_updates import promote_model_staging


def install(item,voices,download,progress=lambda percent:None):
    if item['id'] not in (PARADEE_ID,JUNCO_ID):raise ValueError('Unknown compact model')
    paradee=item['id']==PARADEE_ID
    base,assets=(PARADEE_BASE,PARADEE_ASSETS) if paradee else (JUNCO_BASE,JUNCO_ASSETS)
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+item['id'])
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(remote,size,digest)) in enumerate(assets.items()):
            target=staging/name
            download(base+'/'+remote,target,digest)
            if target.stat().st_size!=size:
                raise ValueError('Unexpected compact-model size: '+name)
            with target.open('rb') as source:
                if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                    raise ValueError('Compact-model checksum failed: '+name)
            progress(int(85*(index+1)/len(assets)))
        if paradee:
            config=json.loads((staging/'config.json').read_text('utf8'))
            if config.get('version')!='1.3' or config.get('voices')!=PARADEE_NAMES or not config.get('vocab'):
                raise ValueError('Paradee language/speaker contract mismatch')
            (staging/'tokens.txt').write_text(''.join(f'{ch} {token}\n' for ch,token in config['vocab'].items()),'utf8')
            for language in PARADEE_LANGUAGES:
                (staging/('voice-'+language+'.json')).write_text(json.dumps(paradee_profile(language),ensure_ascii=False,indent=2),'utf8')
            profile=paradee_profile('en')
            # Keep the historical English model ID/key as the default profile.
            profile['id']=PARADEE_ID
            profile['primary_variant']='en'
            profile['variants']={lang:dict(config='voice-'+lang+'.json') for lang in PARADEE_LANGUAGES}
            profile['components']={'paradee_languages':'1.3-v1'}
        else:
            meta=json.loads((staging/'junco.json').read_text('utf8'))
            if (meta.get('name')!='junco' or meta.get('sample_rate')!=24000 or meta.get('tags')
                    or meta.get('files')!={'encoder':'encoder.onnx','decoder':'decoder-int8.onnx','vocoder':'vocoder.onnx'}):
                raise ValueError('Junco configuration contract mismatch')
            profile=junco_profile()
        profile.update(license=item.get('license',''),source=item.get('source',''))
        (staging/'voice.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
