import base64
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from PIL import Image


ATLAS = Path(__file__).resolve().parents[1] / "skills/mc-cube-audit/scripts/atlas.py"
PNG_PREFIX = "data:image/png;base64,"


def texture(pixel):
    image = Image.new("RGBA", (4, 2), (255, 32, 64, 0))
    image.putpixel(pixel, (0, 0, 0, 1))
    data = io.BytesIO()
    image.save(data, "PNG")
    return {
        "uuid": str(uuid4()),
        "width": 4, "height": 2,
        "uv_width": 2, "uv_height": 1,
        "source": PNG_PREFIX + base64.b64encode(data.getvalue()).decode("ascii"),
    }


class AtlasTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "sample.bbmodel"
        self.textures = [texture((3, 1)), texture((0, 0))]
        self.faces = {
            "east": {"uv": [2, 1, 1.6, 0.6], "texture": 0},
            "west": {"uv": [0, 0, 1, 1], "texture": self.textures[1]["uuid"]},
        }
        self.cube = {"uuid": str(uuid4()), "type": "cube", "faces": self.faces}
        self.model = {
            "meta": {"model_format": "bedrock", "box_uv": False},
            "resolution": {"width": 2, "height": 1},
            "textures": self.textures,
            "elements": [self.cube],
        }

    def audit(self, ok=False, allowance=None):
        self.path.write_bytes(json.dumps(self.model).encode())
        command = [sys.executable, "-IB", str(ATLAS), str(self.path)]
        if allowance is not None:
            path = self.path.with_suffix(".json")
            path.write_bytes(json.dumps(allowance).encode())
            command.extend(["--allow-empty", str(path)])
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, 0 if ok else 1, result.stdout)
        report = json.loads(result.stdout)
        self.assertIs(report["ok"], ok)
        self.assertEqual(bool(report["errors"]), not ok)
        self.assertEqual(report["model_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        return report

    def test_fractional_reversed_scaled_uv_and_both_texture_bindings(self):
        report = self.audit(ok=True)
        self.assertEqual(report["faces"], 2)
        self.assertEqual(report["empty_faces"], [])

    def test_only_exact_reviewed_empty_faces_pass(self):
        self.faces["west"]["texture"] = 0
        report = self.audit()
        entry = {"cube": self.cube["uuid"], "face": "west"}
        self.assertEqual(report["empty_faces"], [entry])
        permit = {"model_sha256": report["model_sha256"], "empty_faces": [entry]}
        approved = self.audit(ok=True, allowance=permit)
        self.assertEqual(approved["empty_faces"], [entry])
        self.assertTrue(approved["warnings"])
        for values in ([], [entry, entry], [entry, dict(entry, face="east")], [dict(entry, face="*")],
                       [dict(entry, cube="*")], [dict(entry, cube=str(uuid4()))], [dict(entry, extra=1)]):
            with self.subTest(values=values):
                self.audit(allowance=dict(permit, empty_faces=values))
        self.cube["name"] = "changed"
        self.assertIn("model_sha256", self.audit(allowance=permit)["errors"][0])

    def test_stale_approval_fails_on_a_painted_face(self):
        report = self.audit(ok=True)
        self.audit(allowance={
            "model_sha256": report["model_sha256"],
            "empty_faces": [{"cube": self.cube["uuid"], "face": "west"}],
        })

    def test_invalid_uv_and_unbound_textures_are_not_transparency(self):
        invalid = [
            {"uv": [-1, 0, 1, 1]}, {"uv": [0, 0, 3, 1]}, {"uv": [0, 0, 0, 1]},
            {"uv": [0, False, 2, 1]}, {"uv": [0, 0, 2]}, {"uv": [0, 0, float("nan"), 1]},
            {"texture": False}, {"texture": -1}, {"texture": 2}, {"texture": str(uuid4())},
        ]
        for patch in invalid:
            self.model["elements"].append({
                "uuid": str(uuid4()), "faces": {"east": dict(self.faces["east"], **patch)}
            })
        report = self.audit()
        self.assertEqual(len(report["errors"]), len(invalid))
        self.assertEqual(report["empty_faces"], [])

    def test_texture_failures(self):
        original = self.textures[0]
        for patch in (
            {"source": "external.png", "path": "external.png"},
            {"source": PNG_PREFIX + "@@@@@"},
            {"source": PNG_PREFIX + "YWJj"},
            {"width": 2}, {"uv_height": 2}, {"height": True},
            {"uuid": self.textures[1]["uuid"]},
        ):
            with self.subTest(patch=patch):
                self.textures[0] = dict(original, **patch)
                report = self.audit()
                self.assertIn("texture", report["errors"][0])

    def test_duplicate_cube_identity_cannot_share_an_allowance(self):
        self.model["elements"].append(self.cube)
        self.assertIn("duplicate cube UUID", self.audit()["errors"][0])


if __name__ == "__main__":
    unittest.main()
