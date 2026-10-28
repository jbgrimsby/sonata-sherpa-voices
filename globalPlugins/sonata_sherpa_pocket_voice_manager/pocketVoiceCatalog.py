# coding: utf-8
"""Downloadable Pocket TTS reference voices from Kyutai's Hugging Face repository."""
import json
import urllib.parse
import urllib.request
from pathlib import Path

# Load the one pure download module without importing a synthesizer or UI package.
import importlib.util as _https_importlib
import sys as _https_sys
_https_path = Path(__file__).resolve().parents[2] / "libs/sonata_https.py"
network = _https_sys.modules.get("_sonata_https")
if network is None:
    _https_spec = _https_importlib.spec_from_file_location("_sonata_https", _https_path)
    network = _https_importlib.module_from_spec(_https_spec)
    _https_sys.modules[_https_spec.name] = network
    _https_spec.loader.exec_module(network)
elif Path(network.__file__).resolve() != _https_path.resolve():
    raise ImportError("A different Sonata download module is loaded; restart required")

API_URL = "https://huggingface.co/api/models/kyutai/tts-voices/tree/main"
RESOLVE_PREFIX = "https://huggingface.co/kyutai/tts-voices/resolve/main/"
# Show only collections known to contain English reference speech.
# The general voice-donations collection is multilingual, so it must not be
# exposed until the repository provides reliable per-file language metadata.
ALLOWED_ROOTS = ("vctk/", "alba-mackenna/", "voice-zero/")


def _read_page(url):
    req = urllib.request.Request(url, headers={"User-Agent": "NVDA Sonata Sherpa Voices"})
    with network.urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8")), response.headers.get("Link")


def _next_link(link):
    if not link:
        return None
    for part in link.split(","):
        if 'rel="next"' in part:
            return part.split(";", 1)[0].strip().strip("<>")
    return None


def load_english_voices():
    """Return one catalog item per usable WAV, preferring enhanced recordings."""
    url = API_URL + "?recursive=true&expand=false&limit=1000"
    files = []
    while url:
        page, link = _read_page(url)
        files.extend(item for item in page if item.get("type") == "file")
        url = _next_link(link)

    wavs = {}
    for item in files:
        path = str(item.get("path") or "")
        low = path.lower()
        if not low.endswith(".wav") or not low.startswith(ALLOWED_ROOTS):
            continue
        base = path[:-13] if low.endswith("_enhanced.wav") else path[:-4]
        previous = wavs.get(base)
        if previous is None or low.endswith("_enhanced.wav"):
            wavs[base] = path

    result = []
    for base, path in wavs.items():
        root = path.split("/", 1)[0]
        relative = base.split("/", 1)[-1]
        display = relative.replace("/", " — ").replace("_", " ").replace("-", " ")
        display = " ".join(word.capitalize() for word in display.split())
        license_name = "CC BY 4.0" if root in ("vctk", "alba-mackenna") else "CC0"
        result.append({
            "name": display,
            "path": path,
            "url": RESOLVE_PREFIX + urllib.parse.quote(path, safe="/"),
            "source": root.replace("-", " ").title(),
            "license": license_name,
        })
    return sorted(result, key=lambda item: item["name"].casefold())
