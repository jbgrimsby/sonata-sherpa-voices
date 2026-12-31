"""Model-scoped Pocket preferences and internal sampler policy, UI and driver.

No inference, downloads, voice selection or bank changes. Old global preferences
are bound once to a demonstrably selected manual model;never copied to siblings.
"""
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import threading

FIELDS = ('temperature', 'lsd_steps', 'eos_threshold')
# Solver work is an internal release policy, not a saved user preference.
LSD_STEPS = 4
SMALL = {
    'english_7m_2026-10': 'aea704a2989277c1a700abc16fb1442cb6baa2fa9ad32251ef7a5f91e4eb7d58',
    'english_2m_2026-10': '74b5fcec78f552580d54010029275beff2e2767596b780dcd3bc022beacfcc8c',
}
_LOCK = threading.RLock()
FOUR_STEP_REVISION = '64d365c78d353ddeadadf12dd2a2baaeeb7ae602+english-wer-rl-native-v2'
_FOUR_BUNDLES = None


def internal_steps(bundle):
    """Current offered contracts only;unqualified legacy keeps its original1.

    Africa is explicitly held after the matched4counterexamples. Fixed-step
    heads/graphs expose their effective1 independently of this request target.
    """
    global _FOUR_BUNDLES
    if _FOUR_BUNDLES is None:
        current = set(SMALL) | {'en-wer-rl-6l-202610', 'zh-4l-r23-20261030', 'persian-v2-public-087cf633'}
        try:
            path = Path(__file__).resolve().parents[1] / 'resources/pocket_models.json'
            if path.stat().st_size > 2 * 1024 * 1024: raise ValueError('Oversized Pocket policy catalog')
            current.update(row['pocket_bundle'] for row in json.loads(path.read_text('utf8'))['models']
                           if row.get('native_pocket') and not row.get('africa_tts'))
        except (OSError, ValueError, KeyError, TypeError):
            pass  # No unverified broad4fallback if catalog data is unavailable.
        _FOUR_BUNDLES = frozenset(current)
    return LSD_STEPS if bundle in _FOUR_BUNDLES else 1


def four_step_big_fast(metadata):
    """Historical exact-checkpoint predicate, no longer the solver-policy gate."""
    return (isinstance(metadata,dict)and metadata.get('engine')=='pocket_native'
        and metadata.get('pocket_bundle')=='en-wer-rl-6l-202610'
        and metadata.get('model_revision')==FOUR_STEP_REVISION
        and metadata.get('pocket_size')=='big'and metadata.get('pocket_runtime')=='cpp')


def model_file(legacy_path):
    path = Path(legacy_path)
    name = 'pocketModelParameters.json' if path.name == 'pocketParameters.json' else path.stem + '-models' + path.suffix
    return path.with_name(name)


def _module(name):
    path = Path(__file__).with_name(name + '.py')
    module = sys.modules.get(name)
    if module is not None:
        if Path(module.__file__).resolve() != path.resolve():
            raise ImportError('Different Sonata parameter dependency loaded; restart required')
        return module
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def defaults(bundle, metadata=None):
    values = dict(temperature=.1, lsd_steps=LSD_STEPS, eos_threshold=-2.)
    values.update(_module('sonata_pocket_languages').DATA.get('model_defaults', {}).get(bundle, {}))
    if str(bundle or '').startswith('africa-tts-'):
        values.update({k: v for k, v in _module('sonata_africa').defaults(bundle).items() if k in FIELDS})
    if bundle in SMALL:
        values.update(temperature=.3, eos_threshold=-1.)
    # Four is the internal target,not a user setting. The current Africa model
    # is NOT admitted at four:matched same-bank/received-text1vs4 diagnostics
    # collapse nso/sop/tiv short outputs. Keep its qualified one-step behavior.
    # Fixed-step exports independently report their unavoidable effective one.
    values['lsd_steps'] = internal_steps(bundle)
    return {k: values[k] for k in FIELDS}


def context(metadata):
    """Identity uses declared model/revision/route,never speaker or display text."""
    bundle = str(metadata.get('pocket_bundle') or '')
    if not bundle or metadata.get('engine') != 'pocket_native':
        raise ValueError('Pocket model identity is unavailable')
    revision = SMALL.get(bundle) or str(metadata.get('model_revision') or metadata.get('model_sha256') or 'legacy')
    route = str(metadata.get('pocket_size') or metadata.get('pocket_route') or 'default')
    runtime = str(metadata.get('pocket_runtime') or 'cpp')
    identity = dict(bundle=bundle, revision=revision, route=route, runtime=runtime)
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return dict(key=key, identity=identity)


def _read(path):
    path = Path(path)
    if model_file(path).exists():
        path = model_file(path)
    if not path.exists():
        return dict(schema=2, models={})
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError('Pocket parameter file is too large')
    data = json.loads(path.read_text('utf8'))
    if not isinstance(data, dict):
        raise ValueError('Invalid Pocket parameters')
    if data.get('schema') == 2 and not isinstance(data.get('models'), dict):
        raise ValueError('Invalid Pocket model preferences')
    if data.get('schema') not in (None, 2):
        raise ValueError('Unsupported Pocket parameter format')
    return data


def _validated(values):
    result = {}
    for key, low, high in [('temperature', 0., 2.), ('eos_threshold', -10., 0.)]:
        if key not in values:
            continue
        value = float(values[key])
        if not math.isfinite(value) or not low <= value <= high:
            raise ValueError('Invalid Pocket generation parameter: ' + key)
        result[key] = value
    return result


def _atomic(path, data):
    # On the next explicit preference save/migration, retire hidden per-model
    # solver overrides, including ones belonging to a different selected size.
    # A read is still read-only; historical legacy_original remains a receipt.
    for row in data.get('models', {}).values():
        if isinstance(row, dict) and isinstance(row.get('values'), dict):
            row['values'].pop('lsd_steps', None)
    encoded = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    if len(encoded.encode('utf8')) > 2 * 1024 * 1024:
        raise ValueError('Pocket parameter file is too large')
    path = model_file(path);path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='pocketParameters-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf8') as f:
            f.write(encoded);f.flush();os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _scoped(data):
    if data.get('schema') == 2:
        return data
    # Preserve original fields,including unknown data,without continuing global
    # overrides. A later confirmed manual selection can bind this pending legacy.
    return dict(schema=2, models={}, legacy_original=data, legacy_owner=None)


def bind_legacy(path, metadata):
    """Called only for the selected manual driver model,not language spans."""
    selected = context(metadata)
    with _LOCK:
        original = _read(path)
        if not Path(path).exists() and not model_file(path).exists():
            return False
        data = _scoped(original)
        if data.get('legacy_owner') is not None or 'legacy_original' not in data:
            return False
        previous = _validated(data['legacy_original'])
        # Never overwrite an explicit new-format edit made before activation.
        data['models'].setdefault(selected['key'], dict(identity=selected['identity'], values=previous))
        data['legacy_owner'] = selected['key']
        _atomic(path, data)
        return True


def load(path, metadata):
    selected = context(metadata);values = defaults(selected['identity']['bundle'],metadata)
    try:
        data = _read(path)
        if data.get('schema') != 2:
            return values  # Pending old global settings are not guessed/inherited.
        row = data['models'].get(selected['key'], {})
        if row and row.get('identity') != selected['identity']:
            raise ValueError('Pocket parameter identity mismatch')
        values.update(_validated(row.get('values', {})))
    except (OSError, ValueError, TypeError):
        pass  # Invalid storage never changes speech to another model or voice.
    return values


def save_many(path, changes):
    """Merge only dialog-confirmed models into fresh storage;Cancel writes none."""
    prepared = [(context(meta), _validated(values)) for meta, values in changes]
    with _LOCK:
        data = _scoped(_read(path))
        for selected, values in prepared:
            row = dict(data['models'].get(selected['key'], {}))
            if row and row.get('identity') != selected['identity']:
                raise ValueError('Pocket parameter identity mismatch')
            previous = dict(row.get('values', {}));previous.update(values)
            row.update(identity=selected['identity'], values=previous)
            data['models'][selected['key']] = row
        _atomic(path, data)


def profiles(target):
    """Bounded local descriptors for Parameters,not inference/encoder discovery."""
    root = Path(target['root']);rows = [];seen = set()
    labels = {'big': 'Big Fast', 'big-standard': 'Big', 'small': 'Small', 'very-small': 'Very small'}
    bundle = str(target.get('bundle') or '')
    african = bundle.startswith('africa-tts-')
    if african:
        # African libraries are virtual per-language roots. Resolve one exact
        # descriptor from the declared shared model owner, not a 92-file scan
        # whose first 64 entries can exclude the selected language.
        try:
            africa = _module('sonata_africa');code = africa.language(bundle)
            shared = Path(target['models_dir']).resolve().parent
            if root.resolve() != africa.bank_directory(shared, code).parent.resolve():
                return []
            primary = shared / 'voice.json'
            if primary.is_symlink() or primary.stat().st_size > 256 * 1024:
                return []
            index = json.loads(primary.read_text('utf8'))
            if not isinstance(index, dict) or index.get('pocket_family') != 'africa' or index.get('engine') != 'pocket_native':
                return []
            variants = index.get('variants')
            if isinstance(variants, dict):
                item = variants.get(code)
                name = item.get('config') if isinstance(item, dict) else None
            else:
                name = 'voice.json' if index.get('pocket_bundle') == bundle else None
            if not isinstance(name, str) or not name or any(c in name for c in '/\\:') or name in ('.', '..'):
                return []
            paths = [shared / name]
        except (OSError, ValueError, KeyError, TypeError):
            return []
    else:
        paths = sorted(root.glob('voice*.json'), key=lambda p: (p.name != 'voice.json', p.name))
    for path in paths[:64]:
        try:
            if path.is_symlink() or path.stat().st_size > 256 * 1024:
                continue
            metadata = json.loads(path.read_text('utf8'))
            if not isinstance(metadata, dict):
                continue
            if african and not (metadata.get('pocket_bundle') == bundle
                    and metadata.get('pocket_family') == 'africa'
                    and metadata.get('africa_language') == code
                    and metadata.get('language') == africa.LANGUAGES[code]['language']
                    and metadata.get('model_revision')
                    and (shared / metadata.get('model_dir', 'onnx')).resolve() == Path(target['models_dir']).resolve()
                    and (shared / metadata.get('tokenizer', 'tokenizer.model')).resolve() == Path(target['tokenizer']).resolve()):
                continue
            selected = context(metadata)
            if selected['key'] in seen:
                continue
            seen.add(selected['key'])
            variant = labels.get(metadata.get('pocket_size')) or str(metadata.get('quality') or metadata.get('pocket_route') or metadata['pocket_bundle'])
            rows.append(dict(metadata=metadata, context=selected, label=variant))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return rows
