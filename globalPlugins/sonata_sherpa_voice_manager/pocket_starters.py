"""Install the explicitly approved starter library without replacing user banks.

Only real embeddings and model-specific saved states are installed as speakers.
Reference recordings are inputs to the target encoder, never selectable banks.
"""
import hashlib
import json
from pathlib import Path
import shutil
import importlib.util
import sys

_language_path = Path(__file__).resolve().parents[2] / 'libs/sonata_pocket_languages.py'
languages = sys.modules.get('_sonata_pocket_languages')
if languages is None:
    _spec = importlib.util.spec_from_file_location('_sonata_pocket_languages', _language_path)
    languages = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = languages
    _spec.loader.exec_module(languages)
elif Path(languages.__file__).resolve() != _language_path.resolve():
    raise ImportError('A different Sonata language module is loaded; restart required')

REVISION = 1
UPSTREAM_NAMES = frozenset("alba anna azelma bill_boerst caro_davy charles cosette eponine estelle eve fantine george giovanni jane javert jean juergen lola marius mary michael paul peter_yearsley rafael stuart_bell vera".split())
SONATA_NAMES = ("Jim Grimsby Jr", "Raquel Vega", "bria", "loona")
SONATA_SHA256 = {
    "Jim Grimsby Jr": "9476111c00159984d15c37212b7f5f1065ca7ef2ff1fc0fe38988e896482193a",
    "Raquel Vega": "77e8984e0e04369928a3d287d91b5478437c0f78a43405900dd0d6148bede2c3",
    "bria": "64f55f43a20445841612395ae7f26b47e6078855e2694084a4358c1787315b18",
    "loona": "ddd92db5f4667a386d181ec02c37b040c059f881e61f8bc3eaccac7d7cada227",
}


def _sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(addon, english):
    """Fail before installation/promotion when the release lost intended assets."""
    addon = Path(addon)
    rows = []
    if english:
        root = addon / "resources/pocket_starters"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        upstream = manifest["voices"]
        if manifest.get("revision") != REVISION or len(upstream) != 26 or {r["name"] for r in upstream} != UPSTREAM_NAMES:
            raise ValueError("The complete 26-voice Pocket starter library is required")
        for row in upstream:
            if languages.offered_in_source_catalog(row):
                continue
            expected_file = row["name"] + (".safetensors" if row["name"] == "rafael" else ".npy")
            if row["file"] != expected_file:
                raise ValueError("Invalid Pocket starter bank filename")
            bank = root / row["file"]
            if bank.stat().st_size != row["bytes"] or _sha(bank) != row["sha256"]:
                raise ValueError("Pocket starter bank checksum mismatch: " + row["name"])
            rows.append(bank)
            for state in row.get('states', ()):
                state_path = root / state['file']
                if state_path.resolve().is_relative_to(root.resolve()) and state_path.is_file() and state_path.stat().st_size == state['bytes'] and _sha(state_path) == state['sha256']:
                    continue
                raise ValueError('Pocket starter companion state is missing or corrupt')
        if not (root / "NOTICES.txt").is_file():
            raise ValueError("Pocket starter voice notices are missing")
    for name in SONATA_NAMES:
        bank = addon / "pocketVoices" / (name + ".npy")
        if not bank.is_file() or _sha(bank) != SONATA_SHA256[name]:
            raise ValueError("Sonata starter bank is missing: " + name)
        rows.append(bank)
    return rows


def install(addon, staging, english, fresh=True, bundle=None, opener=None, encoder_factory=None):
    addon, staging = Path(addon), Path(staging)
    voices = staging / "voices"
    voices.mkdir(parents=True, exist_ok=True)
    if not fresh:
        # Defaults are not mandatory user data. In particular, an update must
        # not recreate any voice the user deliberately removed.
        return sorted(p for p in voices.iterdir() if p.is_file() and p.suffix.casefold() in {'.npy', '.safetensors'})
    if not bundle and not english:
        raise ValueError('An explicit Pocket language/model is required for starter voices')
    if bundle and not english:
        items = languages.starter_assets(bundle)
        engine = None
        try:
            for item in items:
                if item['kind'] == 'recording' and engine is None:
                    if encoder_factory is None:
                        raise ValueError('The selected language requires its native cloning encoder')
                    engine = encoder_factory()
                suffix = '.safetensors' if item['kind'] == 'state' else '.npy'
                languages.install_bank(item, voices / (item['name'] + suffix), bundle, opener, engine)
        finally:
            if engine is not None:
                engine.close()
        (staging / 'starter-bank-manifest.json').write_text(json.dumps(
            {'revision': 3, 'bundle': bundle, 'voices': items}, ensure_ascii=False, indent=2), encoding='utf-8')
        (staging / 'POCKET-STARTER-NOTICES.txt').write_text('\n\n'.join(
            f"{item['name']}\n{item['source']}\n{item['license']}\n{item['url']}"
            + ('\nSynthetic demonstration, not the original human prompt.' if item.get('synthetic') else '')
            for item in items) + '\n', encoding='utf-8')
        return sorted(p for p in voices.iterdir() if p.suffix in {'.npy', '.safetensors'})
    banks = inventory(addon, english)
    if bundle and english:
        banks = [bank for bank in banks if bank.stem not in languages.DATA['foreign_english_banks']]
    existing = {p.stem.casefold(): p for p in voices.iterdir() if p.is_file() and p.suffix.casefold() in {".npy", ".safetensors"}}
    for bank in banks:
        prior = existing.get(bank.stem.casefold())
        # Preserve every user-owned bank, including legacy saved states. A
        # separately named real embedding remains available to the small sizes.
        digest = _sha(bank)
        same_bank = prior is not None and prior.suffix.casefold() == bank.suffix.casefold() and _sha(prior) == digest
        name = bank.name
        if prior is not None and not same_bank:
            for number in range(1, 1001):
                suffix = ' (Starter)' if number == 1 else f' (Starter {number})'
                name = bank.stem + suffix + bank.suffix
                conflict = existing.get((bank.stem + suffix).casefold())
                if conflict is None or (conflict.suffix.casefold() == bank.suffix.casefold() and _sha(conflict) == digest):
                    break
            else:
                raise ValueError('Too many conflicting Pocket starter names')
        target = voices / name
        if not target.exists():
            shutil.copy2(bank, target)
            if bundle:
                manifest = json.loads((addon / 'resources/pocket_starters/manifest.json').read_text(encoding='utf-8'))
                item = next((dict(v, reference_language='en') for v in manifest['voices'] if v['name'] == bank.stem), {'reference_language': 'en'})
                languages.write_metadata(target, bundle, item)
        existing[target.stem.casefold()] = target
        source = bank.with_name(bank.stem + "-source.wav")
        if source.is_file() and not (voices / source.name).exists():
            shutil.copy2(source, voices / source.name)
    if english:
        shutil.copy2(addon / "resources/pocket_starters/manifest.json", staging / "starter-bank-manifest.json")
        shutil.copy2(addon / "resources/pocket_starters/NOTICES.txt", staging / "POCKET-STARTER-NOTICES.txt")
    return sorted(p for p in voices.iterdir() if p.is_file() and p.suffix.casefold() in {".npy", ".safetensors"})
