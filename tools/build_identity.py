"""Local build identities. No publication, runtime or installed-NVDA changes.

prepare-internal changes only manifest.ini and build-state.json. Commit them
before building. A small ledger in Git's common directory serializes allocations
across linked worktrees and prevents an old checkout from reusing a number.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import uuid
import zipfile


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, encoding="utf-8"
    ).strip()


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("Use a two- or three-part numeric version")
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (3 - len(parts))


def state_at(root):
    state = json.loads((root / "build-state.json").read_text(encoding="utf-8"))
    if state.get("schema") != 1 or state.get("kind") not in ("published", "internal", "release", "rc"):
        raise ValueError("Unknown build-state schema or kind")
    if len(state["published_version"].split(".")) != 2 or len(state["target_version"].split(".")) != 2:
        raise ValueError("Public release and target versions must have two parts")
    if version(state["target_version"]) <= version(state["published_version"]):
        raise ValueError("Target release must follow the published release")
    number = state.get("internal_number")
    if type(number) is not int or number < 0 or (state["kind"] == "internal" and number == 0):
        raise ValueError("Invalid internal build counter")
    if state['kind'] == 'rc' and (type(state.get('rc_number')) is not int or state['rc_number'] < 1):
        raise ValueError('Invalid release-candidate counter')
    return state


def identity(state):
    kind = state["kind"]
    if kind == "internal":
        number = f'{state["published_version"]}.{state["internal_number"]}'
        if version(number) >= version(state["target_version"]):
            raise ValueError("Internal version must precede its target release")
    elif kind == 'rc':
        number = f'{state["target_version"]}.RC{state["rc_number"]}'
    else:
        number = state["published_version"] if kind == "published" else state["target_version"]
    suffix = "-internal" if kind == "internal" else ""
    return {"version": number, "kind": kind,
            "target_version": state["target_version"],
            "filename": f"sonata_sherpa_voices-{number}{suffix}.nvda-addon"}


def manifest_version(data):
    matches = re.findall(rb"(?m)^version[ \t]*=[ \t]*([^\r\n]+)", data)
    if len(matches) != 1:
        raise ValueError("Manifest needs exactly one version")
    return matches[0].decode("utf-8").strip().strip('"')


def atomic_write(path, data):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


@contextmanager
def ledger(root):
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    lock = common / "sonata-build-identity.lock"
    path = common / "sonata-build-identity.json"
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RuntimeError("Another build identity operation is active; no number was changed") from None
    try:
        os.close(handle)
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"counters": {}, "versions": {}}
        yield data
        atomic_write(path, json_bytes(data))
    finally:
        lock.unlink()


def prepare(root, kind):
    state = state_at(root)
    original = (root / "manifest.ini").read_bytes()
    if manifest_version(original) != identity(state)["version"]:
        raise ValueError("Manifest and tracked build state disagree; reconcile them before allocating")
    with ledger(root) as shared:
        if kind == "internal":
            base = state["published_version"]
            state["internal_number"] = max(state["internal_number"], shared["counters"].get(base, 0)) + 1
            shared["counters"][base] = state["internal_number"]
        elif kind == 'rc':
            base = state['target_version'] + '.RC'
            # Legacy non-RC states carried the previous release's counter.
            # Only reuse a local counter when its release scope is known;
            # the shared per-target ledger remains authoritative across worktrees.
            scope = state.get('rc_target_version')
            if scope is None and state['kind'] == 'rc':
                scope = state['target_version']
            local = state.get('rc_number', 0) if scope == state['target_version'] else 0
            state['rc_number'] = max(local, shared['counters'].get(base, 0)) + 1
            state['rc_target_version'] = state['target_version']
            shared['counters'][base] = state['rc_number']
        state["kind"] = kind
        result = identity(state)
        # Reserve the counter before changing source. A failed write consumes a
        # number; gaps are harmless, whereas reusing a delivered number is not.
        common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        atomic_write(common / "sonata-build-identity.json", json_bytes(shared))
        updated = re.sub(rb"(?m)^(version[ \t]*=[ \t]*)[^\r\n]+",
                         lambda match: match[1] + result["version"].encode("ascii"), original)
        atomic_write(root / "manifest.ini", updated)
        atomic_write(root / "build-state.json", json_bytes(state))
    return result


def preflight(root, output, reserve=False):
    root, output = root.resolve(), output.absolute()
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Builds require a clean committed checkout")
    state = state_at(root)
    result = identity(state)
    if result["kind"] == "published":
        raise ValueError("This version is already published; prepare a new internal build first")
    if manifest_version((root / "manifest.ini").read_bytes()) != result["version"]:
        raise ValueError("Manifest version does not match tracked build state")
    if output.name != result["filename"]:
        raise ValueError("Expected package filename: " + result["filename"])
    if output.exists() or output.is_symlink():
        raise FileExistsError("Never overwrite an existing package: " + output.name)
    result["source_commit"] = git(root, "rev-parse", "HEAD")
    result["source_tree"] = git(root, "rev-parse", "HEAD^{tree}")
    result["internal_number"] = state["internal_number"]
    with ledger(root) as shared:
        if result["kind"] == "internal" and shared["counters"].get(state["published_version"]) != state["internal_number"]:
            raise ValueError("Stale or unallocated internal build number; allocate a fresh one")
        if result['kind'] == 'rc' and shared['counters'].get(state['target_version'] + '.RC') != state['rc_number']:
            raise ValueError('Stale or unallocated release candidate; allocate a fresh one')
        previous = shared["versions"].get(result["version"])
        if previous and previous != result["source_commit"]:
            raise ValueError("This version already belongs to another source commit; allocate a new version")
        if reserve:
            shared["versions"][result["version"]] = result["source_commit"]
    return result


def check_archive(package, expected):
    with zipfile.ZipFile(package) as archive:
        entries = archive.infolist()
        # Python normalizes backslashes and truncates at NUL when reading ZIP
        # names. Validate the original header names, not that sanitized view.
        names = [entry.orig_filename for entry in entries]
        if len(names) != len(set(entry.filename.casefold() for entry in entries)):
            raise ValueError("Duplicate package members")
        if "manifest.ini" not in names or "./manifest.ini" in names:
            raise ValueError("Manifest must be literally at archive root")
        if any("\0" in name or name.startswith(("/", "\\", "./")) or "\\" in name or
               ":" in name or ".." in name.split("/") for name in names):
            raise ValueError("Unsafe package member")
        internal_docs = [entry.filename for entry in entries
                         if not entry.is_dir() and entry.filename.startswith('doc/')
                         and entry.filename != 'doc/style.css'
                         and not re.fullmatch(r'doc/[^/]+/(?:readme|credits)\.html', entry.filename)]
        if internal_docs:
            raise ValueError('Internal or unapproved documentation in package: ' + ', '.join(internal_docs))
        if manifest_version(archive.read("manifest.ini")) != expected["version"]:
            raise ValueError("Archived manifest differs from allocated version")
        if archive.comment.decode("ascii") != expected["source_commit"]:
            raise ValueError("Archive source commit does not match reserved source")
        if archive.testzip() is not None:
            raise ValueError("Archive integrity check failed")
    with package.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(expected, sha256=digest, size_bytes=package.stat().st_size,
                file_count=sum(not entry.is_dir() for entry in entries),
                validated_utc=datetime.now(timezone.utc).isoformat())


def record(root, package, commit, receipt):
    current = preflight(root, root / identity(state_at(root))["filename"])
    if current["source_commit"] != commit or package.name != current["filename"]:
        raise ValueError("Source or package identity changed during build")
    result = check_archive(package, current)
    # Receipts live outside the deliverable. A package cannot contain its own
    # final hash; do not claim an embedded package hash or alter runtime logs.
    receipt.parent.mkdir(parents=True, exist_ok=True)
    if receipt.exists():
        previous = json.loads(receipt.read_text(encoding="utf-8"))
        for key in ("version", "kind", "source_commit", "source_tree", "sha256", "size_bytes", "file_count"):
            if previous.get(key) != result[key]:
                raise ValueError("Existing receipt identifies a different package; never replace it")
        return previous
    with receipt.open("xb") as stream:
        stream.write(json_bytes(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare-internal", "prepare-release", "prepare-rc", "preflight", "record"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--reserve", action="store_true")
    parser.add_argument("--package", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    if args.command.startswith("prepare-"):
        result = prepare(args.root, args.command.removeprefix("prepare-"))
    elif args.command == "preflight":
        if not args.output:
            parser.error("preflight requires --output")
        result = preflight(args.root, args.output, args.reserve)
    else:
        if not all((args.package, args.commit, args.receipt)):
            parser.error("record requires --package, --commit and --receipt")
        result = record(args.root, args.package, args.commit, args.receipt)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
