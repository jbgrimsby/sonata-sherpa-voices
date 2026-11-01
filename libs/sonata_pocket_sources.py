"""Offline source-voice catalog and installed-language routing, without inference.

Recordings are not banks. They can only be installed through the chosen target's
own encoder. Source language guesses stay explicitly unconfirmed.
"""
import json
from pathlib import Path
from urllib.parse import urlsplit, unquote

ADDON = Path(__file__).resolve().parents[1]
DATA = json.loads((ADDON / 'resources/pocket_voice_sources.json').read_text('utf-8'))


def code(value):
    return str(value or '').replace('_', '-').split('-', 1)[0].lower()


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
    parsed = urlsplit(item.get('source_url') or item.get('url', ''))
    path = unquote(parsed.path)
    if parsed.hostname == 'huggingface.co' and '/resolve/' in path:
        prefix, tail = path.split('/resolve/', 1)
        path = prefix + '/' + tail.split('/', 1)[-1]
    return (parsed.hostname, path.replace('_enhanced.wav', '.wav'), item.get('archive_member', '')) if parsed.hostname else ('sha256', item.get('sha256') or item.get('file'))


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


def catalog(targets, languages):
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
        result.append(group)
    return sorted(result, key=lambda g: g['name'].casefold())


def bootstrap(bundle, languages):
    """Exactly one real language-matched catalog recording, downloaded on install."""
    lang = languages.bundle_language(bundle)
    target = dict(bundle=bundle, language=lang)
    candidates = [r for r in for_target(target, languages) if r.get('kind') == 'recording' and not is_inferred(r) and not r.get('unavailable_reason')]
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
    fields = [('Voice', 'name'), ('Recording language', 'reference_language'), ('Recording locale', 'recording_locale'), ('Language evidence', 'language_evidence'),
              ('Language status', 'language_status'), ('Transcript language confidence', 'language_confidence'), ('Accent', 'accent'), ('Source', 'source'), ('License', 'license'),
              ('Attribution', 'attribution'), ('Notes', 'notes'), ('Availability', 'unavailable_reason'), ('Rights', 'rights_note'), ('Source URL', 'url'),
              ('Source information', 'metadata_url'), ('Revision', 'source_revision'), ('SHA256', 'sha256')]
    text = ['%s: %s' % (label, item[key]) for label, key in fields if item.get(key)]
    if item.get('duration_seconds'):
        text.append('Recording duration: %.2f seconds' % item['duration_seconds'])
    if item.get('language_probability'):
        text.append('Machine language probability: %.3f; not a confirmed language label.' % item['language_probability'])
    if item.get('synthetic'):
        text.append('Synthetic reference, not an original human recording.')
    return '\n'.join(text)
