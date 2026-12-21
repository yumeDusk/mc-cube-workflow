"""Build the local Codex test marketplace with original, non-character fixtures."""
import argparse
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preview import BASE, LOCK, inspect, preview


def encode(data):
    return json.dumps(data, indent=2, allow_nan=False).encode("utf-8")


def bundle():
    files = inspect(BASE, json.loads(LOCK.read_bytes()))
    from sample import model, second_loop

    manifest = json.loads(files["plugin.json"])
    name = manifest["name"]
    prefix = f"plugins/{name}/"
    result = {prefix + k: v for k, v in files.items()}
    # Codex CLI 0.141 looks for the compatibility manifest, not the portable one.
    compat = {k: manifest[k] for k in ("name", "version", "author", "license", "description")}
    compat["skills"] = "./skills/"
    result[prefix + ".codex-plugin/plugin.json"] = encode(compat)
    result[".agents/plugins/marketplace.json"] = encode({
        "name": "yumedusk-beta",
        "plugins": [{
            "name": name,
            "source": {"source": "local", "path": "./" + prefix.rstrip("/")},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Developer Tools",
        }],
    })
    result["START.md"] = (BASE / "checks/START.md").read_bytes()
    strip, seams = model("static")
    broken = copy.deepcopy(strip)
    for field in ("origin", "from", "to"):
        broken["elements"][-1][field][0] += 0.25
    result["samples/strip.bbmodel"] = encode(strip)
    result["samples/gap.bbmodel"] = encode(broken)
    result["samples/seams.json"] = encode(seams)
    loops, edges = model("smooth")
    second_loop(loops)
    result["samples/loops.bbmodel"] = encode(loops)
    result["samples/loops-seams.json"] = encode(edges)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print("ZIP SHA-256:", preview(args.out, bundle()))
