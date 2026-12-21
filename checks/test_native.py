import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageChops

from sample import model

SCRIPT = Path(__file__).resolve().parents[1] / "skills/mc-native-review/scripts/review.mjs"
EDITOR = os.environ.get("BLOCKBENCH_EXE")


def second_loop(data, channel="z", offset=1):
    other = copy.deepcopy(data["animations"][0])
    other.update(uuid=str(uuid4()), name="animation.second")
    for track in other["animators"].values():
        for k in track["keyframes"]:
            k["uuid"] = str(uuid4())
            point = k["data_points"][0]
            point[channel] = float(point[channel])*.9 + offset
    data["animations"].append(other)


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
        if "--trim" in args or "--blend" in args:
            name = "transitions.json" if "--blend" in args else "repair.json"
            record = json.loads((output / name).read_bytes())
            self.assertEqual(record["ok"], code == 0)
            self.assertEqual(record["model_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
            self.assertEqual(json.loads(edge.read_bytes()), seams)
            return record
        report = json.loads((output / "report.json").read_bytes())
        self.assertEqual(report["ok"], code == 0, report["errors"])
        self.assertTrue(report["roundtrip"], report["errors"])
        if report["ok"]:
            self.assertTrue(report["bedrock_readback"])
        self.assertEqual(report["model_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
        for name, item in report["files"].items():
            self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), item["sha256"])
            if name.endswith(".png") and "-locations-" not in name:
                self.assertGreater(item["pixels"], 0)
        return report


class InputTests(Review):
    def test_transition_guards(self):
        data, seams = model("smooth")
        self.assertIn("2-5 loops", self.run_cli(data,seams,"--blend",".55",code=2))
        second_loop(data)
        for options, reason in [
            (["--phase", ".99"], "Phase"), (["--fps","60"], "120 FPS"),
            (["--subject","Strip"], "full review"), (["--chain","Hinge"], "empty chain"),
            (["--peak-budget=-1"], "peak budget")
        ]:
            self.assertIn(reason,self.run_cli(data,seams,"--blend",".55",*options,code=2))
        next(iter(data["animations"][1]["animators"].values()))["keyframes"][2]["data_points"][0]["z"] = -182
        self.assertIn("unwrapped",self.run_cli(data,seams,"--blend",".55",code=2))

    def test_repair_guards(self):
        data, seams = model("smooth")
        target = data["elements"][0]["uuid"]
        args = ["--dynamics", "--locate", "--trim", target]
        for options, reason in [
            (["--locate"], "Use --dynamics"),
            (args, "positive --limit"),
            (args + ["--limit", "0.05", "--subject", "Strip"], "full model"),
            (args + ["--limit", "0.05"], "Protected seam"),
            (args[:-1] + [str(uuid4()), "--limit", "1"], "Unknown trim"),
        ]:
            self.assertIn(reason, self.run_cli(data, seams, *options, code=2))

    def test_dynamic_options(self):
        data, seams = model("smooth")
        for args, reason in [
            (["--fps", "121"], "120 FPS"),
            (["--subject", "Strip"], "Use --dynamics"),
            (["--dynamics", "--subject", "missing"], "empty bone"),
            (["--dynamics", "--max-growth", "NaN"], "nonnegative"),
            (["--preview", "--follow", "missing"], "empty bone"),
            (["--preview"], "python.exe"),
        ]:
            self.assertIn(reason, self.run_cli(data, seams, *args, code=2))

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
    def test_blend_tour(self):
        data, seams = model("smooth")
        second_loop(data)
        result = self.run_cli(data,seams,"--blend",".55","--preview","--python",sys.executable)
        folder = self.root/"new"
        candidate = (folder/"transitions.bbmodel").read_bytes()
        self.assertEqual(result["candidate_sha256"],hashlib.sha256(candidate).hexdigest())
        saved = json.loads(candidate)
        self.assertEqual(len(saved["animations"]),4)
        saved["animations"] = saved["animations"][:2]
        self.assertEqual(saved,data)
        self.assertEqual(len(result["routes"]),2)
        for route in result["routes"]:
            self.assertFalse(route["hard"]["ok"])
            self.assertGreater(route["hard"]["world"]["gap"],.01)
            self.assertTrue(route["entry"]["ok"] and route["release"]["ok"] and route["envelope"]["ok"])
        full = json.loads((folder/result["full_report"]).read_bytes())
        self.assertTrue(full["bedrock_readback"] and full["roundtrip"])
        self.assertEqual(len(full["tour"]["segments"]),4)
        self.assertEqual(full["tour"]["duration"],2)
        self.assertTrue((folder/"full/tour/frame.gif").is_file())

    def test_collision_only_during_blend(self):
        data, seams = self.gate(-4)
        clip = data["animations"][0]
        clip["loop"] = "loop"
        track = next(iter(clip["animators"].values()))
        track["keyframes"] = [dict(uuid=str(uuid4()),channel="position",time=t,
            data_points=[dict(x=0,y=y,z=0)],interpolation="linear")
            for t,y in [(0,0),(.1,0),(.5,.1),(.9,0),(1,0)]]
        second_loop(data,"y",8)
        result = self.run_cli(data,seams,"--blend",".55",code=1)
        full = json.loads((self.root/"new"/result["full_report"]).read_bytes())
        self.assertEqual([a["collisions"]["new_pairs"] for a in full["animations"]],[0,0,1,1])
        for route in result["routes"]:
            self.assertTrue(route["entry"]["ok"] and route["release"]["ok"])
            self.assertFalse(route["envelope"]["ok"])

    def test_closed_but_reversing(self):
        data, seams = model("loop")
        result = self.run_cli(data, seams, "--dynamics", code=1)
        clip = result["animations"][0]
        self.assertEqual(clip["loop_error"], 0)
        self.assertEqual(clip["collisions"]["new_pairs"], 0)
        self.assertGreater(clip["velocity"]["max_jump"], 10)
        self.assertAlmostEqual(clip["boundary"]["slopes"]["rotation"]["jump"], 55/.4 + 55/.6)
        self.assertIn("loop velocity discontinuity", result["errors"][0])

    def test_smooth_loop_and_preview(self):
        result = self.run_cli(*model("smooth"), "--dynamics", "--subject", "Hinge", "--fps", "120",
                              "--preview", "--python", sys.executable, "--follow", "Strip")
        self.assertEqual(result["dynamics"]["subject_cubes"], 2)
        clip = result["animations"][0]
        self.assertTrue(clip["velocity"]["ok"])
        self.assertTrue(clip["boundary"]["ok"])
        self.assertEqual(len(clip["frames"]), 121)
        self.assertEqual(clip["collisions"]["new_pairs"], 0)
        self.assertGreater(clip["collisions"]["candidates"], 0)
        preview = clip["preview"]
        self.assertEqual(preview["follow"], "Strip")
        self.assertEqual(preview["times"][-1], .96)
        with Image.open(self.root / "new" / preview["files"][0]) as gif:
            self.assertEqual(gif.info["loop"], 0)
            self.assertEqual(gif.size, (960, 320))
            start = gif.convert("RGB")
            gif.seek(gif.n_frames // 2)
            diff = ImageChops.difference(start, gif.convert("RGB"))
            for i in range(3):
                self.assertTrue(diff.crop((320*i, 0, 320*(i+1), 320)).getbbox())

    def gate(self, y):
        data, seams = model("loop")
        gate = {"name": "Slider", "uuid": str(uuid4()), "origin": [0, 0, 0]}
        block = copy.deepcopy(data["elements"][0])
        block.update({"name": "Block", "uuid": str(uuid4()), "from": [1, y, 0], "to": [2, y+1, 1]})
        data["groups"].append(gate)
        data["elements"].append(block)
        data["outliner"].append({"uuid": gate["uuid"], "children": [block["uuid"]]})
        clip = data["animations"][0]
        track = next(iter(clip["animators"].values()))
        track["name"] = gate["name"]
        clip["animators"] = {gate["uuid"]: track}
        clip["loop"] = "once"
        for key, distance in zip(track["keyframes"], (0, 8, 0)):
            key.update(channel="position", data_points=[{"x": 0, "y": distance, "z": 0}])
        return data, seams

    def test_crossing_between_keys(self):
        result = self.run_cli(*self.gate(-4), "--subject", "Slider", "--dynamics", "--locate", "--preview",
                              "--python", sys.executable, code=1)
        clip = result["animations"][0]
        self.assertIsNone(clip["velocity"])
        self.assertIsNone(clip["loop_error"])
        self.assertEqual(clip["preview"]["times"][-1], 1)
        with Image.open(self.root / "new/clip-1/frame.gif") as gif:
            self.assertNotIn("loop", gif.info)
            self.assertEqual(gif.width, 640)
        self.assertEqual(clip["collisions"]["rest_pairs"], 0)
        self.assertEqual(clip["collisions"]["new_pairs"], 1)
        pair, = json.loads((self.root / "new/clip-1-contacts.json").read_bytes())
        self.assertAlmostEqual(pair["first"], .1)
        self.assertAlmostEqual(pair["peak"], 1)
        self.assertIn("new penetrations", result["errors"][0])
        locations = clip["locations"]
        self.assertAlmostEqual(locations["rows"][0]["before"]["gap"], -1)
        self.assertTrue((self.root / "new" / locations["sheets"][0]).is_file())

    def graze(self, limit, code):
        data, seams = self.gate(-3.02)
        block = data["elements"][-1]
        track = next(iter(data["animations"][0]["animators"].values()))
        track["keyframes"][1]["data_points"][0]["y"] = 0.07
        record = self.run_cli(data, seams, "--dynamics", "--locate", "--trim", block["uuid"],
                              "--limit", str(limit), code=code)
        return data, seams, record

    def test_limited_trim(self):
        _, _, record = self.graze(0.01, 1)
        self.assertIn("within limit", record["error"])
        self.assertFalse((self.root / "new/candidate.bbmodel").exists())

    def test_trim_and_full_recheck(self):
        data, seams, record = self.graze(0.06, 0)
        folder = self.root / "new"
        before = json.loads((folder / record["before"]).read_bytes())
        after = json.loads((folder / record["after"]).read_bytes())
        self.assertFalse(before["ok"])
        self.assertTrue(after["ok"])
        self.assertEqual(after["dynamics"]["subject_cubes"], 4)
        self.assertEqual(after["animations"][0]["collisions"]["new_pairs"], 0)
        self.assertEqual(after["animations"][0]["collisions"]["comparison"]["worsened"], 0)
        candidate = (folder / "candidate.bbmodel").read_bytes()
        self.assertEqual(after["model_sha256"], hashlib.sha256(candidate).hexdigest())
        seams["model_sha256"] = after["model_sha256"]
        self.assertEqual(json.loads((folder / "seams.json").read_bytes()), seams)
        data["elements"][-1]["to"][1] = record["plan"]["edited"]["to"][1]
        self.assertAlmostEqual(data["elements"][-1]["to"][1], -2.07301, places=5)
        self.assertEqual(json.loads(candidate), data)
        locations = after["animations"][0]["locations"]
        self.assertGreaterEqual(locations["rows"][0]["gap"], record["plan"]["clearance"])
        with Image.open(folder / "after" / locations["sheets"][0]) as sheet:
            rgb = sheet.convert("RGB")
            left = rgb.crop((477, 65, 757, 213))
            right = rgb.crop((776, 65, 1056, 213))
            self.assertIn((255, 70, 91), {c for _, c in left.getcolors(50000)})
            self.assertNotIn((255, 70, 91), {c for _, c in right.getcolors(50000)})

    def test_layer_growth(self):
        result = self.run_cli(*self.gate(-2.8), "--dynamics", "--max-growth", "0.1", code=1)
        scan = result["animations"][0]["collisions"]
        self.assertEqual(scan["rest_pairs"], 1)
        self.assertEqual(scan["new_pairs"], 0)
        self.assertAlmostEqual(scan["max_existing_growth"], .8, places=5)
        self.assertIn("growth exceeds", result["errors"][0])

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
