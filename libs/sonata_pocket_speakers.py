"""Offline speaker navigation over pinned source recordings; never infer identity.

The directory contains metadata and pointers, not a second copy of the audio or
recording catalog. Only a selected language/speaker page is read. Original
download/rights/target-encoder contracts are returned unchanged.
"""
import gzip
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / 'resources/pocket_speaker_catalog'
PAGE = 100


def _json(path, maximum=4 * 1024**2):
    if path.stat().st_size > maximum:
        raise ValueError('Speaker directory exceeds budget')
    return json.loads(path.read_text('utf-8'))


def manifest(root=ROOT):
    data = _json(Path(root) / 'manifest.json')
    if data.get('revision') != 1 or not isinstance(data.get('languages'), dict):
        raise ValueError('Unsupported speaker directory')
    if len(data['languages']) > 512:
        raise ValueError('Speaker directory has too many languages')
    return data


def _records(part, check, root):
    name = part.get('file', '')
    if not re.fullmatch(r'[a-z0-9_.-]+\.jsonl\.gz', name):
        raise ValueError('Unsafe speaker part path')
    base = Path(root).resolve()
    path = (base / name).resolve()
    if (not path.is_relative_to(base) or type(part.get('bytes')) is not int or
            not 0 < part['bytes'] <= 8 * 1024**2 or
            path.stat().st_size != part['bytes']):
        raise ValueError('Invalid speaker directory part')
    check()
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != part['sha256']:
        raise ValueError('Speaker directory checksum changed')
    import io
    total = count = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while True:
            check()
            line = stream.readline(65537)
            if not line:
                break
            count += 1
            total += len(line)
            if len(line) > 65536 or total > 32 * 1024**2 or count > part['rows']:
                raise ValueError('Speaker directory part exceeds budget')
            yield json.loads(line)
    if count != part['rows']:
        raise ValueError('Speaker directory row count changed')


def _slice(parts, start, limit, check, root):
    if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 501:
        raise ValueError('Invalid speaker page')
    for part in parts:
        check()
        if start >= part['rows']:
            start -= part['rows']
            continue
        for row in _records(part, check, root):
            if start:
                start -= 1
                continue
            yield row
            limit -= 1
            if not limit:
                return


def groups(language, start=0, limit=PAGE + 1, check=lambda: None, root=ROOT):
    data = manifest(root)
    entry = data['languages'].get(language, {})
    yield from _slice(entry.get('groups', []), start, limit, check, root)


def group_order(group):
    return (group['identity_status'] == 'unidentified', group['name'].casefold(),
            group['source'].casefold(), group['id'])


def merged_groups(language, items, start=0, limit=PAGE + 1, check=lambda: None, root=ROOT):
    """Merge small speaker descriptors, never scan the recordings on UI open."""
    if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 501:
        raise ValueError('Invalid speaker page')
    curated = curated_groups(items, root)
    navigation = _navigation(root)
    combined = {}
    for part in manifest(root)['languages'].get(language, {}).get('groups', []):
        for original in _records(part, check, root):
            check()
            alias = navigation.get('groups', {}).get(original['id'], {})
            key = alias.get('id', original['id'])
            unknown = original['identity_status'] == 'unidentified'
            if unknown:
                key = 'unidentified-' + language
            component = dict(original, omitted=navigation.get('omitted', {}).get(original['id'], []))
            count = original['recordings'] - len(component['omitted'])
            if not count:
                continue
            group = combined.setdefault(key, dict(original, id=key,
                name=alias.get('name', original['name']), components=[], items=[], recordings=0,
                indexed_recordings=0))
            group['components'].append(component)
            group['recordings'] += count
            group['indexed_recordings'] += count
    for key, c in curated.items():
        alias = navigation.get('groups', {}).get(key, {})
        key = alias.get('id', key)
        if c['identity_status'] == 'unidentified':
            key = 'unidentified-' + language
        group = combined.setdefault(key, dict(c, id=key, components=[], items=[],
            name=alias.get('name', c['name']), recordings=0, indexed_recordings=0))
        group['items'].extend(c['items'])
        group['recordings'] += len(c['items'])
    for number, group in enumerate(sorted(combined.values(), key=group_order)):
        check()
        if number < start:
            continue
        group['source'] = '; '.join(sorted({c['source'] for c in group['components']} |
            {r.get('source', r.get('speaker_source', '')) for r in group['items']}))
        if group['identity_status'] == 'unidentified':
            group['evidence'] = 'Unidentified recordings, potentially different people. Individual sources and terms are retained in each recording\'s Details.'
        yield group
        limit -= 1
        if not limit:
            return


def group_recordings(group, language, targets, shards, start=0, limit=PAGE + 1,
                     check=lambda: None, root=ROOT):
    if type(start) is not int or start < 0 or type(limit) is not int or not 1 <= limit <= 501:
        raise ValueError('Invalid recording page')
    items = group.get('items', [])
    for item in items[start:start+limit]:
        check()
        yield item
        limit -= 1
    if limit and 'components' in group:
        start = max(0, start-len(items))
        for component in group['components']:
            check()
            omitted = set(component.get('omitted', []))
            count = component['recordings'] - len(omitted)
            if start >= count:
                start -= count
                continue
            # Convert the visible offset to the original pointer offset. No
            # audio or preceding recording pages are loaded to skip duplicates.
            raw_start = start
            for offset in sorted(omitted):
                if offset <= raw_start:
                    raw_start += 1
            raw_limit = min(component['recordings']-raw_start, limit+len(omitted))
            # Original resolver has a bounded501-record contract.
            while raw_limit and limit:
                take = min(501, raw_limit)
                for offset, item in enumerate(recordings(component, language, targets, shards,
                        raw_start, take, check, root), raw_start):
                    if offset not in omitted:
                        yield item
                        limit -= 1
                        if not limit:
                            return
                raw_start += take
                raw_limit -= take
            start = 0
    elif limit and group.get('indexed_recordings'):
        index_group = dict(group, recordings=group['indexed_recordings'])
        yield from recordings(index_group, language, targets, shards,
            max(0, start-len(items)), limit, check, root)


def annotated_curated(items, root=ROOT):
    data = _json(Path(root) / 'curated.json')
    navigation = _navigation(root)
    for item in items:
        # Preserve every source row/ID/notice and checkpoint-specific state.
        annotation = data.get(recording_key(item))
        if annotation is None:
            annotation = dict(speaker_group='curated-'+hashlib.sha256(recording_key(item).encode()).hexdigest()[:24],
                speaker_name=item['name'],speaker_source=item.get('source','Pocket presets'),
                speaker_identity_status='curated voice label',
                speaker_evidence='Existing curated voice label; individual linkage to other recordings is not established.')
        annotation = dict(annotation, **navigation.get('curated', {}).get(recording_key(item), {}))
        result = dict(item, **annotation)
        aliases = navigation.get('duplicate_sources', {}).get(recording_key(item), [])
        if aliases:
            result['source_aliases'] = list(item.get('source_aliases', [])) + aliases
        yield result


def _navigation(root):
    path = Path(root) / 'navigation.json'
    return _json(path) if path.is_file() else {}


def audio_identity(item):
    """Only exact audio bytes or an identical pinned source, never transcript."""
    if item.get('kind', 'recording') != 'recording':
        return ('state', recording_key(item))
    # Different excerpt/preparation recipes remain different choices.
    recipe = json.dumps([item.get(k) for k in ('reference_start_seconds',
        'reference_duration_seconds', 'normalize_peak', 'pcm_byte_range', 'pcm_format',
        'parquet_page', 'exact_source_ranges')], sort_keys=True)
    if item.get('source_integrity') == 'original-mp3-prefix':
        recipe += '|opening-prefix-only'
    if re.fullmatch('[0-9a-f]{64}', item.get('sha256') or ''):
        return ('sha256', item['sha256'], item.get('bytes'), recipe)
    if re.fullmatch('[0-9a-f]{40}', item.get('original_file_sha1') or ''):
        return ('sha1', item['original_file_sha1'], item.get('bytes'), recipe)
    return ('source', item.get('url') or item.get('source_url') or recording_key(item),
        item.get('archive_member'), item.get('source_revision'), recipe)


def audio_identities(item):
    """A known checksum must not hide a matching pinned original locator."""
    identity = audio_identity(item)
    yield identity
    if identity[0] in ('sha256','sha1') and (item.get('url') or item.get('source_url')):
        yield ('source', item.get('url') or item.get('source_url'), item.get('archive_member'),
            item.get('source_revision'), identity[-1])


def curated_groups(items, root=ROOT):
    result = {}
    seen = {}
    for item in annotated_curated(items, root):
        identities = list(audio_identities(item))
        previous = next((seen[k] for k in identities if k in seen), None)
        if previous is not None:
            # Contradictory complete-file hashes are not duplicate proof.
            if (previous.get('sha256') and item.get('sha256') and previous['sha256']!=item['sha256']):
                previous = None
        if previous is not None:
            previous.setdefault('source_aliases', []).append({k:v for k,v in item.items()
                if k not in ('targets','source_aliases') and not k.startswith('_')})
            continue
        item = dict(item)
        if item.get('source_aliases'):
            item['source_aliases'] = list(item['source_aliases'])
        for identity in identities:
            seen[identity] = item
        key = item['speaker_group']
        group = result.setdefault(key, dict(id=key, name=item['speaker_name'],
            source=item['speaker_source'], identity_status=item['speaker_identity_status'],
            evidence=item['speaker_evidence'], items=[], recordings=0))
        group['items'].append(item)
        group['recordings'] += 1
    return result


def recordings(group, language, targets, shards, start=0, limit=PAGE + 1,
               check=lambda: None, root=ROOT):
    """Resolve only one speaker's original rows, bounded and cancellable."""
    data = manifest(root)
    if data['source_manifest_sha256'] != hashlib.sha256((shards.ROOT / 'manifest.json').read_bytes()).hexdigest():
        raise ValueError('Speaker directory does not match recording catalog')
    entry = data['languages'][language]
    if start >= group['recordings']:
        return
    limit = min(limit, group['recordings'] - start)
    references = list(_slice(entry['references'], group['offset'] + start, limit, check, root))
    source = shards.manifest()
    # One original part at a time. Do not scan all two million rows at runtime.
    wanted = {}
    for position, ref in enumerate(references):
        if (not isinstance(ref, list) or len(ref) != 4 or
                type(ref[0]) is not int or not 0 <= ref[0] < len(source['parts']) or
                type(ref[1]) is not int or ref[1] < 0):
            raise ValueError('Invalid speaker recording pointer')
        part = source['parts'][ref[0]]
        if shards.ALIASES.get(part['language'], part['language']) != language or ref[1] >= part['rows']:
            raise ValueError('Speaker pointer crosses language or part boundary')
        wanted.setdefault(ref[0], {})[ref[1]] = (position, ref)
    found = {}
    for part_number, positions in wanted.items():
        part = source['parts'][part_number]
        for ordinal, item in enumerate(shards.records(dict(part, profile_data=source['profiles'][part['profile']]), check)):
            if ordinal in positions:
                position, ref = positions[ordinal]
                found[position] = dict(item, targets=[dict(t) for t in targets],
                    source_reference_language=item['reference_language'],
                    reference_language=language,
                    speaker_group=group['id'], speaker_name=group['name'],
                    speaker_source=group['source'],
                    speaker_identity_status=group['identity_status'],
                    speaker_evidence=group['evidence'], recording_style=ref[2],
                    recording_style_evidence=ref[3])
    if len(found) != len(references):
        raise ValueError('Speaker recording pointer is missing')
    for position in range(len(references)):
        check()
        yield found[position]


def recording_key(item):
    return item.get('id') or 'source-'+hashlib.sha256(json.dumps([
        item.get('url') or item.get('source_url'),item.get('archive_member'),
        item.get('reference_language'),item.get('name')],ensure_ascii=False).encode()).hexdigest()


def clip_label(item):
    """Never describe a publisher emotion label as perceived clone quality."""
    label = item['name'] if item.get('speaker_identity_status')=='unidentified' else (item.get('recording_style') or item['name'])
    if item.get('duration_seconds'):
        label += ' — %.1f s' % item['duration_seconds']
    return label


def verify(shards, root=ROOT):
    """Build/release gate over every pointer, data part and original part hash."""
    data = manifest(root)
    original = shards.manifest()
    source_hash = hashlib.sha256((shards.ROOT/'manifest.json').read_bytes()).hexdigest()
    if source_hash != data['source_manifest_sha256']:
        raise ValueError('Speaker index is stale for the source catalog')
    coverage = [bytearray(p['rows']) for p in original['parts']]
    for part in original['parts']:
        path = shards.ROOT/part['file']
        if path.stat().st_size != part['bytes']:
            raise ValueError('Original catalog part size changed')
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=part['sha256']:
                raise ValueError('Original catalog part checksum changed')
    totals = {}
    for language, entry in data['languages'].items():
        groups = [g for p in entry['groups'] for g in _records(p,lambda:None,root)]
        if groups != sorted(groups,key=group_order) or len({g['id'] for g in groups})!=len(groups):
            raise ValueError('Speaker ordering or identity is inconsistent')
        ranges = sorted((g['offset'],g['recordings'],g['source']) for g in groups)
        expected = 0
        for start,count,source in ranges:
            if type(count) is not int or count<1 or start!=expected:
                raise ValueError('Speaker recording ranges overlap or leave gaps')
            expected += count
        n = current = 0
        for part in entry['references']:
            for ref in _records(part,lambda:None,root):
                if not isinstance(ref,list) or len(ref)!=4:
                    raise ValueError('Invalid speaker recording reference')
                pn,rn,style,evidence=ref
                if type(pn) is not int or not 0<=pn<len(original['parts']):
                    raise ValueError('Unknown original data part')
                p=original['parts'][pn]
                if type(rn) is not int or not 0<=rn<p['rows'] or coverage[pn][rn]:
                    raise ValueError('Missing or duplicated original recording pointer')
                if shards.ALIASES.get(p['language'],p['language'])!=language:
                    raise ValueError('Speaker index crosses language boundary')
                while current<len(ranges) and n>=ranges[current][0]+ranges[current][1]:
                    current+=1
                if current==len(ranges) or original['profiles'][p['profile']]['source']!=ranges[current][2]:
                    raise ValueError('Speaker index crosses provider namespace')
                if not isinstance(style,str) or not isinstance(evidence,str):
                    raise ValueError('Invalid delivery metadata')
                coverage[pn][rn]=1;n+=1
        if n!=entry['recordings'] or n!=expected:
            raise ValueError('Speaker recording total mismatch')
        known=sum(g['identity_status']!='unidentified' for g in groups)
        unknown=len(groups)-known
        if known!=entry['speaker_labels'] or unknown!=entry['unidentified_collections']:
            raise ValueError('Speaker/unknown counts are inconsistent')
        totals[language]=dict(speaker_labels=known,unidentified_collections=unknown,recordings=n)
    if any(0 in part for part in coverage):
        raise ValueError('An original recording was lost from speaker navigation')
    curated = _json(Path(root)/'curated.json')
    if not isinstance(curated,dict) or any('transcript' in m for m in curated.values()):
        raise ValueError('Invalid curated speaker annotations')
    navigation = _navigation(root)
    if navigation:
        if navigation.get('revision') != 1 or navigation.get('source_manifest_sha256') != source_hash:
            raise ValueError('Speaker navigation overlay is stale')
        all_groups = {g['id']:g for lang in data['languages'] for g in groups_for_verify(data, lang, root)}
        for key, offsets in navigation.get('omitted', {}).items():
            group = all_groups.get(key)
            if (group is None or not isinstance(offsets,list) or offsets!=sorted(set(offsets)) or
                    any(type(n) is not int or not 0<=n<group['recordings'] for n in offsets)):
                raise ValueError('Invalid duplicate recording offsets')
        if sum(map(len,navigation.get('omitted',{}).values())) != navigation.get('duplicate_originals',0):
            raise ValueError('Duplicate recording total mismatch')
    return dict(status='all_source_pointers_parts_and_group_boundaries_verified',
        recordings=sum(v['recordings'] for v in totals.values()),
        speaker_labels=sum(v['speaker_labels'] for v in totals.values()),
        unidentified_collections=sum(v['unidentified_collections'] for v in totals.values()),
        languages=totals,curated_annotations=len(curated),source_manifest_sha256=source_hash)


def groups_for_verify(data, language, root):
    for part in data['languages'][language]['groups']:
        yield from _records(part, lambda: None, root)
