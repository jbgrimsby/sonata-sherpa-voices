"""Verified original Kitten2 files; no pip, Torch or acoustic weights bundled."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading

from .provider_contracts import load
_contract=load('sonata_kitten2')
ROOT,assets,profile,store_id=_contract.ROOT,_contract.assets,_contract.profile,_contract.store_id
from .model_updates import promote_model_staging
from .piper_assets import install_frontend

_LOCK=threading.RLock()


def valid(path,spec):
    if not path.is_file() or path.stat().st_size!=spec['size']:return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()==spec['sha256']


def install(item,voices,models,shared,download,progress=lambda percent:None):
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+item['id'])
    model_root=Path(models)/store_id(item['id'])
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        with _LOCK:
            model_root.mkdir(parents=True,exist_ok=True)
            wanted=assets(item['id'])
            for index,(name,spec) in enumerate(wanted.items()):
                target=model_root/name
                target.parent.mkdir(parents=True,exist_ok=True)
                if not valid(target,spec):
                    download(spec['url'],target,spec['sha256'])
                if not valid(target,spec):raise ValueError('Kitten2 download verification failed: '+name)
                progress(10+int(75*(index+1)/len(wanted)))
        config=profile(item,os.path.relpath(model_root,destination))
        if config['kitten2_language']=='ja':
            frontend,checksum=install_frontend(ROOT,shared,'kitten_japanese',download)
            config.update(frontend_dir=os.path.relpath(frontend,destination),frontend_manifest_sha256=checksum)
        (staging/'voice.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),'utf-8')
        # Keep user-facing model terms with the model, not just the catalog.
        shutil.copy2(model_root/'README.md',staging/'MODEL_CARD.md')
        if config['kitten2_language']=='en':
            shutil.copy2(ROOT/'libs/sonata_licenses/cmudict-BSD.txt',staging/'CMUDICT-LICENSE.txt')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
