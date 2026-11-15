"""Pinned public Leokani download through existing completion and rollback."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from .model_updates import promote_model_staging


def contract():
    path = Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/leokani_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_leokani_contract', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install(item, voices, download, progress=lambda percent:None):
    data = contract()
    model_id = item['id']
    selected = data.contract(model_id)
    voices = Path(voices)
    voices.mkdir(parents=True, exist_ok=True)
    destination = voices/('catalog-'+model_id)
    staging = Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest,url)) in enumerate(selected['assets'].items()):
            download(url,staging/name,digest)
            if (staging/name).stat().st_size != size:
                raise ValueError('Unexpected Leokani asset size: '+name)
            progress(int(90*(index+1)/len(selected['assets'])))
        data.verify(staging, model_id)
        (staging/'voice.json').write_text(json.dumps(data.profile(model_id),ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
