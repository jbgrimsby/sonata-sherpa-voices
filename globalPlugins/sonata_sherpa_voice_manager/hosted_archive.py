"""Verified model-only release archives. No downloaded installer is executed."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import zipfile


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assets(item):
    result = {}
    for asset in item['files']:
        name = asset['path']
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or '\\' in name or ':' in name
                or '..' in path.parts or name != path.as_posix()
                or name.casefold() in result or not re.fullmatch('[0-9a-f]{64}', asset['sha256'])
                or not isinstance(asset['size'], int) or asset['size'] < 0):
            raise ValueError('Unsafe hosted model manifest')
        result[name.casefold()] = asset
    if not result:
        raise ValueError('Empty hosted model manifest')
    return result


@contextmanager
def prepared(item, download, shared_root=None):
    """Authenticate archive and every member; share existing verified Silero data."""
    expected = assets(item)
    archive = item['model_archive']
    if not re.fullmatch('[0-9a-f]{64}', archive['sha256']) or not archive['url'].startswith(('https://', 'file:///')):
        raise ValueError('Unpinned hosted archive')
    if shared_root is not None:
        root = Path(shared_root).resolve()
        if all((root / a['path']).is_file() and (root / a['path']).stat().st_size == a['size']
               and digest(root / a['path']) == a['sha256'] for a in expected.values()):
            yield root
            return
    with tempfile.TemporaryDirectory(prefix='sonata-model-') as temporary:
        stage = Path(temporary)
        path = stage / 'model.zip'
        download(archive['url'], path, archive['sha256'])
        if path.stat().st_size != archive['size'] or digest(path) != archive['sha256']:
            raise ValueError('Hosted archive size/checksum mismatch')
        root = stage / 'files'
        root.mkdir()
        with zipfile.ZipFile(path) as source:
            members = source.infolist()
            # No extra members, aliases, directories, encrypted data or symlinks.
            if len(members) != len(expected) or len({m.filename.casefold() for m in members}) != len(members):
                raise ValueError('Unexpected archive members')
            for member in members:
                spec = expected.get(member.filename.casefold())
                if (spec is None or member.filename != spec['path'] or member.file_size != spec['size']
                        or member.flag_bits & 1 or (member.external_attr >> 16) & 0o170000 == 0o120000):
                    raise ValueError('Unsafe or unexpected archive member')
                target = root / spec['path']
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(member) as incoming, target.open('xb') as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
                if digest(target) != spec['sha256']:
                    raise ValueError('Hosted member checksum mismatch: ' + member.filename)
        yield root


def local_item(item, root):
    result = dict(item)
    result.pop('model_archive', None)
    result['files'] = [dict(a, url=(root / a['path']).as_uri()) for a in item['files']]
    return result


def read_catalog():
    path = Path(__file__).resolve().parents[2] / 'resources/hosted-models.json'
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(payload, dict):
        result = [dict(payload['bundles'][item['bundle']], **{k:v for k,v in item.items() if k!='bundle'})
                  for item in payload['profiles']]
    else:
        result = payload
    inflect = path.with_name('inflect-models.json')
    if inflect.is_file():
        result += json.loads(inflect.read_text(encoding='utf-8'))
    ids = set()
    offered=[]
    for item in result:
        if (item['id'] in ids or not re.fullmatch('[a-z0-9][a-z0-9_-]{0,100}', item['id'])
                or not item.get('model_revision')):
            raise ValueError('Duplicate or unversioned hosted model')
        ids.add(item['id'])
        assets(item)
        if not item.get('release_hold'):offered.append(item)
    return offered
