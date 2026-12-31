"""Verified direct-upstream Kitsune installation; atomic promotion and notices."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .provider_contracts import load
_contract=load('sonata_kitsune')
ID,ASSETS,SPEAKERS,profile=_contract.ID,_contract.ASSETS,_contract.SPEAKERS,_contract.profile
from .model_updates import promote_model_staging


def install(item, voices, download, progress=lambda percent: None):
    if item.get('id') != ID or not item.get('kitsune_native'):
        raise ValueError('Unknown Kitsune model')
    voices = Path(voices)
    voices.mkdir(parents=True, exist_ok=True)
    destination = voices/('catalog-' + ID)
    staging = Path(tempfile.mkdtemp(prefix=destination.name+'-', suffix='-installing', dir=voices))
    try:
        for index, (name, (url, size, digest)) in enumerate(ASSETS.items()):
            target = staging/name
            download(url, target, digest)
            with target.open('rb') as source:
                if target.stat().st_size != size or hashlib.file_digest(source, 'sha256').hexdigest() != digest:
                    raise ValueError('Kitsune upstream asset verification failed: ' + name)
            progress(int(85*(index+1)/len(ASSETS)))
        upstream = json.loads((staging/'model_config.json').read_text('utf8'))
        if (upstream.get('data', {}).get('sampling_rate') != 22050 or
                upstream.get('speakers') != {name.lower(): i for i, name in enumerate(SPEAKERS)}):
            raise ValueError('Unexpected Kitsune speaker/sample-rate contract')
        (staging/'voice.json').write_text(json.dumps(profile(item), ensure_ascii=False, indent=2), 'utf8')
        (staging/'SONATA-SOURCE-NOTICES.txt').write_text(item['source']+'\n\n'+item['license']+'\n', 'utf8')
        promote_model_staging(staging, destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
