"""Silero selector identity and per-artifact/language choices; no model imports.

The installed frontend declares the exact graph revision. Names and shared
directory labels are not model identity. Unknown legacy bundles stay separate.
"""
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import re


@lru_cache(maxsize=1)
def _corrections():
    path=Path(__file__).resolve().parents[2]/'resources/silero-pairing-corrections.json'
    return json.loads(path.read_text('utf8'))['corrections']


def _published_graphs(metadata,frontend_bytes,graphs):
    """Only byte-exact, independently proved pre/post-privacy pair records.

    This is not a learned/guessed repin and never edits installed files. New or
    unknown frontends retain the ordinary strict manifest verification below.
    """
    fingerprint=hashlib.sha256(frontend_bytes).hexdigest()
    for row in _corrections():
        if (metadata.get('catalog_id')in row['catalog_ids']
                and metadata.get('shared_model_id')==row['shared_model_id']
                and metadata.get('model_revision')==row['model_revision']
                and metadata.get('runtime_sha256')==row['runtimeSHA256']
                and fingerprint==row['frontendSHA256']and graphs==row['oldGraphs']):
            return row['graphs']
    return graphs


@lru_cache(maxsize=128)
def _file_hash(path, size, mtime_ns):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def is_silero(voice):
    return getattr(voice, 'metadata', {}).get('engine') == 'silero'


def bind_metadata(metadata, directory):
    """Bind one installed language profile to its declared immutable payload."""
    root = (Path(directory) / metadata.get('model_dir', '.')).resolve()
    frontend_path = root / 'frontend.json'
    frontend_bytes=frontend_path.read_bytes()if frontend_path.is_file()else b'{}'
    frontend=json.loads(frontend_bytes)
    graphs=_published_graphs(metadata,frontend_bytes,frontend.get('graphs',{}))
    exact = bool(graphs) and all(re.fullmatch(r'[0-9a-f]{64}', str(x.get('sha256', '')))
                               for x in graphs.values())
    verified = exact
    for name, row in graphs.items():
        if Path(name).name != name or '/' in name or '\\' in name or ':' in name:
            raise ValueError('Unsafe Silero graph identity path')
        graph = root / name
        if not graph.is_file():
            verified = False  # metadata-only discovery is not model execution
            continue
        stat = graph.stat()
        if stat.st_size != row.get('bytes') or _file_hash(str(graph), stat.st_size, stat.st_mtime_ns) != row.get('sha256'):
            raise ValueError('Silero graph identity differs from its pinned frontend')
    identity = dict(runtime=metadata.get('runtime_sha256'), graphs=graphs,
                    frontend=hashlib.sha256(frontend_path.read_bytes()).hexdigest()
                    if frontend_path.is_file() else None)
    if not exact:
        # Do not merge two unknown bundles merely because their names agree.
        identity['unresolved_local_bundle'] = str(root)
        identity['revision'] = metadata.get('model_revision')
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    metadata['_silero_artifact_key'] = 'silero-model-' + digest
    metadata['_silero_identity_verified_metadata'] = exact
    metadata['_silero_graph_files_verified'] = verified


def family(metadata):
    return metadata.get('_silero_artifact_key', metadata.get('shared_model_id') or metadata['catalog_id'])


def legacy_voice(voices, value, variant=None):
    """Resolve an exact old profile/family only when it identifies one artifact."""
    candidates = [v for v in voices if is_silero(v) and value in (
        v.key, v.metadata.get('catalog_id'), v.metadata.get('shared_model_id'), v.family_key)]
    if len({v.family_key for v in candidates}) != 1:
        return None
    return next((v for v in candidates if v.variant_key == variant), candidates[0] if candidates else None)


def state_key(voice):
    return voice.family_key + '--language-' + voice.variant_key


def speaker_table(voice):
    return {str(k): str(v) for k, v in voice.metadata.get('speakers', {}).items()}


def saved_speaker(configuration, voice, *, legacy=False):
    """Resolve exact helper ID; never inherit a same-named foreign speaker."""
    table = speaker_table(voice)
    key = state_key(voice)
    section = configuration[key] if key in configuration else {}
    helper_id = section.get('speaker')
    if helper_id in table:
        return table[helper_id]
    if legacy and key not in configuration:
        old = configuration[voice.key] if voice.key in configuration else {}
        bound = old.get('speaker_model')
        value = old.get('speaker') if not bound or bound == voice.family_key else None
        if value in table.values():
            return value
    default = str(voice.metadata.get('default_speaker', min(table, key=int) if table else '0'))
    return table.get(default)


def remember(configuration, voice):
    table = speaker_table(voice)
    selected = str(voice._selected_speaker)
    if selected not in table:
        raise ValueError('Selected Silero helper speaker is not in this language')
    configuration.setdefault(state_key(voice), {})['speaker'] = selected
    configuration.setdefault(voice.family_key, {})['variant'] = voice.variant_key
    configuration.setdefault(voice.key, {})['speaker_model'] = voice.family_key
