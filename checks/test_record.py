import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "skills/mc-character-plan/scripts/record.py"


def png(gray):
    def chunk(tag, payload):
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes([0, gray]))) + chunk(b"IEND", b""))


class RecordTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.project = root / "\u89d2\u8272 demo"
        self.sheet = root / "\u4e09\u89c6 \u56fe.png"
        self.details = root / "detail image.png"
        self.sheet.write_bytes(png(0))
        self.details.write_bytes(png(255))
        self.digest = hashlib.sha256(png(0)).hexdigest()

    def cli(self, *args, code=0):
        command = [sys.executable, "-ISB", SCRIPT, self.project, *args]
        proc = subprocess.run(command, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, code, (proc.stdout, proc.stderr))
        result = json.loads(proc.stdout)
        if code:
            self.assertIs(result["can_model"], False)
        return result

    def ready(self):
        self.cli("submit", self.sheet)
        self.cli("approve", self.digest)
        return self.cli("details", self.details)

    def test_explicit_approval_and_details(self):
        self.assertEqual(self.cli("status")["state"], "needs_submission")
        self.cli("check", code=1)
        self.assertFalse(self.project.exists())
        self.cli("approve", self.digest, code=2)
        first = self.cli("submit", self.sheet)
        self.assertEqual(first["sha256"], self.digest)
        self.assertEqual(first["version"], 1)
        self.assertFalse(first["approved"])
        self.assertEqual(first, self.cli("check", code=1))
        self.cli("details", self.details, code=2)
        self.cli("approve", code=2)
        self.cli("approve", self.digest[:12], code=2)
        self.cli("approve", "f" * 64, code=2)
        self.assertEqual(first, self.cli("status"))
        approved = self.cli("approve", self.digest)
        self.assertTrue(approved["approved"])
        self.assertEqual(approved, self.cli("check", code=1))
        self.cli("details", self.sheet, code=2)
        ready = self.cli("details", self.details)
        self.assertTrue(ready["can_model"])
        self.assertEqual(ready["details_sha256"], hashlib.sha256(png(255)).hexdigest())
        self.sheet.unlink()
        self.details.write_bytes(png(100))
        self.assertEqual(ready, self.cli("check"))
        self.cli("details", self.details, code=2)
        self.assertEqual(ready, self.cli("status"))

    def test_resubmission_invalidates_even_identical_bytes(self):
        first = self.ready()
        second = self.cli("submit", self.sheet)
        self.assertEqual(second["version"], 2)
        self.assertFalse(second["approved"])
        self.assertEqual(second, self.cli("check", code=1))
        self.assertEqual(Path(first["sheet"]).read_bytes(), png(0))
        self.assertEqual(Path(first["details"]).read_bytes(), png(255))
        old = Path(first["sheet"]).with_name("approval.txt")
        Path(second["sheet"]).with_name("approval.txt").write_bytes(old.read_bytes())
        self.cli("check", code=2)
        third = self.cli("submit", self.details)
        self.cli("approve", self.digest, code=2)
        self.assertEqual(third, self.cli("status"))

    def test_missing_or_changed_snapshots_fail_closed(self):
        first = self.cli("submit", self.sheet)
        Path(first["sheet"]).write_bytes(png(5))
        self.cli("approve", self.digest, code=2)
        for field in ("sheet", "details"):
            ready = self.ready()
            path = Path(ready[field])
            path.write_bytes(png(77))
            self.cli("check", code=2)
            path.unlink()
            self.cli("check", code=2)

    def test_no_fallback_to_old_version(self):
        self.ready()
        second = self.cli("submit", self.details)
        Path(second["sheet"]).parent.rename(self.project / "moved")
        self.cli("check", code=2)

    def test_invalid_inputs_do_not_create_assets(self):
        self.cli("submit", self.sheet.with_name("missing.png"), code=2)
        self.sheet.write_bytes(b"not a picture")
        self.cli("submit", self.sheet, code=2)
        self.assertFalse(self.project.exists())


if __name__ == "__main__":
    unittest.main()
