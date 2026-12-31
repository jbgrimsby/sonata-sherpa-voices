"""Pinned Tiny-only data install,normal completion/atomic rollback."""
import importlib.util,json
from pathlib import Path
import shutil,tempfile
from .model_updates import promote_model_staging


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/kale_tiny_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_kale_tiny_install_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def install(item,voices,download,progress=lambda percent:None):
    data=contract()
    if item.get('id')!=data.MODEL_ID or item.get('model_revision')!=data.MODEL_REVISION:
        raise ValueError('Unknown Kale Tiny model/revision')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+data.MODEL_ID)
    stage=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest,url)) in enumerate(data.ASSETS.items()):
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True);download(url,path,digest)
            if path.stat().st_size!=size:raise ValueError('Unexpected Tiny asset size: '+name)
            progress(int(90*(index+1)/len(data.ASSETS)))
        data.verify(stage)
        for variant in data.VARIANTS:
            (stage/('voice-'+variant+'.json')).write_text(json.dumps(data.profile(variant),ensure_ascii=False,indent=2),'utf8')
        primary=data.profile();primary.update(primary_variant='us',variants={v:{'config':'voice-'+v+'.json'} for v in data.VARIANTS})
        (stage/'voice.json').write_text(json.dumps(primary,ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(stage,destination);progress(100);return destination
    finally:
        if stage.exists():shutil.rmtree(stage)
