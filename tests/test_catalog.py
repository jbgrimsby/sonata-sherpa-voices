import importlib.util
from pathlib import Path
import unittest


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

    def test_catalan_multiaccent_model(self):
        model = self.models["matcha-cat-multiaccent-wavenext"]
        self.assertEqual("ca", model["lang"])
        self.assertEqual("Matcha", model["engine"])
        self.assertEqual(8, model["speakers"])
        self.assertEqual(8, len(model["speaker_names"]))
        self.assertTrue(model["matcha_fused_native"])
        self.assertEqual("GPL-3.0", model["license"])

    def test_catalan_central_model(self):
        model = self.models["matcha-cat-central-graphemes-v2"]
        self.assertEqual("ca", model["lang"])
        self.assertEqual("graphemes", model["phoneme_type"])
        self.assertEqual(80, model["speakers"])
        self.assertEqual(80, len(model["speaker_names"]))
        self.assertTrue(model["matcha_fused_native"])
        self.assertEqual("Apache-2.0", model["license"])

    def test_colombian_spanish_optispeech_model(self):
        model = self.models["optispeech-convnext-es-co-marcia-v1"]
        self.assertEqual("es-CO", model["lang"])
        self.assertEqual("Spanish (Colombia)", model["language"])
        self.assertEqual("OptiSpeech", model["engine"])
        self.assertTrue(model["optispeech_native"])
        self.assertEqual("Apache-2.0", model["license"])


if __name__ == "__main__":
    unittest.main()
