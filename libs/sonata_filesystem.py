"""Shared filesystem IO paths; keep ordinary paths for identity/fingerprints."""
import os
from pathlib import Path
import shutil


def filesystem_path(path):
    """Explicit long paths also work in NVDA's non-long-path-aware host."""
    value = os.path.abspath(os.fspath(path))
    if os.name != 'nt' or value.startswith('\\\\?\\'):
        return value
    if value.startswith('\\\\'):
        return '\\\\?\\UNC\\' + value[2:]
    return '\\\\?\\' + value


def remove_tree(path):
    """Remove the selected tree without silently ignoring inaccessible children."""
    target = Path(os.path.abspath(os.fspath(path)))
    if target.parent == target:
        raise ValueError('A filesystem root is not a model directory')
    shutil.rmtree(filesystem_path(target))
