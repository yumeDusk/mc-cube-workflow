import argparse
import ast
import hashlib
import json
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
GUIDE = "skills/mc-cube-guide"
PROJECTS = {
    "forge": ("quasar2333/forge3d", "6f407be4fc87287c21b1034d2d0f4a794daab45e",
              "37afc581b7f0f363957c19bf7f9b85a53b048fb9ed52d563fd9ee3771565d5ed",
              {"forge3d/scripts/forge3d/refs.py": f"{GUIDE}/scripts/forge_sections.py"}),
    "blender": ("EL4CTEO/blender-skills", "164b01d081a3a45920402b527c0dddb4b02a3b14",
                "d81d0037e3a29a01ccfefaae420d5ba73e905cabf3995700e9075c7205c06cc5",
                {f"skills/blender-asset-qa/scripts/{f}": f"{GUIDE}/scripts/blender_qa/{f}"
                 for f in ["qa_check.py", "_bpyx.py"]}),
    "art": ("arjun988/blender-skills", "7b6c2b12b00c9774d4e504f785db32ce9761f250",
            "693a17a74eacc8ad849d248356fba7fab357b0bef5c94f783029033ab2d950d7",
            {".claude/skills/anime-style/references/anime-proportion.md":
             f"{GUIDE}/references/anime-proportion.md"}),
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def excerpt(source):
    text = source.decode("utf-8")
    parts = ["import cv2\nimport numpy as np"]
    functions = ("_runs", "row_runs", "palette_of")
    tree = ast.parse(text)
    for name in functions:
        node, = (item for item in tree.body if isinstance(item, ast.FunctionDef) and item.name == name)
        parts.append(ast.get_source_segment(text, node))
    return ("\n\n\n".join(parts) + "\n").encode("utf-8")


def snapshot(refs):
    files = {}
    projects = []
    for name, (repo, version, license_sha, paths) in PROJECTS.items():
        def show(path):
            return subprocess.check_output(["git", "--git-dir", str(refs / (name + ".git")),
                                            "show", version + ":" + path])

        license_text = show("LICENSE")
        if digest(license_text) != license_sha:
            raise ValueError("Unreviewed license: " + name)
        license_file = f"LICENSES/{name}-MIT.txt"
        files[license_file] = license_text
        project = dict(upstream="https://github.com/" + repo, revision=version, license="MIT",
                       notice=license_text.decode("utf-8").splitlines()[2], license_file=license_file,
                       license_sha256=license_sha, files=[])
        for path, packaged in paths.items():
            source = show(path)
            files[packaged] = excerpt(source) if name == "forge" else source
            change = "Only _runs, row_runs, palette_of; imports restricted to cv2 and numpy." if name == "forge" else "None"
            project["files"].append(dict(source=path, source_sha256=digest(source), path=packaged,
                                         sha256=digest(files[packaged]), modification=change))
        projects.append(project)
    files["third_party.json"] = (json.dumps(projects, indent=2) + "\n").encode("utf-8")
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refs", type=Path, required=True)
    parser.add_argument("--import-missing", action="store_true")
    args = parser.parse_args()
    records = snapshot(args.refs)
    for name, data in records.items():
        dest = BASE / name
        if dest.is_symlink() or dest.resolve() != dest:
            raise ValueError("Indirect destination: " + name)
        if args.import_missing and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(data)
        if dest.read_bytes() != data:
            raise ValueError("Mismatch: " + name)
    print("Verified", len(records), "items;", digest(records["third_party.json"]))
