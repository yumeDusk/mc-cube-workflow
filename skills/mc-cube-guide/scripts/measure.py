import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forge_sections import palette_of, row_runs


def load(path, mode):
    data = path.read_bytes()
    with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
        if image.n_frames != 1 or image.width * image.height > 8_000_000:
            raise ValueError("Expected a single PNG of at most 8 million pixels")
        return np.asarray(image.convert(mode)), hashlib.sha256(data).hexdigest()


def measure(image, mask=None, compare=None):
    rgba, digest = load(image, "RGBA")
    report = {"image_sha256": digest, "size": list(rgba.shape[1::-1])}
    if mask:
        coverage, report["mask_sha256"] = load(mask, "L")
        if coverage.shape != rgba.shape[:2]:
            raise ValueError("Mask dimensions differ")
        foreground = (coverage >= 128) & (rgba[:, :, 3] >= 128)
    else:
        foreground = rgba[:, :, 3] >= 128
    if not foreground.any() or foreground.all():
        raise ValueError("Require both foreground and background; supply an explicit white-on-black mask")
    y, x = np.nonzero(foreground)
    x0, y0, x1, y1 = map(int, (x.min(), y.min(), x.max()+1, y.max()+1))
    if len(x) < 2:
        raise ValueError("Not enough foreground samples")
    bgr = np.ascontiguousarray(rgba[:, :, 2::-1])
    palette, _, _ = palette_of(bgr, foreground, k=8)
    report.update(bbox=[x0, y0, x1, y1], pixels=len(x), palette=palette,
                  spans=row_runs(foreground[y0:y1, x0:x1], n=min(100, y1-y0)))
    if compare:
        model, report["compare_sha256"] = load(compare, "RGBA")
        if model.shape != rgba.shape:
            raise ValueError("Comparison must have identical dimensions")
        candidate = model[:, :, 3] >= 128
        if candidate.all():
            raise ValueError("Comparison must use a transparent background")
        report["overlap"] = {
            "iou": int((foreground & candidate).sum()) / int((foreground | candidate).sum()),
            "missing_px": int((foreground & ~candidate).sum()),
            "extra_px": int((candidate & ~foreground).sum())
        }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Measure one approved view with no fitting or downloads.")
    parser.add_argument("image", type=Path)
    parser.add_argument("--mask", type=Path)
    parser.add_argument("--compare", type=Path)
    try:
        print(json.dumps(measure(**vars(parser.parse_args())), allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
