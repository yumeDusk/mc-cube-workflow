import hashlib
import json
import re
import sys
from pathlib import Path


def read_image(path):
    if not path.is_file():
        raise ValueError(f"Missing image: {path}")
    data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        suffix = ".png"
    elif data.startswith(b"\xff\xd8\xff"):
        suffix = ".jpg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        suffix = ".webp"
    else:
        raise ValueError(f"Expected a PNG, JPEG or WebP image: {path}")
    return data, suffix, hashlib.sha256(data).hexdigest()


def create(path, data):
    with path.open("xb") as output:
        output.write(data)


def save_image(base, receipt, binding, image):
    data, suffix, digest = image
    create(base.with_suffix(suffix), data)
    create(receipt, f"{binding}\n{digest}{suffix}".encode("ascii"))


def verify_image(base, receipt, binding):
    record = receipt.read_text(encoding="ascii")
    match = re.fullmatch(re.escape(binding) + r"\n([a-f0-9]{64})(\.(?:png|jpg|webp))", record)
    if not match:
        raise ValueError(f"Invalid or stale record: {receipt}")
    digest, suffix = match.groups()
    path = base.with_suffix(suffix)
    _, actual_suffix, actual_digest = read_image(path)
    if path.is_symlink() or suffix != actual_suffix or digest != actual_digest:
        raise ValueError(f"Image changed: {path}")
    return str(path), digest


def latest(root):
    if root.is_symlink():
        raise ValueError(f"Expected a local directory: {root}")
    if not root.exists():
        return 0
    versions = (re.fullmatch(r"v([0-9]+)(?:\.sha256)?", p.name) for p in root.iterdir())
    return max((int(m[1]) for m in versions if m), default=0)


def run(project, action, argument):
    root = Path(project).resolve() / ".mc-character-plan"
    version = latest(root) + (action == "submit")
    folder = root / f"v{version:04d}"
    receipt = folder.with_suffix(".sha256")
    sheet = folder / "sheet"
    approval = folder / "approval.txt"
    details = folder / "details"
    details_receipt = details.with_suffix(".sha256")
    result = dict(version=version, sheet=None, sha256=None, approved=False,
                  details=None, details_sha256=None, can_model=False, state="needs_submission")
    if action == "submit":
        image = read_image(Path(argument))
        folder.mkdir(parents=True)
        save_image(sheet, receipt, folder.name, image)
    if not version:
        if action not in ("status", "check"):
            raise ValueError("Submit a sheet first")
        return result
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Missing or invalid version directory: {folder}")

    result["sheet"], digest = verify_image(sheet, receipt, folder.name)
    result.update(sha256=digest, state="pending_approval")
    binding = f"{folder.name}:{digest}"
    if action == "approve":
        if argument.lower() != digest:
            raise ValueError("Approval requires the full SHA-256 of the current sheet")
        create(approval, binding.encode("ascii"))
    if not approval.exists():
        if action == "details":
            raise ValueError("Explicit approval required before details")
        return result
    if approval.is_symlink() or approval.read_text(encoding="ascii") != binding:
        raise ValueError("Invalid or stale approval")

    result.update(approved=True, state="needs_details")
    if action == "details":
        if any(folder.glob("details.*")):
            raise ValueError("Details already exist; submit a new version")
        image = read_image(Path(argument))
        if image[2] == digest:
            raise ValueError("The detail image must differ from the sheet")
        save_image(details, details_receipt, binding, image)
    if details_receipt.exists():
        result["details"], result["details_sha256"] = verify_image(details, details_receipt, binding)
        result.update(can_model=True, state="ready")
    return result


def main(args):
    try:
        match args:
            case [project, ("status" | "check") as action]:
                argument = None
            case [project, ("submit" | "approve" | "details") as action, argument]:
                pass
            case _:
                raise ValueError("Usage: record.py PROJECT {submit IMAGE|status|approve SHA256|details IMAGE|check}")
        result = run(project, action, argument)
        print(json.dumps(result))
        return int(action == "check" and not result["can_model"])
    except (OSError, ValueError) as error:
        print(json.dumps(dict(state="error", can_model=False, error=str(error))))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
