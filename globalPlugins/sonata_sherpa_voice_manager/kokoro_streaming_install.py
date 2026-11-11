"""Pinned public streaming Kokoro installation with ordinary completion/rollback."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from .model_updates import promote_model_staging


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/kokoro_streaming_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_kokoro_stream_contract',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def install(item,voices,download,progress=lambda percent:None):
    data=contract()
    if item['id']!=data.MODEL_ID:raise ValueError('Unsupported streaming Kokoro identity')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+data.MODEL_ID)
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest,url)) in enumerate(data.ASSETS.items()):
            download(url,staging/name,digest)
            if (staging/name).stat().st_size!=size:raise ValueError('Unexpected Kokoro asset size: '+name)
            progress(int(90*(index+1)/len(data.ASSETS)))
        data.verify(staging)
        (staging/'NOTICE.txt').write_text(data.TERMS+'\nSources:\n'+data.BASE+'\n'+data.VOICES_BASE+'\n','utf8')
        (staging/'voice.json').write_text(json.dumps(data.profile(),ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
