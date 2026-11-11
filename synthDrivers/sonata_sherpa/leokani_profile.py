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
TERMS = ('Pinned model files include Creative Commons Attribution-NonCommercial 4.0 '
         'International (CC BY-NC 4.0): noncommercial use, with attribution, licence and '
         'change notices preserved. Leokani-tts by Milliwatt Labs. '
         'The publisher also offers the Milliwatt Labs Model License 1.0, effective '
         'November 8, 2026, for Leokani 7M Dala/Pono and 4.5M. Under that alternative, '
         'personal, research, education and nonprofit use is free without registration. '
         'Commercial use requires free one-time registration and a yearly revenue report; '
         'up to US$1 million annual revenue from products/services using the models is '
         'free, with an annual fee above that and a free first year over the threshold. '
         'Sharing requires the licence or its link. Consent, no impersonation/deception '
         'and watermark-preservation rules apply; see the full licence and terms at '
         'https://milliwattlabs.com/license/ and https://milliwattlabs.com/terms/. '
         'Do not assume unrestricted workplace use. The publisher explicitly preserves '
         'CC BY-NC for copies downloaded before November 8; do not infer that date '
         'exemption for later downloads merely from an older repository revision. '
         'This description does not replace the pinned notices or automatically select '
         'different licence terms for you. '
         'Training speech was generated with hexgrad/Kokoro-82M (Apache-2.0). '
         'Read downloaded MODEL-LICENSE.txt, MODEL-CARD.md and teacher notice. '
         'One fixed American English female voice; not voice cloning. Sonata supplies its own '
         'eSpeak/ONNX adapter and model-specific quiet-tail cleanup. No warranty or endorsement.')

PONO_ID = 'leokani-7m-pono-en-fp32'
DALA_SMALL_ID = 'leokani-4p5m-dala-en-int8'
PONO_BASE = 'https://huggingface.co/milliwattlabs/leokani-tts-7M/resolve/59e9ecbc9cf72384bf47dcdd1144561398bb7aa1'
DALA_SMALL_BASE = 'https://huggingface.co/milliwattlabs/leokani-tts-4.5M/resolve/28d74ad49297e994568dd85791101344e51550ce'


def _additional_assets(base, graph, size, digest, config_size, config_digest, card_size, card_digest, prefix=''):
    return {
        graph: (size, digest, base+'/'+prefix+graph),
        'config.json': (config_size, config_digest, base+'/'+prefix+'config.json'),
        'MODEL-LICENSE.txt': (19347, ASSETS['MODEL-LICENSE.txt'][1], base+'/LICENSE'),
        'MODEL-CARD.md': (card_size, card_digest, base+'/README.md'),
        'Kokoro-82M-Apache-2.0.txt': (11358, ASSETS['Kokoro-82M-Apache-2.0.txt'][1], base+'/licenses/Kokoro-82M-Apache-2.0.txt'),
    }


MODELS = {
    MODEL_ID: dict(model='leokani-tts-int8.onnx', name='Leokani 7M English', speaker='American female',
                   quality='7M INT8 fixed voice', revision=MODEL_REVISION, assets=ASSETS,
                   url='https://huggingface.co/milliwattlabs/leokani-tts-7M'),
    PONO_ID: dict(model='leokani-tts.onnx', name='Leokani 7M Pono English', speaker='Pono — American male',
                  quality='7M FP32 fixed male voice', revision='leokani-59e9ecbc-pono-fp32-sonata1',
                  url='https://huggingface.co/milliwattlabs/leokani-tts-7M/tree/59e9ecbc9cf72384bf47dcdd1144561398bb7aa1/pono',
                  assets=_additional_assets(PONO_BASE, 'leokani-tts.onnx', 28418086,
                      '0bcceb441983448db3b4cf7d44cfb807f865d9e79cc4180e4ca71704c683d62f', 2361,
                      'd07e8c3f03ccf5da05aaebed0b06b19b10018e35f051fd4123083b0bf16d39ce', 12688,
                      '0f6661fe05fe48f1a49ef2cd4445bcc57395fb9df58ee4945096d811cab6c59d', 'pono/')),
    DALA_SMALL_ID: dict(model='leokani-tts-int8.onnx', name='Leokani 4.5M Dala English', speaker='Dala — American female',
                        quality='4.5M INT8 fixed female voice', revision='leokani-28d74ad4-dala45-int8-sonata1',
                        url='https://huggingface.co/milliwattlabs/leokani-tts-4.5M',
                        assets=_additional_assets(DALA_SMALL_BASE, 'leokani-tts-int8.onnx', 5143956,
                            'fafeea440bf4e38687bf32a88c320e8a6694d92eaa8f33a0750fc3207209f3e8', 2461,
                            '23c01c6783131ff6e8568b1d23c18481dfe8ddf174d956e78bbc1ec26976c8ae', 8943,
                            '7a296ac16137cc5944bcea45c74c493ed207c48391f0f544315aa065d01b02f5')),
}


def contract(model_id=MODEL_ID):
    try:
        return MODELS[model_id]
    except (KeyError, TypeError):
        raise ValueError('Unsupported Leokani model identity') from None


def profile(model_id=MODEL_ID):
    item = contract(model_id)
    terms = TERMS if model_id == MODEL_ID else TERMS.replace(
        'One fixed American English female voice;', 'One fixed American English '+('male' if model_id == PONO_ID else 'female')+' voice;')
    return dict(id=model_id, catalog_id=model_id, catalog_engine='Leokani', engine='phoonnx',
        pipeline='leokani_onnx', model=item['model'], model_config='config.json',
        name=item['name'], language='en_US', languages=['en_US'],
        display_language='English (United States)', quality=item['quality'], sample_rate=24000,
        speakers={'0':item['speaker']}, default_speaker=0, model_revision=item['revision'],
        components={'leokani_onnx':1}, license=terms, source='Milliwatt Labs Leokani-tts')


def catalog_entry(model_id=MODEL_ID):
    item = contract(model_id)
    data = profile(model_id)
    data.update(engine='Leokani', language='English (United States)', lang='en-us', speakers=1,
        speaker_names=[item['speaker']], leokani_native=True,
        url=item['url'],
        required_components={'leokani_onnx':1}, required_files={n:s for n,(s,_,_) in item['assets'].items()},
        download_size=sum(s for s,_,_ in item['assets'].values()))
    return data


def verify(root, model_id=MODEL_ID):
    root = Path(root).resolve()
    for name,(size,digest,_) in contract(model_id)['assets'].items():
        path = (root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != size:
            raise ValueError('Missing or invalid Leokani asset: '+name)
        with path.open('rb') as source:
            if hashlib.file_digest(source,'sha256').hexdigest() != digest:
                raise ValueError('Leokani checksum mismatch: '+name)
