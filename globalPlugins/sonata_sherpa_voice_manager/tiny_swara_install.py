"""TinySwara exact loose files via normal atomic Voice Manager installation."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from .model_updates import promote_model_staging

def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/tiny_swara_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_tiny_swara_install',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def install(item,voices,download,progress=lambda value:None):
    data=contract()
    if item.get('id')!=data.MODEL_ID or item.get('model_revision')!=data.MODEL_REVISION:
        raise ValueError('Unknown TinySwara model/revision')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+data.MODEL_ID)
    stage=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for i,(name,(size,digest)) in enumerate(data.ASSETS.items()):
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
            download(data.BASE+name,path,digest)
            if path.stat().st_size!=size:raise ValueError('Unexpected TinySwara size: '+name)
            progress(int(90*(i+1)/len(data.ASSETS)))
        data.verify(stage)
        (stage/'voice.json').write_text(json.dumps(data.profile(),ensure_ascii=False,indent=2),'utf8')
        (stage/'SONATA-SOURCE-NOTICES.txt').write_text(data.TERMS+'\n','utf8')
        promote_model_staging(stage,destination);progress(100);return destination
    finally:
        if stage.exists():shutil.rmtree(stage)
