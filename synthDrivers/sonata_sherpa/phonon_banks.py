"""Local Gradium manager bank contract. No network, credentials or model import.

Safetensors admission matches the separately maintained manager's voice_bank
contract;schema1 descriptors add display labels without making labels identities.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct

MODEL='phonon-31m-92741c5b-q8-v1'
SHELF='sonataGradiumVoiceBanks'
MAX_BANK=4*1024**2
DIGEST=re.compile(r'[0-9a-f]{64}')


class BankError(ValueError):
    """Explicit local selection failed;never substitute a different speaker."""
    phonon_bank_error=True


def regular(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
        raise BankError('Phonon bank must be a regular local file')
    return info


def shelf(path):
    root=Path(path).absolute()
    if root.name!=SHELF:raise BankError('Invalid Phonon bank shelf')
    for parent in (root,*root.parents):
        if parent==root and not parent.exists():continue
        info=parent.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
            raise BankError('Linked Phonon bank shelf refused')
    return root


def validate_bank(data):
    try:
        if not 10<=len(data)<=MAX_BANK:raise ValueError()
        size=int.from_bytes(data[:8],'little')
        if not 2<=size<=min(8192,len(data)-9) or data[8:9]!=b'{':raise ValueError()
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result:raise ValueError()
                result[key]=value
            return result
        fields=json.loads(data[8:8+size],object_pairs_hook=unique)
        metadata=fields.pop('__metadata__',{})
        if not isinstance(metadata,dict) or any(not isinstance(v,str) for v in metadata.values()):raise ValueError()
        if set(fields)!={'speaker_wavs'}:raise ValueError()
        tensor=fields['speaker_wavs']
        if set(tensor)!={'dtype','shape','data_offsets'}:raise ValueError()
        width,code={'F32':(4,'f'),'F16':(2,'e'),'BF16':(2,'H')}[tensor['dtype']]
        shape=tensor['shape']
        if (type(shape)is not list or len(shape)not in (2,3) or
                any(type(n)is not int or n<=0 for n in shape) or
                len(shape)==3 and shape[0]!=1 or shape[-2]!=512 or shape[-1]>256):raise ValueError()
        payload=memoryview(data)[8+size:];end=math.prod(shape)*width
        offsets=tensor['data_offsets']
        if offsets!=[0,end] or any(type(n)is not int for n in offsets) or len(payload)!=end:raise ValueError()
        for (value,) in struct.iter_unpack('<'+code,payload):
            if ((value&0x7f80)==0x7f80) if code=='H' else not math.isfinite(value):raise ValueError()
    except (KeyError,AttributeError,ValueError,TypeError,OverflowError,struct.error):
        raise BankError('Invalid Phonon bank format') from None
    return hashlib.sha256(data).hexdigest()


def discover(directory):
    root=shelf(directory)
    if not root.exists():return {}
    paths=[]
    for path in root.iterdir():
        if path.suffix=='.json':
            paths.append(path)
            if len(paths)>128:raise BankError('Too many Phonon bank descriptors')
    result={}
    for path in sorted(paths):
        digest=path.stem
        if not DIGEST.fullmatch(digest) or not 0<regular(path).st_size<=4096:
            raise BankError('Invalid Phonon bank descriptor')
        value=json.loads(path.read_text('utf8'))
        if (set(value)!={'schema','model','digest','name'} or value.get('schema')!=1
                or value.get('model')!=MODEL or value.get('digest')!=digest
                or not isinstance(value.get('name'),str) or not 1<=len(value['name'])<=96
                or not value['name'].strip() or not value['name'].isprintable()):
            raise BankError('Phonon bank descriptor identity mismatch')
        target=root/(digest+'.safetensors')
        if not 10<=regular(target).st_size<=MAX_BANK:raise BankError('Invalid Phonon bank size')
        result[int(digest,16)]=value
    return result


def read_bank(directory,digest):
    if not isinstance(digest,str) or not DIGEST.fullmatch(digest):raise BankError('Invalid Phonon digest')
    root=shelf(directory);rows=discover(root)
    if int(digest,16)not in rows:raise BankError('Selected Phonon bank unavailable')
    path=root/(digest+'.safetensors');regular(path)
    with path.open('rb') as source:data=source.read(MAX_BANK+1)
    if validate_bank(data)!=digest:raise BankError('Selected Phonon bank checksum mismatch')
    return data


def choice(speaker):
    return 'Default voice' if speaker==0 else 'phonon-bank-'+format(speaker,'064x')


def labels(rows):
    result={0:'Default voice'}
    for speaker,row in rows.items():
        name=row['name']
        if name=='Default voice' or sum(r['name']==name for r in rows.values())>1:
            name+=' ['+row['digest'][:12]+']'
        result[speaker]=name
    return result


def selected(metadata):
    return (isinstance(metadata,dict) and metadata.get('catalog_id')=='phonon-31m-english-q8'
        and metadata.get('model_revision')==MODEL and metadata.get('pipeline')=='phonon_native'
        and metadata.get('engine')=='phoonnx')
