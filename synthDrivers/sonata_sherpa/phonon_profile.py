"""Data-only, pinned public Phonon 31M contract; no runtime/model import."""
import hashlib
from pathlib import Path

REVISION='92741c5b07d085ff840e26fea8ce43110b87852f'
BASE='https://huggingface.co/gradium/phonon-31m-en/resolve/'+REVISION
ASSETS={
 'model.q8.gguf':(64512352,'a7d9aad2cd6dc66473f24a08bc6d2939030ef4d751ef82349361fbef3272dbae'),
 'default-voice.safetensors':(256136,'dc537478eaadc1a5257fcda2e3501ab81e14c111a5d95a5838f350db2afd0f1a'),
 'config.json':(4634,'b5d0f88353638370d94035b7d73d7d6577c0554d78f8d7ecfd40490aae39ae85'),
 'tokenizer.json':(277967,'691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936'),
 'README.md':(10478,'fc04467c0e5560e89cd5bbded052e9b7f6c23e2abcdd03a32a3a07a27a7ea3ed'),
}
MODEL_ID='phonon-31m-english-q8'
MODEL_REVISION='phonon-31m-'+REVISION[:8]+'-q8-v1'


def profile():
    return {'id':MODEL_ID,'catalog_id':MODEL_ID,'catalog_engine':'Phonon',
            'engine':'phoonnx','pipeline':'phonon_native','name':'Phonon 31M English',
            'language':'en_US','display_language':'English (United States)',
            'quality':'31M Q8 native streaming','sample_rate':24000,'model':'model.q8.gguf',
            'speakers':{'0':'Default voice'},'default_speaker':0,'native_voice_ids':{'0':'default'},
            'model_revision':MODEL_REVISION,'components':{'phonon_native':1},
            'license':'Apache-2.0 model and default voice; MIT OR Apache-2.0 runtime',
            'source':'Gradium Phonon; Pocket TTS and Mimi by Kyutai; Sonata native adapter'}


def catalog_entry():
    data=profile()
    data.update(engine='Phonon',language='English (United States)',lang='en-us',speakers=1,
                speaker_names=['Default voice'],phonon_native=True,
                url='https://huggingface.co/gradium/phonon-31m-en',
                required_components={'phonon_native':1},
                required_files={name:size for name,(size,_) in ASSETS.items()})
    data['quality']='31M Q8 native streaming; automatic compatible x64 runtime selection; one default voice'
    return data


def verify(root):
    root=Path(root).resolve()
    for name,(size,expected) in ASSETS.items():
        target=(root/name).resolve()
        if not target.is_relative_to(root) or not target.is_file() or target.stat().st_size!=size:
            raise ValueError('Missing or invalid Phonon asset: '+name)
        with target.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=expected:
                raise ValueError('Phonon checksum mismatch: '+name)
