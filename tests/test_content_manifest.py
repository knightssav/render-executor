#!/usr/bin/env python3
"""Content-manifest scope test: the published manifest must verify over
its declared scope, fail loud on drift in a covered file, fail loud on
an unlisted covered file, and stay green when a declared generated
artifact changes (the PR #2993 defect was a manifest whose declared
scope and bindings disagreed, so it failed its own default verify).

Works on a scratch copy of the tool tree (bindings/assets excluded —
they are outside the manifest's scope by design).

Run: python3 tests/test_content_manifest.py
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
BUILDER = TOOL / "build/amended-gate-v3/runtime-bundle/build_content_addressed_manifest.py"


def copy_tool(dst: Path) -> Path:
    def ignore(dirpath, names):
        rel = Path(dirpath).relative_to(TOOL).as_posix() if Path(dirpath) != TOOL else ""
        drop = set()
        for n in names:
            p = f"{rel}/{n}".strip("/")
            if p in ("build/assets/vc3d-appdir", "build/downloads", "runs",
                     "build/amended-gate-v3/runtime-bundle/RUNTIME_DEPENDENCY_MANIFEST_V3.json",
                     "build/amended-gate-v3/runtime-bundle/BUNDLE_MANIFEST_V3.json",
                     "build/amended-gate-v3/EXECUTOR_RECEIPT_CONTRACT_V2_AMENDED_V3.json",
                     "build/amended-gate-v3/validate_postrender_bound.py",
                     "build/amended-gate-v3/BINDINGS-RECEIPT.json",
                     "build/setup-receipt.json", "__pycache__"):
                drop.add(n)
        return drop
    shutil.copytree(TOOL, dst, ignore=ignore)
    return dst


class ContentManifest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tree = copy_tool(Path(self._tmp.name) / "tool")
        self.builder = self.tree / "build/amended-gate-v3/runtime-bundle/build_content_addressed_manifest.py"

    def run_builder(self, mode: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.builder), mode],
                              capture_output=True, text=True, timeout=120)

    def test_build_verify_drift_unlisted_and_generated(self):
        r = self.run_builder("build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.run_builder("verify")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS_CONTENT_MANIFEST", r.stdout)

        # drift in a covered file -> loud failure naming the file
        target = self.tree / "pixel_instruments.py"
        target.write_bytes(target.read_bytes() + b"\n# drift\n")
        r = self.run_builder("verify")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("CONTENT_MANIFEST_DRIFT", r.stdout)
        self.assertIn("pixel_instruments.py", r.stdout)

        # restore, then an unlisted covered file -> loud failure
        r = self.run_builder("build")
        self.assertEqual(r.returncode, 0)
        (self.tree / "unlisted.txt").write_text("surprise\n")
        r = self.run_builder("verify")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unlisted.txt", r.stdout)
        (self.tree / "unlisted.txt").unlink()

        # a declared generated artifact may change freely
        gen = self.tree / "build/amended-gate-v3/validate_postrender_bound.py"
        gen.write_text("# locally issued bound validator\n")
        r = self.run_builder("verify")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
