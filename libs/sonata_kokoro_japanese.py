"""Reading bridge for the native Kokoro 1.0 Japanese catalog profile."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys

PROFILE = "kokoro-multi-lang-v1_0-ja"
COMPONENT = "kokoro_japanese_readings"
VERSION = 1
_REVISION = "piper-frontends-619f5135-v1"
_HAN_RANGES = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af\u3005"
_HAN = re.compile(f"[{_HAN_RANGES}]")
_JAPANESE_RUN = re.compile(rf"[{_HAN_RANGES}\u3041-\u3096\u30a1-\u30fa\u30fc]+")
_KATAKANA = re.compile(r"[\u30a1-\u30f6\u30fc]+")
_CHARACTER_NAME_WORD = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u30fc]+")
_HIRAGANA = str.maketrans({cp: cp - 0x60 for cp in range(0x30A1, 0x30F7)})
_REQUIRED_FILES = (
    "runtime/pyopenjtalk/__init__.py",
    "runtime/pyopenjtalk/dictionary/sys.dic",
    "runtime/sudachipy/__init__.py",
)


def selected(metadata):
    return (
        metadata.get("catalog_id") == PROFILE
        and metadata.get("engine") == "kokoro"
        and metadata.get("lang") == "ja"
    )


def is_single_kanji(text):
    return _HAN.fullmatch(text) is not None


def character_name(text, lookup):
    """Pick a native Japanese description which the Japanese model can read."""
    try:
        descriptions = lookup("ja", text) or ()
    except LookupError:
        return None
    for description in descriptions:
        words = description.split()
        if words and all(_CHARACTER_NAME_WORD.fullmatch(word) for word in words):
            return " ".join(words)
    return None


def _assets(voice_directory):
    return Path(voice_directory).parent.parent / "shared/piper-frontends" / _REVISION / "japanese"


def profile_ready(voice_directory):
    root = _assets(voice_directory)
    try:
        marker = json.loads((root / "frontend-files.json").read_text("utf-8"))
        return (
            marker.get("revision") == _REVISION
            and marker.get("language") == "japanese"
            and all(name in marker.get("files", {}) and (root / name).is_file()
                    for name in _REQUIRED_FILES)
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return False


@lru_cache(maxsize=1)
def _reader(root):
    root = root.resolve()
    manifest = json.loads((root / "frontend-files.json").read_text("utf-8"))
    for name, expected in manifest["files"].items():
        relative = PurePosixPath(name)
        member = root / relative
        if (relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name
                or not member.resolve().is_relative_to(root)):
            raise ValueError("Invalid Japanese reading asset path")
        with member.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("Japanese reading asset failed its checksum")
    runtime = str(root / "runtime")
    if runtime not in sys.path:
        sys.path.insert(0, runtime)
    import pyopenjtalk

    if not Path(pyopenjtalk.__file__).resolve().is_relative_to(Path(runtime).resolve()):
        raise RuntimeError("The selected Japanese reading module has a different source")
    return pyopenjtalk.run_frontend


def project_readings(text, analyze):
    """Substitute the readings of precisely aligned kanji words in speech text."""
    def project(match):
        surface = match.group()
        if not _HAN.search(surface):
            return surface
        features = analyze(surface)
        if "".join(row["string"] for row in features) != surface:
            raise ValueError("Japanese reader could not align this text")
        result = []
        for row in features:
            original = row["string"]
            if not _HAN.search(original):
                result.append(original)
                continue
            reading = row.get("read")
            if not reading or not _KATAKANA.fullmatch(reading):
                raise ValueError("Japanese reader could not resolve a kanji reading")
            result.append(reading.translate(_HIRAGANA))
        return "".join(result)

    return _JAPANESE_RUN.sub(project, text)


def prepare_text(text, voice_directory):
    if not _HAN.search(text):
        return text
    if not profile_ready(voice_directory):
        raise RuntimeError("Update Kokoro 1.0 Full Japanese in Sonata Voice Manager")
    analyze = _reader(_assets(voice_directory))
    return project_readings(text, lambda run: analyze(
        run, run_marine=False, predict_nani=False, use_sudachi_kanji_yomi=False))
