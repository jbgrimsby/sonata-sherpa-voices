import builtins
import importlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


class _Widget:
    def __init__(self, *args, **kwargs):
        pass


class _Response(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _load_manager(config_root):
    builtins._ = lambda value: value
    wx = types.ModuleType("wx")
    wx.Panel = wx.Dialog = wx.ListCtrl = wx.Button = wx.StaticText = wx.Choice = _Widget
    wx.ProgressDialog = wx.BoxSizer = _Widget
    wx.YES = 1
    wx.YES_NO = wx.OK = wx.ICON_WARNING = wx.ICON_ERROR = wx.ICON_INFORMATION = 0
    wx.HORIZONTAL = wx.VERTICAL = wx.EXPAND = wx.ALL = wx.ALIGN_RIGHT = wx.LEFT = wx.RIGHT = wx.BOTTOM = 0
    wx.PD_APP_MODAL = wx.PD_AUTO_HIDE = 0
    wx.CallAfter = lambda function, *args, **kwargs: function(*args, **kwargs)
    wx.__getattr__ = lambda name: 0
    sys.modules["wx"] = wx

    gui = types.ModuleType("gui")
    gui.messageBox = lambda *args, **kwargs: wx.YES
    gui.mainFrame = types.SimpleNamespace(sysTrayIcon=types.SimpleNamespace(toolsMenu=None))
    sys.modules["gui"] = gui
    global_plugin = types.ModuleType("globalPluginHandler")
    global_plugin.GlobalPlugin = _Widget
    sys.modules["globalPluginHandler"] = global_plugin
    addon = types.ModuleType("addonHandler")
    addon.initTranslation = lambda: None
    sys.modules["addonHandler"] = addon
    for name in ("core", "config", "ui"):
        sys.modules[name] = types.ModuleType(name)
    global_vars = types.ModuleType("globalVars")
    global_vars.appArgs = types.SimpleNamespace(configPath=str(config_root))
    sys.modules["globalVars"] = global_vars
    nvwave = types.ModuleType("nvwave")
    nvwave.WavePlayer = _Widget
    sys.modules["nvwave"] = nvwave
    log_handler = types.ModuleType("logHandler")
    log_handler.log = types.SimpleNamespace(exception=lambda *args, **kwargs: None)
    sys.modules["logHandler"] = log_handler

    sys.path.insert(0, str(ROOT))
    module_name = "globalPlugins.sonata_sherpa_voice_manager"
    for name in tuple(sys.modules):
        if name == module_name or name.startswith(module_name + "."):
            del sys.modules[name]
    return importlib.import_module(module_name)


class PhoonnxLifecycleTests(unittest.TestCase):
    def test_shared_stress_data_survives_until_last_russian_voice_is_removed(self):
        with tempfile.TemporaryDirectory() as temporary:
            manager_module = _load_manager(Path(temporary))
            manager_module._voiceRoots = lambda: iter((manager_module.VOICES,))
            voices = [
                voice
                for voice in manager_module.catalog._phoonnx_frontend_models()
                if voice["language"] == "Russian"
            ][:2]
            manager = object.__new__(manager_module.VoiceManager)
            manager.refreshAll = lambda: None
            manager.restartRequired = False
            dialog = types.SimpleNamespace(Update=lambda *args, **kwargs: None)

            def fake_urlopen(request, timeout=None):
                url = request.full_url
                if url.endswith("config.json"):
                    return _Response(b"{}")
                return _Response((url.rsplit("/", 1)[-1] + " test data").encode("utf-8"))

            with mock.patch.object(manager_module.urllib.request, "urlopen", fake_urlopen):
                manager._installPhoonnx(voices[0], dialog)
                manager._installPhoonnx(voices[1], dialog)

            installed = manager_module.readInstalledVoices()
            self.assertEqual(2, len(installed))
            stress_folder = manager_module.MODELS / "phoonnx-russian-stress"
            self.assertTrue(stress_folder.is_dir())
            for voice in installed:
                config = voice["config"]
                self.assertTrue((voice["folder"] / config["model"]).resolve().is_file())
                self.assertEqual(stress_folder.resolve(), (voice["folder"] / config["stress_model"]).resolve())

            first = next(item for item in installed if item["id"] == voices[0]["id"])
            first_model = (first["folder"] / first["config"]["shared_model_path"]).resolve()
            manager_module.log.exception = lambda message, *args, **kwargs: (_ for _ in ()).throw(RuntimeError(message))
            manager.uninstallVoice(first)
            self.assertFalse(first["folder"].exists())
            self.assertFalse(first_model.exists(), f"shared model was not removed: {first_model}; config={first['config']}")
            self.assertTrue(stress_folder.exists())

            remaining = manager_module.readInstalledVoices()
            self.assertEqual(1, len(remaining))
            last = remaining[0]
            last_model = (last["folder"] / last["config"]["shared_model_path"]).resolve()
            manager.uninstallVoice(last)
            self.assertFalse(last["folder"].exists())
            self.assertFalse(last_model.exists())
            self.assertFalse(stress_folder.exists())


if __name__ == "__main__":
    unittest.main()
