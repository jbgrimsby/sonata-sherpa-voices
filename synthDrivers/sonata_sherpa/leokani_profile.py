"""Pinned Leokani English model contract. No model or runtime imports."""
import hashlib
from pathlib import Path

MODEL_ID = 'leokani-7m-en-int8'
REVISION = '2fbc92f5805f748c7f20653bc9e51e475baf6ecb'
MODEL_REVISION = 'leokani-'+REVISION[:8]+'-int8-sonata1'
BASE = 'https://huggingface.co/milliwattlabs/leokani-tts-7M/resolve/'+REVISION
ASSETS = {
    'leokani-tts-int8.onnx': (7838742, 'b68ebd5df4e2ac24ed8eddae9519db0b3766b1bf5999ddcff0779be036c14a54', BASE+'/leokani-tts-int8.onnx'),
    'config.json': (2343, '9457d15f82bb7f183b56ae96c62daa4635d03e7122a11d623f06a7681a387cff', BASE+'/config.json'),
    'MODEL-LICENSE.txt': (19347, '41003d4a74749c0220e33dd415042164b5a1093ed401f36277234f772d22d3d0', BASE+'/LICENSE'),
    'MODEL-CARD.md': (6599, 'a62b12c40ef36879946a4bdc809b805cff079d48fc3a4f3f7eab627b08843b8b', BASE+'/README.md'),
    'Kokoro-82M-Apache-2.0.txt': (11358, 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30', BASE+'/licenses/Kokoro-82M-Apache-2.0.txt'),
}
TERMS = ('Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0). '
         'Leokani-tts by Milliwatt Labs; noncommercial use only. Commercial use needs separate '
         'permission from the rights holder. Preserve attribution, licence and change notices. '
         'Training speech was generated with hexgrad/Kokoro-82M (Apache-2.0). '
         'Read downloaded MODEL-LICENSE.txt, MODEL-CARD.md and teacher notice. '
         'One fixed American English female voice; not voice cloning. Sonata supplies its own '
         'eSpeak/ONNX adapter and model-specific quiet-tail cleanup. No warranty or endorsement.')


def profile():
    return dict(id=MODEL_ID, catalog_id=MODEL_ID, catalog_engine='Leokani', engine='phoonnx',
        pipeline='leokani_onnx', model='leokani-tts-int8.onnx', model_config='config.json',
        name='Leokani 7M English', language='en_US', languages=['en_US'],
        display_language='English (United States)', quality='7M INT8 fixed voice', sample_rate=24000,
        speakers={'0':'American female'}, default_speaker=0, model_revision=MODEL_REVISION,
        components={'leokani_onnx':1}, license=TERMS, source='Milliwatt Labs Leokani-tts')


def catalog_entry():
    data = profile()
    data.update(engine='Leokani', language='English (United States)', lang='en-us', speakers=1,
        speaker_names=['American female'], leokani_native=True,
        url='https://huggingface.co/milliwattlabs/leokani-tts-7M',
        required_components={'leokani_onnx':1}, required_files={n:s for n,(s,_,_) in ASSETS.items()},
        download_size=sum(s for s,_,_ in ASSETS.values()))
    return data


def verify(root):
    root = Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path = (root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != size:
            raise ValueError('Missing or invalid Leokani asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest() != digest:
                raise ValueError('Leokani checksum mismatch: '+name)
