"""Pinned non-English Pocket routes, installed as one language/bank library."""
import json
from pathlib import Path
import shutil

from . import hosted_archive


def catalog():
    path = Path(__file__).resolve().parents[2]/'resources/pocket_models.json'
    if not path.is_file():
        return []
    rows = json.loads(path.read_text('utf-8'))['models']
    ids = set()
    for row in rows:
        if row['id'] in ids or not row.get('model_revision') or row['lang'].split('-')[0] == 'en':
            raise ValueError('Invalid multilingual Pocket catalog')
        ids.add(row['id'])
        for route in row['pocket_routes'].values():
            hosted_archive.assets(route)
    return rows


def install(staging, routes, download):
    """Verify all models before promotion, including external ONNX data/notices."""
    installed = {}
    for name, contract in routes.items():
        if name not in ('standard', 'fast'):
            raise ValueError('Unknown Pocket route')
        folder = Path(staging)/('onnx' if name == 'fast' else 'standard-onnx')
        folder.mkdir(parents=True, exist_ok=True)
        if contract.get('model_archive'):
            with hosted_archive.prepared(contract, download) as root:
                for asset in contract['files']:
                    destination = folder/asset['path']
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(root/asset['path'], destination)
        else:
            for asset in hosted_archive.assets(contract).values():
                destination = folder/asset['path']
                destination.parent.mkdir(parents=True, exist_ok=True)
                download(asset['url'], destination, asset['sha256'])
                if destination.stat().st_size != asset['size']:
                    raise ValueError('Pocket asset size mismatch: '+asset['path'])
        installed[name] = folder.name
    return installed


def profiles(staging, config, folders, routes):
    primary = 'fast' if 'fast' in folders else 'standard'
    config.update(pocket_route=primary, pocket_primary_route=primary,
                  components={**config.get('components', {}), 'pocket_routes': 1})
    config.update(model_dir=folders[primary], tokenizer=folders[primary]+'/tokenizer.model')
    variants = {}
    for name, folder in sorted(folders.items(), key=lambda p:p[0]!='standard'):
        filename = 'voice.json' if name == primary else 'voice-'+name+'.json'
        variants[name] = {'config': filename}
        if name != primary:
            variant = dict(config, pocket_route=name, model_dir=folder, tokenizer=folder+'/tokenizer.model',
                           quality=routes[name]['quality'])
            (Path(staging)/filename).write_text(json.dumps(variant, ensure_ascii=False, indent=2), encoding='utf-8')
    config.update(variants=variants, quality=routes[primary]['quality'])
    return config
