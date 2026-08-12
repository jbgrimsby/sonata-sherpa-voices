# coding: utf-8
"""Preserve Sonata Sherpa models outside the add-on during upgrades."""
import importlib.util
import json
from pathlib import Path
import shutil
import globalVars
from logHandler import log


def _loadSharedEspeak():
    path = Path(__file__).resolve().parent / "globalPlugins" / "sonata_sherpa_voice_manager" / "shared_espeak.py"
    spec = importlib.util.spec_from_file_location("sonataSharedEspeakInstall", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def onInstall():
    data = Path(globalVars.appArgs.configPath) / "sonataSherpaVoices"
    external = data / "voices"
    legacy = Path(globalVars.appArgs.configPath) / "addons" / "sonataSherpaVoices" / "synthDrivers" / "sonata_sherpa" / "voices"
    if legacy.exists():
        external.mkdir(parents=True, exist_ok=True)
        for source in legacy.iterdir():
            if not source.is_dir() or not (source / "voice.json").exists():
                continue
            destination = external / source.name
            try:
                if destination.exists():
                    continue
                shutil.copytree(source, destination)
                log.info(f"Migrated Sonata Sherpa voice data to {destination}")
            except Exception:
                log.exception(f"Could not migrate Sonata Sherpa voice {source}")
    try:
        migrated = _loadSharedEspeak().migrate_installed_voices(
            external,
            data / "shared",
            logger=log,
        )
        if migrated:
            log.info(f"Migrated {migrated} Sonata voice configurations to shared eSpeak data")
    except Exception:
        # A failed migration leaves every original model copy and configuration
        # intact, so add-on installation can still complete safely.
        log.exception("Could not migrate Sonata voices to shared eSpeak data")
    # Add newly bundled Pocket banks to an existing English Pocket model during
    # an add-on upgrade. Never overwrite a user's bank or saved source recording.
    bundled = Path(__file__).resolve().parent / "pocketVoices"
    if bundled.is_dir() and external.is_dir():
        for voiceRoot in external.iterdir():
            configPath = voiceRoot / "voice.json"
            try:
                if not configPath.is_file():
                    continue
                metadata = json.loads(configPath.read_text(encoding="utf-8"))
                if metadata.get("engine") != "pocket_native":
                    continue
                bundle = str(metadata.get("pocket_bundle") or "").casefold()
                language = str(metadata.get("language") or "").casefold()
                if bundle and not bundle.startswith("english") and not language.startswith("en"):
                    continue
                destinationDir = voiceRoot / "voices"
                destinationDir.mkdir(parents=True, exist_ok=True)
                for source in bundled.iterdir():
                    if not source.is_file() or source.suffix.casefold() not in (".npy", ".wav"):
                        continue
                    destination = destinationDir / source.name
                    if destination.exists():
                        continue
                    shutil.copy2(source, destination)
                    log.info(f"Installed bundled Pocket voice asset {destination}")
            except Exception:
                log.exception(f"Could not install bundled Pocket assets into {voiceRoot}")
