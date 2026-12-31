"""Offline repair of one explicitly qualified factory;never discover user voices."""
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

ROOT=Path(__file__).resolve().parents[1]
BUNDLE='indonesian-6l-20261029'
CATALOG='pocket-tts-native-indonesian-6l-20261029'
REVISION='pocket-models-2026-10-29-indonesian'
NAME='FLEURS female 10069132007254861149'
SOURCE='ca2436c380ee7689fed73e94c2bbb5a917f4341b034fb76489c86ee103c5fa7c'
SOURCE_ID='fleurs:id_id:train/10069132007254861149.wav'
MODEL_FILES={'bundle.json','bos_before_voice.npy','flow_lm_main_int8.onnx','flow_lm_flow_int8.onnx','mimi_decoder_int8.onnx','mimi_encoder.onnx','text_conditioner.onnx','tokenizer.model'}

def sha(path):
    with Path(path).open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def plain(path):
    path=Path(path)
    return all(not p.is_symlink()and not(getattr(p.lstat(),'st_file_attributes',0)&0x400)for p in (path,*path.parents)if p.exists())

def record(addon):
    root=Path(addon)/'resources/pocket_factory_repairs'
    document=json.loads((root/'manifest.json').read_text('utf8'))
    if document.get('revision')!=1 or len(document.get('repairs',[]))!=1:raise ValueError('Unqualified factory repair manifest')
    row=document['repairs'][0]
    if (row.get('bundle'),row.get('catalog_id'),row.get('model_revision'),row.get('name'),row.get('source_sha256'))!=(BUNDLE,CATALOG,REVISION,NAME,SOURCE):raise ValueError('Unqualified factory repair scope')
    for value in (row['old_sha256'],row['bank']['sha256'],row['metadata']['sha256']):
        if not isinstance(value,str)or re.fullmatch('[0-9a-f]{64}',value)is None:raise ValueError('Invalid factory checksum')
    for key,suffix in [('bank','.npy'),('metadata','.pocket-voice.json')]:
        asset=row[key];path=root/asset['file']
        if asset['file']!='indonesian'+suffix or not plain(path)or not 0<asset['bytes']<=1024**2 or path.stat().st_size!=asset['bytes']or sha(path)!=asset['sha256']:raise ValueError('Factory repair asset differs')
    expected={folder+'/'+name for folder in ('onnx','standard-onnx')for name in MODEL_FILES}
    if {m['path']for m in row['models']}!=expected or len(row['models'])!=len(expected):raise ValueError('Factory target identity incomplete')
    for m in row['models']:
        path=PurePosixPath(m['path'])
        if '\\'in m['path']or len(path.parts)!=2 or path.parts[0]not in ('onnx','standard-onnx')or path.name not in MODEL_FILES or re.fullmatch('[0-9a-f]{64}',m['sha256'])is None or not isinstance(m['bytes'],int)or m['bytes']<=0:raise ValueError('Invalid factory target identity')
    return row,root

def recoverable_pair(bank,old_metadata,row):
    """Only an exact known interrupted transaction can finish metadata later."""
    root=bank.parent/'.sonata-pocket-bank-backups'
    if not root.is_dir()or not plain(root):return False
    wanted={bank.name:row['old_sha256'],bank.with_suffix('.pocket-voice.json').name:hashlib.sha256(old_metadata).hexdigest()}
    for directory in itertools.islice(root.iterdir(),256):
        receipt=directory/'restore.json'
        if not directory.is_dir()or not plain(directory)or not receipt.is_file()or not plain(receipt)or receipt.stat().st_size>65536:continue
        try:
            info=json.loads(receipt.read_text('utf8'));files=info['files']
            if info.get('revision')!=1 or info.get('voice')!=bank.name or len(files)!=2 or {r['original_name']for r in files}!=set(wanted):continue
            good=True
            for file in files:
                if re.fullmatch('[0-9]{1,3}',file['backup_name'])is None or file['sha256']!=wanted[file['original_name']]:good=False;break
                path=directory/file['backup_name']
                if not path.is_file()or not plain(path)or path.stat().st_size>1024**2 or sha(path)!=file['sha256']:good=False;break
            if good:return True
        except (KeyError,TypeError,ValueError,OSError):continue
    return False

def repair_profile(directory,addon=ROOT):
    directory=Path(directory);config_path=directory/'voice.json'
    if not directory.is_dir()or not plain(directory)or not config_path.is_file()or not plain(config_path)or config_path.stat().st_size>1024**2:return False
    config_bytes=config_path.read_bytes();config=json.loads(config_bytes.decode('utf8'))
    if not isinstance(config,dict)or (config.get('engine'),config.get('pocket_bundle'),config.get('catalog_id'),config.get('model_revision'),config.get('model_dir'))!=('pocket_native',BUNDLE,CATALOG,REVISION,'onnx'):return False
    if config.get('voice_banks',{}).get('0')!='voices/'+NAME+'.npy':return False
    supplied=directory/'starter-bank-manifest.json'
    if not supplied.is_file()or not plain(supplied)or supplied.stat().st_size>1024**2:return False
    supplied_bytes=supplied.read_bytes();library=json.loads(supplied_bytes.decode('utf8'));entries=library.get('voices',[])
    if library.get('revision')!=3 or library.get('bundle')!=BUNDLE or len(entries)!=1 or (entries[0].get('name'),entries[0].get('id'),entries[0].get('sha256'),entries[0].get('kind'))!=(NAME,SOURCE_ID,SOURCE,'recording'):return False
    bank=directory/'voices'/(NAME+'.npy');metadata=bank.with_suffix('.pocket-voice.json')
    if not all(p.is_file()and plain(p)and p.stat().st_nlink==1 and p.stat().st_size<=1024**2 for p in (bank,metadata))or bank.with_suffix('.safetensors').exists():return False
    if bank.name not in {p.name for p in bank.parent.iterdir()}:return False
    row,assets=record(addon)
    bank_sha=sha(bank)
    if bank_sha not in (row['old_sha256'],row['bank']['sha256']):return False
    old_meta=metadata.read_bytes();info=json.loads(old_meta.decode('utf8'))
    if not isinstance(info,dict)or not isinstance(info.get('reference_tuning'),dict)or (info.get('id'),info.get('sha256'),info.get('target_bundle'))!=(SOURCE_ID,SOURCE,BUNDLE):return False
    if bank_sha==row['bank']['sha256']and info['reference_tuning'].get('bank_sha256')==bank_sha:return False
    if info['reference_tuning'].get('bank_sha256')!=row['old_sha256']:
        if bank_sha==row['old_sha256']and info['reference_tuning'].get('bank_sha256')==row['bank']['sha256']:raise RuntimeError('Incomplete known factory metadata;use retained original recovery pair;left unchanged')
        return False
    recovering=bank_sha==row['bank']['sha256']
    if recovering and not recoverable_pair(bank,old_meta,row):raise RuntimeError('Incomplete known factory pair has no verified original recovery pair;left unchanged')
    for m in row['models']:
        path=directory/m['path']
        if not path.is_file()or not plain(path)or path.stat().st_size!=m['bytes']or sha(path)!=m['sha256']:return False
    new_info=json.loads((assets/row['metadata']['file']).read_text('utf8'))
    if (new_info.get('id'),new_info.get('sha256'),new_info.get('target_bundle'))!=(SOURCE_ID,SOURCE,BUNDLE)or new_info.get('reference_tuning',{}).get('bank_sha256')!=row['bank']['sha256']:raise ValueError('Factory repair provenance differs')
    spec=importlib.util.spec_from_file_location('_sonata_factory_bank_publish',Path(addon)/'libs/sonata_pocket_languages.py')
    languages=importlib.util.module_from_spec(spec);spec.loader.exec_module(languages)
    expected=languages.voice_bank_state(bank)
    info['reference_tuning']=new_info['reference_tuning']
    info['factory_reference_repair']=dict(revision=1,old_sha256=row['old_sha256'],sha256=row['bank']['sha256'],source_sha256=SOURCE,target_bundle=BUNDLE,interrupted_recovery=recovering)
    with tempfile.TemporaryDirectory(prefix='.sonata-factory-repair-',dir=bank.parent)as temporary:
        candidate=Path(temporary)/bank.name;shutil.copyfile(assets/row['bank']['file'],candidate)
        candidate.with_suffix('.pocket-voice.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        if config_path.read_bytes()!=config_bytes or supplied.read_bytes()!=supplied_bytes or sha(bank)!=bank_sha or metadata.read_bytes()!=old_meta:raise FileExistsError('Factory changed during repair;left untouched')
        # Existing publisher validates the snapshot again,rolls back errors and
        # retains the original pair with restore.json for interrupted recovery.
        languages.commit_voice_bank(candidate,bank,expected=expected,retain_backup=not recovering)
    return True

def migrate_installed(addon,voices,logger=None):
    voices=Path(voices)
    if not voices.is_dir()or not plain(voices):return 0
    count=0
    for root in voices.iterdir():
        if not root.is_dir()or not plain(root):continue
        try:count+=bool(repair_profile(root,addon))
        except Exception:
            if logger:logger.exception('Could not repair known Pocket factory;original pair or recovery copy retained')
    return count
