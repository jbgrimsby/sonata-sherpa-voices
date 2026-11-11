"""Pinned English FastDec assets and local,model-preserving installation updates.

Pure file/metadata operations: no NVDA,native libraries,NumPy or network access.
Standard and speaker data are never update targets.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

REVISION = 2
CATALOG_IDS = {'pocket-tts-native-english_2026-04-int8', 'pocket-tts-native-int8'}
ASSETS = {
    'rust': ('decoder.safetensors', 8205164, 'ab43a5000796777a5876b8ec1c71c09f08dec95d83fba9d8197e8fa33ce1fe7d'),
    'cpp': ('mimi_decoder_int8.onnx', 8242065, '38384bf1425ee7fe2acbd3edc098728f07cb1ca541e1ca4f8964609099fbdd89'),
    'cpp_original': ('mimi_decoder_original_int8.onnx', 22616918, 'c5556669a25f646b7238be3fe0e84c8ec76578d1bdd56cd76cc163433e7988f0'),
}
TERMS = ('FastDec decoder (Big Very Fast,Small and Very small only): weights CC BY 4.0; '
         'implementation MIT; Flávio Eler de Melo/fdemelo and Pocket FastDec contributors, '
         'https://huggingface.co/fdemelo/pocket-tts-fastdec-7m, revision '
         'fbe07c04deb6b74a1b8b9789fa1d9244c0e8c30b. Sonata supplies an ONNX export and native Rust port. '
         'The author discloses synthetic training with Pocket voice embeddings including Cosette and Jean '
         '(derived from noncommercial Expresso/EARS corpora),not their original recordings. '
         'See POCKET-FASTDEC-NOTICES.txt for attribution,licences and the complete disclosure.')


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def asset(addon, backend):
    name, size, expected = ASSETS[backend]
    path = Path(addon)/'resources/pocket_fastdec'/name
    if not path.is_file() or path.stat().st_size != size or digest(path) != expected:
        raise ValueError('The bundled Pocket FastDec asset is missing or corrupt: '+name)
    return path


def copy_decoder(addon, model_dir, backend='cpp'):
    source = asset(addon, backend)
    _, size, expected = ASSETS[backend]
    target = Path(model_dir)/ASSETS['cpp'][0]
    if target.is_file() and target.stat().st_size == size and digest(target) == expected:
        return False
    if target.is_symlink():
        raise ValueError('Pocket decoder must not be a symbolic link')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.fastdec-', suffix='.tmp', delete=False) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copyfile(source, temporary)
        if digest(temporary) != expected:
            raise ValueError('Pocket decoder copy verification failed')
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return True


def metadata(config, size='big'):
    result = dict(config)
    result['components'] = {**result.get('components', {}), 'pocket_fastdec': REVISION}
    result['pocket_decoder'] = 'mimi' if size == 'big' else 'fastdec'
    result['pocket_quantize'] = size == 'small'
    current = result.get('license', '')
    legacy_terms = TERMS.replace('Big Very Fast,', 'Big Fast,')
    current = current.replace(TERMS, '').replace(legacy_terms, '').strip()
    result['license'] = (current+' '+TERMS).strip()
    return result


def base_files(addon):
    return json.loads((Path(addon)/'resources/pocket_fastdec/base-files.json').read_text(encoding='utf8'))


def prepare_overlay(addon, root, destination):
    """Share verified immutable graphs; only the FastDec decoder is different.

    NTFS hardlinks avoid a second acoustic-model allocation. Filesystems without
    hardlinks use verified local copies, never another download or live rewrite.
    """
    for name, expected in base_files(addon).items():
        if not reuse_file([Path(root)/'onnx'], name, Path(destination)/name, expected):
            raise ValueError('Pocket shared graph is unavailable or corrupt: '+name)
    copy_decoder(addon, destination)


def big_profiles(config):
    base = metadata(config)
    base.update(pocket_size='big', pocket_runtime='cpp', model_dir='onnx')
    entries = dict(base.get('variants') or {'big': {'config': 'voice.json'}})
    entries.pop('big-very-fast', None)
    # Older drivers understand these four entries and ignore the extension.
    # Keeping the new key separate permits a normal add-on rollback to55.
    base['variants'] = entries
    base['pocket_english_extra_variants'] = {
        **base.get('pocket_english_extra_variants', {}),
        'big-very-fast': {'config': 'voice-big-very-fast.json'},
    }
    if 'big-standard' in entries:
        base['english_sizes'] = 3
        base['components']['english_sizes'] = 3
    fast = metadata(base, 'big-very-fast')
    fast.update(pocket_size='big-very-fast', model_dir='fastdec-onnx',
                tokenizer='onnx/tokenizer.model', quality='Big Very Fast; hybrid April graphs with FastDec')
    return base, fast


def install_notices(addon, root):
    shutil.copyfile(Path(addon)/'resources/pocket_fastdec/NOTICES.txt', Path(root)/'POCKET-FASTDEC-NOTICES.txt')


def finish_new_install(addon, root, config):
    root = Path(root)
    copy_decoder(addon, root/'onnx', 'cpp_original')
    prepare_overlay(addon, root, root/'fastdec-onnx')
    config, very_fast = big_profiles(config)
    (root/'voice-big-very-fast.json').write_text(json.dumps(very_fast, ensure_ascii=False, indent=2), encoding='utf8')
    for size in ('small', 'very-small'):
        path = root/('voice-'+size+'.json')
        value = metadata(json.loads(path.read_text(encoding='utf8')), size)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    install_notices(addon, root)
    return config


def upgrade_existing(addon, root):
    """Offline component update with rollback; return False for unrelated roots.

    Restore Big Fast's original decoder and add the separate Very Fast overlay.
    Standard files, all language-model checkpoints and every bank remain intact.
    """
    root = Path(root)
    config_path = root/'voice.json'
    if not config_path.is_file():
        return False
    config = json.loads(config_path.read_text(encoding='utf8'))
    if (config.get('engine') != 'pocket_native'
            or (config.get('catalog_id') or config.get('id')) not in CATALOG_IDS
            or config.get('pocket_bundle') != 'english_2026-04'
            or config.get('pocket_size') not in (None, 'big')
            or config.get('model_dir', 'onnx') != 'onnx'):
        return False
    target = root/'onnx'/ASSETS['cpp'][0]
    if not target.is_file():
        return False  # A broken/missing installation still needs normal repair.
    overlay = root/'fastdec-onnx'
    very_fast_path = root/'voice-big-very-fast.json'
    fast_decoder = overlay/ASSETS['cpp'][0]
    if (config.get('components', {}).get('pocket_fastdec') == REVISION
            and target.stat().st_size == ASSETS['cpp_original'][1] and digest(target) == ASSETS['cpp_original'][2]
            and very_fast_path.is_file() and fast_decoder.is_file()
            and digest(fast_decoder) == ASSETS['cpp'][2]
            and all((overlay/name).is_file() for name in base_files(addon))):
        return False
    asset(addon, 'cpp')
    asset(addon, 'cpp_original')
    base, very_fast = big_profiles(config)
    changes = {config_path: base, very_fast_path: very_fast}
    for size in ('small', 'very-small'):
        path = root/('voice-'+size+'.json')
        if path.is_file():
            value = json.loads(path.read_text(encoding='utf8'))
            if value.get('pocket_size') != size:
                raise ValueError('Pocket variant profile identity mismatch')
            changes[path] = metadata(value, size)
    notice = root/'POCKET-FASTDEC-NOTICES.txt'
    before = {p: p.read_bytes() if p.exists() else None for p in [*changes, notice]}
    if target.is_symlink() or overlay.is_symlink() or any(p.is_symlink() for p in before):
        raise ValueError('Pocket update must not replace linked metadata or decoder')
    if overlay.exists() and not very_fast_path.is_file():
        raise ValueError('Pocket decoder overlay already exists without its owning profile')
    with tempfile.TemporaryDirectory(dir=root, prefix='.fastdec-update-') as temporary:
        backup = Path(temporary)/'decoder.backup'
        shutil.copyfile(target, backup)
        staged_overlay = Path(temporary)/'new-overlay'
        prepare_overlay(addon, root, staged_overlay)
        saved_overlay = Path(temporary)/'old-overlay'
        decoder_changed = overlay_installed = overlay_saved = False
        try:
            decoder_changed = copy_decoder(addon, target.parent, 'cpp_original')
            if overlay.exists():
                os.replace(overlay, saved_overlay)
                overlay_saved = True
            os.replace(staged_overlay, overlay)
            overlay_installed = True
            install_notices(addon, root)
            # Root component marker is committed last; Standard is not included.
            for path in [p for p in changes if p != config_path]+[config_path]:
                staged = Path(temporary)/path.name
                staged.write_text(json.dumps(changes[path], ensure_ascii=False, indent=2), encoding='utf8')
                os.replace(staged, path)
        except BaseException:
            if decoder_changed:
                os.replace(backup, target)
            if overlay_installed:
                shutil.rmtree(overlay)
            if overlay_saved:
                os.replace(saved_overlay, overlay)
            for path, data in before.items():
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    restore = Path(temporary)/(path.name+'.restore')
                    restore.write_bytes(data)
                    os.replace(restore, path)
            raise
    return True


def reuse_file(roots, relative, destination, expected, size=None):
    """Reuse only a verified immutable model file; no network and no source edits."""
    if not expected:
        return False
    for root in roots:
        source = Path(root)/relative
        if not source.is_file() or source.is_symlink():
            continue
        if size is not None and source.stat().st_size != size:
            continue
        if digest(source) != expected:
            continue
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, destination)
        except OSError:
            shutil.copyfile(source, destination)
        if digest(destination) != expected:
            destination.unlink(missing_ok=True)
            raise ValueError('Reused Pocket model verification failed')
        return True
    return False


def migrate_installed(addon, voices, logger=None):
    count = 0
    if not Path(voices).is_dir():
        return count
    for root in Path(voices).iterdir():
        if not root.is_dir() or root.name.startswith('.') or root.name == '_models':
            continue
        try:
            count += bool(upgrade_existing(addon, root))
        except Exception:
            if logger:
                logger.exception('Could not complete local Pocket FastDec update; original files retained')
    return count
