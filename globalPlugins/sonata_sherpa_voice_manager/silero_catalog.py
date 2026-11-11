"""Validate explicitly supplied Silero manifests; no speculative public URLs."""
import json
from pathlib import PurePosixPath
import re
from urllib.parse import urlparse


def validate_item(item):
    if not isinstance(item, dict) or not item.get("silero_native"):
        raise ValueError("Not a Silero catalog entry")
    for key in ("id", "shared_model_id"):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,100}", str(item.get(key, ""))):
            raise ValueError("Invalid Silero model identity")
    if not item.get("lang") or not item.get("license"):
        raise ValueError("Silero language and license must be explicit")
    names = set()
    for entry in item.get("files", ()):
        name = entry["path"]
        path = PurePosixPath(name)
        if "\\" in name or ":" in name or path.is_absolute() or ".." in path.parts or name != path.as_posix():
            raise ValueError("Unsafe Silero asset path")
        if name.casefold() in names:
            raise ValueError("Duplicate Silero asset")
        names.add(name.casefold())
        if not re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", "")):
            raise ValueError("Silero assets require SHA-256 identities")
        if urlparse(entry.get("url", "")).scheme not in ("https", "file"):
            raise ValueError("Silero assets require HTTPS or an explicit local file")
    if not {"runtime.py", "frontend.json", "acoustic.onnx", "vocoder.onnx"} <= names:
        raise ValueError("Incomplete Silero runtime manifest")
    return item


def read_local_catalog(path):
    if not path.is_file():
        return []
    items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("Silero local catalog must contain a list")
    return [validate_item(item) for item in items]
