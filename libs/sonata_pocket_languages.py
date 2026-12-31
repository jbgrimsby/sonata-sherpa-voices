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
# A new explicit checkpoint's published defaults,not a migration of the shared
# settings file or a change to any existing language/English defaults.
DATA.setdefault('model_defaults',{})['persian-v2-public-087cf633']=dict(temperature=.3,lsd_steps=4,eos_threshold=-2.)
DATA['model_defaults']['en-wer-rl-6l-202610']=dict(temperature=.3,lsd_steps=4,eos_threshold=-4.)
_source_catalog = None
_clone_reference_support = None
_africa_metadata = None


def clone_reference_support():
    """Load the pure local contract without relying on global import paths."""
    global _clone_reference_support
    if _clone_reference_support is None:
        import importlib.util
        spec=importlib.util.spec_from_file_location('_sonata_clone_reference',ADDON/'libs/sonata_pocket_clone_reference.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        _clone_reference_support=module
    return _clone_reference_support


def source_catalog():
    global _source_catalog
    if _source_catalog is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_pocket_source_contract', ADDON / 'libs/sonata_pocket_sources.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _source_catalog = module
    return _source_catalog


def _africa_contract():
    """Load packaged model metadata even when Sonata is not the active synth."""
    global _africa_metadata
    if _africa_metadata is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_pocket_africa_contract', ADDON / 'libs/sonata_africa.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _africa_metadata = module
    return _africa_metadata


def language_code(value):
    return str(value or 'en').replace('_', '-').split('-', 1)[0].lower()


def reference_seconds(bundle):
    if bundle=='persian-v2-public-087cf633':return 4.96
    if str(bundle).startswith('africa-tts-')and clone_reference_support().supported(bundle):
        return clone_reference_support().seconds(bundle)
    # Shared with the helper, but keep panel registration inference-free.
    import importlib.util
    spec = importlib.util.spec_from_file_location('_pocket_reference_policy',
        ADDON/'synthDrivers/sonata_sherpa/pocket_reference_policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.seconds(bundle)


def bundle_language(bundle):
    if str(bundle or '').startswith('africa-tts-'):
        africa = _africa_contract()
        return africa.LANGUAGES[africa.language(bundle)]['language']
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
    if str(bundle or '').startswith('africa-tts-'):
        africa = _africa_contract()
        return africa.LANGUAGES[africa.language(bundle)]['preview']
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
                public=meta.get('pocket_bundle')=='persian-v2-public-087cf633'
                graphs=model/'onnx'if public else model
                if not (model / 'bundle.json').is_file() or not tokenizer.is_file() or not any(graphs.glob('*.onnx')):
                    continue
                bundle_meta = json.loads((model / 'bundle.json').read_text(encoding='utf-8'))
                if public and(bundle_meta.get('architecture')!='persian-v2-public-growing-kv'or
                              bundle_meta.get('public_revision')!='087cf633b8f32ead9225e9621b062f76b7c328e8'):continue
                if meta.get('pocket_family')=='africa':
                    if bundle_meta.get('model_family')!='africa_tts':
                        continue
                    for target in _africa_contract().targets(folder, model, tokenizer):
                        found.setdefault(os.path.normcase(str(target['root'])),target)
                    continue
                bundle = str(meta.get('pocket_bundle') or bundle_meta.get('bundle_name') or '')
                if '/' in bundle or '\\' in bundle or bundle in ('.', '..'):
                    continue
                lang = bundle_language(bundle) or language_code(meta.get('language', 'und'))
                found.setdefault(os.path.normcase(str(folder)), {
                    'root': folder, 'models_dir': model, 'tokenizer': tokenizer,
                    'bundle': bundle, 'language': lang,
                    'language_name': str(meta.get('display_language') or DATA['languages'].get(lang, lang)),
                    'name': str(meta.get('name') or folder.name),
                    'native_english': meta.get('native_recording')==1,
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


def voice_bank_state(bank):
    """Snapshot the exact logical voice a user is being asked to replace."""
    bank = Path(bank).absolute()
    paths = (bank.with_suffix('.npy'), bank.with_suffix('.safetensors'), metadata_path(bank))
    state = {}
    for path in paths:
        try:
            stat = path.stat()
            state[str(path)] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        except FileNotFoundError:
            state[str(path)] = None
    return state


def commit_voice_bank(candidate, destination, expected=None, cancel_check=None, *, retain_backup=False):
    """Publish a validated bank/rights pair, retaining the old pair on failure.

    No overwrite is permitted without the caller's confirmed pre-encoding
    snapshot. Never replace a voice changed since that confirmation.
    """
    candidate, destination = Path(candidate), Path(destination).absolute()
    current = voice_bank_state(destination)
    if expected is None:
        if any(value is not None for path, value in current.items()
                if Path(path).suffix in ('.npy', '.safetensors')):
            raise FileExistsError('A voice with this name is already installed')
        expected = current
    if current != expected:
        raise FileExistsError('The installed voice changed; confirm its replacement again')
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket voice save cancelled')
    check()
    if not candidate.is_file() or not metadata_path(candidate).is_file():
        raise ValueError('The prepared voice or its metadata is missing')
    destination.parent.mkdir(parents=True, exist_ok=True)
    recovery_parent=destination.parent
    if retain_backup and any(value is not None for value in expected.values()):
        recovery_parent=destination.parent/'.sonata-pocket-bank-backups'
        recovery_parent.mkdir(exist_ok=True)
        if recovery_parent.is_symlink() or recovery_parent.resolve().parent!=destination.parent.resolve():
            raise ValueError('Voice rollback copies must remain beside the original banks')
    recovery = Path(tempfile.mkdtemp(prefix='pocket-bank-save-', dir=recovery_parent))
    backups, changed, backup_hashes = {}, [], {}
    clean = True
    saved = False
    try:
        for index, (name, value) in enumerate(expected.items()):
            if value is not None:
                backup = recovery/str(index)
                shutil.copy2(name, backup)
                backups[Path(name)] = backup
                with backup.open('rb') as source:
                    backup_hashes[Path(name)] = hashlib.file_digest(source,'sha256').hexdigest()
        if backups:
            (recovery/'restore.json').write_text(json.dumps({
                'revision':1,'voice':destination.name,'files':[
                    {'original_name':p.name,'backup_name':b.name,
                     'sha256':hashlib.sha256(b.read_bytes()).hexdigest()}
                    for p,b in backups.items()]},indent=2)+'\n',encoding='utf8')
        check()
        if voice_bank_state(destination) != expected:
            raise FileExistsError('The installed voice changed; confirm its replacement again')
        try:
            if expected[str(destination)] is None:
                os.rename(candidate, destination)  # Refuse a newly raced bank.
            else:
                os.replace(candidate, destination)
            changed.append(destination)
            os.replace(metadata_path(candidate), metadata_path(destination))
            changed.append(metadata_path(destination))
            # One logical speaker must not leave a stale bank in another format.
            for name, value in expected.items():
                path = Path(name)
                if value is not None and path != destination and path.suffix in ('.npy', '.safetensors'):
                    path.unlink()
                    changed.append(path)
            saved = True
        except BaseException as interrupted:
            try:
                for path in reversed(changed):
                    if path in backups:os.replace(backups[path], path)
                    else:path.unlink(missing_ok=True)
            except BaseException as failure:
                clean = False  # Never discard the last recoverable old voice.
                raise RuntimeError('Voice rollback failed; recovery files retained at '+str(recovery)) from failure
            # An interruption can occur after replace/unlink but before the
            # operation is appended to changed. Never discard the last original
            # merely because that bookkeeping list reports successful rollback.
            for path, digest in backup_hashes.items():
                try:
                    with path.open('rb') as source:
                        restored = hashlib.file_digest(source,'sha256').hexdigest() == digest
                except OSError:
                    restored = False
                if not restored:
                    clean = False
            if not clean:
                interrupted.add_note('Original voice recovery retained at '+str(recovery))
            raise
    finally:
        if clean and not (saved and retain_backup and backups):shutil.rmtree(recovery)
    return destination


def recording_suffix(item):
    from urllib.parse import urlsplit
    path = item.get('archive_member') or item.get('recording_filename') or urlsplit(item.get('url', '')).path
    extension = Path(path).suffix.lower()
    if extension not in ('.wav', '.mp3', '.flac', '.webm', '.ogg', '.m4a'):
        raise ValueError('Unsupported Pocket reference recording format')
    return extension


def write_metadata(bank, bundle, item=None, *, reference_windows=None,reference_tuning=None,native_variants=None):
    item = item or {}
    record = {'revision': 1, 'target_bundle': bundle,
              'target_language': item.get('target_language') or bundle_language(bundle) or 'und',
              'reference_language': item.get('reference_language', 'unspecified'),
              'synthetic_reference': bool(item.get('synthetic')),
              'source': item.get('source', 'User-selected recording'),
              'source_url': item.get('url', item.get('source_url', '')),
              'license': item.get('license', 'User-provided recording; permission is the user\'s responsibility')}
    for key in ('id', 'attribution', 'source_revision', 'sha256', 'language_status', 'language_evidence',
                'language_probability', 'language_confidence', 'recording_locale', 'notes', 'rights_note',
                'transcript_license', 'transcript_reuse_hold', 'underlying_text_rights_note',
                'transcript_sha256_utf8', 'transcript_hash_method', 'transcript_source_pointer',
                'transcript_distribution_status', 'transcript_available_at_source',
                'metadata_license', 'metadata_license_url',
                'source_integrity', 'source_metadata_sha256', 'verification_status', 'git_blob_sha1',
                'source_index_identity', 'source_aliases', 'source_reference_language', 'original_file_sha1', 'original_bytes', 'source_original_sha1', 'source_resolved_header', 'bytes', 'public_yandex_path', 'exact_source_ranges',
                'archive_metadata_member', 'archive_metadata_expected',
                'zip_header_offset', 'zip_crc32', 'compressed_bytes',
                'processed', 'archive_member', 'archive_format', 'archive_scan_bytes', 'archive_header_offset',
                'archive_header_sha256', 'archive_data_offset', 'pcm_byte_range', 'pcm_format', 'parquet_page',
                  'recording_filename', 'normalize_peak', 'reference_duration_seconds',
                  'speaker_group', 'speaker_name', 'speaker_source', 'speaker_identity_status',
                  'speaker_evidence', 'recording_style', 'recording_style_evidence'):
        if item.get(key) is not None:
            record[key] = item[key]
    path = metadata_path(bank)
    if reference_windows is not None:
        if bundle!='english_2026-04':raise ValueError('Reference windows require the English April encoder')
        from sonata_pocket_reference_windows import bind
        record['reference_windows']=bind(bank,reference_windows)
    if reference_tuning is not None:
        record['reference_tuning']=clone_reference_support().bind(bank,bundle,reference_tuning)
    if native_variants is not None:
        from sonata_pocket_native_recording import BUNDLE,bind
        if bundle!=BUNDLE:raise ValueError('Native English payloads belong to their exact model')
        record['pocket_native_conditioning']=bind(bank,native_variants)
    temporary = path.with_suffix(path.suffix + '.tmp')
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _range_source(url,opener,check=lambda:None):
    import importlib.util
    spec=importlib.util.spec_from_file_location('_pocket_http',ADDON/'libs/sonata_pocket_http.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.HTTPRanges(url,opener,check)


def _download_zip_member(item, target, opener, cancel_check=None, inspect_members=None):
    """Read one pinned original via bounded HTTP ranges, never an entire corpus."""
    import stat
    import urllib.error
    import urllib.request
    import zipfile
    from pathlib import PurePosixPath
    member = item['archive_member']
    path = PurePosixPath(member)
    if path.is_absolute() or '..' in path.parts or '\\' in member:
        raise ValueError('Unsafe Pocket reference archive member')
    if inspect_members is None and (not 0 < item.get('bytes', 0) <= 16 * 1024**2 or len(item.get('sha256', '')) != 64):
        raise ValueError('ZIP reference requires exact bounded size and SHA256')

    class ZipCancelled(Exception):
        pass

    def cancelled():
        if cancel_check and cancel_check():
            # ZipFile treats OSError (including InterruptedError) as a damaged
            # footer. Keep cancellation distinct until outside its parser.
            raise ZipCancelled()

    target = Path(target) if target is not None else None
    try:
        cancelled()
        with zipfile.ZipFile(_range_source(item['url'],opener,cancelled)) as archive:
            if inspect_members is not None:
                result={}
                for name in inspect_members:
                    found=[entry for entry in archive.infolist() if entry.filename==name]
                    if len(found)!=1 or found[0].is_dir() or not 0<found[0].file_size<=16*1024**2:
                        result[name]={'error':'Missing, ambiguous or oversized original member'}
                    else:result[name]={'bytes':found[0].file_size}
                return result
            matches = [info for info in archive.infolist() if info.filename == member]
            if len(matches) != 1:
                raise ValueError('ZIP member missing or ambiguous')
            info = matches[0]
            mode = info.external_attr >> 16
            if (info.is_dir() or stat.S_ISLNK(mode) or info.flag_bits & 1 or
                    info.file_size != item['bytes'] or info.compress_size > 16 * 1024**2 or
                    info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise ValueError('Invalid ZIP reference member')
            digest, total = hashlib.sha256(), 0
            with archive.open(info) as source, target.open('wb') as output:
                while True:
                    cancelled()
                    block = source.read(65536)
                    if not block:
                        break
                    total += len(block)
                    if total > item['bytes']:
                        raise ValueError('ZIP reference exceeds its pinned size')
                    output.write(block)
                    digest.update(block)
            cancelled()
            if total != item['bytes'] or digest.hexdigest() != item['sha256']:
                raise ValueError('Pocket reference failed checksum verification')
    except ZipCancelled:
        if target is not None:target.unlink(missing_ok=True)
        raise InterruptedError('Pocket reference download cancelled') from None
    except Exception:
        if target is not None:target.unlink(missing_ok=True)
        raise


def _download_pinned_range(item,target,opener,cancel_check=None):
    """Pinned plain-TAR member or explicit PCM excerpt, not corpus extraction."""
    import tarfile
    import wave
    target=Path(target)
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket reference download cancelled')
    try:
        check()
        if not 0<item.get('bytes',0)<=16*1024**2 or len(item.get('sha256',''))!=64:
            raise ValueError('Range reference requires exact size/hash')
        source=_range_source(item['url'],opener,check)
        if item.get('exact_source_ranges') is True:source.prefetch=0
        if 'parquet_page' in item:
            import importlib.util
            recipe=item['parquet_page'];start,end=recipe['byte_range']
            if any(type(v)!=int for v in (start,end)) or start<0 or not 0<end-start+1<=16*1024**2:
                raise ValueError('Invalid bounded original audio page')
            spec=importlib.util.spec_from_file_location('_pocket_page',ADDON/'libs/sonata_pocket_page.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            source.seek(start);target.write_bytes(module.audio(source.read(end-start+1),recipe,check))
        elif 'pcm_byte_range' in item:
            start,end=item['pcm_byte_range'];fmt=item['pcm_format']
            rate,channels,width=fmt['sample_rate'],fmt['channels'],fmt['sample_width']
            if (any(type(v)!=int for v in (start,end,rate,channels,width)) or start<0 or end<start or
                    not 8000<=rate<=96000 or channels not in (1,2) or width not in (2,3,4) or
                    (end-start+1)%(channels*width) or not 0<end-start+1<=rate*channels*width*30):
                raise ValueError('Invalid bounded PCM excerpt')
            source.seek(start);raw=source.read(end-start+1)
            with wave.open(str(target),'wb') as out:
                out.setnchannels(channels);out.setsampwidth(width);out.setframerate(rate);out.writeframes(raw)
        else:
            offset=item['archive_header_offset'];data_offset=item['archive_data_offset']
            if type(offset)!=int or offset<0 or offset%512 or data_offset!=offset+512:
                raise ValueError('Invalid pinned TAR offset')
            source.seek(offset);header=source.read(512)
            if hashlib.sha256(header).hexdigest()!=item['archive_header_sha256']:
                raise ValueError('TAR source header changed')
            info=tarfile.TarInfo.frombuf(header,'utf-8','surrogateescape')
            if not info.isfile() or info.size!=item['bytes']:
                raise ValueError('Invalid pinned TAR member')
            source.seek(data_offset);target.write_bytes(source.read(item['bytes']))
        check()
        if target.stat().st_size!=item['bytes'] or hashlib.sha256(target.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Pocket range reference failed checksum verification')
    except Exception:
        target.unlink(missing_ok=True)
        raise


def download(item, target, opener, cancel_check=None):
    """Pinned assets are checked before use, including non-LFS MP3 prompts."""
    def cancelled():
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket reference download cancelled')
    cancelled()
    if item.get('public_yandex_path'):
        import importlib.util
        spec=importlib.util.spec_from_file_location('_pocket_public_source',ADDON/'libs/sonata_pocket_http.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        item=dict(item,url=module.public_yandex_archive(item['url'],item['public_yandex_path'],opener,cancelled))
    if item.get('source_integrity')=='ordered-tar-original':
        import importlib.util
        spec=importlib.util.spec_from_file_location('_pocket_tar_seek',ADDON/'libs/sonata_pocket_tar.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module.download(item,target,opener,cancel_check,_range_source)
    if item.get('source_integrity') in ('git-blob-sha1','zip-index-crc32','original-file-sha1','original-https','original-mp3-prefix'):
        import importlib.util
        spec=importlib.util.spec_from_file_location('_pocket_indexed',ADDON/'libs/sonata_pocket_indexed.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module.download(item,target,opener,cancel_check,_range_source)
    if item.get('archive_format')=='tar-range' or 'pcm_byte_range' in item or 'parquet_page' in item:
        return _download_pinned_range(item,target,opener,cancel_check)
    if item.get('local_file'):
        source = (ADDON / item['local_file']).resolve()
        root = (ADDON / 'resources/pocket_language_references').resolve()
        if (not source.is_relative_to(root) or source.stat().st_size != item['bytes'] or
                hashlib.sha256(source.read_bytes()).hexdigest() != item['sha256']):
            raise ValueError('Bundled Pocket reference failed verification')
        shutil.copy2(source, target)
        return
    if item.get('archive_format') == 'zip':
        return _download_zip_member(item, target, opener, cancel_check)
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
                scan_budget = item.get('archive_scan_bytes', 32 * 1024 * 1024)
                if type(scan_budget) != int or not 0 < scan_budget <= 64 * 1024**2:
                    raise ValueError('Invalid reference archive scan budget')
                if item.get('archive_format') == 'tar.xz':
                    import lzma
                    class XzReader:
                        def __init__(self):
                            self.decoder = lzma.LZMADecompressor(memlimit=64*1024**2)
                            self.buffer = bytearray()
                        def __enter__(self): return self
                        def __exit__(self,*args): pass
                        def read(self,size):
                            while len(self.buffer)<size and not self.decoder.eof:
                                cancelled()
                                chunk = compressed.read(65536) if self.decoder.needs_input else b''
                                if not chunk and self.decoder.needs_input:
                                    raise ValueError('Truncated XZ reference archive')
                                self.buffer.extend(self.decoder.decompress(chunk,max_length=65536))
                            result = bytes(self.buffer[:size])
                            del self.buffer[:size]
                            return result
                    expanded_source = XzReader()
                elif item.get('archive_format') == 'tar.bz2':
                    import bz2
                    expanded_source = bz2.BZ2File(compressed)
                else:
                    expanded_source = gzip.GzipFile(fileobj=compressed)
                with expanded_source as expanded:
                    with tarfile.open(fileobj=BoundedReader(expanded, scan_budget), mode='r|') as archive:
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


def _prepare_local_reference(item, recording, folder, cancel_check, *, _speech_scan=False):
    """Stream a selected local file into one bounded temporary reference WAV."""
    import importlib.util
    import io
    import time
    import numpy as np
    import soundfile as sf
    source=Path(recording)
    output=Path(folder)/'bounded-local-reference.wav'
    if source.resolve()==output.resolve():raise ValueError('Decoded reference must not replace the original')
    seconds=item.get('reference_duration_seconds',30)
    if type(seconds) not in (int,float) or not 1<=seconds<=30:
        raise ValueError('Invalid bounded reference duration')
    deadline=time.monotonic()+60
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket audio preparation cancelled')
        if time.monotonic()>deadline:raise ValueError('Local audio preparation exceeded its processing budget')
    def load(name):
        spec=importlib.util.spec_from_file_location('_pocket_local_'+name,ADDON/('libs/sonata_pocket_'+name+'.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
    check()
    try:
        if source.suffix.lower() in ('.m4a','.mp3'):
            intermediate=Path(folder)/'decoded-aac-reference.wav'
            source=load('mf').decode(source,intermediate,seconds=seconds+30,
                cancel_check=check,maximum_source_bytes=None)
        elif source.suffix.lower() in ('.ogg','.webm'):
            with source.open('rb') as stream:magic=stream.read(4)
            if magic==b'\x1a\x45\xdf\xa3':
                source=io.BytesIO(load('webm').opening_ogg(source,seconds=seconds+30,cancel_check=check))
            elif magic!=b'OggS':raise ValueError('Unsupported compressed reference container')
        # SoundFile seeks in the file; it does not load the whole compressed
        # source. Every read/allocation below is at most one second of PCM.
        with sf.SoundFile(source) as audio:
            if not 8000<=audio.samplerate<=96000 or audio.channels not in (1,2) or audio.frames<1:
                raise ValueError('Unsupported or empty speech reference format')
            rate=audio.samplerate;remaining=min(audio.frames,int((seconds+30)*rate));written=0
            limit=int((seconds+30 if _speech_scan else seconds)*rate);padding=int(.1*rate);window=max(1,int(.02*rate))
            tail=np.empty((0,audio.channels),dtype='float32');found=bool(_speech_scan);skipped=0
            with sf.SoundFile(str(output),'w',samplerate=rate,channels=audio.channels,format='WAV',subtype='FLOAT') as out:
                while remaining and written<limit:
                    check()
                    signal=audio.read(min(remaining,rate),dtype='float32',always_2d=True)
                    if not len(signal):break
                    if not np.isfinite(signal).all():raise ValueError('Invalid decoded reference audio')
                    remaining-=len(signal)
                    for offset in range(0,len(signal),window):
                        part=signal[offset:offset+window]
                        if not found:
                            # Very low thresholds avoid discarding quiet speech.
                            # This is leading near-silence removal, not a VAD,
                            # noise gate, internal-pause edit or normalization.
                            active=(float(np.max(np.abs(part)))>=.0001 or
                                    float(np.sqrt(np.mean(part.astype('float64')**2)))>=.00001)
                            if not active:
                                tail=np.concatenate((tail,part))[-padding:];skipped+=len(part)
                                if skipped>=30*rate:raise ValueError('Reference is silent in the first 30 seconds')
                                continue
                            found=True
                            if len(tail):out.write(tail);written+=len(tail)
                        take=min(len(part),limit-written)
                        if take:out.write(part[:take]);written+=take
                        if written>=limit:break
            if not written:raise ValueError('Reference is silent in the opening recording')
        check();return output
    except Exception:
        output.unlink(missing_ok=True);raise


def prepare_reference(item, recording, folder, cancel_check=None, local_source=False):
    """Contain all source preflight/codec work before returning to the caller."""
    import importlib.util
    spec=importlib.util.spec_from_file_location('_sonata_audio_process',ADDON/'libs/sonata_audio_process.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.prepare(item,recording,folder,cancel_check,local_source)


def _prepare_reference_in_process(item, recording, folder, cancel_check=None, local_source=False):
    """Explicit source-specific preparation; never modify original recordings."""
    if local_source:
        recording=_prepare_local_reference(item,recording,folder,cancel_check)
    elif Path(recording).suffix.lower()=='.m4a':
        import importlib.util
        spec=importlib.util.spec_from_file_location('_pocket_mf',ADDON/'libs/sonata_pocket_mf.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        output=Path(folder)/'decoded-aac-reference.wav'
        if output.resolve()==Path(recording).resolve():raise ValueError('Decoded reference must not replace the original')
        options={'seconds':30,'cancel_check':cancel_check}
        recording=module.decode(recording,output,**options)
    if Path(recording).suffix.lower() in ('.webm', '.ogg'):
        import importlib.util
        import io
        import numpy as np
        import soundfile as sf
        spec = importlib.util.spec_from_file_location('_pocket_webm', ADDON / 'libs/sonata_pocket_webm.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if Path(recording).stat().st_size > 16*1024**2:
            raise ValueError('Oversized compressed reference')
        raw = Path(recording).read_bytes()
        # Some publisher files named .webm are original Ogg/Opus containers.
        # Trust checked container magic, not their filename; do not recode the
        # source or send Ogg packets through the WebM parser.
        ogg = raw if raw.startswith(b'OggS') else module.to_ogg(raw)
        with sf.SoundFile(io.BytesIO(ogg)) as audio:
            # Codec bridge is reference-only; decoding is bounded before allocation.
            if not 8000 <= audio.samplerate <= 96000 or audio.channels not in (1, 2) or audio.frames < 1:
                raise ValueError('Unsupported bounded compressed reference audio format')
            signal = audio.read(min(audio.frames,30*audio.samplerate),dtype='float32',always_2d=True)
            rate = audio.samplerate
        if not len(signal) or not np.isfinite(signal).all():
            raise ValueError('Invalid decoded Opus reference')
        output = Path(folder) / 'decoded-opus-reference.wav'
        if output.resolve() == Path(recording).resolve():
            raise ValueError('Decoded reference must not replace the original')
        sf.write(str(output),signal,rate,subtype='FLOAT')
        recording = output
    if 'reference_duration_seconds' in item and not local_source:
        import soundfile as sf
        seconds = item['reference_duration_seconds']
        if type(seconds) not in (int, float) or not 1 <= seconds <= 30:
            raise ValueError('Invalid bounded reference duration')
        with sf.SoundFile(str(recording)) as audio:
            signal = audio.read(min(audio.frames, int(seconds * audio.samplerate)), dtype='float32', always_2d=True)
            rate = audio.samplerate
        if len(signal) == 0:
            raise ValueError('Empty bounded reference')
        output = Path(folder) / 'bounded-reference.wav'
        if output.resolve() == Path(recording).resolve():
            raise ValueError('Bounded reference must not replace the original')
        sf.write(str(output), signal, rate, subtype='FLOAT')
        recording = output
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


def install_bank(item, destination, bundle, opener, engine=None, cancel_check=None, prepared=None, commit=None):
    """Create a bank atomically. The caller owns the target engine lifetime."""
    if cancel_check and cancel_check():
        raise InterruptedError('Pocket voice operation cancelled before installation')
    destination = Path(destination)
    reference_tuning=None
    native_variants=None
    if item.get('kind') in ('state', 'bundled') and item['bundle'] != bundle:
        raise ValueError('This saved voice belongs to a different Pocket model')
    if commit is None and (destination.exists() or any(destination.with_suffix(s).exists() for s in ('.npy', '.safetensors'))):
        raise FileExistsError('A voice with this name is already installed')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='pocket-reference-', dir=destination.parent) as folder:
        raw = Path(folder) / ('reference' + recording_suffix(item)) if item['kind'] == 'recording' and prepared is None else Path(folder) / 'unused.wav'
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
            import numpy as np
            if prepared is not None:
                catalog=source_catalog()
                if (prepared.get('bundle')!=bundle or catalog.source_key(item)!=catalog.source_key(prepared['item']) or
                        item.get('id')!=prepared['item'].get('id') or
                        item.get('source_revision')!=prepared['item'].get('source_revision')):
                    raise ValueError('The audition belongs to another recording or Pocket model')
                # Preserve the checked download receipt/rights from the exact
                # source already heard; only the requested install name changes.
                item=dict(prepared['item'],name=item['name'],target_language=item.get('target_language',item.get('reference_language')))
                value=prepared['embedding']
            else:
                receipt=download(item, raw, opener, cancel_check)
                if receipt:item=dict(item,**receipt)
                elif item.get('source_index_identity'):
                    item=dict(item,bytes=raw.stat().st_size,sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),
                        verification_status='Original download passed the pinned SHA256 check before decoding/encoding.')
                # Even Install without a preview passes only a bounded generated
                # WAV to the encoder, not the original untrusted media again.
                controls=dict(item,reference_duration_seconds=min(reference_seconds(bundle),item.get('reference_duration_seconds',30)))
                item=controls
                if bundle!='english_2026-04'and clone_reference_support().supported(bundle):
                    reference,reference_tuning=clone_reference_support().prepare(bundle,raw,folder,cancel_check,
                        maximum_seconds=controls['reference_duration_seconds'],normalize_peak=controls.get('normalize_peak'))
                else:reference = prepare_reference(controls, raw, folder, cancel_check)
                value = None
            if cancel_check and cancel_check():
                raise InterruptedError('Pocket voice operation cancelled before encoding')
            if prepared is not None and bundle=='en-wer-rl-6l-202610'and (engine.bundle_dir.parent/'native-encoders').is_dir()and not prepared.get('native_variants'):
                raise ValueError('This English audition has no native Small recording data;prepare it again before installing')
            if prepared is None:
                from sonata_pocket_native_recording import BUNDLE,create_pair
                root=engine.bundle_dir.parent if bundle==BUNDLE else None
                if root is not None and(root/'native-encoders').is_dir():value,native_variants,reference=create_pair(root,reference,folder,engine,cancel_check)
                else:value = clone_reference_support().encode(engine,reference,bundle,reference_tuning)
            if not isinstance(value, np.ndarray) or value.ndim != 3 or value.shape[0] != 1 or value.shape[1] < 1 or value.shape[-1] != engine.conditioning_dim or not np.isfinite(value).all():
                raise ValueError('The target-model encoder produced an invalid voice bank')
            np.save(candidate, value)
            check = np.load(candidate, allow_pickle=False)
            if check.shape != value.shape or check.dtype != value.dtype:
                raise ValueError('The saved Pocket bank failed validation')
        # Pinned states are validated against their actual main graph by the
        # preview/driver importer, not reinterpreted as arbitrary embeddings.
        write_metadata(candidate, bundle, item,
            reference_windows=prepared.get('reference_windows')if prepared is not None else None,
            reference_tuning=prepared.get('reference_tuning')if prepared is not None else reference_tuning,
            native_variants=prepared.get('native_variants')if prepared is not None else native_variants)
        if cancel_check and cancel_check():
            raise InterruptedError('Pocket voice operation cancelled before installation')
        # The manager's existing clone save path supplies its confirmed shared
        # publisher; direct callers still cannot overwrite an installed bank.
        if commit is None:commit_voice_bank(candidate, destination, cancel_check=cancel_check)
        else:commit(candidate, destination)
    return destination
