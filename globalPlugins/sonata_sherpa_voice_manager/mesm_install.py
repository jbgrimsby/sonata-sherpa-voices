"""Normal pinned model-only install, keeping publisher notices and identity."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .provider_contracts import load
mesm=load('sonata_mesm_tts')
from .model_updates import promote_model_staging


def install(item,voices,download,progress=lambda value:None):
    key=mesm.key(item.get('id'))
    if item.get('model_revision')!=mesm.REVISION:raise ValueError('Unknown Mesm revision')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    dest=voices/('catalog-'+item['id'])
    staging=Path(tempfile.mkdtemp(prefix=dest.name+'-',suffix='-installing',dir=voices))
    try:
        assets=mesm.assets(key)
        for i,(name,row)in enumerate(assets.items()):
            p=staging/name;download(row['url'],p,row['sha256'])
            if p.stat().st_size!=row['bytes']:raise ValueError('Mesm asset size mismatch: '+name)
            with p.open('rb')as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            if digest!=row['sha256']:raise ValueError('Mesm asset checksum mismatch: '+name)
            progress(int(85*(i+1)/len(assets)))
        config=json.loads((staging/'config.json').read_text('utf8'))
        tokenizer=json.loads((staging/'tokenizer.json').read_text('utf8'))
        voices_meta=json.loads((staging/'voices.json').read_text('utf8'))
        if (config.get('model_type')!='mesm-tts' or config.get('sample_rate')!=24000
                or config.get('max_input_ids')!=512 or not config.get('vocab')
                or tokenizer['model']['vocab']!=dict(config['vocab'],**{'$':0})
                or voices_meta.get('sample_rate')!=24000):
            raise ValueError('Mesm tokenizer/audio contract mismatch')
        (staging/'tokens.txt').write_text(''.join(f'{ch} {value}\n'for ch,value in config['vocab'].items()),'utf8')
        profile=mesm.profile(key);profile.update(source=item['source'],components={'mesm_native':1})
        (staging/'voice.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(staging,dest);progress(100)
        return dest
    finally:
        if staging.exists():shutil.rmtree(staging)
