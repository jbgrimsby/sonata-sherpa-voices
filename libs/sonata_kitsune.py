"""Pinned, upstream-only Kitsune V1 download and inference contract."""
ID = 'kitsune-tts-v1-pt-br'
MODEL_REV = '5dc1d97844fc70b90a99c001a9895208f57714db'
SOURCE_REV = '0385453ed5d189f4662eb519d048b7f68af4d30c'
REVISION = 'kitsune-v1-' + MODEL_REV + '-v1'
BASE = 'https://huggingface.co/Heitorkk2/Kitsune-TTS-V1/resolve/' + MODEL_REV
SOURCE = 'https://raw.githubusercontent.com/Heitorkk2/Kitsune-TTS/' + SOURCE_REV
SPEAKERS = ['Emilia', 'Frieren', 'ZeroTwo', 'Violet', 'Hiro']
# The upstream reduced symbol order is part of the trained graph's contract.
# Adapted from kitsune/data/symbols.py, GPL-3.0-only; see the bundled notice.
SYMBOLS = ('_' + ';:,.!?¡¿—…"«»“” ' + 'aãeẽiĩoõuũɛɔæœyøʌɑəɪʊɐɚɜᵻ'
           + 'pbtdkgfvszʃʒçxrmnɲŋlʎjhwθðɹɡɾ' + 'ˈˌː̃')
ASSETS = {
    'kitsune39M.onnx': (BASE + '/kitsune39M.onnx', 121070514, '7a43c36e8a3c2380e536f3ac6cc5a8859b92e9d48d8013f512dd48bf49106eaa'),
    'model_config.json': (BASE + '/model_config.json', 1123, 'e2714b27b5c1c7be20eb4c60db180ef3b9894bcef2d9a8fd710b73e1fc2257c3'),
    'MODEL_CARD.md': (BASE + '/README.md', 8538, '34d4dde6fa762821e0fb66ba7fecbf2f83dc9366bd02d7694fb8cedfe3436523'),
    'SOURCE-LICENSE.txt': (SOURCE + '/LICENSE', 35149, '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'),
    'SOURCE-README.md': (SOURCE + '/README.md', 9289, 'e9b5fb58c12e5a660e1e34d66a9f744dd869140462e278bd676bdac63a28b476'),
}


def offer():
    return dict(id=ID, name='Kitsune TTS V1', engine='Kitsune',
        language='Portuguese (Brazil)', lang='pt_BR', quality='V1, five fixed speakers',
        speakers=5, speaker_names=SPEAKERS[:], speaker_ids=list(range(5)),
        kitsune_native=True, model_revision=REVISION,
        required_components={'kitsune': 1},
        required_files={name: size for name, (_, size, _) in ASSETS.items()},
        url='https://huggingface.co/Heitorkk2/Kitsune-TTS-V1/tree/' + MODEL_REV,
        source='Kitsune TTS by Heitorkk2. Five Brazilian Portuguese fixed voices. '
               'Files download directly from the pinned upstream repositories when you choose Install; '
               'Sonata does not host or bundle the model weights or reference recordings.',
        license='Weights and synthetic dataset: author-declared GPL-3.0. Code: GPL-3.0-only. '
                'Upstream describes transfer from VCTK (CC BY 4.0) and synthetic voice cloning '
                'with OmniVoice and XTTS. The underlying human reference-voice permissions '
                'have not been independently verified by Sonata. These are the published '
                'upstream notices, not a separate rights-clearance claim. Review the model '
                'card and source notices before downloading or using the voices.',
        notes='Select one of the five voices in Speaker. CPU ONNX; no PyTorch. '
              'Initial model loading takes several seconds.',
        files=[dict(path=name, url=url, size=size, sha256=digest)
               for name, (url, size, digest) in ASSETS.items()])


def profile(item):
    return dict(id=ID, catalog_id=ID, catalog_engine='Kitsune', name=item['name'],
        display_language=item['language'], language='pt_BR', engine='phoonnx',
        pipeline='kitsune_onnx', model='kitsune39M.onnx', model_config='model_config.json',
        sample_rate=22050, speakers={str(i): name for i, name in enumerate(SPEAKERS)},
        default_speaker=1, quality=item['quality'], model_revision=REVISION,
        components={'kitsune': 1}, license=item['license'], source=item['source'])
