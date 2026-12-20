import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

SKILLS = Path(__file__).resolve().parents[1] / "skills"
GUIDE = SKILLS / "mc-cube-guide/scripts"
AUDIT = SKILLS / "mc-cube-audit/scripts"


def cmd(script, *args, success=True):
    result = subprocess.run([sys.executable, "-IB", script, *args], capture_output=True, timeout=30)
    if (result.returncode == 0) != success:
        raise AssertionError((result.returncode, result.stdout[:800], result.stderr[:800]))
    return json.loads(result.stdout) if result.stdout else None


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_measure_gaps_and_camera(self):
        mask = Image.new("L", (14, 8))
        mask.paste(255, (1, 1, 5, 7))
        mask.paste(255, (9, 1, 13, 7))
        mask.save(self.root / "mask.png")
        original = self.root / "view.png"
        reference = Image.new("RGB", mask.size, "#edcb76")
        reference.save(original)
        reference.putalpha(mask)
        reference.save(self.root / "render.png")
        args = [GUIDE / "measure.py", original, "--mask", self.root / "mask.png", "--compare"]
        report = cmd(*args, self.root / "render.png")
        self.assertEqual(report["pixels"], 48)
        self.assertEqual(report["spans"][0][1], [[0, 3], [8, 11]])
        self.assertEqual(report["overlap"]["iou"], 1)
        self.assertEqual(report["palette"][0][1], 1)
        cmd(GUIDE / "measure.py", original, success=False)
        Image.new("L", (6, 6)).save(self.root / "small.png")
        cmd(*args, self.root / "small.png", success=False)

    def test_fold_uv_and_scope(self):
        recipe = self.root / "segments.json"
        recipe.write_text('{"thickness":0.5,"segments":[[4,2,0],[3,1.5,25],[2,0.75,50]]}')
        dest = self.root / "output"
        cmd(GUIDE / "fold.py", recipe, dest)
        model = dest / "sample.bbmodel"
        edited = self.root / "edited.bbmodel"
        self.assertEqual(cmd(AUDIT / "atlas.py", model)["faces"], 18)
        self.assertEqual(cmd(AUDIT / "geometry.py", model, "--seams", dest / "seams.json")["checked_seams"], 2)
        data = json.loads(model.read_bytes())
        target = data["elements"][0]
        target["rotation"][2] = 10
        edited.write_bytes(json.dumps(data).encode())
        args = [AUDIT / "scope.py", model, edited]
        self.assertFalse(cmd(*args, success=False)["ok"])
        self.assertTrue(cmd(*args, "--allow", target["uuid"])["ok"])
        data["textures"][0]["name"] = "another.png"
        edited.write_bytes(json.dumps(data).encode())
        self.assertEqual(cmd(*args, "--allow", target["uuid"], success=False)["other_changes"], ["textures"])


if __name__ == "__main__":
    unittest.main()
