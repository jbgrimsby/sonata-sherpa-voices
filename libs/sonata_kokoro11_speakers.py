"""Speaker IDs from the native Kokoro 1.1 FP32 Sherpa graph."""
from functools import lru_cache
import hashlib
from pathlib import Path


MODEL_ID = "kokoro-multi-lang-v1_1"
CHINESE_ID = MODEL_ID + "-zh"
REMOVED_NAME = "zf_009"
SPEAKERS = (
    "af_maple", "af_sol", "bf_vale",
    *(f"zf_{i:03d}" for i in (
        1, 2, 3, 4, 5, 6, 7, 8, 17, 18, 19, 21, 22, 23, 24, 26, 27, 28,
        32, 36, 38, 39, 40, 42, 43, 44, 46, 47, 48, 49, 51, 59, 60, 67, 70,
        71, 72, 73, 74, 75, 76, 77, 78, 79, 83, 84, 85, 86, 87, 88, 90, 92,
        93, 94, 99,
    )),
    *(f"zm_{i:03d}" for i in (
        9, 10, 11, 12, 13, 14, 15, 16, 20, 25, 29, 30, 31, 33, 34, 35, 37,
        41, 45, 50, 52, 53, 54, 55, 56, 57, 58, 61, 62, 63, 64, 65, 66, 68,
        69, 80, 81, 82, 89, 91, 95, 96, 97, 98, 100,
    )),
)
_CHINESE = {str(i): name for i, name in enumerate(SPEAKERS) if i >= 3}
_STALE = SPEAKERS[:11] + (REMOVED_NAME,) + SPEAKERS[11:]
_STALE_CHINESE = {str(i): name for i, name in enumerate(_STALE) if i >= 3}
_SAVED_IDS = {name: i for i, name in _STALE_CHINESE.items() if name != REMOVED_NAME}


@lru_cache(maxsize=8)
def _sha256(path, size, modified, created):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _file_matches(root, filename, size, sha256):
    try:
        path = (Path(root) / filename).resolve(strict=True)
        stat = path.stat()
        return stat.st_size == size and _sha256(
            path, size, stat.st_mtime_ns, stat.st_ctime_ns
        ) == sha256
    except (OSError, TypeError, ValueError):
        return False


def known_chinese_profile(config, root):
    return (
        config.get("catalog_id") == CHINESE_ID
        and config.get("shared_model_id") == MODEL_ID
        and config.get("engine") == "kokoro"
        and config.get("lang") == "zh"
        and config.get("speakers") in (_STALE_CHINESE, _CHINESE)
        and _file_matches(root, config.get("model"), 325561476,
                          "99db0bc8fd0c5033d249fe922db16768b71b4a6b26cfd93d206fbf66c76efb5f")
        and _file_matches(root, config.get("voices"), 53790720,
                          "e64a5a581d8c2a350d848f51c3121657cd83aa07ed6109172177345874a7244c")
    )


def repair_profile(config, root):
    """Read an old Manager profile without rewriting it or guessing its bank."""
    if (config.get("speakers") != _STALE_CHINESE or config.get("default_speaker") != 3
            or not known_chinese_profile(config, root)):
        return config
    return dict(config, speakers=_CHINESE)


def saved_speaker_id(config, root, name):
    """Keep stored selector identities stable across a Manager reinstall."""
    if config.get("speakers") == _CHINESE and known_chinese_profile(config, root):
        return _SAVED_IDS.get(name)
    return None


def removed_speaker(config, root, name):
    return name == REMOVED_NAME and known_chinese_profile(config, root)
