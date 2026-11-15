# coding: utf-8
"""Safely share Sherpa's identical espeak-ng-data between installed voices."""

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path


SHARED_DIRECTORY_NAME = "espeak-ng-data"
MARKER_NAME = "espeak-ng-data.json"
REQUIRED_FILES = ("phondata", "phonindex", "phontab", "intonations")
MINIMUM_FILE_COUNT = 300


def _tree_info(directory):
    directory = Path(directory)
    if not directory.is_dir():
        raise RuntimeError("The eSpeak data directory is missing")
    for name in REQUIRED_FILES:
        if not (directory / name).is_file():
            raise RuntimeError("The eSpeak data directory is incomplete: missing " + name)
    if not (directory / "lang").is_dir() or not (directory / "voices").is_dir():
        raise RuntimeError("The eSpeak language or voice data is missing")

    files = sorted(
        (path for path in directory.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(directory).as_posix().casefold(),
    )
    if len(files) < MINIMUM_FILE_COUNT:
        raise RuntimeError("The eSpeak data directory contains too few files")

    digest = hashlib.sha256()
    byte_count = 0
    for path in files:
        relative = path.relative_to(directory).as_posix()
        size = path.stat().st_size
        byte_count += size
        file_digest = hashlib.sha256()
        with path.open("rb") as source:
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                file_digest.update(block)
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(size).encode("ascii"))
        digest.update(b"\0")
        digest.update(file_digest.hexdigest().encode("ascii"))
        digest.update(b"\n")
    return {
        "version": 1,
        "files": len(files),
        "bytes": byte_count,
        "fingerprint": digest.hexdigest(),
    }


def _write_json_atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
        os.replace(os.fspath(temporary), os.fspath(path))
    finally:
        if temporary.exists():
            temporary.unlink()


def _write_shared_marker(shared_parent, info):
    _write_json_atomic(Path(shared_parent) / MARKER_NAME, info)


def _ensure_shared(source, shared_parent):
    """Return (directory, is_shared, info) without removing source."""
    source = Path(source)
    shared_parent = Path(shared_parent)
    shared = shared_parent / SHARED_DIRECTORY_NAME
    source_info = _tree_info(source)

    try:
        shared_info = _tree_info(shared)
    except Exception:
        shared_info = None

    if shared_info:
        _write_shared_marker(shared_parent, shared_info)
        return shared, source_info["fingerprint"] == shared_info["fingerprint"], shared_info

    shared_parent.mkdir(parents=True, exist_ok=True)
    staging = shared_parent / (".espeak-ng-data-installing-" + uuid.uuid4().hex)
    backup = None
    try:
        shutil.copytree(source, staging)
        staged_info = _tree_info(staging)
        if staged_info["fingerprint"] != source_info["fingerprint"]:
            raise RuntimeError("The staged eSpeak data failed verification")
        if shared.exists():
            backup = shared_parent / (".espeak-ng-data-broken-" + uuid.uuid4().hex)
            shared.rename(backup)
        staging.rename(shared)
        _write_shared_marker(shared_parent, staged_info)
        if backup and backup.exists():
            shutil.rmtree(backup)
        return shared, True, staged_info
    except Exception:
        if staging.exists():
            shutil.rmtree(staging)
        if backup and backup.exists() and not shared.exists():
            backup.rename(shared)
        raise


def share_extracted_data(model_root, config_root, shared_parent):
    """Share a newly extracted model's data and return its config-relative path."""
    model_root = Path(model_root)
    config_root = Path(config_root)
    candidates = sorted(
        (path for path in model_root.rglob(SHARED_DIRECTORY_NAME) if path.is_dir()),
        key=lambda path: len(path.parts),
    )
    if not candidates:
        return None

    source = candidates[0]
    shared, identical, unused_info = _ensure_shared(source, shared_parent)
    selected = source
    if identical:
        if source.resolve() != shared.resolve():
            shutil.rmtree(source)
        selected = shared
    return os.path.relpath(os.fspath(selected), os.fspath(config_root)).replace("\\", "/")


def shared_relative_path(config_root, shared_parent):
    """Return an existing validated shared path relative to a voice config."""
    shared = Path(shared_parent) / SHARED_DIRECTORY_NAME
    _tree_info(shared)
    return os.path.relpath(os.fspath(shared), os.fspath(config_root)).replace("\\", "/")


def configured_relative_path(model_root, config_root):
    """Keep a reused archive installation's validated shared-data reference.

    Extracted data is moved out of an archive model on first installation. A
    subsequent staging copy therefore has voice.json, not a local data folder.
    Never infer a frontend for a graph which did not previously configure one.
    """
    model_root = Path(model_root)
    config_path = model_root / "voice.json"
    if not config_path.is_file():
        return None
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not config.get("data_dir"):
        return None
    selected = _configured_data_path(config_path, config)
    _tree_info(selected)
    return os.path.relpath(os.fspath(selected), os.fspath(config_root)).replace("\\", "/")


def _configured_data_path(config_path, config):
    value = config.get("data_dir")
    if not value:
        candidate = config_path.parent / SHARED_DIRECTORY_NAME
    else:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = config_path.parent / candidate
    return Path(os.path.abspath(os.fspath(candidate)))


def migrate_installed_voices(voices_root, shared_parent, logger=None):
    """Move identical existing voice data to one shared, crash-safe location."""
    voices_root = Path(voices_root)
    if not voices_root.is_dir():
        return 0

    records = []
    for config_path in sorted(voices_root.rglob("voice.json"), key=lambda path: str(path).casefold()):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            data_path = _configured_data_path(config_path, config)
            if data_path.is_dir() and data_path.name == SHARED_DIRECTORY_NAME:
                data_info = _tree_info(data_path)
                records.append((config_path, config, data_path, data_info))
        except Exception:
            if logger:
                logger.exception("Could not inspect Sonata eSpeak data for %s", config_path)

    if not records:
        return 0

    shared = Path(shared_parent) / SHARED_DIRECTORY_NAME
    try:
        shared_info = _tree_info(shared)
        _write_shared_marker(shared_parent, shared_info)
    except Exception:
        groups = {}
        for record in records:
            groups.setdefault(record[3]["fingerprint"], []).append(record)
        selected_group = max(groups.values(), key=len)
        shared, unused_identical, shared_info = _ensure_shared(
            selected_group[0][2], shared_parent
        )
    migrated = 0
    removable = set()
    for config_path, config, data_path, data_info in records:
        try:
            if data_info["fingerprint"] != shared_info["fingerprint"]:
                continue
            relative = os.path.relpath(
                os.fspath(shared), os.fspath(config_path.parent)
            ).replace("\\", "/")
            if config.get("data_dir") != relative:
                config["data_dir"] = relative
                _write_json_atomic(config_path, config)
            if data_path.resolve() != shared.resolve():
                removable.add(data_path)
            migrated += 1
        except Exception:
            if logger:
                logger.exception("Could not migrate Sonata eSpeak data for %s", config_path)

    referenced = set()
    for config_path in voices_root.rglob("voice.json"):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            referenced.add(_configured_data_path(config_path, config).resolve())
        except Exception:
            continue
    for duplicate in sorted(removable, key=lambda path: len(path.parts), reverse=True):
        try:
            if duplicate.resolve() not in referenced and duplicate.exists():
                shutil.rmtree(duplicate)
        except Exception:
            if logger:
                logger.exception("Could not remove duplicate Sonata eSpeak data at %s", duplicate)
    return migrated
