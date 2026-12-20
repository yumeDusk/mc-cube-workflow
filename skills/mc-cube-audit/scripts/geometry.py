import argparse
import hashlib
import json
import math
import sys
from pathlib import Path


FACES = {"north", "south", "east", "west", "up", "down"}
MAX_TOLERANCE = 1e-4


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(items):
    result = {}
    for key, value in items:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), f"Invalid number: {value!r}")
    return float(value)


def read_json(path, report, label):
    data = path.read_bytes()
    report[f"{label}_sha256"] = hashlib.sha256(data).hexdigest()
    obj = json.loads(data, object_pairs_hook=unique_keys, parse_constant=finite)
    require(isinstance(obj, dict), f"{label}: expected a JSON object")
    return obj


def vector(value, label, size=3):
    require(isinstance(value, list) and len(value) == size, f"{label}: expected {size} numbers")
    return tuple(map(finite, value))


def identifier(node, key="uuid"):
    require(isinstance(node, dict), f"Expected object with {key}")
    value = node.get(key)
    require(isinstance(value, str) and value.strip() == value and value, f"Invalid {key}")
    return value


def transform(node):
    uid = node["uuid"]
    for key in ("visibility", "export"):
        require(node.get(key, True) is True, f"{uid}: {key} must be true")
    for key in ("pivot", "scale", "stretch", "position"):
        require(key not in node, f"{uid}: unsupported {key}")
    for key in ("rescale", "reset"):
        require(node.get(key, False) is False, f"{uid}: unsupported {key}")
    require(finite(node.get("inflate", 0)) == 0, f"{uid}: unsupported inflate")
    angles = vector(node.get("rotation", [0, 0, 0]), f"{uid}.rotation")
    pivot = vector(node.get("origin", [0, 0, 0]), f"{uid}.origin")
    if not any(angles):
        return ()
    require("origin" in node, f"{uid}: rotation requires origin")
    trig = tuple((math.cos(a), math.sin(a)) for a in map(math.radians, angles))
    return ((pivot, trig),)


def world_point(point, chain):
    for pivot, trig in chain:
        x, y, z = (v - p for v, p in zip(point, pivot))
        (cx, sx), (cy, sy), (cz, sz) = trig
        y, z = cx * y - sx * z, sx * y + cx * z
        x, z = cy * x + sy * z, -sy * x + cy * z
        x, y = cz * x - sz * y, sz * x + cz * y
        point = (x + pivot[0], y + pivot[1], z + pivot[2])
    require(all(map(math.isfinite, point)), "Non-finite transformed point")
    return point


def cube_points(node, parents):
    uid = node["uuid"]
    require(node.get("type") == "cube", f"{uid}: not a cube")
    require(node.get("box_uv", False) is False, f"{uid}: box UV is unsupported")
    faces = node.get("faces")
    require(isinstance(faces, dict) and faces.keys() == FACES, f"{uid}: expected six faces")
    for name, face in faces.items():
        require(isinstance(face, dict), f"{uid}: invalid {name} face")
        u, v, s, t = vector(face.get("uv"), f"{uid}.{name}.uv", 4)
        require(u != s and v != t, f"{uid}: empty {name} UV")
    lo = vector(node.get("from"), f"{uid}.from")
    hi = vector(node.get("to"), f"{uid}.to")
    require(all(0 < b - a < math.inf for a, b in zip(lo, hi)), f"{uid}: invalid extents")
    chain = transform(node) + parents
    points = []
    for bits in range(8):
        point = tuple((hi if bits & (1 << i) else lo)[i] for i in range(3))
        points.append(world_point(point, chain))
    require(len(set(points)) == 8, f"{uid}: collapsed corners")
    return points


def index(nodes, label):
    require(isinstance(nodes, list), f"{label}: expected an array")
    by_id = {}
    for node in nodes:
        uid = identifier(node)
        require(uid not in by_id, f"{label}: duplicate UUID {uid}")
        by_id[uid] = node
    return by_id


def geometry(model, report, max_cubes):
    meta = model.get("meta")
    require(isinstance(meta, dict) and meta.get("model_format") == "bedrock", "Expected Bedrock")
    require(meta.get("box_uv") is False, "Expected meta.box_uv=false")
    cubes = index(model.get("elements"), "elements")
    groups = index(model.get("groups", []), "groups")
    report.update(cubes=len(cubes), groups=len(groups))
    require(cubes, "No cubes")
    if max_cubes is not None:
        require(type(max_cubes) is int and max_cubes > 0, "Expected a positive cube budget")
        require(len(cubes) <= max_cubes, f"Exceeded cube budget: {max_cubes}")
    require(cubes.keys().isdisjoint(groups), "Group and cube UUID collision")
    outliner = model.get("outliner")
    require(isinstance(outliner, list), "Expected outliner array")
    pending = [(node, ()) for node in outliner]
    points = {}
    visited = set()
    while pending:
        node, parents = pending.pop()
        if isinstance(node, str):
            require(node in cubes, f"Unknown cube: {node}")
            require(node not in points, f"Repeated cube: {node}")
            points[node] = cube_points(cubes[node], parents)
            continue
        uid = identifier(node)
        require(uid not in cubes and uid not in visited, f"Repeated UUID: {uid}")
        visited.add(uid)
        children = node.get("children")
        require(isinstance(children, list), f"{uid}: expected children array")
        if "groups" in model:
            require(uid in groups, f"Unknown group: {uid}")
            entry = groups[uid]
            require(entry.get("children", []) in ([], children), f"{uid}: conflicting children")
            for key in ("rotation", "origin", "visibility", "export", "inflate", "rescale", "reset"):
                if key in node and key in entry:
                    require(node[key] == entry[key], f"{uid}: conflicting {key}")
            node = entry | node
        chain = transform(node) + parents
        pending.extend((child, chain) for child in children)
    report["groups"] = len(visited)
    require(visited.issuperset(groups), "Group missing from outliner")
    require(points.keys() == cubes.keys(), "Cube missing from outliner")
    return points


def endpoints(claim, side, points):
    uid = identifier(claim, side)
    require(uid in points, f"Unknown cube: {uid}")
    edge = claim.get(f"edge_{side}")
    require(isinstance(edge, list) and len(edge) == 2, f"Invalid edge_{side}")
    require(all(type(i) is int and 0 <= i < 8 for i in edge), f"Invalid corner in edge_{side}")
    i, j = sorted(edge)
    require((i ^ j) in (1, 2, 4), f"Not a complete cube edge: edge_{side}")
    return (uid, i, j), (points[uid][i], points[uid][j])


def edge_error(a, b):
    return min(max(math.dist(p, q) for p, q in zip(a, order)) for order in (b, b[::-1]))


def check_claim(claim, points, tolerance, ids, pairs):
    name = identifier(claim, "id")
    require(name not in ids, f"Repeated seam ID: {name}")
    ids.add(name)
    require(claim.keys() <= {"id", "a", "b", "edge_a", "edge_b", "expected_edge"}, "Unknown field")
    ka, a = endpoints(claim, "a", points)
    kb, b = endpoints(claim, "b", points)
    require(ka[0] != kb[0], "Both edges belong to the same cube")
    pair = frozenset((ka, kb))
    require(pair not in pairs, "Duplicate edge pair")
    pairs.add(pair)
    edges = [a, b]
    if "expected_edge" in claim:
        expected = claim["expected_edge"]
        require(isinstance(expected, list) and len(expected) == 2, "Invalid expected_edge")
        edges.append(tuple(vector(p, "expected_edge") for p in expected))
    for edge in edges:
        require(2 * tolerance < math.dist(*edge) < math.inf, "Edge too short or non-finite")
    error = max(edge_error(x, y) for i, x in enumerate(edges) for y in edges[:i])
    require(math.isfinite(error), "Non-finite endpoint error")
    return name, error


def check_seams(data, points, report):
    claims = data.get("seams")
    require(isinstance(claims, list) and claims, "Expected a nonempty seams array")
    report["declared_seams"] = len(claims)
    require(data.keys() <= {"rotation_order", "tolerance", "seams", "model_sha256"}, "Unknown field")
    require(data.get("rotation_order") == "ZYX", "Expected rotation_order=ZYX")
    if "model_sha256" in data:
        require(data["model_sha256"] == report["model_sha256"], "Model SHA-256 mismatch")
    tolerance = finite(data.get("tolerance"))
    require(0 < tolerance <= MAX_TOLERANCE, f"Expected tolerance in (0, {MAX_TOLERANCE}]")
    report["tolerance"] = tolerance
    ids, pairs = set(), set()
    for i, claim in enumerate(claims):
        try:
            name, error = check_claim(claim, points, tolerance, ids, pairs)
            report["checked_seams"] += 1
            if report["max_error"] is None or error > report["max_error"]:
                report.update(max_error=error, worst_seam=name)
            require(error <= tolerance, f"{name}: endpoint error {error} > {tolerance}")
        except (ValueError, OverflowError) as exc:
            report["errors"].append(f"seams[{i}]: {exc}")
    report["seams_ok"] = not report["errors"]


def audit(model, seams=None, max_cubes=None):
    report = dict(ok=False, model_sha256=None, seams_sha256=None, cubes=0, groups=0,
                  declared_seams=0, checked_seams=0, seams_ok=None if seams is None else False,
                  tolerance=None, max_error=None, worst_seam=None, errors=[])
    try:
        points = geometry(read_json(Path(model), report, "model"), report, max_cubes)
        if seams is not None:
            check_seams(read_json(Path(seams), report, "seams"), points, report)
        report["ok"] = not report["errors"]
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        report["errors"].append(str(exc))
    return report


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main():
    parser = Parser(description="Check static Bedrock BBModel cubes and optional complete edges.")
    parser.add_argument("model", metavar="MODEL", type=Path)
    parser.add_argument("--seams", metavar="JSON", type=Path)
    parser.add_argument("--max-cubes", metavar="N", type=int)
    try:
        report = audit(**vars(parser.parse_args()))
    except ValueError as exc:
        report = {"ok": False, "errors": [str(exc)]}
    print(json.dumps(report, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
