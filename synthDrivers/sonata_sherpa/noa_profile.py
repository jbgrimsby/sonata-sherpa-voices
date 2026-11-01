"""Pure pinned Noa Hebrew contract; no imports of model/runtime code."""
import hashlib
from pathlib import Path

MODEL_ID = 'vits-piper-he_IL-noa-medium'
MODEL_REVISION = 'noa-23f8e069-renikud-a59c632-v1'
VOICE_BASE = 'https://huggingface.co/thewh1teagle/piper-he-noa/resolve/23f8e06909e9a1e562a50f99df63e3785451379a'
FRONT_BASE = 'https://huggingface.co/renikud/renikud/resolve/a59c632c8cbac0f8c63f298cad77ef3a3a2547c9'
ASSETS = {
    'model.onnx': (77056101, '83b18c0b8fad6ac00fcea5c5bdf3c1fdbec182f9eadad9f97bc423ab4e22be7d', VOICE_BASE+'/he_IL-noa-medium.onnx'),
    'model.onnx.json': (5048, '109a7a2a0739061510f318d987e81c27ba81ca57c9303444298f712f71b1082c', VOICE_BASE+'/he_IL-noa-medium.onnx.json'),
    'MODEL_CARD': (1846, '6ac05d8d71625dd19b6fd80d8df9b80ef0ad2d93add1460a8d784dcc23a406b9', VOICE_BASE+'/README.md'),
    'renikud.onnx': (20620594, '8b881a3a8f00283d86c6d1feea44d37e09c1ea6609a4de7d820d937e7f3dbbca', FRONT_BASE+'/model.onnx'),
    'RENIKUD_MODEL_CARD': (878, '8d99a2e8587cce248781e8a7e88481fe6747c0dad8970b7d2309625f9749e7d2', FRONT_BASE+'/README.md'),
}


def profile():
    return {'id': MODEL_ID, 'catalog_id': MODEL_ID, 'catalog_engine': 'VITS / Piper',
            'engine': 'phoonnx', 'pipeline': 'piper_renikud', 'phoneme_type': 'hebrew',
            'name': 'Noa Hebrew', 'language': 'he_IL', 'display_language': 'Hebrew (Israel)',
            'quality': 'medium', 'sample_rate': 22050, 'model': 'model.onnx',
            'model_config': 'model.onnx.json', 'renikud': 'renikud.onnx',
            'speakers': {'0': 'Noa'}, 'default_speaker': 0,
            # The original two-speaker graph/map is retained, unmodified. Jim's
            # requested product route exposes its Hebrew voice, not redundant LJ.
            'acoustic_speaker_ids': {'noa': 0, 'ljspeech': 1},
            'model_revision': MODEL_REVISION, 'components': {'piper_renikud': 1},
            'license': 'CC BY 4.0 model and renikud frontend; see retained model cards and licence',
            'source': 'Noa Piper voice by thewh1teagle; renikud by Maxim Melichov, Yakov Kolani and Morris Alper; Sonata adapter'}


def catalog_entry():
    data = profile()
    data.update(engine='VITS / Piper', language='Hebrew (Israel)', lang='he-il',
                speakers=1, speaker_names=['Noa'], speaker_ids=[0], noa_native=True,
                url='https://huggingface.co/thewh1teagle/piper-he-noa',
                required_components={'piper_renikud': 1},
                required_files={name: size for name, (size, _, _) in ASSETS.items()},
                download_size=sum(size for size, _, _ in ASSETS.values()))
    return data


def verify(root):
    root = Path(root).resolve()
    for name, (size, expected, _) in ASSETS.items():
        target = (root/name).resolve()
        if not target.is_relative_to(root) or not target.is_file() or target.stat().st_size != size:
            raise ValueError('Missing or invalid Noa asset: '+name)
        with target.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError('Noa checksum mismatch: '+name)
