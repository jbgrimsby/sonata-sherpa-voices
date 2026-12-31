"""Finite TinySwara compatibility pairing, not a global fingerprint override."""
import hashlib
from pathlib import Path

MODEL_ID='tiny-swara-bn-int8'
REVISION='9432a340c46249c8acae4ff4b062d46b9cbd1991'
MODEL_REVISION='tiny-swara-9432a340-sonata1'
BASE='https://huggingface.co/Xeven7/tiny-swara/resolve/'+REVISION+'/'
DECLARED='54cece4f400be1fbb56c30bbeedbcdcf5d432702e6d8c6389f44fbb79dc4c94b'
EFFECTIVE='9b2e2c1495ada4f44cb6a52c1fb7811fb7756beda6ae20185d9b66ef6195bada'
ASSETS={
 'onnx/tiny-swara-int8.onnx':(8643037,'f3080233715cf22ebf519cfc1f81a8ebe4c937c0cdce0285b2cf51998c64eabb'),
 'config.json':(1756,'874e6125e316306b8d6cd45ad2829bbdb1f2f0db16159b0f93f3881353bd1835'),
 'inventory.json':(2176,'ac19dcd4fbd16daa9d6a446ebc99ee560c554072cf4d6f124479da12beb2f34e'),
 'lexicon.json':(6680,'68f02681f0515d645a4443ca2e79953428e9084f28df3fae7e945c2668e86e1b'),
 'tiny_voca/text.py':(13977,'8ffe2dff0f0829a8ed517af7e21a3bf5ef58b9485f0ad98622ae987ea9963c49'),
 'tiny_voca/__init__.py':(124,'a670c1637dab68097ce83f08b1cc3a0fc3f73c88ae3b1f1f0440bdf15bbbba21'),
 'LICENSE':(10926,'9a6356d06968ce1df9d7b1e62497b82b0a469db238a51538e2e223c758ab8ee9')}
TERMS=('TinySwara Bengali by Xeven7;publisher declares Apache-2.0 model/code. '
       'Retain LICENSE and this attribution. Architecture/recipe: Muhammed Nazeem '
       '(n4ze3m/tiny-voca),Apache-2.0;exact historical training fork unidentified. '
       'Training source declared AI4Bharat Rasa,CC BY4.0: Praveen Srinivasa '
       'Varadhan,Ashwin Sankar,Giri Raju,Mitesh M. Khapra,INTERSPEECH2024. '
       'BF/BM are the two fixed publisher voices,not voice cloning. Existing '
       'eSpeak NG Bengali/GPL component is separate from the Apache model. '
       'Sonata uses a finite tested compatibility pairing for this exact release: '
       'the original published frontend fingerprint conflicts with its own '
       'files;original bytes are retained and every file remains hash-verified. '
       'Local ASR recovered Bengali with residual errors;native pronunciation '
       'and naturalness ungraded,feedback welcome. No endorsement or independent '
       'speaker-rights certification. Sonata removes measured sub-bass/DC '
       'rumble with a model-local65Hz filter after the original peak scaling, '
       'without cropping or re-normalizing the result. First PCM is not '
       'necessarily first heard speech.')

def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='TinySwara',
        name='TinySwara Bengali',engine='phoonnx',pipeline='tiny_swara_onnx',
        model='onnx/tiny-swara-int8.onnx',model_revision=MODEL_REVISION,
        language='bn_IN',languages=['bn_IN'],display_language='Bengali',
        sample_rate=24000,quality='Compact INT8 CPU',speakers={'0':'BF','1':'BM'},
        default_speaker=0,components={'tiny_swara':1},license=TERMS,source='Xeven7/tiny-swara;AI4Bharat Rasa')

def catalog_entry():
    row=profile()
    row.update(engine='TinySwara',language='Bengali',lang='bn',speakers=2,
        speaker_names=['BF','BM'],speaker_ids=[0,1],tiny_swara_native=True,
        url='https://huggingface.co/Xeven7/tiny-swara',
        required_components={'tiny_swara':1},required_files={n:s for n,(s,_) in ASSETS.items()},
        download_size=sum(s for s,_ in ASSETS.values()))
    return row

def verify(root):
    root=Path(root).resolve()
    for name,(size,digest) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing/outside TinySwara asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                raise ValueError('TinySwara checksum mismatch: '+name)
