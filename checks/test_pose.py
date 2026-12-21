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
from pose import Rig, bake, check_motion, joint_solve, motion, np, solve
from coordinate import chain_contacts, chain_links
from regression import aggregate, audit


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


def double():
    data, seams = paddles()
    other = copy.deepcopy(data["animations"][0])
    other.update(uuid=str(uuid4()), name="animation.reach", length=1.5)
    for track in other["animators"].values():
        for i,key in enumerate(track["keyframes"]):
            key.update(uuid=str(uuid4()), time=i*.15)
            key["data_points"][0]["z"] *= .8
    data["animations"].append(other)
    return data, seams


class PoseTests(unittest.TestCase):
    def test_joint_motion(self):
        data, _ = double()
        rigs = [Rig(dict(data,animations=[a]),"Strip",["Port","Starboard"]) for a in data["animations"]]
        results = joint_solve(rigs,[])
        offset = [p-r.base for p,r in zip(results,rigs)]
        np.testing.assert_allclose(offset[0][:,0],offset[1][:,0],atol=1e-6)
        self.assertGreater(np.abs(offset[0]).max(),0)
        rigs[1].roots.reverse()
        with self.assertRaisesRegex(ValueError,"matching"):
            joint_solve(rigs,[])

    def test_chain_requires_persistent_pair(self):
        data, _ = paddles()
        with self.assertRaisesRegex(ValueError,"Branched"):
            chain_links(data,["Strip"])
        chain = ({"a":"root","b":"joint","c":"joint"},[("root","joint")])
        pair = dict(a="a",b="b",rest=.01,samples=20)
        self.assertEqual(len(chain_contacts(chain,[pair],[pair],20)),1)
        for changed in [dict(pair,b="c"),dict(pair,samples=19),dict(pair,rest=0)]:
            with self.assertRaisesRegex(ValueError,"persistent"):
                chain_contacts(chain,[pair],[changed],20)

    def test_no_duplicate_character(self):
        row = dict(model_sha256="one",shape_sha256="shape",clips=[{}])
        with self.assertRaisesRegex(ValueError,"distinct"):
            aggregate([row,dict(row,model_sha256="two")])
        self.assertEqual(aggregate([row,dict(row,model_sha256="two",shape_sha256="b")])["clips"],2)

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
        self.check_editor(paddles)

    @unittest.skipUnless(os.environ.get("BLOCKBENCH_EXE"), "Requires native editor")
    def test_native_joint(self):
        self.check_editor(double)

    def check_editor(self, sample):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data, seams = sample()
            seams["seams"][0]["id"] = "sample/hinge"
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
            self.assertEqual(len(record["clips"]),len(data["animations"]))
            self.assertEqual(len(record["clips"][0]["motion"]), 2)
            self.assertEqual(len(audit(out)["clips"]),len(data["animations"]))
            with (out/"full/clip-1-tracks.json").open("ab") as stream:
                stream.write(b" ")
            with self.assertRaisesRegex(ValueError,"Changed evidence"):
                audit(out)
            self.assertEqual(data,json.loads((root/"p.bbmodel").read_bytes()))
            self.assertEqual(data["elements"],json.loads((out/record["candidate"]).read_bytes())["elements"])
