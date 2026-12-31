"""Pinned loose-file install through the normal recoverable Manager lifecycle."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .provider_contracts import load
linnet=load('sonata_linnet')
from .model_updates import promote_model_staging


def install(item,voices,download,progress=lambda value:None):
    language=linnet.key(item.get('id'));profile=linnet.profile(language)
    if item.get('model_revision')!=profile['model_revision']:raise ValueError('Unknown Linnet revision')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+item['id'])
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        assets=linnet.DATA['models'][language]
        for i,(name,row)in enumerate(assets.items()):
            path=staging/name;path.parent.mkdir(parents=True,exist_ok=True)
            download(row['url'],path,row['sha256'])
            if path.stat().st_size!=row['bytes']:raise ValueError('Linnet download size mismatch: '+name)
            with path.open('rb')as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            if digest!=row['sha256']:raise ValueError('Linnet download checksum mismatch: '+name)
            progress(int(90*(i+1)/len(assets)))
        linnet.verify(staging,language)
        profile.update(source=item['source'])
        (staging/'voice.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2)+'\n','utf8')
        promote_model_staging(staging,destination);progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
