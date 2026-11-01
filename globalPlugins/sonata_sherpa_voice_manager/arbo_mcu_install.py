"""Pinned original bundle -> existing sanoTTS pack, normal staged completion."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
from .model_updates import promote_model_staging


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/arbo_mcu_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_arbo_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def install(item,voices,download,progress=lambda percent:None):
    data=contract();identity=item['id']
    if identity not in data.LOCALES:raise ValueError('Unsupported Arbo catalog identity')
    voices=Path(voices);voices.mkdir(parents=True,exist_ok=True)
    destination=voices/('catalog-'+identity)
    staging=Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for i,(name,(size,digest,url)) in enumerate(data.ASSETS.items()):
            download(url,staging/name,digest)
            if (staging/name).stat().st_size!=size:raise ValueError('Unexpected Arbo asset size: '+name)
            progress(int(70*(i+1)/len(data.ASSETS)))
        data.convert(staging,identity)
        (staging/'voice.json').write_text(json.dumps(data.profile(identity),ensure_ascii=False,indent=2),'utf-8')
        # The public bundle remains obtainable; inference needs only converted
        # weights/config. Do not leave a redundant source model per installation.
        (staging/data.BUNDLE).unlink();(staging/'phoneme_map.json').unlink()
        promote_model_staging(staging,destination);progress(100)
        return destination
    finally:
        if staging.exists():shutil.rmtree(staging)
