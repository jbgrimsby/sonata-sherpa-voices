import importlib.util
from pathlib import Path
import unittest


MODULE_PATH = (
    Path(__file__).parents[1]
    / "globalPlugins"
    / "sonata_sherpa_voice_manager"
    / "language_catalog.py"
)
SPEC = importlib.util.spec_from_file_location("language_catalog", MODULE_PATH)
language_catalog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(language_catalog)


def family_label(value):
    return "Piper" if value == "VITS / Piper" else value


class LanguageFamilyFilterTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [
            {"engine": "Kokoro", "lang": "ar"},
            {"engine": "Kokoro", "lang": "en-us"},
            {"engine": "Kitten", "lang": "en"},
            {"engine": "VITS / Piper", "lang": "ar-AE"},
        ]

    def test_arabic_only_offers_arabic_families(self):
        self.assertEqual(
            ["Kokoro", "Piper"],
            language_catalog.families_for_language(
                self.catalog, "Arabic", "All languages", family_label
            ),
        )

    def test_all_languages_offers_every_family(self):
        self.assertEqual(
            ["Kitten", "Kokoro", "Piper"],
            language_catalog.families_for_language(
                self.catalog, "All languages", "All languages", family_label
            ),
        )


if __name__ == "__main__":
    unittest.main()
