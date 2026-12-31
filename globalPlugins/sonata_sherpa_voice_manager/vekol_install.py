"""Exact Sorani JSON-direct install;shared raw Piper validation is unchanged."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from .model_updates import promote_model_staging


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/vekol_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_vekol_install_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def install(item,voices,download,progress=lambda value:None):
    data=contract()
    if item.get('id')!=data.MODEL_ID or item.get('model_revision')!=data.MODEL_REVISION:
        raise ValueError('Unknown Vekol model/revision')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+data.MODEL_ID)
    stage=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest,url)) in enumerate(data.ASSETS.items()):
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
            download(url,path,digest)
            if path.stat().st_size!=size:raise ValueError('Unexpected Vekol size: '+name)
            progress(int(90*(index+1)/len(data.ASSETS)))
        data.verify(stage)
        # Preserve exact LF map and num_speakers=2 in the authenticated source
        # config. Only the independently validated installed profile exposes0.
        (stage/'voice.json').write_text(json.dumps(data.profile(),ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(stage,destination);progress(100)
        return destination
    finally:
        if stage.exists():shutil.rmtree(stage)
