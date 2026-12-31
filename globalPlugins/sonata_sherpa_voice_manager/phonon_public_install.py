"""Strict finite model/bank admission independent of synth imports."""
import importlib.util
from pathlib import Path


def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/phonon_public_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_public_phonon_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def configure(root,item):
    data=contract();key=item.get('public_phonon_key');expected=data.profile(key)
    if item.get('id')!=expected['id'] or item.get('model_revision')!=expected['model_revision']:
        raise ValueError('Unsupported public Phonon identity')
    members={a['path']:{'size':a['size'],'sha256':a['sha256']} for a in item['files']}
    if len(members)!=len(item['files']) or members!=data.assets(key):raise ValueError('Public Phonon install member contract mismatch')
    data.verify(root,key)
    return expected
