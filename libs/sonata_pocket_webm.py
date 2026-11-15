"""Small bounded Opus/WebM-to-Ogg bridge for verified recording references.

No codec implementation or external executable: preserve encoded Opus packets,
then let the already bundled libsndfile decode them. Single audio track and
unlaced blocks only; unsupported layouts fail explicitly. Ogg/Opus framing is
implemented from RFC7845/6716, not copied from third-party implementation code.
"""
import struct


def opening_ogg(source, seconds=30, cancel_check=None):
    """Seek a local WebM, retaining only the opening Opus packets.

    Total file length is not an input budget. Actual retained/read metadata and
    packets remain bounded; irrelevant Cues/Attachments are skipped on disk.
    The existing checked packet-preserving bridge constructs the final Ogg.
    """
    if type(seconds) not in (int,float) or not 1<=seconds<=60:
        raise ValueError('Invalid reference decoding duration')
    read_bytes=visited=total=0
    tracks=[];blocks=[];track=None;needed=None
    level_one={0x114D9B74,0x1549A966,0x1654AE6B,0x1F43B675,0x1C53BB6B,0x1941A469,0x1043A770,0x1254C367}
    class Complete(Exception):pass
    def check():
        if cancel_check and cancel_check():raise InterruptedError('Pocket audio preparation cancelled')
    def element(tag,payload):
        for width in range(1,9):
            if len(payload)<(1<<(7*width))-1:break
        return tag.to_bytes((tag.bit_length()+7)//8,'big')+(len(payload)|(1<<(7*width))).to_bytes(width,'big')+payload
    with open(source,'rb') as stream:
        stream.seek(0,2);file_end=stream.tell();stream.seek(0)
        def read(count):
            nonlocal read_bytes
            check()
            if count<0 or read_bytes+count>16*1024**2:raise ValueError('WebM opening exceeds compressed-data budget')
            value=stream.read(count);read_bytes+=len(value)
            if len(value)!=count:raise ValueError('Truncated WebM opening')
            return value
        def integer(identifier=False):
            first=read(1)
            if not first[0]:raise ValueError('Invalid WebM integer')
            width=1
            while not first[0]&(1<<(8-width)):width+=1
            if width>(4 if identifier else 8):raise ValueError('Invalid WebM integer width')
            value=int.from_bytes(first+read(width-1),'big')
            return (value if identifier else value&((1<<(7*width))-1)),width
        def fields(raw):
            offset=0;result=[]
            while offset<len(raw):
                check()
                tag,n=vint(raw,offset,True);size,m=vint(raw,offset+n);start=offset+n+m;end=start+size
                if size==(1<<(7*m))-1 or end>len(raw):raise ValueError('Invalid bounded WebM field')
                result.append((tag,raw[start:end]));offset=end
            return result
        def keep(tag,raw):
            nonlocal total
            entries=fields(raw) if tag==0xA0 else [(0xA3,raw)]
            packets=[p for t,p in entries if t in (0xA1,0xA3)]
            if len(packets)!=1:raise ValueError('Invalid WebM audio block group')
            value=packets[0];number,width=vint(value,0)
            if number!=track:return
            if len(value)<=width+3 or value[width+2]&6:raise ValueError('Unsupported WebM reference block')
            packet=value[width+3:]
            if len(packet)>65000:raise ValueError('Oversized Opus reference packet')
            total+=opus_samples(packet);blocks.append(element(tag,raw))
            if len(blocks)>6000:raise ValueError('WebM opening exceeds packet budget')
            if total>=needed:raise Complete()
        def walk(end,parent=None,unknown_parent=False,depth=0):
            nonlocal visited,track,needed
            if depth>8:raise ValueError('WebM opening nesting exceeds budget')
            while stream.tell()<end:
                check();visited+=1
                if visited>50000:raise ValueError('WebM opening exceeds element budget')
                start=stream.tell()
                try:tag,n=integer(True);size,m=integer();payload=stream.tell()
                except ValueError:
                    if parent==0x1F43B675 and unknown_parent and blocks and end-start<=65000:
                        stream.seek(start)
                        if read(1)==b'\xa3':stream.seek(end);return
                    raise
                if parent==0x1F43B675 and unknown_parent and tag in level_one:
                    stream.seek(start);return
                unknown=size==(1<<(7*m))-1
                if unknown and tag not in (0x18538067,0x1F43B675):raise ValueError('Unknown-sized WebM reference element')
                finish=end if unknown else payload+size
                if finish>end:
                    if parent==0x1F43B675 and unknown_parent and blocks and tag==0xA3 and end-start<=65000:
                        stream.seek(end);return
                    raise ValueError('Truncated WebM opening element')
                if tag in (0x18538067,0x1654AE6B,0x1F43B675):
                    if tag==0x1F43B675 and track is None:raise ValueError('WebM audio track must precede the opening cluster')
                    walk(finish,tag,unknown,depth+1)
                    if unknown:continue
                elif tag==0xAE:
                    if size>1024**2:raise ValueError('WebM track metadata exceeds budget')
                    raw=read(size);data=dict(fields(raw))
                    if data.get(0x86)==b'A_OPUS':
                        head=data.get(0x63A2,b'');track=int.from_bytes(data.get(0xD7,b'\0'),'big')
                        if (tracks or not track or len(head)!=19 or not head.startswith(b'OpusHead') or
                                head[8]!=1 or head[9] not in (1,2) or head[18]!=0):
                            raise ValueError('Reference requires one supported Opus track')
                        tracks.append(element(tag,raw));needed=int(seconds*48000)+int.from_bytes(head[10:12],'little')
                elif tag in (0xA3,0xA0):
                    if track is None:raise ValueError('Missing WebM audio track')
                    if tag==0xA3:
                        # Skip other tracks (including large video frames) without
                        # allocating their packets or applying a whole-file limit.
                        number,_=integer()
                        if number!=track:stream.seek(finish);continue
                        stream.seek(payload)
                    if size>1024**2:raise ValueError('WebM audio block metadata exceeds budget')
                    keep(tag,read(size))
                stream.seek(finish)
        check()
        if read(4)!=b'\x1a\x45\xdf\xa3':raise ValueError('Invalid WebM reference')
        stream.seek(0)
        try:walk(file_end)
        except Complete:pass
    if not tracks or not blocks:raise ValueError('Empty WebM opening')
    check()
    bounded=element(0x1A45DFA3,b'')+element(0x18538067,
        element(0x1654AE6B,b''.join(tracks))+element(0x1F43B675,b''.join(blocks)))
    return to_ogg(bounded,local_opening=True)


def vint(raw, offset, identifier=False):
    if offset >= len(raw) or not raw[offset]:
        raise ValueError('Invalid WebM integer')
    width = 1
    while not raw[offset] & (1 << (8-width)):
        width += 1
    if width > (4 if identifier else 8) or offset+width > len(raw):
        raise ValueError('Truncated WebM integer')
    value = int.from_bytes(raw[offset:offset+width], 'big')
    if not identifier:
        value &= (1 << (7*width))-1
    return value, width


def opus_samples(packet):
    if not packet:
        raise ValueError('Empty Opus packet')
    config, packing = packet[0] >> 3, packet[0] & 3
    frame = (120 << (config & 3)) if config >= 16 else (480 << (config & 1)) if config >= 12 else (480,960,1920,2880)[config & 3]
    if packing == 3 and len(packet) < 2:
        raise ValueError('Truncated Opus frame count')
    count = 1 if packing == 0 else 2 if packing in (1,2) else packet[1] & 63
    samples = frame * count
    if not 0 < samples <= 5760:
        raise ValueError('Invalid Opus packet duration')
    return samples


def to_ogg(raw,local_opening=False):
    if len(raw) > 16*1024**2 or not raw.startswith(b'\x1a\x45\xdf\xa3'):
        raise ValueError('Invalid or oversized WebM reference')
    tracks, blocks, visited = [], [], 0
    masters = {0x18538067, 0x1654AE6B, 0x1F43B675}
    live_clusters = set()
    level_one = {0x114D9B74,0x1549A966,0x1654AE6B,0x1F43B675,0x1C53BB6B,0x1941A469,0x1043A770,0x1254C367}

    def cluster_end(start,end):
        # An unknown-sized live Cluster ends at the next Segment-level element,
        # not at EOF with subsequent Clusters incorrectly nested beneath it.
        for _ in range(50000):
            if start>=end:return end
            try:
                tag,width=vint(raw,start,True);size,sw=vint(raw,start+width)
            except ValueError:
                if raw[start:start+1]==b'\xa3' and end-start<=65000:return end
                raise
            if tag in level_one:return start
            payload=start+width+sw
            if size==(1<<(7*sw))-1:raise ValueError('Unknown-sized non-master WebM element')
            if payload+size>end:
                if tag==0xA3 and end-start<=65000:return end
                raise ValueError('Truncated live WebM element')
            start=payload+size
        raise ValueError('WebM live Cluster exceeds element budget')

    def elements(start, end, depth=0):
        nonlocal visited
        start0 = start
        if depth > 8:
            raise ValueError('WebM nesting exceeds reference budget')
        while start < end:
            visited += 1
            if visited > 50000:
                raise ValueError('WebM exceeds reference element budget')
            try:
                tag, width = vint(raw,start,True)
                size, size_width = vint(raw,start+width)
            except ValueError:
                if start0 in live_clusters and blocks and raw[start:start+1]==b'\xa3' and end-start<=65000:
                    return  # Incomplete final capture packet, never middle data.
                raise
            payload = start+width+size_width
            unknown=size == (1 << (7*size_width))-1
            if unknown and tag not in (0x18538067,0x1F43B675):raise ValueError('Unknown-sized non-master WebM element')
            finish = end if unknown else payload+size
            if unknown and tag==0x1F43B675:
                live_clusters.add(payload);finish=cluster_end(payload,end)
            if finish > end or payload > finish:
                if start0 in live_clusters and blocks and tag==0xA3 and end-start<=65000:
                    return
                raise ValueError('Truncated WebM element')
            yield tag,payload,finish,depth
            start = finish

    def block(payload, finish, padding=0):
        track,width = vint(raw,payload)
        if payload+width+3 >= finish:
            raise ValueError('Truncated WebM audio block')
        flags = raw[payload+width+2]
        if flags & 6:
            raise ValueError('Laced WebM reference is not supported')
        packet = raw[payload+width+3:finish]
        if len(packet) > 65000:
            raise ValueError('Oversized Opus reference packet')
        blocks.append((track,packet,padding))

    def walk(start,end,depth=0):
        for tag,payload,finish,level in elements(start,end,depth):
            if tag in masters:
                walk(payload,finish,level+1)
            elif tag == 0xAE:  # TrackEntry
                fields = {t:raw[p:f] for t,p,f,_ in elements(payload,finish,level+1)}
                if fields.get(0x86) == b'A_OPUS':
                    tracks.append((int.from_bytes(fields.get(0xD7,b'\0'),'big'),fields.get(0x63A2,b'')))
            elif tag == 0xA3:
                block(payload,finish)
            elif tag == 0xA0:  # BlockGroup: retain final discard padding.
                fields = list(elements(payload,finish,level+1))
                padding = next((int.from_bytes(raw[p:f],'big',signed=True) for t,p,f,_ in fields if t==0x75A2),0)
                for t,p,f,_ in fields:
                    if t == 0xA1:
                        block(p,f,padding)
    walk(0,len(raw))
    if len(tracks) != 1:
        raise ValueError('Reference requires exactly one Opus audio track')
    track,head = tracks[0]
    if len(head) != 19 or not head.startswith(b'OpusHead') or head[8] != 1 or head[9] not in (1,2) or head[18] != 0:
        raise ValueError('Unsupported WebM Opus channel mapping')
    packets = [(p,pad) for t,p,pad in blocks if t==track]
    if not packets or len(packets)>(6000 if local_opening else 3000):
        raise ValueError('Invalid Opus reference packet count')
    total, granules = 0, []
    for index,(packet,pad) in enumerate(packets):
        if pad < 0 or (pad and index != len(packets)-1):
            raise ValueError('Unsupported Opus reference trimming')
        samples = opus_samples(packet)
        trim = round(pad*48000/1_000_000_000)
        if trim > samples:
            raise ValueError('Opus discard padding exceeds its packet')
        total += samples
        granules.append(total-trim)
    if total > (62 if local_opening else 60)*48000 or granules[-1] < int.from_bytes(head[10:12],'little'):
        raise ValueError('Opus reference exceeds duration budget')

    table = []
    for number in range(256):
        value = number << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04C11DB7 if value & 0x80000000 else 0)) & 0xffffffff
        table.append(value)

    def page(packet,sequence,granule,flags=0):
        lacing = [255]*(len(packet)//255)+[len(packet)%255]
        if len(lacing)>255:
            raise ValueError('Opus packet exceeds Ogg page budget')
        header = struct.pack('<4sBBQIIIB',b'OggS',0,flags,granule,1,sequence,0,len(lacing))
        value = bytearray(header+bytes(lacing)+packet)
        checksum = 0
        for octet in value:
            checksum = ((checksum << 8) & 0xffffffff) ^ table[((checksum >> 24)^octet)&255]
        value[22:26] = checksum.to_bytes(4,'little')
        return bytes(value)
    tags = b'OpusTags'+struct.pack('<I',6)+b'Sonata'+struct.pack('<I',0)
    pages = [page(head,0,0,2),page(tags,1,0)]
    pages.extend(page(packet,index+2,granules[index],4 if index==len(packets)-1 else 0)
                 for index,(packet,_) in enumerate(packets))
    return b''.join(pages)
