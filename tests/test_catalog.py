import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


CATALOG_PATH = (
    Path(__file__).resolve().parents[1]
    / "globalPlugins"
    / "sonata_sherpa_voice_manager"
    / "catalog.py"
)
SPEC = importlib.util.spec_from_file_location("sonata_catalog", CATALOG_PATH)
CATALOG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CATALOG)


class NativeCatalogTests(unittest.TestCase):
    def setUp(self):
        self.models = {model["id"]: model for model in CATALOG.NATIVE_MODELS}

    def test_catalan_central_model(self):
        model = self.models["matcha-cat-central-graphemes-v2"]
        self.assertEqual("ca", model["lang"])
        self.assertEqual("graphemes", model["phoneme_type"])
        self.assertEqual(80, model["speakers"])
        self.assertEqual(80, len(model["speaker_names"]))
        self.assertTrue(model["matcha_fused_native"])
        self.assertEqual("Apache-2.0", model["license"])

    def test_sanotts_piperlite_models(self):
        models = [
            model for model in self.models.values()
            if model.get("sanotts_native")
        ]
        self.assertEqual(5, len(models))
        self.assertEqual(
            {
                "sanotts-amy-1p1m",
                "sanotts-amy-1p46m",
                "sanotts-amy-1p8m",
                "sanotts-hfc-1p8m",
                "sanotts-kristin-1p4m",
            },
            {model["id"] for model in models},
        )
        for model in models:
            self.assertEqual("sanoTTS", model["engine"])
            self.assertEqual("en-us", model["lang"])
            self.assertEqual("MIT", model["license"])
            self.assertTrue(model["archive_url"].endswith(".tar.gz"))
        self.assertFalse(any("heart" in model["id"] for model in models))


class OpenVoiceOsPiperCatalogTests(unittest.TestCase):
    @staticmethod
    def _record(repo_id, license_slug="cc-by-nc-nd-4.0", model="miro_en-US.onnx"):
        tags = [f"license:{license_slug}"] if license_slug else []
        return {
            "id": repo_id,
            "private": False,
            "gated": False,
            "tags": tags,
            "siblings": [
                {"rfilename": model},
                {"rfilename": f"{model}.json"},
            ],
        }

    def test_explicitly_licensed_model_is_available(self):
        item = CATALOG._openvoiceos_piper_item(
            self._record("OpenVoiceOS/pipertts_en-US_miro")
        )
        self.assertIsNotNone(item)
        self.assertTrue(item["raw_piper"])
        self.assertEqual("English (United States)", item["language"])
        self.assertEqual("en-US", item["lang"])
        self.assertEqual("Miro", item["name"])
        self.assertIn("noncommercial use only", item["license"])
        self.assertTrue(item["model_url"].endswith("/miro_en-US.onnx"))
        self.assertTrue(item["config_url"].endswith("/miro_en-US.onnx.json"))

    def test_missing_or_unknown_license_is_excluded(self):
        missing = self._record("OpenVoiceOS/pipertts_pt-PT_voice3", "", "voice3.onnx")
        unknown = self._record("OpenVoiceOS/pipertts_pt-PT_voice4", "unknown", "voice4.onnx")
        self.assertIsNone(CATALOG._openvoiceos_piper_item(missing))
        self.assertIsNone(CATALOG._openvoiceos_piper_item(unknown))

    def test_ambiguous_model_exports_are_excluded(self):
        record = self._record("OpenVoiceOS/pipertts_en-US_miro")
        record["siblings"].extend([
            {"rfilename": "other.onnx"},
            {"rfilename": "other.onnx.json"},
        ])
        self.assertIsNone(CATALOG._openvoiceos_piper_item(record))

    def test_refresh_failure_preserves_cached_secondary_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            primary_cache = Path(directory) / "piperVoices.json"
            secondary_cache = primary_cache.with_name("openVoiceOsPiperVoices.json")
            secondary_cache.write_text(json.dumps([
                self._record("OpenVoiceOS/pipertts_en-US_miro")
            ]), encoding="utf-8")
            with mock.patch.object(CATALOG.urllib.request, "urlopen", side_effect=OSError("offline")):
                items = CATALOG._load_openvoiceos_piper_catalog(primary_cache, refresh=True)
            self.assertEqual(["Miro"], [item["name"] for item in items])

if __name__ == "__main__":
    unittest.main()
