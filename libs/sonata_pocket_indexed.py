"""Selected original recordings from verified publisher indexes, not corpora.

Existing SHA256-pinned downloads keep their original contract. These explicitly
labelled additional records bind either a pinned Git blob or an indexed ZIP
local header/size/CRC. Successful downloads acquire a measured SHA256 for the
saved bank; an indexed record is never called previously audio-audited.
"""
import hashlib
from pathlib import Path, PurePosixPath
import re
import struct
import zlib
from urllib.parse import urlsplit

LIMIT=16*1024**2


def _integer(value,minimum,maximum):
    if type(value) is not int or not minimum<=value<=maximum:
        raise ValueError('Invalid bounded indexed recording contract')
    return value


def download(item,target,opener,cancel_check,range_factory):
    import urllib.request
    target=Path(target)
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket reference download cancelled')
    try:
        check()
        if not re.fullmatch(r'[0-9a-f]{64}',item.get('source_metadata_sha256','')):
            raise ValueError('Indexed recording lacks its checked metadata identity')
        kind=item.get('source_integrity')
        size=_integer(item.get('bytes',LIMIT) if kind=='original-https' else item.get('bytes'),1,LIMIT)
        expected_sha=item.get('sha256')
        if expected_sha and not re.fullmatch(r'[0-9a-f]{64}',expected_sha):
            raise ValueError('Invalid recording SHA256')
        digest=hashlib.sha256();crc=0;total=0
        def consume(block,output):
            nonlocal total,crc
            check();total+=len(block)
            if total>size:raise ValueError('Indexed recording exceeds its checked size')
            digest.update(block);crc=zlib.crc32(block,crc);output.write(block)
        if kind=='original-mp3-prefix':
            # A separately labelled partial-source tier, never the whole-file
            # SHA1 contract. Keep the publisher identity and measured prefix
            # hash distinct; the complete original is NOT downloaded/hashed.
            original_size=_integer(item.get('original_bytes'),LIMIT+1,2**63-1)
            published=item.get('source_original_sha1','')
            origin=urlsplit(item['url'])
            if (origin.scheme!='https' or not origin.path.lower().endswith('.mp3') or
                    not re.fullmatch('[0-9a-f]{40}',published) or size>2*1024**2):
                raise ValueError('Invalid bounded original MP3 prefix contract')
            source=range_factory(item['url'],opener,check)
            if source.total!=original_size:raise ValueError('Original MP3 size differs from publisher metadata')
            source.prefetch=0;source.seek(0);raw=source.read(size)
            with target.open('wb') as output:consume(raw,output)
        elif kind in ('git-blob-sha1','original-file-sha1'):
            expected=item.get('git_blob_sha1' if kind=='git-blob-sha1' else 'original_file_sha1','')
            if not re.fullmatch(r'[0-9a-f]{40}',expected):raise ValueError('Invalid original Git blob identity')
            git=hashlib.sha1(b'blob '+str(size).encode('ascii')+b'\0' if kind=='git-blob-sha1' else b'')
            req=urllib.request.Request(item['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
            with opener(req,timeout=30) as response,target.open('wb') as output:
                while True:
                    check();block=response.read(min(65536,size-total+1))
                    if not block:break
                    consume(block,output);git.update(block)
            if git.hexdigest()!=expected:raise ValueError('Original Git blob checksum changed')
        elif kind=='original-https':
            # Some original per-file publisher APIs provide no audio digest.
            # This separate, explicit tier does NOT replace an existing pin.
            # HTTPS origin, stable requested file/member, bounded bytes, ZIP CRC
            # when present, decoding and newly measured SHA256 remain mandatory.
            import io
            import stat
            import zipfile
            if urlsplit(item['url']).scheme!='https':raise ValueError('Original recording requires HTTPS')
            req=urllib.request.Request(item['url'],headers={'User-Agent':'NVDA Sonata Sherpa Voices'})
            blocks=[];received=0
            with opener(req,timeout=30) as response:
                while True:
                    check();block=response.read(min(65536,LIMIT-received+1))
                    if not block:break
                    received+=len(block)
                    if received>LIMIT:raise ValueError('Original recording exceeds download budget')
                    blocks.append(block)
            raw=b''.join(blocks)
            if raw.startswith(b'PK\x03\x04'):
                if not item.get('allow_single_file_zip'):raise ValueError('Unexpected archive instead of original audio')
                member=item['archive_member'];expected_path=PurePosixPath(member)
                if expected_path.is_absolute() or '..' in expected_path.parts or '\\' in member:raise ValueError('Unsafe API ZIP member')
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    found=[i for i in archive.infolist() if i.filename==member]
                    if len(found)!=1:raise ValueError('Original API ZIP member missing or ambiguous')
                    info=found[0]
                    if info.is_dir() or stat.S_ISLNK(info.external_attr>>16) or info.flag_bits&1 or info.compress_type not in (0,8) or not 0<info.file_size<=LIMIT:
                        raise ValueError('Unsafe or oversized original API ZIP member')
                    with archive.open(info) as stream:raw=stream.read(LIMIT+1)
            if not 0<len(raw)<=LIMIT or ('bytes' in item and len(raw)!=size):raise ValueError('Original API recording size changed')
            check()
            with target.open('wb') as output:consume(raw,output)
        elif kind=='zip-index-crc32':
            member=item['archive_member'];path=PurePosixPath(member)
            if path.is_absolute() or '..' in path.parts or '\\' in member:
                raise ValueError('Unsafe indexed ZIP member')
            offset=_integer(item.get('zip_header_offset'),0,2**63-1)
            compressed=_integer(item.get('compressed_bytes'),1,LIMIT)
            expected_crc=item.get('zip_crc32','')
            if not re.fullmatch(r'[0-9a-f]{8}',expected_crc):raise ValueError('Invalid indexed ZIP CRC')
            source=range_factory(item['url'],opener,check)
            source.seek(offset);header=source.read(30)
            if len(header)!=30:raise ValueError('Truncated ZIP local header')
            signature,version,flags,method,mtime,mdate,header_crc,header_compressed,header_size,names,extras=struct.unpack('<4s5H3I2H',header)
            if signature!=b'PK\x03\x04' or flags&0x41 or method not in (0,8) or names+extras>65536:
                raise ValueError('Unsupported indexed ZIP local header')
            rawname=source.read(names);extra=source.read(extras)
            name=rawname.decode('utf-8' if flags&0x800 else 'cp437')
            pos=0
            while pos<len(extra):
                if pos+4>len(extra):raise ValueError('Truncated ZIP extra header')
                tag,length=struct.unpack_from('<HH',extra,pos);pos+=4
                payload=extra[pos:pos+length];pos+=length
                if len(payload)!=length:raise ValueError('Truncated ZIP extra value')
                if tag==1:
                    at=0
                    if header_size==0xffffffff:
                        if len(payload)<8:raise ValueError('Missing ZIP64 size')
                        header_size=struct.unpack_from('<Q',payload,at)[0];at+=8
                    if header_compressed==0xffffffff:
                        if len(payload)<at+8:raise ValueError('Missing ZIP64 compressed size')
                        header_compressed=struct.unpack_from('<Q',payload,at)[0]
                if tag==0x7075 and len(payload)>=5 and payload[0]==1 and int.from_bytes(payload[1:5],'little')==zlib.crc32(rawname):
                    name=payload[5:].decode('utf-8')
            if name!=member:raise ValueError('Indexed ZIP member name changed')
            if flags&8:
                if header_size not in (0,size) or header_compressed not in (0,compressed) or header_crc not in (0,int(expected_crc,16)):
                    raise ValueError('Indexed ZIP descriptor header changed')
            elif (header_size,header_compressed,header_crc)!=(size,compressed,int(expected_crc,16)):
                raise ValueError('Indexed ZIP size/checksum changed')
            data_offset=offset+30+names+extras
            if data_offset+compressed>source.total:raise ValueError('Indexed ZIP member exceeds archive')
            source.seek(data_offset)
            decoder=zlib.decompressobj(-15) if method==8 else None
            with target.open('wb') as output:
                remaining=compressed
                while remaining:
                    check();block=source.read(min(65536,remaining))
                    if not block:raise ValueError('Truncated indexed ZIP member')
                    remaining-=len(block)
                    if decoder is None:consume(block,output)
                    else:
                        consume(decoder.decompress(block,size-total+1),output)
                        if decoder.unconsumed_tail:raise ValueError('Indexed ZIP output exceeds size')
                if decoder is not None and (not decoder.eof or decoder.unused_data):
                    raise ValueError('Invalid indexed ZIP deflate extent')
            if crc!=int(expected_crc,16):raise ValueError('Indexed ZIP recording checksum changed')
        else:raise ValueError('Unknown indexed recording integrity contract')
        check()
        if (kind!='original-https' and total!=size) or (expected_sha and digest.hexdigest()!=expected_sha):
            raise ValueError('Indexed recording size/SHA256 verification failed')
        status=('Exact HTTPS opening range/total size checked; prefix SHA256 measured locally. '
                'Publisher SHA1 identifies the complete original in metadata; complete-file SHA1 was NOT verified.'
                if kind=='original-mp3-prefix' else
                'Downloaded original passed its stated source/integrity checks; SHA256 measured locally before decoding/encoding.')
        return dict(sha256=digest.hexdigest(),bytes=total,verification_status=status)
    except Exception:
        target.unlink(missing_ok=True)
        raise
