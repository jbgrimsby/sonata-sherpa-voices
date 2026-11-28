"""Configuration contract for verified Inflect v3 model-only archives."""
import json

VOICES = ('Hope', 'Sophia', 'Cassidy', 'James', 'Jasper', 'Mark')


def configure(item, root):
    family = item.get('inflect_model')
    if family not in ('atom', 'micro', 'mini'):
        raise ValueError('Unsupported Inflect model')
    metadata = json.loads((root / 'bundle.json').read_text('utf-8'))
    if metadata != {'format': 1, 'model': family, 'sample_rate': 24000, 'speakers': list(VOICES)}:
        raise ValueError('Unsupported Inflect bundle')
    graphs = ('encoder', 'decoder') if family == 'atom' else ('tokens', 'prosody', 'spectrum')
    if family == 'mini':
        graphs += ('pitch',)
    required = {g + '.onnx' for g in graphs} | {'assets.npz', 'vocab.json', 'bundle.json',
                'LICENSE.md', 'LICENSING.md', 'LICENSE_SCOPE.json', 'PROVENANCE.json'}
    if not required <= {a['path'] for a in item['files']}:
        raise ValueError('Incomplete Inflect bundle')
    return dict(engine='phoonnx', pipeline='inflect_v3_onnx', inflect_model=family,
        model=graphs[0]+'.onnx', sample_rate=24000, inflect_files=item['files'],
        speakers={str(i): name for i, name in enumerate(VOICES)}, default_speaker=0)
