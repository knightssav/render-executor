#!/usr/bin/env python3
"""Unit tests for the 2026-12-29 linked-tool executor repairs (LT-3/LT-4).

LT-3 refuse-before-launch receipt gate (villa-review[bot], 2026-12-20: an
interrupted prefetch left the receipt absent/partial; `render` created
runtime and log files and then raised an uncaught exception with no
refusal record):
  * absent receipt      -> named refusal PREFETCH_RECEIPT_ABSENT, journaled
  * partial receipt     -> named refusal PREFETCH_RECEIPT_INCOMPLETE, journaled
  * invalid receipt     -> named refusal PREFETCH_RECEIPT_INVALID, journaled
  * valid receipt       -> returned; no refusal journaled
  * every refusal is written to the refusal journal BEFORE the raise
    (write-ahead), and the journal survives across attempts (recovery
    record preserved).

LT-4 attempt-scoped resource samples (the shipped assembly took the
first precreate sample in the journal regardless of attempt, so a
restart re-used an earlier attempt's failed sample):
  * assembly returns the CURRENT attempt's precreate sample;
  * assembly with no open attempt fails loud (RESOURCE_ATTEMPT_NOT_OPEN);
  * assembly with a missing/duplicated current-attempt sample fails loud.

Run: python3 -m pytest test_receipt_gate.py   (or: python3 test_receipt_gate.py)
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("executor_receipt_gate", HERE / "executor_v2_amended.py")
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)

CONTRACT = {"schema": "fixture"}


def valid_receipt() -> dict:
    return {"schema": "savage-pherc1203-prefetch-receipt/v1", "completed": True,
            "source_tree_sha256": "0" * 64, "source_chunk_count": 485,
            "source_chunk_bytes": 1017118720, "objects": [], "metadata": []}


class ReceiptGate(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.state = Path(self._tmp.name) / "state"
        ex.STATE_ROOT = self.state
        self.run_root = Path(self._tmp.name) / "run"
        self.run_root.mkdir(parents=True)
        self.receipt_path = self.run_root / "prefetch_receipt.json"
        self.lay = {"prefetch_receipt": self.receipt_path}

    def journal_rows(self) -> list[dict]:
        p = ex.state_dir(CONTRACT) / "refusal_journal.jsonl"
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]

    def test_absent_receipt_refuses_with_journal(self):
        with self.assertRaises(ex.Fail) as cm:
            ex.load_prefetch_receipt(CONTRACT, self.lay)
        self.assertEqual(cm.exception.code, "PREFETCH_RECEIPT_ABSENT")
        rows = self.journal_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["code"], "PREFETCH_RECEIPT_ABSENT")
        self.assertEqual(rows[0]["decision"], "REFUSED_BEFORE_LAUNCH")
        self.assertIn("recovery", rows[0])

    def test_partial_receipt_refuses_as_incomplete(self):
        self.receipt_path.write_text('{"schema": "savage-pherc1203-prefetch-receipt/v1", "completed": tr')
        with self.assertRaises(ex.Fail):
            ex.load_prefetch_receipt(CONTRACT, self.lay)
        self.assertEqual(self.journal_rows()[-1]["code"], "PREFETCH_RECEIPT_INCOMPLETE")

    def test_invalid_receipt_refuses_as_invalid(self):
        bad = valid_receipt(); bad["completed"] = False
        self.receipt_path.write_text(json.dumps(bad))
        with self.assertRaises(ex.Fail):
            ex.load_prefetch_receipt(CONTRACT, self.lay)
        self.assertEqual(self.journal_rows()[-1]["code"], "PREFETCH_RECEIPT_INVALID")

    def test_valid_receipt_passes_and_journals_nothing(self):
        self.receipt_path.write_text(json.dumps(valid_receipt()))
        got = ex.load_prefetch_receipt(CONTRACT, self.lay)
        self.assertEqual(got["source_chunk_count"], 485)
        self.assertEqual(self.journal_rows(), [])

    def test_refusals_accumulate_across_attempts(self):
        # recovery record: a second refusal must not erase the first
        with self.assertRaises(ex.Fail):
            ex.load_prefetch_receipt(CONTRACT, self.lay)
        self.receipt_path.write_text("{partial")
        with self.assertRaises(ex.Fail):
            ex.load_prefetch_receipt(CONTRACT, self.lay)
        codes = [r["code"] for r in self.journal_rows()]
        self.assertEqual(codes, ["PREFETCH_RECEIPT_ABSENT", "PREFETCH_RECEIPT_INCOMPLETE"])


class AttemptScoping(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        ex.STATE_ROOT = Path(self._tmp.name) / "state"

    def _sample(self, passed: bool) -> dict:
        return {"phase": "precreate", "passed": passed, "returncode": 0,
                "checks": {"memory_ok": passed}, "sampled_utc": "t"}

    def test_assembly_uses_current_attempt_only(self):
        a1 = ex.open_attempt(CONTRACT)
        ex.journal(CONTRACT, "resource_samples.jsonl", self._sample(False))  # attempt 1: FAILED sample
        a2 = ex.open_attempt(CONTRACT)
        ex.journal(CONTRACT, "resource_samples.jsonl", self._sample(True))   # attempt 2: healthy sample
        pre = {"phase": "pre_sample", "passed": True}
        post = {"phase": "post_sample", "passed": True}
        samples = ex.assemble_resource_samples(CONTRACT, pre, post)
        self.assertEqual(len(samples), 3)
        self.assertTrue(samples[0]["passed"], "assembly must select the current attempt's sample")
        self.assertEqual(samples[0]["attempt_id"], a2)
        self.assertNotEqual(a1, a2)

    def test_assembly_without_attempt_fails_loud(self):
        with self.assertRaises(ex.Fail) as cm:
            ex.assemble_resource_samples(CONTRACT, {"phase": "pre_sample"}, {"phase": "post_sample"})
        self.assertEqual(cm.exception.code, "RESOURCE_ATTEMPT_NOT_OPEN")

    def test_assembly_without_current_sample_fails_loud(self):
        ex.open_attempt(CONTRACT)  # attempt opened, but preflight sample never journaled
        with self.assertRaises(ex.Fail) as cm:
            ex.assemble_resource_samples(CONTRACT, {"phase": "pre_sample"}, {"phase": "post_sample"})
        self.assertEqual(cm.exception.code, "RESOURCE_PRECREATE_SAMPLE_FOR_ATTEMPT")


if __name__ == "__main__":
    unittest.main(verbosity=2)
