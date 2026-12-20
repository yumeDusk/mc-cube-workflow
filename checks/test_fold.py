import base64
import hashlib
import io
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image


SKILLS = Path(__file__).resolve().parents[1] / "skills"
FOLD = SKILLS / "mc-cube-guide" / "scripts" / "fold.py"
AUDIT = SKILLS / "mc-cube-audit" / "scripts" / "geometry.py"


def run(script, *args):
    return subprocess.run(
        [sys.executable, "-IB", script, *args], text=True, capture_output=True, timeout=20
    )


class FoldTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.recipe = Path(temporary.name) / "recipe.json"
        self.destination = Path(temporary.name) / "sample"

    def generate(self, segments, thickness=0.5):
        data = {"thickness": thickness, "segments": segments}
        self.recipe.write_text(json.dumps(data), encoding="utf-8")
        return run(FOLD, self.recipe, self.destination)

    def check_fold(self, direction):
        rows = [[4, 2, 0], [3, 1.5, direction * 30], [2, 0.75, direction * 60]]
        created = self.generate(rows)
        self.assertEqual(created.returncode, 0, created.stderr)
        model = self.destination / "sample.bbmodel"
        manifest = self.destination / "seams.json"
        checked = run(AUDIT, model, "--seams", manifest)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        report = json.loads(checked.stdout)
        self.assertTrue(report["seams_ok"])
        self.assertEqual(report["checked_seams"], 2)
        self.assertLess(report["max_error"], 1e-10)

        data = json.loads(model.read_bytes())
        claims = json.loads(manifest.read_bytes())
        self.assertEqual(claims["model_sha256"], hashlib.sha256(model.read_bytes()).hexdigest())
        joint = claims["seams"][1]["expected_edge"]
        for point, z in zip(joint, (0, 0.5)):
            self.assertAlmostEqual(point[0], 4 + 1.5 * math.sqrt(3))
            self.assertAlmostEqual(point[1], direction * 1.5)
            self.assertEqual(point[2], z)

        texture, = data["textures"]
        prefix, payload = texture["source"].split(",", 1)
        self.assertEqual(prefix, "data:image/png;base64")
        with Image.open(io.BytesIO(base64.b64decode(payload, validate=True))) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.size, (data["resolution"]["width"], data["resolution"]["height"]))
            cells = set()
            for cube, (length, width, angle) in zip(data["elements"], rows, strict=True):
                self.assertEqual(cube["rotation"], [0, 0, angle])
                for a, b, size in zip(cube["from"], cube["to"], (length, width, 0.5)):
                    self.assertAlmostEqual(b - a, size)
                for face in cube["faces"].values():
                    self.assertEqual(face["texture"], 0)
                    cells.add(tuple(face["uv"]))
                    self.assertEqual(image.crop(face["uv"]).getchannel("A").getextrema(), (255, 255))
            self.assertEqual(len(cells), 18)

    def test_left(self):
        self.check_fold(1)

    def test_right(self):
        self.check_fold(-1)

    def test_exclusive_destination(self):
        rows = [[4, 2, 0], [3, 1, 90]]
        self.destination.mkdir()
        self.assertNotEqual(self.generate(rows).returncode, 0)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_invalid_recipes_do_not_write(self):
        pair = [[2, 1, 0], [1, 0.5, 30]]
        for rows, thickness in [
            (pair[:1], 1), (pair, 0), (pair, True), (pair, math.inf),
            ([pair[0], [-1, 1, 30]], 1), ([pair[0], [1, 0, 30]], 1),
            ([pair[0], [1, 1, 100]], 1), (pair + [[1, 1, 15]], 1),
        ]:
            with self.subTest(rows=rows, thickness=thickness):
                self.assertNotEqual(self.generate(rows, thickness).returncode, 0)
                self.assertFalse(self.destination.exists())


if __name__ == "__main__":
    unittest.main()
