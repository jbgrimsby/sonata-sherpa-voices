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
    # Defer model downloads to the accessible manager after NVDA starts. A
    # marker requests reconciliation, not a false claim that any model updated.
    data.mkdir(parents=True, exist_ok=True)
    (data / "pending-model-updates.json").write_text(
        json.dumps({"schema": 1, "reason": "add-on-install-or-upgrade"}), encoding="utf-8"
    )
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
    # Starter banks belong to a fresh model installation in the Voice Manager.
    # An add-on upgrade must not resurrect deliberately deleted banks/recordings.
    try:
        path = Path(__file__).resolve().parent/'libs/sonata_pocket_fastdec.py'
        spec = importlib.util.spec_from_file_location('sonataFastdecInstall', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        changed = module.migrate_installed(Path(__file__).resolve().parent, external, logger=log)
        if changed:
            log.info('Updated %s installed Pocket decoder components locally; model files reused', changed)
    except Exception:
        log.exception('Could not finish local Pocket decoder updates; normal model repair remains available')
    try:
        path=Path(__file__).resolve().parent/'libs/sonata_africa_starters.py'
        spec=importlib.util.spec_from_file_location('sonataAfricaStarterInstall',path)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        changed=module.migrate_installed(Path(__file__).resolve().parent,external,logger=log)
        if changed:
            log.info('Repaired %s supplied African starter banks locally; models and user banks preserved',changed)
    except Exception:
        log.exception('Could not finish supplied African starter repair; original files retained')
    try:
        path=Path(__file__).resolve().parent/'libs/sonata_pocket_factory_repair.py'
        spec=importlib.util.spec_from_file_location('sonataFactoryRepairInstall',path)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        changed=module.migrate_installed(Path(__file__).resolve().parent,external,logger=log)
        if changed:
            log.info('Repaired %s exact known Pocket factory banks;original recovery pair retained',changed)
    except Exception:
        log.exception('Could not finish known Pocket factory repair;original banks retained')
