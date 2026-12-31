"""Offline, hash-qualified supplied-bank repairs; never rewrite user clones."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def _plain(path):
    path=Path(path)
    return not path.is_symlink() and not (path.exists() and
        getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)


def repair_bank(directory, code, addon=ROOT):
    directory=Path(directory)
    if not isinstance(code,str) or re.fullmatch(r'[a-z]{3}',code) is None or not directory.is_dir():
        return False
    if not all(_plain(p) for p in [directory,*list(directory.parents)[:3]]):
        return False
    bank=directory/'Starter.npy'
    metadata=directory/'Starter.pocket-voice.json'
    if not bank.is_file() or not _plain(bank) or not _plain(metadata):
        return False
    if bank.stat().st_size>1024**2:
        return False
    records=json.loads((Path(addon)/'resources/pocket_africa_starters/manifest.json').read_text('utf8'))['repairs']
    if code not in records:
        return False
    manifest=records[code]
    before=bank.read_bytes()
    previous=[manifest['replaces_sha256'],*manifest.get('also_replaces_sha256',[])]
    if any(not isinstance(value,str) or re.fullmatch(r'[0-9a-f]{64}',value) is None for value in previous):
        raise ValueError('Invalid African starter replacement identity')
    if hashlib.sha256(before).hexdigest() not in previous:
        return False
    asset=Path(addon)/'resources/pocket_africa_starters'/manifest['file']
    if manifest['file']!=code+'.npy' or not 0<manifest['bytes']<=1024**2 or not _plain(asset) or asset.stat().st_size!=manifest['bytes']:
        raise ValueError('Invalid African starter repair asset')
    payload=asset.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=manifest['sha256']:
        raise ValueError('African starter repair checksum mismatch')
    if metadata.exists() and metadata.stat().st_size>1024**2:
        raise ValueError('African starter metadata is too large')
    old_metadata=metadata.read_bytes() if metadata.exists() else None
    info=json.loads(old_metadata.decode('utf8')) if old_metadata is not None else {}
    if not isinstance(info,dict):
        raise ValueError('Invalid African starter metadata')
    info['africa_reference_preparation']=dict(manifest,revision=1)
    with tempfile.TemporaryDirectory(prefix='.africa-starter-repair-',dir=directory) as temporary:
        staged=Path(temporary)/'bank.npy'
        staged.write_bytes(payload)
        sidecar=Path(temporary)/'metadata.json'
        sidecar.write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n','utf8')
        # Do not race a rename,overwrite or deletion that happened during staging.
        if bank.read_bytes()!=before or (metadata.read_bytes() if metadata.exists() else None)!=old_metadata:
            raise RuntimeError('African starter changed during repair')
        os.replace(staged,bank)
        try:
            os.replace(sidecar,metadata)
        except BaseException:
            staged.write_bytes(before)
            os.replace(staged,bank)
            raise
    return True


def migrate_installed(addon, voices, logger=None):
    voices=Path(voices)
    if not voices.is_dir() or not _plain(voices):
        return 0
    count=0
    records=json.loads((Path(addon)/'resources/pocket_africa_starters/manifest.json').read_text('utf8'))['repairs']
    if any(not isinstance(code,str) or re.fullmatch(r'[a-z]{3}',code) is None for code in records):
        raise ValueError('Invalid African starter language identity')
    for root in voices.iterdir():
        if not root.is_dir() or not _plain(root) or not (root/'voice.json').is_file():
            continue
        try:
            config=json.loads((root/'voice.json').read_text('utf8'))
            if config.get('engine')!='pocket_native' or config.get('pocket_family')!='africa':
                continue
            for code in records:
                try:
                    count+=bool(repair_bank(root/'languages'/code/'voices',code,addon))
                except Exception:
                    if logger:
                        logger.exception('Could not repair supplied African starter; original files retained')
        except Exception:
            if logger:
                logger.exception('Could not repair supplied African starter; original files retained')
    return count
