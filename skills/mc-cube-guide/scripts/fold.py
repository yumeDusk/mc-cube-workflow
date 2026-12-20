import argparse
import base64
import hashlib
import io
import json
import math
import uuid
from pathlib import Path

from PIL import Image


SWATCHES = {
    "north": "#369A99", "south": "#64CFC0", "east": "#D86840",
    "west": "#F5B94C", "up": "#9DDFCF", "down": "#25535D",
}


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"Expected a number in [{low}, {high}], got {value!r}")
    return value


def parse_recipe(data):
    if not isinstance(data, dict) or data.keys() != {"thickness", "segments"}:
        raise ValueError("Expected thickness and segments")
    thickness = number(data["thickness"], 0.001, 64)
    segments = data["segments"]
    if not isinstance(segments, list) or not 2 <= len(segments) <= 64:
        raise ValueError("Expected 2 to 64 segments")
    for row in segments:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("Expected [length, width, absolute Z angle in degrees]")
        number(row[0], 0.001, 64)
        number(row[1], 0.001, 64)
        number(row[2], -180, 180)
    angles = [row[2] for row in segments]
    direction = 1 if angles[-1] > angles[0] else -1
    if abs(angles[-1] - angles[0]) > 90 or any(
        direction * (b - a) <= 0 for a, b in zip(angles, angles[1:])
    ):
        raise ValueError("Angles must change strictly in one direction across at most 90 degrees")
    return thickness, segments, direction


def swatches(image, row):
    faces = {}
    for column, (face, color) in enumerate(SWATCHES.items()):
        x, y = column * 8, row * 8
        image.paste(color, (x, y, x + 8, y + 8))
        faces[face] = {"uv": [x + 1, y + 1, x + 7, y + 7], "texture": 0}
    return faces


def build(data):
    thickness, segments, direction = parse_recipe(data)
    image = Image.new("RGBA", (64, 1 << (len(segments) * 8 - 1).bit_length()))
    cubes, seams = [], []
    x = y = 0.0
    corner = 2 if direction > 0 else 0
    for i, (length, width, angle) in enumerate(segments):
        uid = str(uuid.uuid4())
        origin = [x, y, 0]
        if i:
            seams.append({
                "id": f"fold_{i}", "a": cubes[-1]["uuid"], "b": uid,
                "edge_a": [corner + 1, corner + 5], "edge_b": [corner, corner + 4],
                "expected_edge": [origin, [x, y, thickness]],
            })
        other_y = y - direction * width
        cubes.append({
            "type": "cube", "name": f"strip_{i + 1}", "uuid": uid,
            "from": [x, min(y, other_y), 0], "to": [x + length, max(y, other_y), thickness],
            "origin": origin, "rotation": [0, 0, angle],
            "box_uv": False, "autouv": 0, "faces": swatches(image, i),
        })
        x += length * math.cos(math.radians(angle))
        y += length * math.sin(math.radians(angle))

    png = io.BytesIO()
    image.save(png, format="PNG")
    resolution = {"width": image.width, "height": image.height}
    group = {"name": "Strip", "uuid": str(uuid.uuid4()), "origin": [0, 0, 0], "children": []}
    model = {
        "meta": {"format_version": "5.0", "model_format": "bedrock", "box_uv": False},
        "name": "Fold", "model_identifier": "fold_sample", "resolution": resolution,
        "elements": cubes, "groups": [group],
        "outliner": [group | {"children": [cube["uuid"] for cube in cubes]}],
        "textures": [{
            "name": "fold.png", "id": "0", "uuid": str(uuid.uuid4()), **resolution,
            "uv_width": image.width, "uv_height": image.height, "mode": "bitmap",
            "internal": True, "saved": False, "visible": True,
            "source": "data:image/png;base64," + base64.b64encode(png.getvalue()).decode("ascii"),
        }],
    }
    return model, {"rotation_order": "ZYX", "tolerance": 1e-6, "seams": seams}


def main():
    parser = argparse.ArgumentParser(description="Create a planar folded strip and full-edge checks.")
    parser.add_argument("recipe", type=Path, metavar="RECIPE.json")
    parser.add_argument("destination", type=Path, metavar="NEW_DIR")
    args = parser.parse_args()
    try:
        model, manifest = build(json.loads(args.recipe.read_bytes()))
        data = json.dumps(model, allow_nan=False, indent=2).encode("utf-8")
        manifest["model_sha256"] = hashlib.sha256(data).hexdigest()
        checks = json.dumps(manifest, allow_nan=False, indent=2).encode("utf-8")
        args.destination.mkdir(parents=True, exist_ok=False)
        for name, content in (("sample.bbmodel", data), ("seams.json", checks)):
            with (args.destination / name).open("xb") as stream:
                stream.write(content)
    except (OSError, ValueError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
