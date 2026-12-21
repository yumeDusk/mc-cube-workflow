import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview import BASE, LOCK, ROOT_FILES, digest, inspect, preview
from beta import bundle


class PreviewTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.dir = Path(sandbox.name).resolve()
        self.folder = self.dir / "copy"
        self.lock = json.loads(LOCK.read_bytes())
        self.folder.mkdir()
        for name in ROOT_FILES:
            shutil.copyfile(BASE / name, self.folder / name)
        for name in ("skills", "LICENSES"):
            shutil.copytree(BASE / name, self.folder / name)

    def test_roundtrip_and_exclusive_output(self):
        data = inspect(self.folder, self.lock)
        first = self.dir / "first.zip"
        self.assertEqual(preview(first, data), preview(self.dir / "second.zip", data))
        with self.assertRaises(FileExistsError):
            preview(first, data)

    def test_beta_marketplace(self):
        files = bundle()
        entry, = json.loads(files[".agents/plugins/marketplace.json"])["plugins"]
        root = "plugins/" + entry["name"] + "/"
        self.assertEqual(entry["source"], {"source": "local", "path": "./" + root[:-1]})
        compat = json.loads(files[root + ".codex-plugin/plugin.json"])
        original = json.loads(files[root + "plugin.json"])
        self.assertEqual(compat["name"], entry["name"])
        self.assertEqual(compat["version"], original["version"])
        self.assertEqual(compat["skills"], "./skills/")
        self.assertEqual(sum(k.startswith(root + "skills/") and k.endswith("/SKILL.md")
                             for k in files), 4)
        for path, sha in self.lock.items():
            self.assertEqual(digest(files[root + path]), sha, path)

    def test_extra_and_missing(self):
        leak = self.folder / "skills/reference.bbmodel"
        leak.touch()
        with self.assertRaises(ValueError):
            inspect(self.folder, self.lock)
        leak.unlink()
        (self.folder / "LICENSES/art-MIT.txt").unlink()
        with self.assertRaises(ValueError):
            inspect(self.folder, self.lock)

    def test_even_with_new_package_lock(self):
        for name in ("LICENSE", "third_party.json", "LICENSES/forge-MIT.txt", "THIRD_PARTY_NOTICES.md",
                     "skills/mc-cube-guide/scripts/forge_sections.py"):
            with self.subTest(name=name):
                target = self.folder / name
                previous = target.read_bytes()
                target.write_bytes(b"unreviewed")
                with self.assertRaises(ValueError):
                    inspect(self.folder, self.lock | {name: digest(b"unreviewed")})
                target.write_bytes(previous)


if __name__ == "__main__":
    unittest.main()
