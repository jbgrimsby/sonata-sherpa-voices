"""Bounded optional recording data, read only for an opened language branch.

No network, model import, text corpus or audio preload. Each provider/language
part is independently pinned and carries its own data licence/profile.
"""
import gzip
import hashlib
import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/'resources/pocket_source_shards'
ALIASES=json.loads((ROOT.parent/'pocket_language_aliases.json').read_text('utf-8'))['aliases']
MAX_COMPRESSED=8*1024**2
MAX_EXPANDED=64*1024**2


def manifest(root=ROOT):
    path=Path(root)/'manifest.json'
    if not path.exists():return dict(revision=1,parts=[],profiles={})
    raw=path.read_bytes()
    if len(raw)>4*1024**2:raise ValueError('Recording index manifest exceeds budget')
    data=json.loads(raw)
    if data.get('revision')!=1 or not isinstance(data.get('parts'),list) or not isinstance(data.get('profiles'),dict):
        raise ValueError('Unsupported recording index manifest')
    if len(data['parts'])>2048:raise ValueError('Recording index exceeds part budget')
    seen=set()
    for part in data['parts']:
        if not isinstance(part,dict):raise ValueError('Invalid recording index part')
        name=part.get('file','');code=part.get('language','');digest=part.get('sha256','')
        if (not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.gz',name) or name in seen or
                not isinstance(code,str) or not re.fullmatch('[a-z]{2,3}',code) or
                type(part.get('rows')) is not int or not 0<part['rows']<=5000 or
                type(part.get('bytes')) is not int or not 0<part['bytes']<=MAX_COMPRESSED or
                not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest) or
                not isinstance(data['profiles'].get(part.get('profile')),dict)):
            raise ValueError('Invalid bounded recording index manifest')
        seen.add(name)
    return data


def parts(language,root=ROOT):
    data=manifest(root)
    code=ALIASES.get(language,language)
    return [dict(p,profile_data=data['profiles'][p['profile']]) for p in data['parts'] if ALIASES.get(p['language'],p['language'])==code]


def records(part,check=lambda:None,root=ROOT):
    import io
    root=Path(root).resolve();path=(root/part['file']).resolve()
    if not path.is_relative_to(root) or path.suffix!='.gz':raise ValueError('Unsafe recording index path')
    check()
    if not 0<part['bytes']<=MAX_COMPRESSED or path.stat().st_size!=part['bytes']:
        raise ValueError('Recording index size changed')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=part['sha256']:raise ValueError('Recording index checksum changed')
    profile=part['profile_data'];count=0;expanded=0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while True:
            check();line=stream.readline(65537)
            if not line:break
            expanded+=len(line);count+=1
            if len(line)>65536 or expanded>MAX_EXPANDED or count>part['rows']:
                raise ValueError('Recording index exceeds declared bounds')
            row=dict(profile,**json.loads(line))
            if row['reference_language']!=part['language'] or row.get('kind')!='recording':
                raise ValueError('Recording index language/type changed')
            if 'transcript' in row:raise ValueError('Recording index must not redistribute transcript text')
            yield row
    if count!=part['rows']:raise ValueError('Recording index count changed')


def available(group,check=lambda:None,root=ROOT):
    """Yield only that installed language's rows with its compatible targets."""
    skip=group.get('index_start',0);remaining=group.get('index_limit')
    if type(skip) is not int or skip<0 or (remaining is not None and (type(remaining) is not int or not 1<=remaining<=501)):
        raise ValueError('Invalid bounded recording page')
    for part in group.get('index_parts',()):
        if remaining==0:return
        if skip>=part['rows']:skip-=part['rows'];continue
        for row in records(part,check,root):
            check()
            if skip:skip-=1;continue
            if remaining==0:return
            code=ALIASES.get(row['reference_language'],row['reference_language'])
            yield dict(row,reference_language=code,source_reference_language=row['reference_language'],
                       targets=[dict(t) for t in group['index_targets']])
            if remaining is not None:remaining-=1
