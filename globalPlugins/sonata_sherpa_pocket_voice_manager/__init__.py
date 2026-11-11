# coding: utf-8
"""Pocket Voice Manager settings-panel registration."""
from pathlib import Path

import globalPluginHandler
import globalVars
import gui
from logHandler import log

from .pocketVoiceManagerPanel import PocketVoiceManagerPanel
from .pocketVoiceCatalog import languages

DATA_ROOT = Path(globalVars.appArgs.configPath) / "sonataSherpaVoices"
VOICE_ROOTS = (
    DATA_ROOT / "voices",
    DATA_ROOT / "synthDrivers" / "sonata_sherpa" / "voices",
    Path(globalVars.appArgs.configPath) / "addons" / "sonataSherpaVoices" / "synthDrivers" / "sonata_sherpa" / "voices",
)


def findInstalledPocketModel():
    """Return the first valid installed Sonata Pocket model folder, or None."""
    models = findInstalledPocketModels()
    if models:
        item = models[0]
        return item['root'], item['models_dir'], item['tokenizer']
    return None


def findInstalledPocketModels():
    """Return all installed model targets without loading inference runtimes."""
    return languages.discover(VOICE_ROOTS)


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
    def __init__(self):
        super().__init__()
        self._registered = False
        if findInstalledPocketModel() is None:
            return
        PocketVoiceManagerPanel.findPocketModel = staticmethod(findInstalledPocketModel)
        PocketVoiceManagerPanel.findPocketModels = staticmethod(findInstalledPocketModels)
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
