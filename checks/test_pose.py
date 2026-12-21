import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from sample import model

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/mc-native-review/scripts"
sys.path.insert(0, str(SCRIPTS))
from pose import Rig, bake, check_motion, motion, np, solve


def paddles():
    data, seams = model("static")
    tracks = {}
    for name, x, sign in [("Port", 0, -1), ("Starboard", 1.12, 1)]:
        uid = str(uuid4())
        pivot = [x + .5, 4, .5]
        data["groups"].append(dict(name=name, uuid=uid, origin=pivot))
        block = copy.deepcopy(data["elements"][0])
        block.update({"name":name, "uuid":str(uuid4()), "from":[x, 4, 0],
                      "to":[x+1, 8, 1], "origin":pivot})
        data["elements"].append(block)
        data["outliner"][0]["children"].append(dict(uuid=uid, children=[block["uuid"]]))
        frames = []
        for i in range(11):
            z = round(sign*math.sin(i*math.pi/5), 6)
            frames.append(dict(uuid=str(uuid4()), time=i/10, channel="rotation",
                               interpolation="linear", data_points=[dict(x=0, y=0, z=z)]))
        tracks[uid] = dict(type="bone", name=name, keyframes=frames)
    data["animations"] = [dict(uuid=str(uuid4()), name="animation.paddles", length=1, snapping=20,
                               loop="loop", animators=tracks)]
    return data, seams


class PoseTests(unittest.TestCase):
    def test_linked(self):
        data, _ = paddles()
        source = copy.deepcopy(data)
        rig = Rig(data, "Strip", ["Port", "Starboard"])
        log = []
        solution = solve(rig, log)
        self.assertEqual(log[0]["pairs"], 1)
        self.assertEqual(log[-1]["pairs"], 0)
        self.assertTrue(np.all(np.max(np.abs(solution-rig.base),axis=(1,2)) > 0))
        np.testing.assert_allclose(solution[:,1]-solution[:,0], solution[:,-1]-solution[:,-2], atol=1e-9)
        bake(data,rig,solution)
        self.assertNotEqual(data.pop("animations"), source.pop("animations"))
        self.assertEqual(data,source)

    def test_wrong_scope_and_grid(self):
        data, _ = paddles()
        with self.assertRaises(ValueError):
            Rig(data, "Strip", ["Port"])
        for track in data["animations"][0]["animators"].values():
            track["keyframes"][1]["time"] = .15
        with self.assertRaisesRegex(ValueError, "uniform"):
            Rig(data, "Strip", ["Port","Starboard"])

    def test_motion_relative_to_anchor(self):
        a = np.array([[[2.,1.,0.]], [[3.,2.,0.]], [[2.,0.,0.]]])
        score = motion(["arm"], a, 3-a)["arm"]
        self.assertAlmostEqual(score["ratio"], 1)
        self.assertAlmostEqual(score["correlation"], -1)
        with self.assertRaisesRegex(ValueError, "retention"):
            check_motion({"arm":score}, None)
        with self.assertRaisesRegex(ValueError, "Missing swing"):
            motion(["arm"], a, np.zeros_like(a))

    def test_tip_budget(self):
        a = np.array([[[0.,0.,0.]], [[0.,2.,0.]]])
        shifted = motion(["arm"], a, a+[0.2,0.,0.])
        check_motion(shifted, None)
        with self.assertRaisesRegex(ValueError, "Tip deviation"):
            check_motion(shifted, .1)
        with self.assertRaisesRegex(ValueError, "retention"):
            check_motion(motion(["arm"], a, a*.5), None)

    @unittest.skipUnless(os.environ.get("BLOCKBENCH_EXE"), "Requires native editor")
    def test_native_coordination(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data, seams = paddles()
            for name, value in [("p.bbmodel", data), ("seams.json", seams)]:
                (root/name).write_text(json.dumps(value), encoding="utf-8")
            out = root/"result"
            cmd = [sys.executable, "-IB", SCRIPTS/"coordinate.py", root/"p.bbmodel",
                   "--blockbench", os.environ["BLOCKBENCH_EXE"], "--out", out,
                   "--seams", root/"seams.json", "--anchor", "Strip",
                   "--branch", "Port", "--branch", "Starboard", "--max-angle", "1",
                   "--max-shift", ".05"]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            record = json.loads((out/"coordination.json").read_bytes())
            self.assertTrue(record["ok"])
            self.assertEqual(record["selected_before"], 1)
            self.assertEqual(record["total_after"], 0)
            self.assertEqual(record["locked_cubes"], 5)
            self.assertEqual(len(record["motion"]), 2)
            self.assertEqual(data,json.loads((root/"p.bbmodel").read_bytes()))
            self.assertEqual(data["elements"],json.loads((out/record["candidate"]).read_bytes())["elements"])
