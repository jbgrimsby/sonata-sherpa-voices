"""Install only pinned language-specific frontend assets, never pip or live code.

The ordinary manager download callback supplies its normal HTTPS policy and
hash verification. Larger assets remain outside the add-on, shared per language.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import threading
import tarfile
import zipfile

_LOCK = threading.RLock()


def _hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _relative(name):
    path = PurePosixPath(name)
    if not name or "\\" in name or ":" in name or path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe Piper frontend asset path")
    return path


def install_frontend(addon, shared, language, download):
    manifest = json.loads((Path(addon)/"resources/piper-frontends.json").read_text(encoding="utf-8"))
    entries = manifest["frontends"][language]
    revision = manifest.get("frontend_revisions", {}).get(language, manifest["revision"])
    destination = Path(shared)/"piper-frontends"/revision/language
    marker = destination/"frontend-files.json"
    with _LOCK:
        if marker.is_file():
            saved = json.loads(marker.read_text(encoding="utf-8"))
            if saved.get("revision") == revision and saved.get("language") == language and all(
                (destination/_relative(name)).is_file() and _hash(destination/name) == digest for name,digest in saved.get("files", {}).items()
            ) and saved.get("files"):
                return destination, _hash(marker)
        staging = destination.with_name(language+"-installing")
        if staging.exists():
            raise RuntimeError("Another Piper frontend installation is pending")
        staging.mkdir(parents=True)
        files = {}
        try:
            for index, entry in enumerate(entries):
                archive = staging/("asset-"+str(index))
                download(entry["url"], archive, entry["sha256"])
                if archive.stat().st_size != entry["bytes"]:
                    raise ValueError("Piper frontend asset size mismatch")
                if entry.get("archive") == 'tar.gz':
                    with tarfile.open(archive, 'r:gz') as bundle:
                        members = entry['members']
                        selected = [member for member in bundle.getmembers() if member.name in members]
                        if (len(selected) != len(members) or len({m.name for m in selected}) != len(members)
                                or any(not m.isfile() for m in selected)
                                or sum(m.size for m in selected) != entry['unpacked_bytes']):
                            raise ValueError('Piper frontend archive inventory mismatch')
                        for member in selected:
                            spec = members[member.name]
                            relative = _relative(spec['target'])
                            target = staging/relative
                            if target.exists():
                                raise ValueError('Piper frontend assets overlap')
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with bundle.extractfile(member) as source, target.open('wb') as output:
                                shutil.copyfileobj(source, output, 1024*1024)
                            digest = _hash(target)
                            if digest != spec['sha256']:
                                raise ValueError('Piper frontend member checksum mismatch')
                            files[relative.as_posix()] = digest
                    archive.unlink()
                elif entry.get("wheel"):
                    with zipfile.ZipFile(archive) as wheel:
                        names = entry.get("members") or {name: {"target": "runtime/"+name} for name in wheel.namelist() if not name.endswith("/")}
                        for member, spec in names.items():
                            relative = _relative(spec["target"])
                            target = staging/relative
                            if target.exists():
                                raise ValueError("Piper frontend assets overlap")
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with wheel.open(member) as source, target.open("wb") as output:
                                shutil.copyfileobj(source, output, 1024*1024)
                            digest = _hash(target)
                            if spec.get("sha256") and digest != spec["sha256"]:
                                raise ValueError("Piper frontend member checksum mismatch")
                            files[relative.as_posix()] = digest
                    archive.unlink()
                else:
                    relative = _relative(entry["target"])
                    target = staging/relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    archive.replace(target)
                    files[relative.as_posix()] = entry["sha256"]
            (staging/"frontend-files.json").write_text(json.dumps({"revision": revision, "language": language, "files": files}, sort_keys=True, indent=2), encoding="utf-8")
            destination.parent.mkdir(parents=True, exist_ok=True)
            # A damaged shared installation is retained for diagnosis, not
            # silently recursively deleted while another profile may use it.
            if destination.exists():
                raise RuntimeError("Existing Piper frontend assets are damaged; installation was not replaced")
            staging.replace(destination)
            return destination, _hash(marker)
        except Exception:
            if staging.exists() and staging.resolve().parent == destination.resolve().parent:
                shutil.rmtree(staging)
            raise
