import ast
from pathlib import Path
import unittest


HELPER_PATH = (
    Path(__file__).resolve().parents[1]
    / "globalPlugins"
    / "sonata_sherpa_pocket_voice_manager"
    / "restorationHelper.py"
)


class RestorationInstallerTests(unittest.TestCase):
    def test_get_pip_source_is_commit_pinned(self):
        tree = ast.parse(HELPER_PATH.read_text(encoding="utf-8"))
        constants = {}
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant)
            ):
                constants[node.targets[0].id] = node.value.value
        commit = constants["GET_PIP_COMMIT"]
        checksum = constants["GET_PIP_SHA256"]
        self.assertEqual(40, len(commit))
        self.assertTrue(all(character in "0123456789abcdef" for character in commit))
        self.assertEqual(64, len(checksum))

        source = HELPER_PATH.read_text(encoding="utf-8")
        self.assertIn("raw.githubusercontent.com/pypa/get-pip/", source)
        self.assertNotIn('GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"', source)


if __name__ == "__main__":
    unittest.main()
