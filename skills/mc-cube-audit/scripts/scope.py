import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from geometry import geometry, read_json, require


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def inspect(base, edited, allow):
    result = dict(ok=False, errors=[], changed=[], other_changes=[], allowed=allow)
    try:
        old = read_json(base, result, "baseline")
        new = read_json(edited, result, "candidate")
        geometry(old, {}, None)
        geometry(new, {}, None)
        a = {obj["uuid"]: obj for obj in old["elements"]}
        b = {obj["uuid"]: obj for obj in new["elements"]}
        require(set(allow) <= a.keys(), "Unknown allowed cube")
        require(len(set(allow)) == len(allow), "Repeated allowed cube")
        metadata = (old.keys() | new.keys()) - {"elements"}
        result["other_changes"] = sorted(key for key in metadata if key not in old or key not in new
                                         or canonical(old[key]) != canonical(new[key]))
        if list(a) != list(b):
            result["other_changes"].append("element_ids_or_order")
        result["changed"] = sorted(key for key in a.keys() & b.keys() if canonical(a[key]) != canonical(b[key]))
        result["outside_scope"] = sorted(set(result["changed"]) - set(allow))
        require(not result["outside_scope"] and not result["other_changes"], "Change outside approved cubes")
        result["ok"] = True
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        result["errors"].append(str(exc))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare static edits with frozen IDs, hierarchy and atlases.")
    parser.add_argument("base", type=Path)
    parser.add_argument("edited", type=Path)
    parser.add_argument("--allow", action="append", default=[], metavar="CUBE_UUID")
    report = inspect(**vars(parser.parse_args()))
    print(json.dumps(report))
    sys.exit(0 if report["ok"] else 1)
