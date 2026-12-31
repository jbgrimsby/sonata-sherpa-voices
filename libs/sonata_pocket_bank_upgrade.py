"""Exact-pair Pocket library upgrade,inside an unpromoted installation only.

No live hooks or model imports at registration. April originals remain read-
only until the existing whole-model promotion transaction has completed.
"""
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

REVISION=1
SOURCE_BUNDLE='english_2026-04'
TARGET_BUNDLE='en-wer-rl-6l-202610'
TARGET_ENCODER='66b287be9e7851250ae71c9f6cf85c150ba689ef565e77ff34cb92ee5a81ac9f'
BACKUPS='.sonata-pocket-bank-backups'


def numerical_runtime():
    """Same on-demand bundled path as Pocket cloning;never at registration.

    NVDA does not ship NumPy. The Voice Manager may run before the synth or
    cloning panel has initialized their paths. Do not rely on that side effect
    or install anything into NVDA/system Python.
    """
    import sys
    folder=str(Path(__file__).resolve().parent)
    if folder not in sys.path:sys.path.insert(0,folder)
    import numpy
    return numpy


def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def variants(addon):
    spec=importlib.util.spec_from_file_location('_pocket_upgrade_variants',Path(addon)/'synthDrivers/sonata_sherpa/pocket_variants.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def legacy(addon):
    spec=importlib.util.spec_from_file_location('_pocket_legacy_upgrade',Path(addon)/'libs/sonata_pocket_legacy.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def preflight(addon,previous,external=None):
    """Inspect supported saved data before model downloads;never rebuild by name."""
    np=numerical_runtime();previous=Path(previous);helper=legacy(addon)
    helper.ordinary_file(previous/'voice.json')
    if(previous/'voice.json').stat().st_size>1024**2:raise ValueError('Legacy Pocket profile is too large')
    config=json.loads((previous/'voice.json').read_text('utf8'))
    if config.get('pocket_bundle')==TARGET_BUNDLE:
        if config.get('voice_bank_dir','voices')!='voices':raise ValueError('Custom native Pocket bank directory needs explicit recovery')
        return []
    if config.get('pocket_bundle')!=SOURCE_BUNDLE or config.get('engine')!='pocket_native':raise ValueError('Pocket upgrade source is not April')
    rows=helper.inventory(previous,external);shared=variants(addon)
    for row in rows:
        bank=row['path']
        try:value=np.load(bank,allow_pickle=False)if bank.suffix.lower()=='.npy'else shared.tensor_from_safetensors(bank,'emb')[0]
        except (KeyError,ValueError)as error:raise ValueError('Legacy KV-only state needs its explicitly selected original recording;no bank was substituted')from error
        if value.dtype!=np.float32 or value.ndim!=3 or value.shape[0]!=1 or not 0<value.shape[1]<=375 or value.shape[2]!=1024 or not np.isfinite(value).all():raise ValueError('Legacy bank is not verified finite April conditioning;rebuild from its original recording')
    helper.user_trees(previous)
    return rows


def backup_history(root,shared):
    """Opaque user recovery data,not active banks or disposable model cache."""
    root=Path(shared.filesystem_path(Path(root)/BACKUPS))
    if not root.exists():return None
    if not root.is_dir()or root.is_symlink()or getattr(root,'is_junction',lambda:False)():raise ValueError('Redirected Pocket backup history')
    inspector=legacy(Path(__file__).resolve().parents[1]);inspector.safe(root);inspector.named_streams(root)
    result=dict(directories=[],files=[])
    for path in sorted(root.rglob('*')):
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('Redirected Pocket backup history entry')
        name=path.relative_to(root).as_posix()
        inspector.safe(path)
        if path.is_dir():inspector.named_streams(path);result['directories'].append(name)
        elif path.is_file():
            inspector.ordinary_file(path);result['files'].append(dict(path=name,bytes=path.stat().st_size,sha256=digest(path)))
        else:raise ValueError('Unsupported Pocket backup history entry')
    return result


def preserve_backup_history(source,destination,shared):
    snapshot=backup_history(source,shared)
    if snapshot is None:return None
    src=Path(shared.filesystem_path(Path(source)/BACKUPS));dst=Path(shared.filesystem_path(Path(destination)/BACKUPS))
    if src.resolve()!=dst.resolve():
        dst.mkdir(exist_ok=False)
        for name in snapshot['directories']:(dst/name).mkdir(parents=True,exist_ok=True)
        for row in snapshot['files']:shutil.copy2(src/row['path'],dst/row['path'])
    if backup_history(source,shared)!=snapshot or backup_history(destination,shared)!=snapshot:raise ValueError('Pocket backup history changed during preservation')
    return snapshot


def reproject(value,source,target):
    np=numerical_runtime()
    if value.dtype!=np.float32 or value.ndim!=3 or value.shape[0]!=1 or not 0<value.shape[1]<=375 or value.shape[2]!=1024 or not np.isfinite(value).all():
        raise ValueError('Pocket upgrade requires finite original April FP32 conditioning,up to30seconds;KV-only states require rebuilding first')
    source=np.asarray(source,dtype=np.float64);target=np.asarray(target,dtype=np.float64)
    if source.shape!=(32,1024)or target.shape!=(32,1024)or not np.isfinite(source).all()or not np.isfinite(target).all():
        raise ValueError('Invalid exact-pair Pocket projection')
    u,s,vt=np.linalg.svd(source,full_matrices=False)
    if np.count_nonzero(s>s[0]*1e-12)!=32:raise ValueError('April projection is not full rank')
    latent=value.astype(np.float64)@((vt.T/s)@u.T)
    scale=float(np.linalg.norm(value))
    if not scale or np.linalg.norm(latent@source-value)/scale>2e-4:raise ValueError('Bank is outside the verified April encoder subspace')
    return (latent@target).astype('<f4')


def prepare(addon,previous,staging,external=None,expected_sources=None):
    """Prepare every bank and both native small payloads,or fail before commit."""
    np=numerical_runtime()
    previous,staging=Path(previous),Path(staging)
    if previous.resolve()==staging.resolve()or previous.parent.resolve()!=staging.parent.resolve():raise ValueError('Invalid Pocket upgrade staging')
    for root in(previous,staging):
        if root.is_symlink()or getattr(root,'is_junction',lambda:False)():raise ValueError('Pocket upgrade cannot follow a redirected model')
    config=json.loads((previous/'voice.json').read_text('utf8'))
    if config.get('pocket_bundle')==TARGET_BUNDLE and config.get('pocket_bank_upgrade')==1:return existing(previous,staging)
    if config.get('pocket_bundle')!=SOURCE_BUNDLE or config.get('engine')!='pocket_native':raise ValueError('Pocket upgrade source is not April')
    source=previous/'voices';destination=staging/'voices';destination.mkdir(exist_ok=True)
    for folder in(source,destination):
        if folder.is_symlink()or getattr(folder,'is_junction',lambda:False)():raise ValueError('Redirected Pocket bank library')
    helper=legacy(addon);inventory=preflight(addon,previous,external);banks=[row['path']for row in inventory]
    if expected_sources is not None and inventory!=expected_sources:raise ValueError('Legacy bank inventory changed during model preparation;retry with originals intact')
    if not banks:raise ValueError('No declared April banks to upgrade')
    shared=variants(addon)
    old_projection=shared.source_projection(previous/config.get('model_dir','onnx')/'mimi_encoder.onnx')
    new_projection=shared.source_projection(staging/'onnx/mimi_encoder.onnx',expected_sha256=TARGET_ENCODER)
    record=dict(revision=REVISION,source_bundle=SOURCE_BUNDLE,target_bundle=TARGET_BUNDLE,banks=[],
        external_library=helper.external_snapshot(external))
    with tempfile.TemporaryDirectory(prefix='.pocket-bank-source-',dir=shared.filesystem_path(staging))as temporary:
        temporary=Path(temporary)
        converters={size:shared.BankConverter(previous/config.get('model_dir','onnx')/'mimi_encoder.onnx',staging/'small'/size/'model.safetensors',item['width'],item['sha256'])for size,item in shared.SMALL_VARIANTS.items()}
        for entry in inventory:
            bank=entry['path']
            expected_parent=source if entry['kind']=='installed'else Path(record['external_library']['path'])
            if bank.is_symlink()or bank.resolve().parent!=expected_parent.resolve():raise ValueError('Bank escapes declared April library')
            if not 0<bank.stat().st_size<=2*1024**2:raise ValueError('April conditioning bank exceeds bounded upgrade size')
            probe=np.load(bank,allow_pickle=False,mmap_mode='r')if bank.suffix.lower()=='.npy'else shared.tensor_from_safetensors(bank,'emb')[0]
            if probe.dtype!=np.float32 or probe.ndim!=3 or probe.shape[0]!=1 or not 0<probe.shape[1]<=375 or probe.shape[2]!=1024:raise ValueError('Unsupported original April bank shape')
            del probe # Release the Windows mapping before atomic promotion.
            original=digest(bank)
            if original!=entry['sha256']:raise ValueError('Legacy bank changed after preflight')
            local=temporary/bank.name;shutil.copyfile(bank,local)
            sidecar=bank.with_suffix('.pocket-voice.json');metadata={};side_hash=None
            if sidecar.exists():
                if sidecar.is_symlink()or sidecar.stat().st_size>1024**2:raise ValueError('Invalid Pocket bank metadata')
                side_hash=digest(sidecar);metadata=json.loads(sidecar.read_text('utf8'));shutil.copyfile(sidecar,local.with_suffix('.pocket-voice.json'))
            # Existing converters preserve independently encoded short windows.
            native={}
            for size,converter in converters.items():
                path=converter.convert(local);value,_=shared.tensor_from_safetensors(path,'emb');payload=value.astype('<f4').tobytes()
                native[size]=dict(model_sha256=converter.model_hash,width=converter.width,frames=value.shape[1],sha256=hashlib.sha256(payload).hexdigest(),data=base64.b64encode(payload).decode('ascii'))
            if side_hash!=entry['metadata_sha256']:raise ValueError('Legacy metadata changed after preflight')
            value=np.load(local,allow_pickle=False)if local.suffix.lower()=='.npy'else shared.tensor_from_safetensors(local,'emb')[0]
            converted=reproject(value,old_projection,new_projection)
            output=destination/(bank.stem+'.npy')
            if output.exists():raise ValueError('Upgrade would overwrite a staged speaker')
            np.save(output,converted);new_hash=digest(output)
            # Do not retain old April arrays inside a stale reference sidecar.
            metadata.pop('reference_windows',None);metadata.pop('reference_tuning',None)
            metadata.update(target_bundle=TARGET_BUNDLE,pocket_bank_upgrade=dict(revision=REVISION,bank_sha256=new_hash,source_sha256=original,source_bundle=SOURCE_BUNDLE,native_variants=native))
            output.with_suffix('.pocket-voice.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n','utf8')
            if digest(bank)!=original or(side_hash is not None and digest(sidecar)!=side_hash):raise ValueError('April bank changed while updating;retry')
            record['banks'].append(dict(name=output.name,source_name=bank.name,source_kind=entry['kind'],source_sha256=original,source_metadata_sha256=side_hash,sha256=new_hash,metadata_sha256=digest(output.with_suffix('.pocket-voice.json'))))
    record['preserved_bank_backups']=preserve_backup_history(source,destination,shared)
    record['preserved_user_trees']=helper.preserve(previous,staging)
    for path in(source.iterdir()if source.exists()else()):
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('Redirected user bank data')
        if path.is_dir():
            if path.name not in('.sonata-pocket-variants','.sonata-pocket-kv',BACKUPS)and 'voices/'+path.name not in record['preserved_user_trees']:raise ValueError('User directory appeared during Pocket upgrade')
        elif path.suffix.lower()not in('.npy','.safetensors')and path.name not in {p.with_suffix('.pocket-voice.json').name for p in banks if p.parent==source}:
            if (destination/path.name).exists():raise ValueError('Local user metadata conflicts with an imported legacy bank')
            shutil.copyfile(path,destination/path.name)
    for row in record['banks']:
        parent=source if row.get('source_kind','installed')=='installed'else Path(record['external_library']['path'])
        bank=parent/row.get('source_name',row['name']);sidecar=bank.with_suffix('.pocket-voice.json')
        if digest(bank)!=row['source_sha256']or(digest(sidecar)if sidecar.exists()else None)!=row['source_metadata_sha256']:raise ValueError('April library changed during preparation')
    if helper.external_snapshot(external)!=record['external_library']:raise ValueError('External legacy library changed during preparation')
    if preflight(addon,previous,external)!=inventory:raise ValueError('Legacy bank inventory changed while preparing the update')
    (staging/'pocket-bank-upgrade.json').write_text(json.dumps(record,indent=2)+'\n','utf8')
    validate(staging)
    return record


def verify_previous(previous,destination,record):
    """Deletion requires every obsolete bank to match the prepared snapshot."""
    previous,destination=Path(previous),Path(destination)
    expected={r.get('source_name',r['name']):r for r in record['banks']if r.get('source_kind','installed')=='installed'}
    shared=variants(Path(__file__).resolve().parents[1])
    helper=legacy(Path(__file__).resolve().parents[1])
    helper.verify_trees(previous,record.get('preserved_user_trees'))
    helper.verify_trees(destination,record.get('preserved_user_trees'))
    external=record.get('external_library')
    if external and helper.external_snapshot(external['path'])!=external:raise ValueError('External legacy source changed;rollback retained')
    history=record.get('preserved_bank_backups')
    if backup_history(previous/'voices',shared)!=history or backup_history(destination/'voices',shared)!=history:raise ValueError('Pocket backup history changed;rollback retained')
    actual={p.name for p in((previous/'voices').iterdir()if(previous/'voices').exists()else())if p.suffix.lower()in('.npy','.safetensors')}
    if actual!=set(expected):raise ValueError('Obsolete bank inventory changed;rollback retained')
    for name,row in expected.items():
        bank=previous/'voices'/name;metadata=bank.with_suffix('.pocket-voice.json')
        if digest(bank)!=row['source_sha256']or(digest(metadata)if metadata.exists()else None)!=row['source_metadata_sha256']:raise ValueError('Obsolete source changed;rollback retained')
    metadata_names={Path(name).with_suffix('.pocket-voice.json').name for name in expected}
    for path in((previous/'voices').iterdir()if(previous/'voices').exists()else()):
        if path.is_dir()and path.name not in('.sonata-pocket-variants','.sonata-pocket-kv',BACKUPS)and 'voices/'+path.name not in record.get('preserved_user_trees',{}):raise ValueError('New user directory appeared;rollback retained')
        if path.is_file()and path.name not in expected and path.name not in metadata_names:
            target=destination/'voices'/path.name
            if not target.is_file()or digest(target)!=digest(path):raise ValueError('User recording/data not preserved;rollback retained')
    profiles={'voice.json','voice-big-standard.json','voice-big-very-fast.json','voice-small.json','voice-very-small.json','pocket-bank-upgrade.json'}
    for path in previous.iterdir():
        if path.is_dir()and path.name not in('onnx','standard-onnx','fastdec-onnx','native-encoders','small','voices')and path.name not in record.get('preserved_user_trees',{}):raise ValueError('New user model directory appeared;rollback retained')
        if path.is_file()and path.name not in profiles:
            target=destination/path.name
            if not target.is_file()or digest(target)!=digest(path):raise ValueError('User model data not preserved;rollback retained')


def validate(root):
    """Validate the complete committed library before discarding its rollback."""
    numerical_runtime()
    root=Path(root);record=json.loads((root/'pocket-bank-upgrade.json').read_text('utf8'))
    if record.get('revision')!=REVISION or record.get('source_bundle')not in(SOURCE_BUNDLE,TARGET_BUNDLE)or record.get('target_bundle')!=TARGET_BUNDLE or not record.get('banks'):raise ValueError('Invalid Pocket bank upgrade journal')
    shared=variants(Path(__file__).resolve().parents[1])
    legacy(Path(__file__).resolve().parents[1]).verify_trees(root,record.get('preserved_user_trees'))
    if backup_history(root/'voices',shared)!=record.get('preserved_bank_backups'):raise ValueError('Preserved Pocket backup history changed')
    if (root/'voices').is_symlink()or getattr(root/'voices','is_junction',lambda:False)():raise ValueError('Redirected migrated bank library')
    if len({r['name'].casefold()for r in record['banks']})!=len(record['banks']):raise ValueError('Duplicate migrated bank identity')
    for row in record['banks']:
        name=row['name']
        if Path(name).name!=name or Path(name).suffix.lower()!='.npy':raise ValueError('Unsafe Pocket bank upgrade entry')
        bank=root/'voices'/name
        if bank.is_symlink()or bank.resolve().parent!=(root/'voices').resolve()or digest(bank)!=row['sha256']or digest(bank.with_suffix('.pocket-voice.json'))!=row['metadata_sha256']:raise ValueError('Migrated Pocket bank changed')
        for size,item in shared.SMALL_VARIANTS.items():
            if shared.native_conditioning(bank,item['sha256'],item['width'])is None:raise ValueError('Missing migrated native Small data')
    return record


def existing(previous,staging):
    """Reinstall current native libraries without converting them a second time."""
    numerical_runtime()
    previous,staging=Path(previous),Path(staging);source=previous/'voices';destination=staging/'voices';destination.mkdir(exist_ok=True)
    shared=variants(Path(__file__).resolve().parents[1]);record=dict(revision=REVISION,source_bundle=TARGET_BUNDLE,target_bundle=TARGET_BUNDLE,banks=[])
    helper=legacy(Path(__file__).resolve().parents[1])
    descriptor=helper.safe(previous/'voice.json')
    if descriptor.exists():
        helper.ordinary_file(descriptor)
        if descriptor.stat().st_size>1024**2:raise ValueError('Native Pocket profile is too large')
        config=json.loads(descriptor.read_text('utf8'))
        if config.get('voice_bank_dir','voices')!='voices':raise ValueError('Custom native Pocket bank directory needs explicit recovery')
    elif previous.resolve()!=staging.resolve():raise ValueError('Existing native Pocket profile is missing')
    # Fresh native installation validates its just-created bank payloads here
    # before writing the four model profiles. It has no old voice.json yet.
    record['preserved_user_trees']=helper.user_trees(previous)if previous.resolve()==staging.resolve()else helper.preserve(previous,staging)
    for bank in sorted(source.glob('*.npy')):
        if bank.is_symlink()or bank.resolve().parent!=source.resolve():raise ValueError('Redirected existing Pocket bank')
        metadata=bank.with_suffix('.pocket-voice.json')
        if metadata.is_symlink()or metadata.stat().st_size>1024**2:raise ValueError('Invalid existing Pocket metadata')
        for item in shared.SMALL_VARIANTS.values():
            if shared.native_conditioning(bank,item['sha256'],item['width'])is None:raise ValueError('Existing English bank lacks native Small conditioning;rebuild before updating')
        metadata=bank.with_suffix('.pocket-voice.json');digest_before=digest(bank);meta_before=digest(metadata)
        if previous.resolve()!=staging.resolve():
            shutil.copyfile(bank,destination/bank.name);shutil.copyfile(metadata,(destination/bank.name).with_suffix('.pocket-voice.json'))
        record['banks'].append(dict(name=bank.name,source_sha256=digest_before,source_metadata_sha256=meta_before,sha256=digest_before,metadata_sha256=meta_before))
    known={r['name']for r in record['banks']}|{Path(r['name']).with_suffix('.pocket-voice.json').name for r in record['banks']}
    record['preserved_bank_backups']=preserve_backup_history(source,destination,shared)
    for path in source.iterdir():
        if path.is_symlink()or getattr(path,'is_junction',lambda:False)():raise ValueError('Redirected existing bank data')
        if path.is_dir():
            if path.name not in('.sonata-pocket-variants','.sonata-pocket-kv',BACKUPS)and 'voices/'+path.name not in record['preserved_user_trees']:raise ValueError('Unknown existing user bank directory')
        elif path.name not in known:
            if path.suffix.lower()=='.safetensors':raise ValueError('Unexpected legacy state in native library')
            if previous.resolve()!=staging.resolve():shutil.copyfile(path,destination/path.name)
    if not record['banks']:raise ValueError('No native English banks to preserve')
    for row in record['banks']:
        bank=source/row['name']
        if digest(bank)!=row['source_sha256']or digest(bank.with_suffix('.pocket-voice.json'))!=row['source_metadata_sha256']:raise ValueError('Native English library changed during preparation')
    (staging/'pocket-bank-upgrade.json').write_text(json.dumps(record,indent=2)+'\n','utf8');validate(staging);return record
