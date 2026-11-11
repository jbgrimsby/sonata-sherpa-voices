"""Verified download/promotion of both Twi variants; no model execution."""
import importlib.util
import json
from pathlib import Path
import shutil
import tarfile
import tempfile
from . import shared_espeak
from .model_updates import promote_model_staging


def contract():
    path = Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/ghana_twi_profile.py'
    spec = importlib.util.spec_from_file_location('sonata_ghana_twi_contract',path)
    data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(data)
    return data


def install(item, voices, shared, download, extract, progress=lambda percent:None):
    data = contract()
    if item['id']!=data.MODEL_ID:
        raise ValueError('Unsupported Ghana Twi catalog identity')
    voices = Path(voices)
    voices.mkdir(parents=True,exist_ok=True)
    destination = voices/('catalog-'+data.MODEL_ID)
    staging = Path(tempfile.mkdtemp(prefix=destination.name+'-',suffix='-installing',dir=voices))
    try:
        for index,(name,(size,digest)) in enumerate(data.ASSETS.items()):
            remote = 'README.md' if name=='MODEL-CARD.md' else name
            download(data.BASE+'/'+remote,staging/name,digest)
            if (staging/name).stat().st_size!=size:
                raise ValueError('Unexpected Ghana Twi asset size: '+name)
            progress(int(80*(index+1)/len(data.ASSETS)))
        data.verify(staging)
        archive = staging/'frontend.tar.bz2'
        download(data.FRONTEND_URL,archive,data.FRONTEND_SHA256)
        if archive.stat().st_size!=data.FRONTEND_BYTES:
            raise ValueError('Unexpected Ghana Twi frontend size')
        with tarfile.open(archive,'r:bz2') as source:
            extract(source,staging)
        archive.unlink()
        # Whole-archive pin includes fallback dictionaries missing upstream.
        if not (staging/'espeak-ng-data/en_dict').is_file():
            raise ValueError('Ghana Twi frontend is incomplete')
        frontend = shared_espeak.share_extracted_data(staging,staging,shared)
        if not frontend:
            raise ValueError('Ghana Twi frontend cannot be configured')
        addon = Path(__file__).resolve().parents[2]
        shutil.copy2(addon/'LICENSE.txt',staging/'ESPEAK-DATA-LICENSE.txt')
        (staging/'SONATA-NOTICE.txt').write_text(data.TERMS+'\nModel revision: '+data.REVISION+
            '\nModel source: '+data.BASE+'\nFrontend source: '+data.FRONTEND_URL+
            '\nFrontend SHA256: '+data.FRONTEND_SHA256+'\n',encoding='utf8')
        variants = {}
        for variant in ('steps4','steps2'):
            config = data.profile(variant)
            config['data_dir'] = frontend
            filename = 'voice-'+variant+'.json'
            (staging/filename).write_text(json.dumps(config,ensure_ascii=False,indent=2),'utf8')
            # Discovery sorts underlying voice keys. Keep four-step first
            # without changing the shared driver's selection/sort policies.
            key = 'default-steps4' if variant=='steps4' else 'fast-steps2'
            variants[key] = {'name':config['quality'],'config':filename}
        root = data.profile()
        root.update(data_dir=frontend,variants=variants)
        (staging/'voice.json').write_text(json.dumps(root,ensure_ascii=False,indent=2),'utf8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
