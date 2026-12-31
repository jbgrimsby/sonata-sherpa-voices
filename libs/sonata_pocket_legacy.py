"""Bounded legacy inventory and opaque user-data preservation;no model loading.

Only declared April conditioning can be imported. Unknown folders are preserved
as data,never interpreted as speakers. Every copy is verified before disposal.
"""
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat

MODEL_DIRS={'onnx','standard-onnx','fastdec-onnx','native-encoders','small','voices'}
CACHE_DIRS={'.sonata-pocket-variants','.sonata-pocket-kv','.sonata-pocket-bank-backups'}
_spec=importlib.util.spec_from_file_location('_legacy_pocket_filesystem',Path(__file__).with_name('sonata_filesystem.py'))
_filesystem=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(_filesystem)

def sha(path):
    with Path(path).open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()

def safe(path):
    path=Path(os.path.abspath(path))
    for part in (path,*path.parents):
        try:attributes=getattr(part.lstat(),'st_file_attributes',0)
        except FileNotFoundError:continue
        if part.is_symlink() or attributes&0x400:
            raise ValueError('Redirected legacy Pocket data;originals unchanged')
        if attributes&(0x1000|0x4000):raise ValueError('Offline or encrypted legacy data needs explicit recovery;originals unchanged')
    return path

def ordinary_file(path):
    """Do not silently lose NTFS named streams when copying opaque user files."""
    safe(path)
    if not stat.S_ISREG(path.lstat().st_mode):raise ValueError('Unsupported legacy Pocket file')
    named_streams(path)

def named_streams(path):
    if os.name!='nt':return
    from ctypes import wintypes
    class Stream(ctypes.Structure):
        _fields_=[('size',ctypes.c_longlong),('name',ctypes.c_wchar*296)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    first=kernel.FindFirstStreamW;first.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD];first.restype=wintypes.HANDLE
    next_stream=kernel.FindNextStreamW;next_stream.argtypes=[wintypes.HANDLE,ctypes.c_void_p];next_stream.restype=wintypes.BOOL
    close=kernel.FindClose;close.argtypes=[wintypes.HANDLE];close.restype=wintypes.BOOL
    row=Stream();handle=first(_filesystem.filesystem_path(path),0,ctypes.byref(row),0)
    if handle==wintypes.HANDLE(-1).value:
        error=ctypes.get_last_error()
        if error==38:return
        raise OSError(error,'Could not verify legacy file streams')
    try:
        while True:
            if row.name!='::$DATA':raise ValueError('Legacy file has named streams;originals retained for explicit import')
            if not next_stream(handle,ctypes.byref(row)):
                error=ctypes.get_last_error()
                if error!=38:raise OSError(error,'Could not finish legacy stream inspection')
                break
    finally:close(handle)

def snapshot(root):
    root=safe(root)
    if not root.is_dir():raise ValueError('Legacy user directory is unavailable')
    named_streams(root)
    result={'directories':[],'files':[]};stack=[root]
    while stack:
        current=stack.pop()
        for path in sorted(current.iterdir(),key=lambda p:p.name.casefold()):
            safe(path);name=path.relative_to(root).as_posix()
            if path.is_dir():named_streams(path);result['directories'].append(name);stack.append(path)
            else:
                ordinary_file(path);before=path.stat();digest=sha(path);after=path.stat()
                if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('Legacy user data changed during snapshot')
                result['files'].append(dict(path=name,bytes=after.st_size,sha256=digest))
    result['directories'].sort();result['files'].sort(key=lambda row:row['path'])
    return result

def user_trees(root):
    """Only formerly rejected directories outside declared model/cache roots."""
    root=safe(root);result={}
    for path in root.iterdir():
        safe(path)
        if path.is_dir() and path.name not in MODEL_DIRS:result[path.name]=snapshot(path)
    voices=safe(root/'voices')
    for path in(voices.iterdir()if voices.exists()else()):
        safe(path)
        if path.is_dir() and path.name not in CACHE_DIRS:result['voices/'+path.name]=snapshot(path)
    return result

def space(destination,required):
    destination=Path(destination)
    floor=30*1024**3 if destination.drive.upper().endswith('C:') else 0
    if shutil.disk_usage(_filesystem.filesystem_path(destination)).free<floor+required:raise ValueError('Insufficient space to preserve legacy user data;originals unchanged')

def preserve(root,destination):
    root,destination=Path(root),Path(destination);before=user_trees(root)
    space(destination,sum(r['bytes']for tree in before.values()for r in tree['files']))
    for name,tree in before.items():
        src=safe(root/name);dst=safe(destination/name)
        if dst.exists():raise ValueError('Legacy user directory conflicts with staged data')
        dst.mkdir(parents=True)
        for rel in tree['directories']:(dst/rel).mkdir(parents=True,exist_ok=True)
        for row in tree['files']:shutil.copy2(src/row['path'],dst/row['path'])
        if snapshot(dst)!=tree:raise ValueError('Legacy user directory copy did not verify')
    if user_trees(root)!=before:raise ValueError('Legacy user directory changed while preserving')
    return before

def verify_trees(root,expected):
    if user_trees(root)!=(expected or {}):raise ValueError('Preserved legacy user directories changed;rollback retained')

def inventory(previous,external=None):
    """Explicit old shared library only;no sibling/profile-wide search or names."""
    previous=safe(previous);descriptor=previous/'voice.json';ordinary_file(descriptor)
    if descriptor.stat().st_size>1024**2:raise ValueError('Legacy Pocket profile is too large')
    config=json.loads(descriptor.read_text('utf8'))
    if config.get('voice_bank_dir','voices')!='voices':raise ValueError('Custom Pocket bank directory needs explicit import before updating')
    embedded=safe(previous/config.get('model_dir','onnx')/'voices')
    if not embedded.is_relative_to(previous):raise ValueError('Pocket model bank directory escapes installed model')
    if embedded.is_dir()and any(p.suffix.lower()in('.npy','.safetensors')for p in embedded.iterdir()):
        raise ValueError('Banks embedded in the old model bundle need explicit import before updating')
    roots=[('installed',safe(previous/'voices'))]
    if external is not None:
        external=safe(external)
        if external.exists():
            if not external.is_dir():raise ValueError('Legacy Pocket library is not a directory')
            if external==roots[0][1]or external.is_relative_to(previous)or previous.is_relative_to(external):raise ValueError('Legacy shared library overlaps installed model')
            roots.append(('external',external))
    result=[];names=set()
    for kind,root in roots:
        if not root.exists():continue
        for bank in sorted(root.iterdir(),key=lambda p:p.name.casefold()):
            safe(bank)
            if bank.is_dir():
                if bank.suffix.lower()in('.npy','.safetensors'):raise ValueError('Legacy directory has an ambiguous speaker-bank name;rename or explicitly import it first')
                continue
            if bank.suffix.lower()not in('.npy','.safetensors'):continue
            ordinary_file(bank)
            if not 0<bank.stat().st_size<=2*1024**2:raise ValueError('Legacy bank exceeds bounded conditioning size;rebuild from original recording')
            if bank.stem.casefold()in names:raise ValueError('Conflicting legacy speaker names;rename or explicitly import before updating')
            names.add(bank.stem.casefold());side=bank.with_suffix('.pocket-voice.json');metadata={}
            if side.exists():
                ordinary_file(side)
                if side.stat().st_size>1024**2:raise ValueError('Invalid legacy Pocket metadata')
                metadata=json.loads(side.read_text('utf8'))
                if not isinstance(metadata,dict):raise ValueError('Legacy Pocket metadata must be an object')
            if (kind=='external'or bank.suffix.lower()=='.safetensors')and metadata.get('target_bundle')!='english_2026-04':
                raise ValueError('Legacy bank lacks exact April provenance;select its original recording for explicit rebuild')
            result.append(dict(path=bank,kind=kind,sha256=sha(bank),metadata_sha256=sha(side)if side.exists()else None))
    return result

def external_snapshot(root):
    if root is None:return None
    root=safe(root)
    if not root.exists():return None
    rows=[]
    for path in sorted(root.iterdir(),key=lambda p:p.name.casefold()):
        if path.suffix.lower()in('.npy','.safetensors')or path.name.endswith('.pocket-voice.json'):
            ordinary_file(path);rows.append(dict(name=path.name,bytes=path.stat().st_size,sha256=sha(path)))
    return dict(path=str(root),files=rows)
