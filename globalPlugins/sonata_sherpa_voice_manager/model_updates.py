"""Pure helpers for catalog model updates and Pocket user-data migration."""

import shutil
import json
import re
import importlib.util
import os
from pathlib import Path
from .provider_contracts import load

_filesystem_spec = importlib.util.spec_from_file_location(
    '_sonata_model_filesystem', Path(__file__).resolve().parents[2]/'libs/sonata_filesystem.py')
_filesystem = importlib.util.module_from_spec(_filesystem_spec)
_filesystem_spec.loader.exec_module(_filesystem)
remove_model_tree = _filesystem.remove_tree
_pending_promotions = {}


def _promotion_key(destination):
    return os.path.normcase(os.path.abspath(os.fspath(destination)))


def _backup_candidates(destination, catalog_ids, previous_name=None):
    """Only known generated backup directories with matching model identities."""
    destination = Path(destination)
    root = destination.parent/'_models'/'.sonata-model-update-backups'
    if not root.exists():
        return
    if root.is_symlink() or getattr(root, 'is_junction', lambda:False)():
        raise ValueError('Model backup cleanup must not follow a redirected root')
    identities = {str(value) for value in catalog_ids if value}
    names = {destination.name, *('catalog-'+value.replace('/', '_') for value in identities)}
    if previous_name:
        names.add(previous_name)
    for directory in root.iterdir():
        if not directory.is_dir() or directory.is_symlink() or getattr(directory, 'is_junction', lambda:False)():
            continue
        if directory.resolve().parent != root.resolve() or not any(
                re.fullmatch(re.escape(name)+r'(?:-[0-9a-f]{12})?', directory.name) for name in names):
            continue
        try:
            metadata = json.loads((directory/'voice.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue  # Unknown data is not disposable model rollback data.
        if isinstance(metadata, dict) and str(metadata.get('catalog_id') or metadata.get('id') or '') in identities:
            yield directory


def finish_model_update(destination, catalog_ids=()):
    """After real completion, retain exactly the immediate pre-update model."""
    key = _promotion_key(destination)
    promotion = _pending_promotions.get(key)
    if promotion is None:
        return []
    keep, previous_name = promotion
    # Never prune the older rollback if this operation's rollback disappeared.
    metadata = json.loads((keep/'voice.json').read_text(encoding='utf-8'))
    identities = {*catalog_ids, metadata.get('catalog_id') or metadata.get('id')}
    candidates = list(_backup_candidates(destination, identities, previous_name))
    if keep not in candidates:
        raise ValueError('The immediate previous model was not verified for retention')
    current=json.loads((Path(destination)/'voice.json').read_text('utf8'))
    if current.get('pocket_bank_upgrade')==1:
        # Jim's explicit English upgrade discards obsolete April copies only
        # after the new complete library and unchanged source are verified.
        spec=importlib.util.spec_from_file_location('_finish_pocket_bank_upgrade',Path(__file__).resolve().parents[2]/'libs/sonata_pocket_bank_upgrade.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        try:
            if current.get('engine')!='pocket_native'or current.get('pocket_bundle')!='en-wer-rl-6l-202610':raise ValueError('Invalid English upgrade identity')
            record=module.validate(destination);module.verify_previous(keep,destination,record)
        except Exception as error:
            # Reject the new installation before touching old banks. Restore
            # the exact old model,including any last-moment user bank change.
            import uuid
            # The failed replacement may contain newly added user data. Keep
            # it in the existing hidden backup root,not among installed models;
            # it is not a disposable staging copy until its data is reviewed.
            rejected=keep.parent/(Path(destination).name+'-rejected-'+uuid.uuid4().hex[:12])
            Path(destination).rename(rejected)
            try:keep.rename(Path(destination).parent/previous_name)
            except BaseException:
                rejected.rename(destination)
                raise
            _pending_promotions.pop(key,None)
            if hasattr(error,'add_note'):error.add_note('Failed Pocket replacement retained for recovery: '+str(rejected))
            if isinstance(error,ValueError):raise ValueError(str(error)+'\nFailed Pocket replacement retained for recovery: '+str(rejected))from error
            raise
        for directory in candidates:remove_model_tree(directory)
        _pending_promotions.pop(key,None)
        return candidates
    removed = []
    for directory in candidates:
        if directory != keep:
            remove_model_tree(directory)
            removed.append(directory)
    _pending_promotions.pop(key, None)
    return removed


def remove_model_backups(destination, catalog_ids=()):
    """A confirmed whole-model uninstall also removes its identified rollbacks."""
    removed = []
    for directory in list(_backup_candidates(destination, catalog_ids)):
        remove_model_tree(directory)
        removed.append(directory)
    _pending_promotions.pop(_promotion_key(destination), None)
    return removed


def catalog_update_available(catalog_item, installed_config, installed_root=None):
    """Return whether a revisioned catalog item supersedes an installation."""
    available = str(catalog_item.get("model_revision") or "").strip()
    installed = str(installed_config.get("model_revision") or "").strip()
    if available and available != installed:
        return True
    required = catalog_item.get("required_components") or {}
    present = installed_config.get("components") or {}
    if any(present.get(key) != value for key, value in required.items()):
        return True
    if installed_root is not None:
        file_root = Path(installed_root)
        if (catalog_item.get("id") == "kokoro-multi-lang-v1_0-ja"
                and not load("sonata_kokoro_japanese").profile_ready(file_root)):
            return True
        if catalog_item.get('kitten2_native'):
            contract=load('sonata_kitten2')
            assets,store_id=contract.assets,contract.store_id
            try:
                expected=(file_root.parent/'_models'/store_id(catalog_item['id'])).resolve()
                relative=installed_config.get('shared_model_path')
                if (installed_config.get('engine')!='phoonnx' or installed_config.get('pipeline')!='kitten2_onnx'
                        or installed_config.get('shared_model_id')!=store_id(catalog_item['id'])
                        or not relative or (file_root/relative).resolve()!=expected):return True
                for name,spec in assets(catalog_item['id']).items():
                    path=expected/name
                    if not path.is_file() or path.stat().st_size!=spec['size']:return True
            except (KeyError,TypeError,ValueError,OSError):return True
        if catalog_item.get("silero_native"):
            # Silero profiles contain voice.json only. Required model assets
            # belong to the one declared shared store, not every language folder.
            identity = str(catalog_item.get("shared_model_id") or "")
            relative = installed_config.get("shared_model_path")
            if (not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,100}", identity)
                    or installed_config.get("engine") != "silero"
                    or installed_config.get("shared_model_id") != "silero-" + identity
                    or not isinstance(relative, str) or not relative):
                return True
            try:
                expected = (file_root.parent / "_models" / ("silero-" + identity)).resolve()
                if ((file_root / relative).resolve() != expected
                        or (file_root / installed_config.get("model_dir", relative)).resolve() != expected):
                    return True
            except (OSError, ValueError, TypeError):
                return True
            file_root = expected
        for relative, size in (catalog_item.get("required_files") or {}).items():
            target = file_root/relative
            # Hosted manifests give exact member sizes, including deliberately
            # empty Python package markers. Older component contracts use zero
            # as an unspecified, nonempty size; preserve that existing meaning.
            # Silero's verified local-install route drops model_archive but
            # retains the authenticated member manifest and its exact sizes.
            exact_size = bool(catalog_item.get("model_archive")) or bool(size) or any(
                asset.get("path") == relative and asset.get("size") == size
                for asset in catalog_item.get("files", ())
            )
            if not target.is_file() or (target.stat().st_size != size if exact_size else target.stat().st_size == 0):
                return True
    return False


def pending_model_updates(catalog, installed):
    """Known installed catalog entries only; never install unrelated new models."""
    by_id = {str(item["id"]): item for item in catalog}
    for item in catalog:
        for old_id in item.get("replaces_catalog_ids", ()):
            by_id[str(old_id)] = item
    result = []
    installed_ids = {str(voice["id"]) for voice in installed}
    for voice in installed:
        item = by_id.get(str(voice["id"]))
        if item and str(voice["id"]) != str(item["id"]) and str(item["id"]) in installed_ids:
            continue
        if item and catalog_update_available(item, voice["config"], voice.get("folder")) and not any(queued["id"] == item["id"] for queued in result):
            if str(voice["id"]) != str(item["id"]):
                result.append({**item, "upgrade_source_id": voice["id"], "upgrade_source_folder": str(voice["folder"])})
            else:
                result.append(item)
    return result


def promote_model_staging(staging, destination, previous_model=None):
    """Commit a complete staged installation, rolling back a failed promotion."""
    staging, destination = Path(staging), Path(destination)
    if staging.parent.resolve() != destination.parent.resolve() or not (staging/"voice.json").is_file():
        raise ValueError("Invalid model installation staging")
    json.loads((staging/"voice.json").read_text(encoding="utf-8"))
    previous = Path(previous_model) if previous_model is not None and not destination.exists() else destination
    if previous.parent.resolve() != destination.parent.resolve():
        raise ValueError("The previous model must be in the same installed-model root")
    backup = destination.parent/"_models"/".sonata-model-update-backups"/previous.name
    moved = False
    if previous.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            # Keep an existing rollback instead of destructively replacing it.
            import uuid
            backup = backup.with_name(backup.name+"-"+uuid.uuid4().hex[:12])
        previous.rename(backup)
        moved = True
    try:
        staging.rename(destination)
    except BaseException:
        if moved and not previous.exists():
            backup.rename(previous)
        raise
    if moved:
        _pending_promotions[_promotion_key(destination)] = (backup, previous.name)
    else:
        _pending_promotions.pop(_promotion_key(destination), None)
    return backup if moved else None


def preserve_pocket_user_files(source_directory, destination_directory):
    """Copy user-owned Pocket banks and recordings, but never model caches."""
    source = Path(source_directory)
    destination = Path(destination_directory)
    if not source.is_dir():
        return []
    destination.mkdir(parents=True, exist_ok=True)
    copied = []
    for path in source.iterdir():
        if not path.is_file() or (path.suffix.casefold() not in {".npy", ".safetensors", ".wav"}
                                  and not path.name.endswith('.pocket-voice.json')):
            continue
        target = destination / path.name
        shutil.copy2(path, target)
        copied.append(target)
    return copied
