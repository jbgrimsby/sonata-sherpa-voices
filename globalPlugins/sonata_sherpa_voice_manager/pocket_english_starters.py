"""Approved fresh English defaults, already bound to all four model sizes.

Never run on an existing library: updates preserve its user's voice choices.
Official voices remain available through the separate online voice catalog.
"""
import hashlib
import json
from pathlib import Path
import shutil

NAMES = ('Jim Grimsby Jr', 'Raquel Vega')
BUNDLE = 'en-wer-rl-6l-202610'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def install(addon, staging):
    source = Path(addon) / 'resources/pocket_english_starters'
    manifest = json.loads((source / 'manifest.json').read_text('utf8'))
    if (manifest.get('revision') != 1 or manifest.get('bundle') != BUNDLE
            or tuple(row['name'] for row in manifest['voices']) != NAMES):
        raise ValueError('The approved two-voice English starter library is required')
    files = []
    for row in manifest['voices']:
        for name in (row['name'] + '.npy', row['name'] + '.pocket-voice.json'):
            item = row['files'][name]
            path = source / name
            if (path.is_symlink() or not path.is_file() or path.resolve().parent != source.resolve()
                    or path.stat().st_size != item['bytes'] or digest(path) != item['sha256']):
                raise ValueError('English starter bank or variant data is missing or corrupt: ' + name)
            files.append(path)
    voices = Path(staging) / 'voices'
    if voices.exists() and any(voices.iterdir()):
        raise ValueError('Fresh English starter installation cannot overwrite an existing voice library')
    voices.mkdir(exist_ok=True)
    # All source members are checked before copying any. Outer model staging
    # remains the existing atomic/recoverable Manager installation transaction.
    for path in files:
        shutil.copyfile(path, voices / path.name)
        if digest(voices / path.name) != digest(path):
            raise ValueError('English starter copy verification failed')
    shutil.copyfile(source / 'NOTICES.txt', Path(staging) / 'POCKET-STARTER-NOTICES.txt')
    return [voices / (name + '.npy') for name in NAMES]
