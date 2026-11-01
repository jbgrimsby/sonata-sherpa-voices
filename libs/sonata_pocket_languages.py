"""Lightweight Pocket model/language and reference-bank contracts.

No inference library is imported while NVDA registers its settings panels.
Saved KV states are scoped to the target checkpoint family, never shared across
languages or 6/24-layer architectures. English sizes share their original library.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

ADDON = Path(__file__).resolve().parents[1]
DATA = json.loads((ADDON / 'resources/pocket_language_voices.json').read_text(encoding='utf-8'))
_source_catalog = None


def source_catalog():
    global _source_catalog
    if _source_catalog is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_pocket_source_contract', ADDON / 'libs/sonata_pocket_sources.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _source_catalog = module
    return _source_catalog


def language_code(value):
    return str(value or 'en').replace('_', '-').split('-', 1)[0].lower()


def bundle_language(bundle):
    head = str(bundle).casefold().split('_', 1)[0].split('-', 1)[0]
    if head in DATA['languages']:
        return head
    return {'english': 'en', 'french': 'fr', 'german': 'de', 'italian': 'it',
            'portuguese': 'pt', 'spanish': 'es', 'hindi': 'hi',
            'indonesian': 'id', 'dutch': 'nl', 'polish': 'pl', 'czech': 'cs',
            'estonian': 'et', 'persian': 'fa', 'farsi': 'fa', 'turkish':'tr',
            'gujarati':'gu', 'russian':'ru', 'korean':'ko', 'greek':'el',
            'japanese':'ja', 'marathi':'mr', 'kannada':'kn', 'malayalam':'ml',
            'tamil':'ta', 'basque':'eu', 'wolof':'wo'}.get(head, '')


def preview_text(bundle, language=None):
    code = bundle_language(bundle) or (language_code(language) if language else '')
    # An older/custom installed language remains a cloning target. Never
    # substitute English preview speech where native preview text is unknown.
    return DATA['preview_text'].get(code, '')


def discover(roots):
    """One descriptor per installed root, not per English variant profile."""
    found = {}
    for root in map(Path, roots):
        if not root.is_dir():
            continue
        for config in root.rglob('voice.json'):
            if '.sonata-model-update-backups' in config.parts or any(
                    p.endswith(('-installing', '.staging')) for p in config.parts):
                continue
            try:
                meta = json.loads(config.read_text(encoding='utf-8'))
                if meta.get('engine') != 'pocket_native':
                    continue
                folder = config.parent.resolve()
                model = (folder / meta.get('model_dir', 'onnx')).resolve()
                tokenizer = (folder / meta.get('tokenizer', 'tokenizer.model')).resolve()
                if not model.is_relative_to(folder) or not tokenizer.is_relative_to(folder):
                    continue
                if not (model / 'bundle.json').is_file() or not tokenizer.is_file() or not any(model.glob('*.onnx')):
                    continue
                bundle_meta = json.loads((model / 'bundle.json').read_text(encoding='utf-8'))
                bundle = str(meta.get('pocket_bundle') or bundle_meta.get('bundle_name') or '')
                if '/' in bundle or '\\' in bundle or bundle in ('.', '..'):
                    continue
                lang = bundle_language(bundle) or language_code(meta.get('language', 'und'))
                found.setdefault(os.path.normcase(str(folder)), {
                    'root': folder, 'models_dir': model, 'tokenizer': tokenizer,
                    'bundle': bundle, 'language': lang,
                    'language_name': str(meta.get('display_language') or DATA['languages'].get(lang, lang)),
                    'name': str(meta.get('name') or folder.name),
                })
            except (OSError, ValueError, TypeError):
                continue
    return sorted(found.values(), key=lambda x: (x['language'] != 'en', x['language'], x['name'].casefold()))


def available(bundle, include_other=False):
    lang = bundle_language(bundle)
    rows = [dict(v) for v in DATA['voices'] if v['bundle'] == bundle and
            (include_other or v['reference_language'] == lang)]
    if lang == 'en' and include_other:
        for reference in DATA['references']:
            row = dict(reference, bundle=bundle)
            if offered_in_source_catalog(row):
                row.pop('local_file', None)
            # Public duplicates are no longer embedded NPY payloads. Explicit
            # cross-language callers still encode the genuine original with
            # their selected target, using held gated sources when necessary.
            rows.append(row)
    return rows


def starter_assets(bundle):
    from types import SimpleNamespace
    contract = SimpleNamespace(DATA=DATA, available=available, bundle_language=bundle_language)
    # Keep genuine unavailable/gated originals we already lawfully bundle.
    # Public catalog duplicates are optional downloads, not extra defaults.
    remaining = [r for r in available(bundle) if not source_catalog().offered(r, contract)]
    return remaining or source_catalog().bootstrap(bundle, contract)


def offered_in_source_catalog(item):
    from types import SimpleNamespace
    return source_catalog().offered(item, SimpleNamespace(DATA=DATA, available=available, bundle_language=bundle_language))


def metadata_path(bank):
    return Path(bank).with_suffix('.pocket-voice.json')


def recording_suffix(item):
    from urllib.parse import urlsplit
    path = item.get('archive_member') or urlsplit(item.get('url', '')).path
    extension = Path(path).suffix.lower()
    if extension not in ('.wav', '.mp3', '.flac'):
        raise ValueError('Unsupported Pocket reference recording format')
    return extension


def write_metadata(bank, bundle, item=None):
    item = item or {}
    record = {'revision': 1, 'target_bundle': bundle,
              'target_language': item.get('target_language') or bundle_language(bundle) or 'und',
              'reference_language': item.get('reference_language', 'unspecified'),
              'synthetic_reference': bool(item.get('synthetic')),
              'source': item.get('source', 'User-selected recording'),
              'source_url': item.get('url', item.get('source_url', '')),
              'license': item.get('license', 'User-provided recording; permission is the user\'s responsibility')}
    for key in ('id', 'attribution', 'source_revision', 'sha256', 'language_status', 'language_evidence',
                'language_probability', 'language_confidence', 'recording_locale', 'notes', 'rights_note', 'processed', 'archive_member', 'normalize_peak'):
        if item.get(key) is not None:
            record[key] = item[key]
    path = metadata_path(bank)
    temporary = path.with_suffix(path.suffix + '.tmp')
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def download(item, target, opener, cancel_check=None):
    """Pinned assets are checked before use, including non-LFS MP3 prompts."""
    def cancelled():
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket reference download cancelled')
    cancelled()
    if item.get('local_file'):
        source = (ADDON / item['local_file']).resolve()
        root = (ADDON / 'resources/pocket_language_references').resolve()
        if (not source.is_relative_to(root) or source.stat().st_size != item['bytes'] or
                hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']):
            raise ValueError('Bundled Pocket reference failed verification')
        shutil.copy2(source, target)
        return
    import urllib.request
    req = urllib.request.Request(item['url'], headers={'User-Agent': 'NVDA Sonata Sherpa Voices'})
    digest = hashlib.sha256()
    total = 0
    try:
        with opener(req, timeout=180) as source, Path(target).open('wb') as out:
            if item.get('archive_member'):
                # FLEURS has no permanent per-WAV URL. Stream only the bounded
                # archive prefix needed for this exact checked member; never
                # extract paths or download a whole language archive to disk.
                import gzip
                import tarfile
                from pathlib import PurePosixPath
                name = item['archive_member']
                member_path = PurePosixPath(name)
                if member_path.is_absolute() or '..' in member_path.parts or '\\' in name:
                    raise ValueError('Unsafe Pocket reference archive member')
                class BoundedReader:
                    def __init__(self, stream, limit):
                        self.stream, self.remaining = stream, limit
                    def read(self, size=-1):
                        cancelled()
                        if self.remaining <= 0:
                            raise ValueError('Pocket reference archive exceeds its scan budget')
                        block = self.stream.read(min(self.remaining, size if size >= 0 else 1024 * 1024))
                        self.remaining -= len(block)
                        return block
                compressed = BoundedReader(source, 64 * 1024 * 1024)
                with gzip.GzipFile(fileobj=compressed) as expanded:
                    with tarfile.open(fileobj=BoundedReader(expanded, 32 * 1024 * 1024), mode='r|') as archive:
                        stream = None
                        for member in archive:
                            if member.name == name:
                                if not member.isfile() or member.size != item['bytes'] or member.size > 16 * 1024 * 1024:
                                    raise ValueError('Invalid Pocket reference archive member')
                                stream = archive.extractfile(member)
                                break
                        if stream is None:
                            raise ValueError('Pocket reference not found in archive')
                        while block := stream.read(1024 * 1024):
                            cancelled()
                            digest.update(block)
                            total += len(block)
                            out.write(block)
            else:
                while block := source.read(1024 * 1024):
                    cancelled()
                    total += len(block)
                    if total > item.get('bytes', 16 * 1024 * 1024):
                        raise ValueError('Pocket reference exceeds its pinned size')
                    digest.update(block)
                    out.write(block)
        cancelled()
        if total < 1 or ('bytes' in item and total != item['bytes']) or ('sha256' in item and digest.hexdigest() != item['sha256']):
            raise ValueError('Pocket reference failed checksum verification')
    except Exception:
        Path(target).unlink(missing_ok=True)
        raise


def prepare_reference(item, recording, folder):
    """Explicit source-specific gain only; never modify a user's recording."""
    if 'normalize_peak' not in item:
        return Path(recording)
    import numpy as np
    import soundfile as sf
    target = item['normalize_peak']
    if type(target) not in (int, float) or not .1 <= target <= .99:
        raise ValueError('Invalid reference normalization target')
    info = sf.info(str(recording))
    if info.duration > 30 or info.channels not in (1, 2):
        raise ValueError('Reference normalization exceeds the bounded source contract')
    signal, rate = sf.read(str(recording), dtype='float32')
    if not signal.size or not np.isfinite(signal).all():
        raise ValueError('Reference normalization requires finite speech')
    peak = float(np.max(np.abs(signal)))
    if peak < .00001:
        raise ValueError('Reference is silent; gain cannot restore speech')
    if peak >= target:
        return Path(recording)
    output = Path(folder) / 'gain-normalized-reference.wav'
    sf.write(str(output), signal * (target / peak), rate, subtype='FLOAT')
    return output


def install_bank(item, destination, bundle, opener, engine=None, cancel_check=None):
    """Create a bank atomically. The caller owns the target engine lifetime."""
    if cancel_check and cancel_check():
        raise InterruptedError('Pocket voice operation cancelled before installation')
    destination = Path(destination)
    if item.get('kind') in ('state', 'bundled') and item['bundle'] != bundle:
        raise ValueError('This saved voice belongs to a different Pocket model')
    if destination.exists() or any(destination.with_suffix(s).exists() for s in ('.npy', '.safetensors')):
        raise FileExistsError('A voice with this name is already installed')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pocket-reference-', dir=destination.parent) as folder:
        raw = Path(folder) / ('reference' + recording_suffix(item)) if item['kind'] == 'recording' else Path(folder) / 'unused.wav'
        candidate = Path(folder) / destination.name
        if item['kind'] == 'bundled':
            source = ADDON / 'resources/pocket_starters' / item['file']
            if source.stat().st_size != item['bytes'] or hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']:
                raise ValueError('Bundled Pocket bank failed verification')
            shutil.copy2(source, candidate)
        elif item['kind'] == 'state':
            download(item, candidate, opener, cancel_check)
        else:
            if engine is None:
                raise ValueError('A matching Pocket encoder is required')
            download(item, raw, opener, cancel_check)
            import numpy as np
            prepared = prepare_reference(item, raw, folder)
            if cancel_check and cancel_check():
                raise InterruptedError('Pocket voice operation cancelled before encoding')
            value = engine.encode_voice(str(prepared))
            if not isinstance(value, np.ndarray) or value.ndim != 3 or value.shape[0] != 1 or value.shape[1] < 1 or value.shape[-1] != engine.conditioning_dim or not np.isfinite(value).all():
                raise ValueError('The target-model encoder produced an invalid voice bank')
            np.save(candidate, value)
            check = np.load(candidate, allow_pickle=False)
            if check.shape != value.shape or check.dtype != value.dtype:
                raise ValueError('The saved Pocket bank failed validation')
        # Pinned states are validated against their actual main graph by the
        # preview/driver importer, not reinterpreted as arbitrary embeddings.
        write_metadata(candidate, bundle, item)
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket voice operation cancelled before installation')
        # Windows rename refuses an existing destination, including a bank
        # created by another operation while this reference was downloading.
        os.rename(candidate, destination)
        os.replace(metadata_path(candidate), metadata_path(destination))
    return destination
