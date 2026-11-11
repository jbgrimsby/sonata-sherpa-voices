"""Checked data-only installation, using the normal staged promotion contract."""
import hashlib
import json
from pathlib import Path
import shutil
import urllib.request

from .paradis_catalog import ASSETS, BASE
from .catalog import network
from .model_updates import promote_model_staging


def install(item, voices, progress=lambda percent: None):
    voices = Path(voices); voices.mkdir(parents=True, exist_ok=True)
    destination = voices/('catalog-'+item['id'])
    staging = destination.with_name(destination.name+'-installing')
    # A concurrent/stale staging folder must not be overwritten or removed.
    staging.mkdir(exist_ok=False)
    try:
        variants = {}
        count = sum(map(len, ASSETS.values())); completed = 0
        for variant, assets in ASSETS.items():
            bundle = staging/variant; bundle.mkdir()
            for name,(size,expected) in assets.items():
                target = bundle/name; digest = hashlib.sha256(); received = 0
                request = urllib.request.Request(BASE+'/'+variant+'/'+name, headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
                with network.urlopen(request, timeout=300) as source, target.open('xb') as output:
                    while block := source.read(1024*1024):
                        received += len(block)
                        if received>size: raise ValueError('Unexpected Paradis asset size: '+name)
                        digest.update(block); output.write(block)
                if received!=size or digest.hexdigest()!=expected:
                    raise ValueError('Paradis download verification failed: '+variant+'/'+name)
                completed += 1; progress(int(completed*95/count))
            config = {
                'catalog_id':item['id'], 'catalog_engine':'Kokoro', 'engine':'phoonnx',
                'pipeline':'paradis_onnx', 'id':item['id']+'-'+variant, 'name':item['name'],
                'language':'fr_FR', 'lang':'fr-fr', 'display_language':item['language'],
                'model_variant_id':variant, 'model_variant_name':variant.upper(),
                'quality':variant.upper(), 'bundle':variant,
                'manifest_sha256':assets['manifest.json'][1], 'sample_rate':24000,
                'speakers':{'0':'ff_siwis'}, 'default_speaker':0,
                'model_revision':item['model_revision'], 'components':item['required_components'],
                'license':item['license'], 'source':item['source'],
            }
            filename='voice-'+variant+'.json'
            (staging/filename).write_text(json.dumps(config,indent=2),encoding='utf-8')
            variants[variant]={'name':variant.upper(),'config':filename}
        config=json.loads((staging/'voice-fp32.json').read_text(encoding='utf-8'))
        config['variants']=variants
        (staging/'voice.json').write_text(json.dumps(config,indent=2),encoding='utf-8')
        promote_model_staging(staging,destination)
        progress(100)
        return destination
    except BaseException:
        # Only this call's newly created private staging directory is disposable.
        if staging.exists(): shutil.rmtree(staging)
        raise
