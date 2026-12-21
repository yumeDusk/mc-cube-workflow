import argparse
import copy
import json
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/mc-cube-guide/scripts"))
from fold import build


def model(mode):
    data, seams = build({"thickness": 1.5, "segments": [[4, 2, 0], [3, 1.5, 20], [2, 1, 45]]})
    base = data["groups"][0]
    base.pop("children")
    hinge = {"name": "Hinge", "uuid": str(uuid4()), "origin": [4, 0, 0]}
    data["groups"].append(hinge)
    one, two, three = [cube["uuid"] for cube in data["elements"]]
    data["outliner"] = [{"uuid": base["uuid"], "children": [
        one, {"uuid": hinge["uuid"], "children": [two, three]}
    ]}]
    if mode != "static":
        points = [(0, 0), (0.4, 0 if mode == "still" else 55), (1, 25 if mode == "broken" else 0)]
        if mode == "smooth":
            points = [(0, 0), (0.1, 0), (0.4, 55), (0.9, 0), (1, 0)]
        data["animations"] = [{
            "uuid": str(uuid4()), "name": "animation.fold.lift", "length": 1,
            "loop": "loop", "snapping": 20,
            "animators": {hinge["uuid"]: {
                "name": "Hinge", "type": "bone", "keyframes": [
                    {"uuid": str(uuid4()), "channel": "rotation", "time": time,
                     "data_points": [{"x": "0", "y": "0", "z": str(angle)}],
                     "interpolation": "linear"} for time, angle in points
                ]
            }}
        }]
    return data, seams


def second_loop(data, channel="z", offset=1):
    other = copy.deepcopy(data["animations"][0])
    other.update(uuid=str(uuid4()), name="animation.second")
    for track in other["animators"].values():
        for k in track["keyframes"]:
            k["uuid"] = str(uuid4())
            point = k["data_points"][0]
            point[channel] = float(point[channel]) * .9 + offset
    data["animations"].append(other)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=["loop", "smooth", "broken", "still", "static"], default="loop")
    args = parser.parse_args()
    project, contacts = model(args.mode)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, data in [("model.bbmodel", project), ("seams.json", contacts)]:
        with (args.output / name).open("x", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
