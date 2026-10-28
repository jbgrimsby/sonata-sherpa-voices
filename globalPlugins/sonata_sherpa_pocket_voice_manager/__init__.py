# coding: utf-8
"""Pocket Voice Manager settings-panel registration."""
import json
from pathlib import Path

import globalPluginHandler
import globalVars
import gui
from logHandler import log

from .pocketVoiceManagerPanel import PocketVoiceManagerPanel

DATA_ROOT = Path(globalVars.appArgs.configPath) / "sonataSherpaVoices"
VOICE_ROOTS = (
    DATA_ROOT / "voices",
    DATA_ROOT / "synthDrivers" / "sonata_sherpa" / "voices",
    Path(globalVars.appArgs.configPath) / "addons" / "sonataSherpaVoices" / "synthDrivers" / "sonata_sherpa" / "voices",
)


def findInstalledPocketModel():
    """Return the first valid installed Sonata Pocket model folder, or None."""
    try:
        for root in VOICE_ROOTS:
            if not root.is_dir():
                continue
            for configPath in root.rglob("voice.json"):
                if ".sonata-model-update-backups" in configPath.parts or any(part.endswith(("-installing", ".staging")) for part in configPath.parts):
                    continue
                try:
                    metadata = json.loads(configPath.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if metadata.get("engine") != "pocket_native":
                    continue
                folder = configPath.parent
                modelDir = folder / metadata.get("model_dir", "onnx")
                tokenizer = folder / metadata.get("tokenizer", "tokenizer.model")
                if modelDir.is_dir() and tokenizer.is_file() and any(modelDir.glob("*.onnx")):
                    return (folder, modelDir, tokenizer)
    except Exception:
        log.exception("Sonata Pocket Voice Manager: model detection failed")
    return None


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
    def __init__(self):
        super().__init__()
        self._registered = False
        if findInstalledPocketModel() is None:
            return
        PocketVoiceManagerPanel.findPocketModel = staticmethod(findInstalledPocketModel)
        categories = gui.settingsDialogs.NVDASettingsDialog.categoryClasses
        if PocketVoiceManagerPanel not in categories:
            categories.append(PocketVoiceManagerPanel)
        self._registered = True

    def terminate(self):
        try:
            categories = gui.settingsDialogs.NVDASettingsDialog.categoryClasses
            if PocketVoiceManagerPanel in categories:
                categories.remove(PocketVoiceManagerPanel)
        except Exception:
            log.exception("Sonata Pocket Voice Manager: could not unregister settings panel")
        finally:
            super().terminate()
