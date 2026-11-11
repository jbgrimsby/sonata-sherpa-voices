"""Verified official Noa data install; no changes to existing Hebrew voices."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

from .model_updates import promote_model_staging


def contract():
    path = Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/noa_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_noa_contract', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install(item, voices, download, progress=lambda percent: None):
    data = contract()
    if item['id'] != data.MODEL_ID:
        raise ValueError('Unsupported Noa model')
    voices = Path(voices)
    voices.mkdir(parents=True, exist_ok=True)
    destination = voices/('catalog-'+item['id'])
    staging = Path(tempfile.mkdtemp(prefix=destination.name+'-', suffix='-installing', dir=voices))
    try:
        for index, (name, (size, digest, url)) in enumerate(data.ASSETS.items()):
            download(url, staging/name, digest)
            if (staging/name).stat().st_size != size:
                raise ValueError('Unexpected Noa asset size: '+name)
            progress(int(90*(index+1)/len(data.ASSETS)))
        data.verify(staging)
        notices = Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/_piper_renikud'
        for name in ('LICENSE', 'NOTICE.txt'):
            shutil.copy2(notices/name, staging/name)
        (staging/'voice.json').write_text(json.dumps(data.profile(), indent=2), 'utf-8')
        promote_model_staging(staging, destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
