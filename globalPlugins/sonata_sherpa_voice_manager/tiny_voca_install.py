"""User-requested pinned upstream files, retained notices and atomic promotion."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .model_updates import promote_model_staging
from .piper_assets import _relative


def install(item, voices, download, progress=lambda percent: None):
    if item.get('id') != 'tiny-voca-lg' or not item.get('tiny_voca_native'):
        raise ValueError('Unknown Tiny-Voca model')
    voices = Path(voices)
    voices.mkdir(parents=True, exist_ok=True)
    destination = voices/('catalog-'+item['id'])
    staging = Path(tempfile.mkdtemp(prefix=destination.name+'-', suffix='-installing', dir=voices))
    try:
        for index, asset in enumerate(item['files']):
            target = staging/_relative(asset['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            download(asset['url'], target, asset['sha256'])
            with target.open('rb') as source:
                if (target.stat().st_size != asset['size'] or
                        hashlib.file_digest(source, 'sha256').hexdigest() != asset['sha256']):
                    raise ValueError('Tiny-Voca upstream asset verification failed: '+asset['path'])
            progress(int(85*(index+1)/len(item['files'])))
        upstream = json.loads((staging/'model.json').read_text('utf8'))
        if (upstream.get('sample_rate') != 24000 or upstream.get('voices') != ['F2', 'M2'] or
                upstream.get('frontend_fingerprint') != '89f8eca58520c5e03a8b59c10cfc9465408cc25df62a1e0681f0f1178fb05840'):
            raise ValueError('Unexpected Tiny-Voca frontend/speaker contract')
        config = dict(id=item['id'], catalog_id=item['id'], catalog_engine=item['engine'],
            name=item['name'], display_language=item['language'], language='lg',
            engine='phoonnx', pipeline='tiny_voca_onnx', sample_rate=24000,
            model='model.onnx', model_config='model.json', source_dir='frontend',
            quality=item['quality'], speakers={'0': 'F2', '1': 'M2'}, default_speaker=0,
            model_revision=item['model_revision'], components={'tiny_voca': 1},
            source=item['source'], license=item['license'])
        (staging/'SONATA-SOURCE-NOTICES.txt').write_text(item['source']+'\n\n'+item['license']+'\n', 'utf8')
        (staging/'voice.json').write_text(json.dumps(config, ensure_ascii=False, indent=2), 'utf8')
        promote_model_staging(staging, destination)
        progress(100)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)
