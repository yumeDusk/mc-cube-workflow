import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from sample import model

SCRIPT = Path(__file__).resolve().parents[1] / "skills/mc-native-review/scripts/review.mjs"
EDITOR = os.environ.get("BLOCKBENCH_EXE")


class Review(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_cli(self, data, seams, *args, code=0, existing=False):
        src = self.root / "a file.bbmodel"
        src.write_text(json.dumps(data), encoding="utf-8")
        edge = self.root / "seams.json"
        edge.write_text(json.dumps(seams), encoding="utf-8")
        output = self.root / "new"
        result = subprocess.run(["node", SCRIPT, src, "--seams", edge, "--out", output,
                                 "--blockbench", EDITOR or "not-installed.exe", *args],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertEqual(json.loads(src.read_bytes()), data)
        if code == 2:
            self.assertEqual(output.exists(), existing)
            return result.stderr
        report = json.loads((output / "report.json").read_bytes())
        self.assertEqual(report["ok"], code == 0, report["errors"])
        self.assertTrue(report["roundtrip"], report["errors"])
        if report["ok"]:
            self.assertTrue(report["bedrock_readback"])
        self.assertEqual(report["model_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
        for name, item in report["files"].items():
            self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), item["sha256"])
            if name.endswith(".png"):
                self.assertGreater(item["pixels"], 0)
        return report


class InputTests(Review):
    def test_preflight(self):
        data, seams = model("loop")
        mutations = [
            (lambda d: d["textures"][0].update(path="some-file"), "embedded PNG"),
            (lambda d: d["groups"][1].update(name="Strip"), "Duplicate name"),
            (lambda d: d["animations"][0].update(loop_delay="query.x"), "expression"),
            (lambda d: d["animations"][0]["animators"].update(effects={}), "missing bone"),
            (lambda d: d["outliner"].clear(), "Incomplete outliner"),
        ]
        for mutate, reason in mutations:
            with self.subTest(reason=reason):
                case = copy.deepcopy(data)
                mutate(case)
                self.assertIn(reason, self.run_cli(case, seams, code=2))
        clip = data["animations"][0]
        track = next(iter(clip["animators"].values()))
        track["keyframes"][1]["data_points"][0]["x"] = "query.anim_time"
        self.assertIn("Unsupported expression", self.run_cli(data, seams, code=2))
        data, seams = model("loop")
        seams["model_sha256"] = "0" * 64
        self.assertIn("Invalid seam manifest", self.run_cli(data, seams, code=2))

    def test_existing_destination(self):
        dest = self.root / "new"
        dest.mkdir()
        data, seams = model("loop")
        self.assertIn("EEXIST", self.run_cli(data, seams, code=2, existing=True))
        self.assertEqual(list(dest.iterdir()), [])


@unittest.skipUnless(EDITOR, "Set BLOCKBENCH_EXE for isolated desktop integration")
class EditorTests(Review):
    def test_loop_and_once(self):
        data, seams = model("loop")
        other = model("broken")[0]["animations"][0]
        other.update(loop="once", name="animation.fold.once")
        other["animators"] = {data["groups"][1]["uuid"]: next(iter(other["animators"].values()))}
        data["animations"].append(other)
        result = self.run_cli(data, seams, "--animations", "--expect", "animation.fold.lift", "--fps", "7")
        loop, once = result["animations"]
        self.assertEqual(len(loop["frames"]), 9)
        self.assertEqual(loop["peak"]["time"], 0.4)
        self.assertEqual(loop["snapping"], 20)
        anim = json.loads((self.root / "new/model.animation.json").read_bytes())
        keys = anim["animations"]["animation.fold.lift"]["bones"]["Hinge"]["rotation"]
        self.assertEqual(keys["0.4"], [0, 0, 55])
        self.assertAlmostEqual(loop["peak"]["motion"], 4.835052876, places=6)
        self.assertLess(loop["worst"]["gap"], 1e-6)
        self.assertLess(loop["loop_error"], 1e-6)
        self.assertIsNone(once["loop_error"])
        self.assertGreater(once["frames"][-1]["motion"], 1)
        files = result["files"]
        self.assertEqual(files["clip-1-start.png"]["sha256"], files["clip-1-end.png"]["sha256"])
        self.assertNotEqual(files["clip-1-start.png"]["sha256"], files["clip-1-peak.png"]["sha256"])

    def test_broken_loop(self):
        result = self.run_cli(*model("broken"), "--animations", code=1)
        self.assertIn("loop does not close", result["errors"][0])

    def test_export_snap(self):
        data, seams = model("loop")
        data["animations"][0]["snapping"] = 24
        result = self.run_cli(data, seams, code=1)
        self.assertFalse(result["bedrock_readback"])
        self.assertIn("Animation key mismatch", result["errors"][0])

    def test_wrong_target(self):
        data, seams = model("static")
        seams["seams"][0]["expected_edge"][0][0] += 1
        result = self.run_cli(data, seams, code=1)
        self.assertIn("rest: seam fold_1", result["errors"][0])

    def test_hold_with_position_and_scale(self):
        data, seams = model("loop")
        clip = data["animations"][0]
        clip["loop"] = "hold"
        frames = next(iter(clip["animators"].values()))["keyframes"]
        for frame in frames:
            frame["data_points"][0].update(x="12", y="-7")
        for channel in ["position", "scale"]:
            extra = next(iter(model("loop")[0]["animations"][0]["animators"].values()))["keyframes"][0]
            extra.update(channel=channel, data_points=[{"x": "1", "y": "1", "z": "1"}])
            frames.append(extra)
        result = self.run_cli(data, seams, code=1)
        self.assertTrue(result["bedrock_readback"], result["errors"])
        self.assertIn("seam fold_1 open", result["errors"][0])
        self.assertIsNone(result["animations"][0]["loop_error"])

    def test_still(self):
        result = self.run_cli(*model("still"), "--animations", code=1)
        self.assertIn("no sampled movement", result["errors"][0])

    def test_missing(self):
        result = self.run_cli(*model("static"), "--animations", "--expect", "walk", code=1)
        self.assertIsNone(result["animations"])
        self.assertEqual(result["errors"], ["No animations", "Missing clip: walk"])

    def test_dynamic_gap(self):
        data, seams = model("loop")
        data["groups"][1]["origin"][1] = 1
        result = self.run_cli(data, seams, code=1)
        self.assertLess(result["rest"]["worst"]["gap"], 1e-6)
        self.assertIn("seam fold_1 open", result["errors"][0])
