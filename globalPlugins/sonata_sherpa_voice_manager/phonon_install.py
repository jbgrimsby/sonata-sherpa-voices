"""Normal, verified Phonon data downloads; no pip, credentials or native code."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

from .model_updates import promote_model_staging


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/phonon_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_phonon_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def install(item,voices,download,progress=lambda percent:None):
    data=contract()
    if item['id']!=data.MODEL_ID:raise ValueError('Unsupported Phonon model')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+item['id'])
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest)) in enumerate(data.ASSETS.items()):
            download(data.BASE+'/'+name,staging/name,digest)
            if (staging/name).stat().st_size!=size:raise ValueError('Unexpected Phonon asset size: '+name)
            progress(int(90*(index+1)/len(data.ASSETS)))
        data.verify(staging)
        notices=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/_phonon'
        shutil.copy2(notices/'LICENSE-APACHE',staging/'LICENSE-APACHE')
        (staging/'voice.json').write_text(json.dumps(data.profile(),indent=2),'utf-8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
