import argparse
import base64
import hashlib
import io
import json
import math
import warnings
from pathlib import Path
from uuid import UUID


DIRECTIONS = ("north", "south", "east", "west", "up", "down")
PNG_PREFIX = "data:image/png;base64,"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_object(data):
    obj = json.loads(data, object_pairs_hook=unique_fields)
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def identifier(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("expected a canonical UUID")
    return value


def read_allowance(path, digest):
    if path is None:
        return set()
    allowance = read_object(path.read_bytes())
    if set(allowance) != {"model_sha256", "empty_faces"} or not isinstance(allowance["empty_faces"], list):
        raise ValueError("expected model_sha256 and an empty_faces array")
    if allowance["model_sha256"] != digest:
        raise ValueError("model_sha256 does not match this model")
    allowed = set()
    for entry in allowance["empty_faces"]:
        if not isinstance(entry, dict) or set(entry) != {"cube", "face"} or entry["face"] not in DIRECTIONS:
            raise ValueError("each allowance must specify one cube UUID and face direction")
        key = identifier(entry["cube"]), entry["face"]
        if key in allowed:
            raise ValueError(f"duplicate allowance: {key}")
        allowed.add(key)
    return allowed


def dimensions(obj, prefix=""):
    values = obj.get(prefix + "width"), obj.get(prefix + "height")
    if not all(type(v) is int and v > 0 for v in values):
        raise ValueError(f"expected positive integer {prefix}width and {prefix}height")
    return values


def read_alpha(texture, domain):
    from PIL import Image

    source = texture.get("source")
    if not isinstance(source, str) or not source.startswith(PNG_PREFIX):
        raise ValueError("expected an embedded PNG data URI")
    if "uv_width" in texture or "uv_height" in texture:
        if dimensions(texture, "uv_") != domain:
            raise ValueError("texture UV domain does not match model resolution")
    stream = io.BytesIO(base64.b64decode(source[len(PNG_PREFIX):], validate=True))
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(stream, formats=["PNG"]) as image:
            if image.n_frames != 1 or image.size != dimensions(texture):
                raise ValueError("expected a single PNG frame matching texture width and height")
            image.verify()
        with Image.open(stream, formats=["PNG"]) as image:
            return image.convert("RGBA").getchannel("A")


def pixel_box(uv, domain, pixels):
    if not isinstance(uv, list) or len(uv) != 4 or not all(type(v) in (int, float) for v in uv):
        raise ValueError("expected four numeric UV coordinates")
    left, right = sorted((uv[0], uv[2]))
    top, bottom = sorted((uv[1], uv[3]))
    w, h = domain
    if not (0 <= left < right <= w and 0 <= top < bottom <= h):
        raise ValueError("UV rectangle is empty or outside the logical resolution")
    return (
        math.floor(left * pixels[0] / w),
        math.floor(top * pixels[1] / h),
        math.ceil(right * pixels[0] / w),
        math.ceil(bottom * pixels[1] / h),
    )


def inspect(model, report):
    meta = model.get("meta")
    if not isinstance(meta, dict) or meta.get("model_format") != "bedrock" or meta.get("box_uv", False) is not False:
        raise ValueError("expected a per-face Bedrock model")
    if not isinstance(model.get("resolution"), dict):
        raise ValueError("missing model resolution")
    domain = dimensions(model["resolution"])
    for field in ("textures", "elements"):
        if not isinstance(model.get(field), list) or not model[field]:
            raise ValueError(f"expected a nonempty {field} array")
    textures = {}
    for index, texture in enumerate(model["textures"]):
        if not isinstance(texture, dict):
            raise ValueError(f"invalid texture {index}")
        uid = identifier(texture.get("uuid"))
        if uid in textures:
            raise ValueError(f"duplicate texture UUID: {uid}")
        try:
            textures[index] = textures[uid] = read_alpha(texture, domain)
        except Exception as exc:
            raise ValueError(f"texture {index}: {exc}") from exc

    cubes = set()
    for element in model["elements"]:
        if not isinstance(element, dict) or element.get("type", "cube") != "cube" or element.get("box_uv", False) is not False:
            raise ValueError("expected per-face cubes only")
        cube = identifier(element.get("uuid"))
        if cube in cubes:
            raise ValueError(f"duplicate cube UUID: {cube}")
        cubes.add(cube)
        faces = element.get("faces")
        if not isinstance(faces, dict) or not faces:
            raise ValueError(f"{cube}: missing faces")
        for direction, face in faces.items():
            report["faces"] += 1
            try:
                if direction not in DIRECTIONS or not isinstance(face, dict):
                    raise ValueError("invalid face")
                binding = face.get("texture")
                if type(binding) not in (int, str) or binding not in textures:
                    raise ValueError("expected a bound texture index or UUID")
                alpha = textures[binding]
                box = pixel_box(face.get("uv"), domain, alpha.size)
                if alpha.crop(box).getbbox() is None:
                    report["empty_faces"].append({"cube": cube, "face": direction})
            except ValueError as exc:
                report["errors"].append(f"{cube}/{direction}: {exc}")


def main():
    parser = Parser(description="Audit embedded PNG alpha coverage of per-face Bedrock cubes.", allow_abbrev=False)
    parser.add_argument("model", type=Path)
    parser.add_argument("--allow-empty", type=Path, metavar="FILE")
    report = {"model_sha256": None, "faces": 0, "empty_faces": [], "warnings": [], "errors": []}
    try:
        args = parser.parse_args()
        raw = args.model.read_bytes()
        report["model_sha256"] = hashlib.sha256(raw).hexdigest()
        inspect(read_object(raw), report)
        allowed = read_allowance(args.allow_empty, report["model_sha256"])
        empty = {(item["cube"], item["face"]) for item in report["empty_faces"]}
        for cube, direction in sorted(empty - allowed):
            report["errors"].append(f"{cube}/{direction}: fully transparent without allowance")
        for cube, direction in sorted(allowed - empty):
            report["errors"].append(f"{cube}/{direction}: stale or unknown allowance")
        if allowed & empty:
            report["warnings"].append(f"allowed fully transparent faces: {len(allowed & empty)}")
    except Exception as exc:
        report["errors"].append(str(exc))
    report["ok"] = not report["errors"]
    print(json.dumps(report, allow_nan=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
