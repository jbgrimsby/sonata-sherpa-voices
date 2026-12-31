"""Pure file-bound compact contract;Manager must not rely on synth imports."""
import importlib.util
from pathlib import Path

def contract():
    path=Path(__file__).resolve().parents[2]/'synthDrivers/sonata_sherpa/phonon_compact_profile.py'
    spec=importlib.util.spec_from_file_location('sonata_compact_phonon_install_contract',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def configure(root,item):
    data=contract();profile=data.profile()
    if item.get('id')!=data.MODEL_ID or item.get('model_revision')!=profile['model_revision']:
        raise ValueError('Unsupported compact Phonon install identity')
    expected={n:(s,h) for n,(s,h) in data.ASSETS.items()}
    if {a['path']:(a['size'],a['sha256']) for a in item['files']}!=expected:
        raise ValueError('Compact Phonon install member contract mismatch')
    data.verify(root)
    return profile
