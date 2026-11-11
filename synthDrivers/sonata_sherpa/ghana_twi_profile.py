"""Data-only pinned Ghana Nano Twi contract, using the existing Matcha backend."""
import hashlib
from pathlib import Path

MODEL_ID = 'matcha-ghana-nano-twi'
REVISION = '6361eec3662a2d7a04e2611aedd575c3a596b083'
MODEL_REVISION = 'ghana-twi-'+REVISION[:8]+'-steps2-4-front1'
BASE = 'https://huggingface.co/ghanaopenai/ghana-voice-nano-twi/resolve/'+REVISION
ASSETS = {
    'twi_steps4.onnx': (74053288, 'd1db0572da09ae66bc86d7aa910131cb52bda1d9eafb8c33ef734033b4f73c60'),
    'twi_steps2.onnx': (73609364, 'd8033e6c6d0571291d2438154922c760acc494e6256b7c13a84648d6dc0845b8'),
    'vocos-22khz-univ.onnx': (53884024, '0574a135aa1db2de6e181050db2ec528496cacd4a4701fc5d7faf9f9804c0081'),
    'tokens.txt': (1098, 'd15cb5385bd427ec5fc6c8b19f37da783e7deca6b88d7153462e29188b69e81f'),
    'MODEL-CARD.md': (4405, 'b2dbe56ee6f8ec3f7f2854225ba57f7ad348563d49e1a294c85e3eb1b34c2a5b'),
}
FRONTEND_URL = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/espeak-ng-data.tar.bz2'
FRONTEND_BYTES = 7252012
FRONTEND_SHA256 = '4135ccf82e1f40613491c0874d4945ae9e9c7840933d8e25a6f9e003d9ebf533'
TERMS = ('Ghana Voice Nano Asante Twi by GhanaOpenAI: model weights MIT, '
         'matching eSpeak-ng data GPL-3.0; Matcha-TTS/Vocos MIT, sherpa-onnx Apache-2.0. '
         'One fixed voice, not cloning. Includes four-step (default) and faster two-step '
         'variants. Trained mostly on read scripture. English words may have Twi '
         'pronunciation. Sonata supplies complete matching frontend data and reads '
         'numeric digits individually in Twi, not full cardinal/date/currency grammar. '
         'Native isolated letters use phonetic readings, not verified conventional '
         'letter names. Read MODEL-CARD.md and downloaded notices.')


def profile(variant='steps4'):
    if variant not in ('steps4','steps2'):
        raise ValueError('Unknown Ghana Twi variant')
    return dict(id=MODEL_ID+'-'+variant, catalog_id=MODEL_ID, catalog_engine='Matcha',
        engine='matcha', name='Ghana Nano Twi', language='tw', languages=['tw','ak'],
        display_language='Twi (Ghana)', quality='4 steps' if variant=='steps4' else '2 steps',
        acoustic_model='twi_'+variant+'.onnx', vocoder='vocos-22khz-univ.onnx',
        tokens='tokens.txt', sample_rate=22050, speakers={'0':'Default'},
        default_speaker=0, model_revision=MODEL_REVISION, components={'ghana_twi':1},
        license=TERMS, source='GhanaOpenAI Ghana Voice Nano Asante Twi')


def catalog_entry():
    return dict(id=MODEL_ID, name='Ghana Nano Twi', language='Twi (Ghana)',
        lang='tw', engine='Matcha', quality='4 steps / 2 steps', speakers=1,
        speaker_names=['Default'], ghana_twi_native=True, model_revision=MODEL_REVISION,
        required_components={'ghana_twi':1}, required_files={n:s for n,(s,_) in ASSETS.items()},
        download_size=sum(s for s,_ in ASSETS.values())+FRONTEND_BYTES,
        source='GhanaOpenAI Ghana Voice Nano Asante Twi', license=TERMS,
        url='https://huggingface.co/ghanaopenai/ghana-voice-nano-twi')


def verify(root):
    root = Path(root).resolve()
    for name,(size,digest) in ASSETS.items():
        path = (root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing or invalid Ghana Twi asset: '+name)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                raise ValueError('Ghana Twi checksum mismatch: '+name)
