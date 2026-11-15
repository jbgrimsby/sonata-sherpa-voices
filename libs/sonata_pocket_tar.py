"""Bounded seek of an exact original member in an ordered, uncompressed TAR.

Probe real checksum-valid headers, never infer byte offsets from row numbers.
Every result must match the requested name and the source's ordering. PAX/GNU
long names are decoded with Python's TAR parser; no archive paths are extracted.
"""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import tarfile

LIMIT=16*1024**2


def headers(raw,start,prefix,suffix):
    result={};position=0
    while True:
        mark=raw.find(b'ustar',position)
        if mark<0:break
        position=mark+5;at=mark-257
        if at<0 or (start+at)%512 or at+512>len(raw):continue
        try:
            head=tarfile.TarInfo.frombuf(raw[at:at+512],'utf-8','surrogateescape')
            if head.type in (tarfile.XHDTYPE,tarfile.GNUTYPE_LONGNAME):
                if head.size>65536:continue
                with tarfile.open(fileobj=io.BytesIO(raw[at:at+min(65536,len(raw)-at)]),mode='r:') as tf:
                    info=tf.next()
                    if info is None:continue
                    data_offset=start+at+info.offset_data
            elif head.isfile():info=head;data_offset=start+at+512
            else:continue
        except (ValueError,tarfile.TarError,UnicodeError):continue
        name=info.name
        if (not info.isfile() or not name.startswith(prefix) or not name.endswith(suffix) or
                PurePosixPath(name).is_absolute() or '..' in PurePosixPath(name).parts or '\\' in name):continue
        header_start=start+at
        if data_offset-header_start>65536:continue
        entry=dict(name=name,bytes=info.size,header_start=header_start,data_offset=data_offset)
        prior=result.get(data_offset)
        if prior is None or header_start<prior['header_start']:result[data_offset]=entry
    return sorted(result.values(),key=lambda r:r['data_offset'])


def locate(source,member,check=lambda:None,order='lexical'):
    path=PurePosixPath(member)
    if path.is_absolute() or '..' in path.parts or '\\' in member:raise ValueError('Unsafe TAR source member')
    suffix=path.suffix
    if suffix not in ('.wav','.flac','.mp3','.ogg','.webm','.m4a'):raise ValueError('Unsupported TAR source member type')
    prefix=''
    # Exact names, not one universal numeric/space assumption. Lexical TAR
    # ordering is checked against the observed real source headers.
    if order not in ('lexical','natural'):raise ValueError('Unsupported original TAR ordering')
    def key(name):
        return tuple((1,int(p)) if p.isdigit() else (0,p) for p in re.split(r'(\d+)',name)) if order=='natural' else name
    wanted=key(member)
    low,high=0,source.total;observed={};attempted=set()
    for step in range(32):
        check()
        if high<=low:break
        guess=low if step==0 else (low+high)//2
        found=[]
        for width in (262144,1048576,4194304):
            start=max(low,guess-width//2)//512*512
            end=min(high,source.total,start+width)
            probe_key=(start,end)
            if probe_key in attempted:continue
            attempted.add(probe_key);source.seek(start);raw=source.read(end-start)
            found=headers(raw,start,prefix,suffix)
            if found:break
        if not found:raise ValueError('No bounded ordered TAR header probe could be established')
        for e in found:observed[e['data_offset']]=e
        ordered=sorted(observed.values(),key=lambda r:r['data_offset'])
        if any(key(a['name'])>=key(b['name']) for a,b in zip(ordered,ordered[1:])):
            raise ValueError('Original TAR member ordering is not suitable for bounded seek')
        matches=[e for e in found if e['name']==member]
        if matches:
            if len(matches)!=1:raise ValueError('Ambiguous original TAR member')
            e=matches[0]
            if not 0<e['bytes']<=LIMIT or e['data_offset']+e['bytes']>source.total:
                raise ValueError('Original TAR member exceeds bounded audio limits')
            source.seek(e['header_start']);binding=source.read(e['data_offset']-e['header_start'])
            return dict(e,header_sha256=hashlib.sha256(binding).hexdigest())
        lower=[e for e in found if key(e['name'])<wanted];upper=[e for e in found if key(e['name'])>wanted]
        previous=(low,high)
        if lower:
            e=lower[-1];low=max(low,e['data_offset']+((e['bytes']+511)//512)*512)
        if upper:high=min(high,upper[0]['header_start'])
        if previous==(low,high):break
    raise ValueError('Exact original TAR member not located within bounded probes')


def download(item,target,opener,cancel_check,range_factory):
    target=Path(target)
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket TAR reference download cancelled')
    try:
        check();source=range_factory(item['url'],opener,check)
        info=locate(source,item['archive_member'],check,item.get('archive_order','lexical'))
        if 'bytes' in item and item['bytes']!=info['bytes']:raise ValueError('TAR member size differs from publisher metadata')
        expected=item.get('archive_metadata_expected')
        if expected:
            # ParCzech's row-to-member mapping was reconstructed. Bind the
            # adjacent original JSON to speaker/token/span metadata before use,
            # not merely to the inferred numeric audio filename.
            metadata_member=item['archive_metadata_member']
            start=max(0,info['header_start']-65536)//512*512
            source.seek(start);raw=source.read(info['header_start']-start)
            matches=[e for e in headers(raw,start,'','.json') if e['name']==metadata_member]
            if len(matches)!=1:raise ValueError('Original TAR metadata identity cannot be established')
            e=matches[0]
            if not 0<e['bytes']<=65536:raise ValueError('Oversized original member metadata')
            source.seek(e['data_offset']);metadata=json.loads(source.read(e['bytes']))
            if any(metadata.get(key)!=value for key,value in expected.items()):
                raise ValueError('Original TAR metadata does not match requested speaker/span')
        source.seek(info['data_offset']);raw=source.read(info['bytes']);check()
        digest=hashlib.sha256(raw).hexdigest()
        if item.get('sha256') and item['sha256']!=digest:raise ValueError('Original TAR member checksum changed')
        target.write_bytes(raw);check()
        return dict(sha256=digest,bytes=len(raw),source_resolved_header=info,
                    verification_status='Exact original TAR name/size/header located and checked; downloaded SHA256 measured before decoding/encoding.')
    except Exception:
        target.unlink(missing_ok=True);raise
