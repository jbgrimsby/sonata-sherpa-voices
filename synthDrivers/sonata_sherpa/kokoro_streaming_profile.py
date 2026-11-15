"""Pinned optional English streaming Kokoro contract; no model imports."""
import hashlib
from pathlib import Path

MODEL_ID = 'kokoro-82m-streaming-en'
REVISION = '8bc34e57e9aa89edbbc9be2eb9e7ba18caa0ac99'
MODEL_REVISION = 'kokoro-stream-'+REVISION[:8]+'-sonata1'
BASE = 'https://huggingface.co/marcosremar2/kokoro-82m-streaming-onnx/resolve/'+REVISION
VOICES_BASE = 'https://huggingface.co/csukuangfj/kokoro-multi-lang-v1_0/resolve/f7b96bb6bef5c5da4d3aa4f4e0498fbbf62dc78b'
ASSETS = {
    'front.onnx': (246501309,'a6974df9fb9c2b590ede7f1de24b306efb5cd19d065e6a600fa531914571df8c',BASE+'/front.onnx'),
    'generator_streaming.onnx': (78941628,'e9c488dc616d8b8ad9bcc60c2b14456caef6dca5b3365a393c5ccfd069a0233a',BASE+'/generator_streaming.onnx'),
    'config.json': (2351,'5abb01e2403b072bf03d04fde160443e209d7a0dad49a423be15196b9b43c17f',BASE+'/config.json'),
    'MODEL-CARD.md': (4063,'e79c02d53166cec3e99f22de417a0f47b99c6358e65bed8c1fa7594cba1570a0',BASE+'/README.md'),
    'voices.bin': (28200960,'1c5a5b983d3d50d8586d437a51f3faa2da7919ce76a013c081e65671a3447c29',VOICES_BASE+'/voices.bin'),
    'MODEL-LICENSE.txt': (11358,'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',VOICES_BASE+'/LICENSE'),
}
SPEAKERS = ('af_alloy','af_aoede','af_bella','af_heart','af_jessica','af_kore','af_nicole',
    'af_nova','af_river','af_sarah','af_sky','am_adam','am_echo','am_eric','am_fenrir',
    'am_liam','am_michael','am_onyx','am_puck','am_santa','bf_alice','bf_emma',
    'bf_isabella','bf_lily','bm_daniel','bm_fable','bm_george','bm_lewis')
TERMS = ('Apache License 2.0. Original Kokoro-82M weights and stock voices by hexgrad; '
    'streaming export and fixed-normalization generator fine-tuning by marcosremar2. '
    'Stock voice-pack packaging by sherpa-onnx/csukuangfj. Sonata adds its own native '
    'English frontend, cancellable window decoder and playback-rate-aware buffering. '
    'Optional modified decoder, not identical to the original full Kokoro model. '
    'English American/British voices only in this route; existing multilingual Full '
    'Kokoro remains available. Faster rates buffer the complete bounded speech request to '
    'avoid underruns. Read downloaded MODEL-CARD.md, MODEL-LICENSE.txt and NOTICE.txt. '
    'No warranty or endorsement.')


def profile():
    return dict(id=MODEL_ID,catalog_id=MODEL_ID,catalog_engine='Kokoro',engine='phoonnx',
        pipeline='kokoro_streaming',name='Kokoro 82M Streaming English',language='en_US',
        languages=['en_US','en_GB'],display_language='English (United States and Britain)',
        quality='82M FP32 streaming',sample_rate=24000,model='front.onnx',
        speakers={str(i):s for i,s in enumerate(SPEAKERS)},default_speaker=3,
        model_revision=MODEL_REVISION,components={'kokoro_streaming':1},license=TERMS,
        source='hexgrad Kokoro-82M; streaming adaptation by marcosremar2')


def catalog_entry():
    result=profile()
    result.update(engine='Kokoro',language='English (United States and Britain)',lang='en-us',
        speakers=len(SPEAKERS),speaker_names=list(SPEAKERS),kokoro_streaming_native=True,
        url='https://huggingface.co/marcosremar2/kokoro-82m-streaming-onnx',
        required_components={'kokoro_streaming':1},required_files={n:s for n,(s,_,_) in ASSETS.items()},
        download_size=sum(s for s,_,_ in ASSETS.values()))
    return result


def verify(root):
    root=Path(root).resolve()
    for name,(size,digest,_) in ASSETS.items():
        path=(root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size!=size:
            raise ValueError('Missing or invalid streaming Kokoro asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest()!=digest:
                raise ValueError('Streaming Kokoro checksum mismatch: '+name)
