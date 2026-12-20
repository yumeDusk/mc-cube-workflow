import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


BASE = Path(__file__).resolve().parents[1]
LOCK = BASE / "checks/reviewed.json"
ROOT_FILES = {"LICENSE", "README.md", "THIRD_PARTY_NOTICES.md", "third_party.json", "plugin.json"}
LICENSE_LOCK = "b87e90ccd168f34cfc17f35bd7b468d75c00654e25cf2f9321aea47da6bb697f"
VENDOR_LOCK = "dda165b38a4f93dc44eaf5049afa468091825c0943e37c9f7a01ea1943d1c89d"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def inspect(folder, lock):
    if folder.resolve() != folder:
        raise ValueError("Indirect package root")
    data = {}
    paths = [folder / name for name in ROOT_FILES]
    for name in ("LICENSES", "skills"):
        root = folder / name
        if root.is_symlink() or root.resolve() != root or not root.is_dir():
            raise ValueError("Invalid directory: " + name)
        paths.extend(root.rglob("*"))
    for item in sorted(paths):
        relative = item.relative_to(folder).as_posix()
        if item.is_symlink() or item.resolve() != item:
            raise ValueError("Indirect file: " + relative)
        if item.is_dir():
            continue
        if relative not in lock or not item.is_file():
            raise ValueError("Unreviewed file: " + relative)
        raw = item.read_bytes()
        if digest(raw) != lock[relative]:
            raise ValueError("File changed: " + relative)
        data[relative] = raw
    if data.keys() != lock.keys():
        raise ValueError("Missing: " + str(sorted(lock.keys() - data.keys())))
    if digest(data["LICENSE"]) != LICENSE_LOCK:
        raise ValueError("Incorrect project license")
    if digest(data["third_party.json"]) != VENDOR_LOCK:
        raise ValueError("Unreviewed third-party snapshot")
    notice = data["THIRD_PARTY_NOTICES.md"].decode("utf-8")
    for item in json.loads(data["third_party.json"]):
        if item["notice"] not in notice or item["license_file"] not in notice:
            raise ValueError("Missing credit: " + item["upstream"])
        if digest(data[item["license_file"]]) != item["license_sha256"]:
            raise ValueError("Missing or wrong license")
        for f in item["files"]:
            if digest(data[f["path"]]) != f["sha256"]:
                raise ValueError("Incorrect upstream payload: " + f["path"])
    return data


def preview(dest, data):
    with ZipFile(dest, mode="x") as archive:
        for name, raw in data.items():
            archive.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
    with ZipFile(dest) as archive:
        if archive.namelist() != list(data) or any(archive.read(k) != v for k, v in data.items()):
            raise ValueError("ZIP readback mismatch")
    return digest(dest.read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify or build a local plugin archive.")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    files = inspect(BASE, json.loads(LOCK.read_bytes()))
    print("Plugin:", len(files), "files verified")
    if args.out:
        print("ZIP SHA-256:", preview(args.out, files))
