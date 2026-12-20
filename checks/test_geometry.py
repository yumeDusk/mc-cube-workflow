import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "skills/mc-cube-audit/scripts/geometry.py"


def cube(uid, x, z=0):
    faces = ("east", "west", "north", "south", "up", "down")
    return {
        "type": "cube",
        "uuid": uid,
        "from": [x, 0, z],
        "to": [x + 1, 1, z + 1],
        "faces": {face: {"uv": [0, 0, 1, 1]} for face in faces},
    }


class GeometryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.model_path = Path(directory.name) / "test.bbmodel"
        self.seams_path = Path(directory.name) / "seams.json"
        self.model = {
            "meta": {"model_format": "bedrock", "box_uv": False},
            "elements": [cube("a", 0), cube("b", 1)],
            "outliner": ["a", "b"],
        }
        self.claim = {"id": "join", "a": "a", "b": "b", "edge_a": [1, 3], "edge_b": [2, 0]}
        self.data = {"rotation_order": "ZYX", "tolerance": 1e-5, "seams": [self.claim]}

    def cli(self, ok, *args):
        process = subprocess.run(
            [sys.executable, "-ISB", SCRIPT, self.model_path, *args],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(process.stderr, "")
        report = json.loads(process.stdout)
        self.assertEqual(process.returncode == 0, ok, report)
        self.assertIs(report["ok"], ok)
        self.assertEqual(bool(report["errors"]), not ok)
        return report

    def check(self, ok=True, *, model=None, data=None, seams=True, limit=None):
        self.model_path.write_bytes(json.dumps(self.model if model is None else model).encode())
        args = []
        if seams:
            self.seams_path.write_bytes(json.dumps(self.data if data is None else data).encode())
            args.extend(["--seams", self.seams_path])
        if limit is not None:
            args.extend(["--max-cubes", str(limit)])
        return self.cli(ok, *args)

    def test_structure_only(self):
        report = self.check(seams=False, limit=2)
        self.assertIsNone(report["seams_ok"])
        self.assertIsNone(report["max_error"])
        self.assertEqual(report["checked_seams"], 0)
        self.assertEqual(report["cubes"], 2)
        self.assertEqual(report["model_sha256"], hashlib.sha256(self.model_path.read_bytes()).hexdigest())
        for limit in (1, 0, -1, "unbounded"):
            with self.subTest(limit=limit):
                self.check(False, seams=False, limit=limit)

    def test_opposite_endpoint_order_and_digest(self):
        report = self.check()
        self.assertTrue(report["seams_ok"])
        self.assertEqual(report["declared_seams"], 1)
        self.assertEqual(report["checked_seams"], 1)
        self.assertEqual(report["max_error"], 0)
        self.assertEqual(report["seams_sha256"], hashlib.sha256(self.seams_path.read_bytes()).hexdigest())
        self.data["model_sha256"] = report["model_sha256"]
        self.check()
        self.model["name"] = "new revision"
        self.assertIn("SHA-256", self.check(False)["errors"][0])

    def test_local_then_inner_then_outer_rotations(self):
        self.model["elements"][0].update(rotation=[90, 90, 90], origin=[1, 0, 0])
        self.model["elements"][1] = cube("b", 1, -1)
        outer = {"uuid": "outer", "rotation": [0, 90, 0], "origin": [0, 0, 0]}
        inner = {"uuid": "inner", "rotation": [0, 0, 90], "origin": [1, 0, 1]}
        self.model["groups"] = [outer, inner]
        self.model["outliner"] = [
            {"uuid": "outer", "children": [{"uuid": "inner", "children": ["a"]}]}, "b",
        ]
        self.claim.update(edge_a=[0, 2], edge_b=[4, 0], expected_edge=[[1, 0, 0], [1, 0, -1]])
        report = self.check()
        self.assertLess(report["max_error"], 1e-12)
        self.assertEqual(report["groups"], 2)
        self.model["outliner"][0]["rotation"] = [0, 0, 0]
        self.assertIn("conflicting", self.check(False)["errors"][0])
        del self.model["groups"]
        self.model["outliner"] = [outer | {"children": [inner | {"children": ["a"]}]}, "b"]
        self.check()

    def test_partial_edge_and_point_contact_fail(self):
        self.model["elements"][1]["to"][1] = 0.5
        self.assertAlmostEqual(self.check(False)["max_error"], 0.5)
        self.model["elements"][1]["to"][1] = 1
        self.claim["edge_b"] = [0, 4]
        self.assertFalse(self.check(False)["seams_ok"])

    def test_error_is_euclidean_and_includes_expected_points(self):
        self.claim["expected_edge"] = [[1, 0, 0], [1, 1, 8e-6]]
        self.assertAlmostEqual(self.check()["max_error"], 8e-6)
        self.claim["expected_edge"][1][0] += 8e-6
        self.assertGreater(self.check(False)["max_error"], 1e-5)

    def test_invalid_claims(self):
        patches = [
            {"id": ""}, {"b": "missing"}, {"b": "a", "edge_b": [1, 3]},
            {"edge_a": [0, 3]}, {"edge_a": [1, 1]}, {"edge_a": [0, 8]},
            {"edge_b": [False, 2]}, {"edge_b": [0.0, 2]}, {"edge_b": [-1, 0]},
            {"expected_edge": None}, {"expected_edge": [[1, 0, 0]] * 2},
            {"expected_edges": []},
        ]
        for patch in patches:
            with self.subTest(patch=patch):
                report = self.check(False, data=self.data | {"seams": [self.claim | patch]})
                self.assertFalse(report["seams_ok"])
                self.assertEqual(report["checked_seams"], 0)

    def test_invalid_manifest(self):
        for patch in ({"rotation_order": "XYZ"}, {"seams": []}, {"seams": {}}, {"seams": [None]}):
            with self.subTest(patch=patch):
                self.check(False, data=self.data | patch)
        for tolerance in (None, False, 0, -1, 1, float("nan"), float("inf")):
            with self.subTest(tolerance=tolerance):
                self.check(False, data=self.data | {"tolerance": tolerance})

    def test_duplicate_evidence(self):
        reverse = {"id": "again", "a": "b", "b": "a", "edge_a": [0, 2], "edge_b": [3, 1]}
        for duplicate in (self.claim, reverse):
            report = self.check(False, data=self.data | {"seams": [self.claim, duplicate]})
            self.assertEqual(report["declared_seams"], 2)
            self.assertEqual(report["checked_seams"], 1)

    def test_invalid_structure(self):
        for patch in (
            {"meta": {}}, {"meta": {"model_format": "bedrock", "box_uv": True}},
            {"elements": []}, {"elements": [cube("a", 0)] * 2},
            {"outliner": ["a"]}, {"outliner": ["a", "b", "b"]},
            {"outliner": ["a", "b", "x"]}, {"groups": [{"uuid": "unused"}]},
            {"outliner": [{"uuid": "a", "children": ["a", "b"]}]},
        ):
            with self.subTest(patch=patch):
                self.check(False, model=self.model | patch, seams=False)

    def test_invalid_cube(self):
        for patch in (
            {"type": "mesh"}, {"box_uv": True}, {"faces": {}}, {"visibility": False},
            {"export": False}, {"inflate": 0.1}, {"rotation": [90, 0, 0]}, {"origin": [0, 0]},
            {"to": [1, 1, 0]}, {"to": [True, 1, 1]}, {"to": [1, float("inf"), 1]},
        ):
            with self.subTest(patch=patch):
                self.model["elements"][0] = cube("a", 0) | patch
                self.check(False, seams=False)
        self.model["elements"][0] = cube("a", 0)
        self.model["elements"][0]["faces"]["east"]["uv"] = [0, 0, 0, 1]
        self.check(False, seams=False)

    def test_input_errors_are_json(self):
        self.cli(False)
        self.model_path.write_bytes(b'{"meta": {}, "meta": {}}')
        self.assertIn("Duplicate", self.cli(False)["errors"][0])
        self.model_path.write_bytes(b'{')
        self.cli(False)


if __name__ == "__main__":
    unittest.main()
