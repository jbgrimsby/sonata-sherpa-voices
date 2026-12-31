"""Held Sorani candidate:exact pair/sid0,not an offered/cataloged model."""
import hashlib
from pathlib import Path

MODEL_ID='vekol-tts-ckb-edge'
REVISION='64037ebd9dedeacb7b946752d474a3a265b3f853'
CODE_REVISION='724942e959709f024f0eecdcf67fde4616a9ab42'
MODEL_REVISION='vekol-64037ebd-front-724942e9-sonata1'
ADMISSION_HOLD='Consolidated visibleGUI/live and physical reconnect acceptance pending. Automatic language activation and controlled owned endpoint recreation are verified in isolated source/helper. Not a native-quality or NC-only veto.'
HF='https://huggingface.co/RevgeAI/vekol-tts-ckb-edge/resolve/'+REVISION+'/'
GH='https://raw.githubusercontent.com/Revge/vekol-tts-ckb-edge/'+CODE_REVISION+'/'
ASSETS={
 'model.onnx':(77071526,'92a30317e6e9a5bf7f61cca4e6f37d7ecff495677169e83e085757760c033f39',HF+'model.onnx'),
 'model.onnx.json':(1690,'fb13ff182624e8519979b44dcc178634a29ef6bb55bb718368b1fc678601cba1',HF+'model.onnx.json'),
 'NOTICE':(1259,'eb7b0c45aee380dba3f6a7e4355f3091689d1162ec363c8fced612e3de4b0754',HF+'NOTICE'),
 'README.md':(1004,'914b9f26870ed44c8c212fa91978fba31623298d41add8dc4527b686171de723',HF+'README.md'),
 'LICENSE':(473,'cf5a7e381c1dafe867c247175a65d2277b13d4aa23da54ffb4eec438f60b00a2',GH+'LICENSE'),
 'MODEL_CARD.md':(3000,'aada6cb24b94fdb140fc2c88cab209fbb556a54dc398f325b07bee116f75343b',GH+'MODEL_CARD.md'),
 'vekol_tts.py':(8820,'bf48f26dbdf0e6b66991e692264a59969cae3d82bde2ae107afe2a628d4dfe8f',GH+'vekol_tts.py')}
TERMS=('Vekol-TTS Sorani by Darvan Shvan / Revge. Model: CC BY-NC 4.0, '
       'NONCOMMERCIAL use only; preserve LICENSE, NOTICE and attribution. '
       'https://creativecommons.org/licenses/by-nc/4.0/legalcode . Publisher '
       'NOTICE identifies a Piper base/recipe and Vekol server/Coqui XTTS-v2 '
       'distilled-audio teacher carrying CPML/noncommercial terms. Exact base, '
       'teacher checkpoint and corpus releases are not identified; this is '
       'publisher provenance,not independent rights clearance. Only verified '
       'speaker 0 is exposed although the original config declares two; no '
       'identity or consent claim for another speaker. Unprepared ordinary '
       'digits use model-local digit words,preserving leading zeros,not cardinal '
       'or date/time grammar. Protected/raw unsupported content fails visibly '
       'rather than being silently dropped. Native pronunciation,naturalness '
       'and live NVDA acceptance remain ungraded. Config noise_w .8 is retained '
       'from the qualified pair;reference Python uses .35,no silent tuning. '
       'Reference downloader,spectral denoise,tail trimming and shortest-of-two '
       'rerender are not executed. Sonata applies model-local65Hz sub-bass/DC '
       'cleanup without cropping,rescaling or changing inference scales. '
       'First PCM is not necessarily first heard speech.')


def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Vekol',name='Vekol Sorani',
        engine='phoonnx',pipeline='vekol_onnx',model='model.onnx',model_revision=MODEL_REVISION,
        phoneme_type='text',model_config='model.onnx.json',model_config_sha256=ASSETS['model.onnx.json'][1],
        language='ckb',languages=['ckb'],display_language='Central Kurdish (Sorani)',quality='Edge CPU',
        sample_rate=22050,speakers={'0':'Publisher speaker 0'},default_speaker=0,
        components={'vekol':1},license=TERMS,source='Darvan Shvan / Revge; RevgeAI/vekol-tts-ckb-edge')


def candidate_entry():
    value=profile()
    value.update(engine='Vekol',language='Central Kurdish (Sorani)',lang='ckb',speakers=1,
        speaker_names=['Publisher speaker 0'],speaker_ids=[0],vekol_native=True,
        url='https://huggingface.co/RevgeAI/vekol-tts-ckb-edge',required_components={'vekol':1},
        required_files={name:size for name,(size,_,_) in ASSETS.items()},
        download_size=sum(size for size,_,_ in ASSETS.values()))
    return value


def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing/outside Vekol asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                raise ValueError('Vekol checksum mismatch: '+name)
