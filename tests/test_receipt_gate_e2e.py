#!/usr/bin/env python3
"""End-to-end refuse-before-launch test at the executor CLI (LT-3).

Runs against a SET-UP checkout (setup.py has issued local bindings).
The shipped defect (villa-review[bot], 2026-12-20): with the prefetch
receipt absent or partial, `render` created runtime and log files in
the run root and then raised an uncaught exception, leaving no refusal
record. This test drives the real CLI:

  1. empty run root, no receipt -> render refuses with
     PREFETCH_RECEIPT_ABSENT in the refusal journal and creates NO
     files in the run root;
  2. partial (truncated) receipt -> PREFETCH_RECEIPT_INCOMPLETE,
     still no files created by render;
  3. recovery: a schema-valid receipt lets render PAST the receipt
     gate into real work (the runtime validator's preflight report
     appears in the run root; the run then fails later, at the source
     gate, because the fixture receipt's source hash is a dummy) —
     and both earlier refusals remain in the journal.

Safety: refuses to run if the run root already exists (never touches a
real run); uses a unique V3_RUN_TAG for state; cleans up after itself.

Run: python3 tests/test_receipt_gate_e2e.py
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
GATE = TOOL / "build/amended-gate-v3"
EXECUTOR = GATE / "executor_v2_amended.py"
CONTRACT = GATE / "EXECUTOR_RECEIPT_CONTRACT_V2_AMENDED_V3.json"
RUN_ROOT = TOOL / "runs/pherc1203_v5_authorized_run"
TAG = f"e2e-receipt-gate-{os.getpid()}"
STATE_DIR = TOOL / "runs/state" / TAG


def run_render() -> subprocess.CompletedProcess:
    env = dict(os.environ, V3_RUN_TAG=TAG)
    return subprocess.run([sys.executable, str(EXECUTOR), "render"],
                          capture_output=True, text=True, env=env, timeout=300)


def journal_codes() -> list[str]:
    p = STATE_DIR / "refusal_journal.jsonl"
    if not p.exists():
        return []
    return [json.loads(line)["code"] for line in p.read_text().splitlines() if line.strip()]


@unittest.skipUnless(CONTRACT.exists(), "local bindings not issued; run setup.py first")
class ReceiptGateE2E(unittest.TestCase):
    def setUp(self):
        if RUN_ROOT.exists():
            self.skipTest(f"run root already exists ({RUN_ROOT}); refusing to touch a real run")
        RUN_ROOT.mkdir(parents=True)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        shutil.rmtree(RUN_ROOT, ignore_errors=True)
        shutil.rmtree(STATE_DIR, ignore_errors=True)

    def test_absent_partial_then_recovery(self):
        # 1) absent receipt
        r1 = run_render()
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("PREFETCH_RECEIPT_ABSENT", r1.stderr)
        self.assertEqual(journal_codes(), ["PREFETCH_RECEIPT_ABSENT"])
        self.assertEqual(list(RUN_ROOT.iterdir()), [],
                         "render must create NO files in the run root when it refuses at the receipt gate")

        # 2) partial receipt (interrupted prefetch)
        (RUN_ROOT / "prefetch_receipt.json").write_text('{"schema": "savage-pherc1203-prefetch-receipt/v1", "completed": tr')
        r2 = run_render()
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("PREFETCH_RECEIPT_INCOMPLETE", r2.stderr)
        self.assertEqual(journal_codes(), ["PREFETCH_RECEIPT_ABSENT", "PREFETCH_RECEIPT_INCOMPLETE"])
        self.assertEqual([p.name for p in RUN_ROOT.iterdir()], ["prefetch_receipt.json"],
                         "render must create no files beyond the receipt it was handed")

        # 3) recovery: schema-valid receipt passes the gate into real work
        receipt = {"schema": "savage-pherc1203-prefetch-receipt/v1", "completed": True,
                   "source_tree_sha256": "0" * 64, "source_chunk_count": 485,
                   "source_chunk_bytes": 1017118720, "objects": [], "metadata": []}
        (RUN_ROOT / "prefetch_receipt.json").write_text(json.dumps(receipt))
        r3 = run_render()
        self.assertNotEqual(r3.returncode, 0)  # dummy source hash must fail later, loudly
        self.assertNotIn("PREFETCH_RECEIPT_", r3.stderr)
        self.assertTrue((RUN_ROOT / "runtime_preflight.json").exists(),
                        "passing the receipt gate must reach the runtime validator (its report is the proof)")
        self.assertEqual(journal_codes()[:2], ["PREFETCH_RECEIPT_ABSENT", "PREFETCH_RECEIPT_INCOMPLETE"],
                         "the refusal record must be preserved across the recovery")


if __name__ == "__main__":
    unittest.main(verbosity=2)
