"""Pure pinned EMA Lightning Turkish catalog/installer/helper contract."""
import hashlib
from pathlib import Path

MODEL_ID = 'ema-lightning-8m-tr'
MODEL_REVISION = 'ema-bc08ba02-front174f2944-v1'
BASE = 'https://huggingface.co/fr0stb1rd/ema-lightning-web-onnx/resolve/bc08ba02f1a0de2e3b8266a8f21700a1fc298ea5'
CODE = 'https://raw.githubusercontent.com/fr0stb1rd/ema-lightning-web/174f29442e67d73ab15ab9e34412b64affd579cb'
ASSETS = {
    'text_stage.onnx': (4926920, '96d6624b4932ac4afef69986910e33e148aae3c39265c7181e2867d2b4187ca1', BASE+'/text_stage.onnx'),
    'sound_stage.onnx': (20001912, '5ceadb8c8a69d04ec0bf1e7ef17af5a84aeadd58f3c815eab9ca7d5572b88489', BASE+'/sound_stage.onnx'),
    'decoder.onnx': (12468757, '81068406edecc4252a2d0f45c617356239801dab25d16d2d63ac86eebd105fa8', BASE+'/decoder.onnx'),
    'vocab.json': (778, '95685d95b8540f7914650596f86306b975f0ca0eda74e5472bb337f0211b0261', CODE+'/vocab.json'),
    'MODEL-LICENSE.txt': (11357, 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4', CODE+'/LICENSE'),
    'MODEL-CARD.md': (934, '31c9f1dfed006dc69281eded94392a7e8a345962a416f0e93bdf2648478317a8', BASE+'/README.md'),
}
TERMS = ('Apache License 2.0. Model: EMA Lightning by Canberk Aslan (canberk7/canberkkkkkk); '
         'ONNX conversion: fr0stb1rd/ema-lightning-web. Attribution and licence notices must be '
         'preserved when redistributing. No warranty, speaker endorsement or additional voice '
         'rights are implied. Read downloaded MODEL-LICENSE.txt and MODEL-CARD.md. '
         'One fixed Turkish voice; not voice cloning. Sonata handles supported numbers/letters '
         'before synthesis; this does not promise interpretation of every technical notation.')


def profile():
    return dict(id=MODEL_ID, catalog_id=MODEL_ID, catalog_engine='EMA Lightning',
        engine='phoonnx', pipeline='ema_lightning_onnx', model='text_stage.onnx',
        name='EMA Lightning Turkish', language='tr_TR', languages=['tr_TR'],
        display_language='Turkish (Turkey)', quality='8.6M FP32', sample_rate=48000,
        speakers={'0': 'EMA Lightning'}, default_speaker=0,
        model_revision=MODEL_REVISION, components={'ema_lightning_onnx': 1}, license=TERMS,
        source='EMA Lightning by Canberk Aslan; ONNX conversion by fr0stb1rd')


def catalog_entry():
    data = profile()
    data.update(engine='EMA Lightning', language='Turkish (Turkey)', lang='tr-tr',
        speakers=1, speaker_names=['EMA Lightning'], ema_lightning_native=True,
        url='https://huggingface.co/fr0stb1rd/ema-lightning-web-onnx',
        required_components={'ema_lightning_onnx': 1},
        required_files={name: size for name, (size, _, _) in ASSETS.items()},
        download_size=sum(size for size, _, _ in ASSETS.values()))
    return data


def verify(root):
    root = Path(root).resolve()
    for name, (size, digest, _) in ASSETS.items():
        path = (root/name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != size:
            raise ValueError('Missing or invalid EMA Lightning asset: '+name)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError('EMA Lightning checksum mismatch: '+name)
