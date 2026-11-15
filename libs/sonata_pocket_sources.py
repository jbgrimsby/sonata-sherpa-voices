"""Offline source-voice catalog and installed-language routing, without inference.

Recordings are not banks. They can only be installed through the chosen target's
own encoder. Source language guesses stay explicitly unconfirmed.
"""
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote

ADDON = Path(__file__).resolve().parents[1]
DATA = json.loads((ADDON / 'resources/pocket_voice_sources.json').read_text('utf-8'))
ALIASES = json.loads((ADDON / 'resources/pocket_language_aliases.json').read_text('utf-8'))['aliases']


def code(value):
    raw = str(value or '').replace('_', '-').split('-', 1)[0].lower()
    return ALIASES.get(raw, raw)


def choose_target(targets, language, preferred_root=None):
    """Resolve an installed encoder automatically; never cross a language boundary."""
    matches = [t for t in targets if code(t['language']) == code(language)]
    if not matches:
        return None
    return next((t for t in matches if preferred_root is not None and
                 str(t['root']).casefold() == str(preferred_root).casefold()), matches[0])


def is_inferred(item):
    return bool(item.get('language_probability')) or 'unconfirmed' in item.get('language_status', '')


def source_key(item):
    """Pin revisions for downloads but de-duplicate the same underlying file."""
    if item.get('source_index_identity'):
        return ('indexed-original',item['source_index_identity'])
    parsed = urlsplit(item.get('source_url') or item.get('url', ''))
    path = unquote(parsed.path)
    if parsed.hostname == 'huggingface.co' and '/resolve/' in path:
        prefix, tail = path.split('/resolve/', 1)
        path = prefix + '/' + tail.split('/', 1)[-1]
    key=(parsed.hostname, path.replace('_enhanced.wav', '.wav'), item.get('archive_member', '')) if parsed.hostname else ('sha256', item.get('sha256') or item.get('file'))
    return key+('pcm-range',tuple(item['pcm_byte_range'])) if 'pcm_byte_range' in item else key


def safe_name(item):
    value = ''.join('_' if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in item['name']).strip(' .')[:100]
    if not value or value.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL', *('COM'+str(n) for n in range(1, 10)), *('LPT'+str(n) for n in range(1, 10))}:
        value = 'Voice ' + (value or 'recording')
    return value


def recordings(languages):
    """Curated originals take priority over mirrors and enhanced duplicates."""
    rows = [dict(r) for r in DATA['recordings']]
    # The five genuine multilingual presets work with each language's encoder.
    # Do not import the English bank, or use published incompatible KV states.
    rows = [dict(r, language_status='published metadata') for r in languages.DATA['references']] + [
        dict(r) for r in languages.DATA['voices'] if r.get('kind') == 'recording'] + rows
    seen = set()
    result = []
    for item in rows:
        item.pop('local_file', None)
        if 'huggingface.co/kyutai/pocket-tts/resolve/' in item.get('url', ''):
            continue  # Known gated originals are not obtainable catalog choices.
        if item.get('reference_language') != code(item.get('reference_language')):
            item['recording_locale'] = item['reference_language']
        item['reference_language'] = code(item.get('reference_language'))
        key = (item['reference_language'], source_key(item))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def for_target(target, languages):
    lang = code(target['language'])
    rows = [r for r in recordings(languages) if r['reference_language'] == lang]
    # Checkpoint-bound saved states and existing explicit provider recordings
    # remain available, but only for their actual target/checkpoint.
    rows = [dict(r) for r in languages.available(target['bundle'])] + rows
    seen = set()
    result = []
    for row in rows:
        row.pop('local_file', None)
        if 'huggingface.co/kyutai/pocket-tts/resolve/' in row.get('url', ''):
            continue
        key = source_key(row)
        if key not in seen:
            seen.add(key)
            result.append(row)
    return sorted(result, key=lambda r: (is_inferred(r), r['name'].casefold(), r.get('id', '')))


def catalog(targets, languages, include_indexes=False):
    """Language -> files, each file carrying only compatible installed targets."""
    groups = {}
    for target in targets:
        lang = code(target['language'])
        group = groups.setdefault(lang, {'language': lang, 'name': target['language_name'], 'items': {}})
        for row in for_target(target, languages):
            key = source_key(row)
            # A saved state is not portable to another model of this language.
            if row.get('kind') in ('state', 'bundled'):
                key = (key, target['bundle'])
            item = group['items'].setdefault(key, dict(row, targets=[]))
            if not any(str(t['root']).casefold() == str(target['root']).casefold() for t in item['targets']):
                item['targets'].append(dict(target))
    result = []
    for group in groups.values():
        group['items'] = sorted(group['items'].values(), key=lambda r: (is_inferred(r), r['name'].casefold(), r.get('id', '')))
        if include_indexes:
            module=source_shards()
            group['index_parts']=module.parts(group['language'])
            group['index_targets']=[dict(t) for t in targets if code(t['language'])==group['language']]
        result.append(group)
    return sorted(result, key=lambda g: g['name'].casefold())


def source_shards():
    import importlib.util
    spec=importlib.util.spec_from_file_location('_sonata_source_shards',ADDON/'libs/sonata_pocket_source_shards.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def speaker_directory():
    import importlib.util
    spec = importlib.util.spec_from_file_location('_sonata_speaker_directory', ADDON/'libs/sonata_pocket_speakers.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bootstrap(bundle, languages):
    """Exactly one real language-matched catalog recording, downloaded on install."""
    lang = languages.bundle_language(bundle)
    target = dict(bundle=bundle, language=lang)
    candidates = [r for r in for_target(target, languages) if r.get('kind') == 'recording' and not is_inferred(r) and not r.get('unavailable_reason')]
    # Adding optional recordings must not change an established starter merely
    # because their display names sort earlier. A new language with no older
    # starter can still obtain its first usable recording.
    candidates = [r for r in candidates if not r.get('catalog_only')] or candidates
    preferred = next((r for r in candidates if r.get('starter_name') == 'alba'), None) if lang == 'en' else None
    preferred = preferred or next((r for r in candidates if r.get('bootstrap')), None)
    preferred = preferred or next((r for r in candidates if r.get('sha256')), None)
    if preferred is None:
        raise ValueError('No verified catalog starter is available for ' + bundle)
    # Catalog starter delivery must use the public asset, not a bundled recording.
    return [dict({k: v for k, v in preferred.items() if k != 'local_file'}, bundle=bundle)]


def offered(item, languages):
    """Only publicly obtainable sources replace shipped starter assets."""
    key = source_key(item)
    return any(source_key(row) == key for row in recordings(languages))


def details(item):
    fields = [('Voice', 'name'), ('Speaker label', 'speaker_name'), ('Speaker identity status', 'speaker_identity_status'),
              ('Speaker evidence', 'speaker_evidence'), ('Published delivery label', 'recording_style'),
              ('Delivery evidence', 'recording_style_evidence'), ('Recording language', 'reference_language'), ('Published source language code', 'source_reference_language'), ('Recording locale', 'recording_locale'), ('Language evidence', 'language_evidence'),
              ('Language status', 'language_status'), ('Transcript language confidence', 'language_confidence'), ('Accent', 'accent'), ('Source', 'source'), ('License', 'license'),
              ('Attribution', 'attribution'), ('Notes', 'notes'), ('Availability', 'unavailable_reason'), ('Rights', 'rights_note'), ('Source URL', 'url'),
              ('Source information', 'metadata_url'), ('Verification', 'verification_status'),
              ('Revision', 'source_revision'), ('SHA256', 'sha256'), ('Publisher Git blob', 'git_blob_sha1'), ('Publisher ZIP CRC32', 'zip_crc32'),
              ('Whole-original publisher SHA1 (not a prefix hash)', 'source_original_sha1'), ('Whole-original bytes', 'original_bytes')]
    text = ['%s: %s' % (label, item[key]) for label, key in fields if item.get(key)]
    if item.get('duration_seconds'):
        text.append('Recording duration: %.2f seconds' % item['duration_seconds'])
    if item.get('reference_duration_seconds'):
        text.append('Preview and cloning use up to %.0f seconds, or the selected model\'s shorter reference window; the original download is not changed.' % item['reference_duration_seconds'])
    if item.get('language_probability'):
        text.append('Machine language probability: %.3f; not a confirmed language label.' % item['language_probability'])
    if item.get('synthetic'):
        text.append('Synthetic reference, not an original human recording.')
    for alias in item.get('source_aliases', []):
        text.append('Duplicate source attribution: ' + str({k:alias[k] for k in
            ('id','source','url','license','attribution','rights_note') if alias.get(k)}))
    return '\n'.join(text)
