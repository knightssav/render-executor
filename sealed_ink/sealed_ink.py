#!/usr/bin/env python3
"""SEALED INK harness — Pinpoint automatic under the Executor seal chain.

Protocol: protocols/SEALED-INK-FREEZE-2026-12-29.md (frozen before this
harness was built; the pins below are parsed from that file at runtime —
the freeze record is the single source of truth and lives outside every
staging area).

Arms (identical scorer; only the trust layer differs):
  Arm A — Pinpoint 0.1.0 as shipped: the staged tree's own verify.py
          (SHA256SUMS checksums + counts.py recount comparison), then
          the shipped recount/score path (counts.py --write) plus the
          harness ink summary over calls.npz.
  Arm B — the same, but before scoring, every freeze-listed asset in
          the staging is verified against the FREEZE pins; any mismatch
          is a named refusal-before-ink, and `recover` re-stages from
          custody and reproduces the clean ink artifacts byte-identically.

The scorer is Pinpoint's own verification/counts.py (its tables are the
ink score artifacts) plus a disclosed harness recomputation over
calls.npz (majority-truth AP and equal-false counts; Pinpoint's
published oracle-threshold figures live in its RESULTS.md and are not
re-claimed here).

Usage:
  sealed_ink.py suite --pinpoint DIR --work DIR [--freeze FILE]
Outputs SUITE-RECEIPT.json in --work and prints the gate table.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
DEFAULT_FREEZE = HERE.parent / "protocols" / "SEALED-INK-FREEZE-2026-12-29.md"
INK_TABLES = ["scores", "paired", "budget", "regions", "sign"]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_freeze_pins(freeze_path: Path) -> dict[str, str]:
    pins = {}
    for line in freeze_path.read_text().splitlines():
        m = re.match(r"\| `([^`]+)` \| \d+ \| `([0-9a-f]{64})` \|", line.strip())
        if m:
            pins[m.group(1)] = m.group(2)
    if len(pins) < 10:
        raise SystemExit(f"freeze pin table not found or incomplete in {freeze_path}")
    return pins


def stage_tree(pinpoint: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(pinpoint, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def verify_pins(staging: Path, pins: dict[str, str]) -> list[str]:
    bad = []
    for rel, want in pins.items():
        p = staging / rel
        if not p.exists() or sha256_file(p) != want:
            bad.append(rel)
    return bad


def ink_summary(calls_path: Path) -> dict:
    """Disclosed harness recomputation over the labelled score table.

    truth: reference call count >= 17 (majority of 32) marks known ink.
    AP: average precision of each method's call counts against truth.
    equal-false: repair at threshold 17 sets the false budget F; auto is
    thresholded to the smallest threshold whose false count is <= F;
    true-call counts are compared at that budget.
    """
    z = np.load(calls_path)
    groups: dict[str, dict[str, list]] = {}
    for key in z.files:
        case, method = key.split("__")
        winding = case.rsplit("-", 1)[0] if case.startswith("dev-") else case.split("-")[0]
        groups.setdefault(winding, {}).setdefault(method, []).append(z[key].astype(np.float64).ravel())
    out: dict = {"truth_definition": "reference >= 17 of 32 calls", "windings": {}}
    tot = {"repair": [0, 0], "auto": [0, 0]}  # [true, false] at own majority threshold
    for winding, methods in sorted(groups.items()):
        truth = np.concatenate(methods["reference"]) >= 17
        entry = {}
        for method in ("repair", "auto"):
            s = np.concatenate(methods[method])
            order = np.argsort(-s, kind="mergesort")
            t_sorted = truth[order]
            tp = np.cumsum(t_sorted)
            precision = tp / (np.arange(len(s)) + 1)
            ap = float(precision[t_sorted].sum() / max(truth.sum(), 1))
            pred = s >= 17
            entry[method] = {"ap": ap,
                             "true_at_majority": int((pred & truth).sum()),
                             "false_at_majority": int((pred & ~truth).sum())}
            tot[method][0] += entry[method]["true_at_majority"]
            tot[method][1] += entry[method]["false_at_majority"]
        # equal-false: auto thresholded to repair's false budget
        s_auto = np.concatenate(methods["auto"])
        budget = entry["repair"]["false_at_majority"]
        best = None
        for t in range(0, 33):
            pred = s_auto >= t
            f = int((pred & ~truth).sum())
            if f <= budget:
                best = (t, int((pred & truth).sum()), f)
                break
        entry["auto_equal_false"] = {"threshold": best[0], "true": best[1], "false": best[2]} if best else None
        out["windings"][winding] = entry
    out["totals"] = {"repair_true": tot["repair"][0], "repair_false": tot["repair"][1],
                      "auto_true": tot["auto"][0], "auto_false": tot["auto"][1]}
    return out


def score(staging: Path, out_dir: Path) -> dict[str, str]:
    """Run Pinpoint's shipped recount (counts.py --write) + ink summary.
    Returns {artifact_name: sha256}. Raises on any failure.
    counts.py --write creates the output dir itself (exist_ok=False)."""
    proc = subprocess.run([sys.executable, "-B", "verification/counts.py", "--write", str(out_dir)],
                          cwd=staging, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError(f"counts.py failed: {proc.stderr.strip()[-300:]}")
    summary = ink_summary(staging / "evidence/reading/calls.npz")
    (out_dir / "ink-summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return {p.name: sha256_file(p) for p in sorted(out_dir.iterdir()) if p.is_file()}


def arm_a(staging: Path, out_dir: Path) -> dict:
    """Pinpoint as shipped: verify.py (checksums + recount), then score."""
    proc = subprocess.run([sys.executable, "-B", "verify.py"], cwd=staging,
                          capture_output=True, text=True, timeout=1200)
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr).strip().splitlines()
        return {"caught": True, "stage": "verify.py", "detail": tail[-1] if tail else "verify failed"}
    try:
        artifacts = score(staging, out_dir)
    except Exception as exc:
        return {"caught": True, "stage": "score", "detail": f"loud failure, no ink: {exc}"[:200]}
    return {"caught": False, "stage": "scored", "artifacts": artifacts}


def arm_b(staging: Path, out_dir: Path, pins: dict[str, str]) -> dict:
    """Sealed: freeze-pin verification gates the identical scorer."""
    bad = verify_pins(staging, pins)
    if bad:
        return {"caught": True, "stage": "seal", "refused_assets": bad}
    try:
        artifacts = score(staging, out_dir)
    except Exception as exc:
        return {"caught": True, "stage": "score", "detail": f"loud failure, no ink: {exc}"[:200]}
    return {"caught": False, "stage": "scored", "artifacts": artifacts}


# ---------------- corruption suite (frozen classes) ----------------

def flip_byte(p: Path, offset: int) -> None:
    data = bytearray(p.read_bytes())
    data[offset] ^= 0xFF
    p.write_bytes(bytes(data))


def injections(staging: Path) -> dict[str, callable]:
    w058 = staging / "evidence/support/export/w058.tifxyz"
    calls = staging / "evidence/reading/calls.npz"
    joint = staging / "evidence/reading/joint.npz"
    ranks = staging / "evidence/reading/ranks.npz"
    scores = staging / "evidence/summary/scores.csv"
    paired = staging / "evidence/summary/paired.csv"

    def shifted_recomputed():
        data = (w058 / "x.tif").read_bytes()
        shifted = data[16:] + data[:16]
        (w058 / "x.tif").write_bytes(shifted)
        new_hash = hashlib.sha256(shifted).hexdigest()
        sums = staging / "SHA256SUMS"
        lines = sums.read_text().splitlines()
        key = "evidence/support/export/w058.tifxyz/x.tif"
        lines = [f"{new_hash}  {key}" if line.endswith(key) else line for line in lines]
        sums.write_text("\n".join(lines) + "\n")

    def swap(a: Path, b: Path):
        da, db = a.read_bytes(), b.read_bytes()
        a.write_bytes(db); b.write_bytes(da)

    return {
        "byte-flip-calls": lambda: flip_byte(calls, 4096),
        "byte-flip-surface": lambda: flip_byte(w058 / "x.tif", 8192),
        "byte-flip-scores": lambda: flip_byte(scores, scores.stat().st_size // 2),
        "swap-windings": lambda: swap(joint, ranks),
        "swap-surface-axes": lambda: swap(w058 / "x.tif", w058 / "z.tif"),
        "shifted-surface-recomputed": shifted_recomputed,
        "stale-table-other-region": lambda: shutil.copyfile(joint, calls),
        "stale-scores-older": lambda: shutil.copyfile(paired, scores),
        "truncated-calls": lambda: calls.write_bytes(calls.read_bytes()[: calls.stat().st_size // 2]),
        "truncated-surface": lambda: (w058 / "z.tif").write_bytes((w058 / "z.tif").read_bytes()[: (w058 / "z.tif").stat().st_size * 3 // 4]),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["suite"])
    ap.add_argument("--pinpoint", type=Path, required=True)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--freeze", type=Path, default=DEFAULT_FREEZE)
    args = ap.parse_args()

    pins = load_freeze_pins(args.freeze)
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    receipt: dict = {"schema": "sealed-ink-suite-receipt/v1",
                     "freeze": str(args.freeze), "pin_count": len(pins), "runs": []}

    # clean runs (also the false-refusal + non-inferiority + timing legs)
    clean = {}
    for arm in ("A", "B"):
        staging = work / f"clean-{arm}"
        stage_tree(args.pinpoint, staging)
        t0 = time.time()
        res = arm_a(staging, work / f"clean-{arm}-ink") if arm == "A" else arm_b(staging, work / f"clean-{arm}-ink", pins)
        res["wall_s"] = round(time.time() - t0, 2)
        res["arm"] = arm
        clean[arm] = res
        receipt["runs"].append({"state": "clean", **res})
        shutil.rmtree(staging, ignore_errors=True)
    receipt["clean_non_inferiority"] = (
        clean["A"].get("artifacts") is not None
        and clean["A"].get("artifacts") == clean["B"].get("artifacts"))
    # a false refusal is a SEAL-stage refusal on clean data; a clean-run
    # score failure is a scorer defect and is reported separately
    receipt["false_refusals_arm_b"] = 1 if (clean["B"]["caught"] and clean["B"].get("stage") == "seal") else 0
    receipt["clean_scorer_failures"] = [a for a in ("A", "B")
                                        if clean[a]["caught"] and clean[a].get("stage") == "score"]
    clean_b_artifacts = clean["B"].get("artifacts")

    # corruption suite
    inj = injections(work / "probe")  # names only; applied per-staging below
    for name in inj:
        row = {"state": name}
        for arm in ("A", "B"):
            staging = work / f"inj-{name}-{arm}"
            stage_tree(args.pinpoint, staging)
            injections(staging)[name]()
            res = arm_a(staging, work / f"inj-{name}-{arm}-ink") if arm == "A" \
                else arm_b(staging, work / f"inj-{name}-{arm}-ink", pins)
            row[f"arm_{arm.lower()}"] = res
            # recovery (Arm B only): re-stage, verify, re-score, compare
            if arm == "B" and res["caught"]:
                rec_dir = work / f"inj-{name}-B-recovered"
                stage_tree(args.pinpoint, rec_dir)
                rec = arm_b(rec_dir, work / f"inj-{name}-B-recovered-ink", pins)
                row["recovery"] = {"caught": rec["caught"],
                                   "byte_identical_to_clean": rec.get("artifacts") == clean_b_artifacts}
                shutil.rmtree(rec_dir, ignore_errors=True)
            shutil.rmtree(staging, ignore_errors=True)
        receipt["runs"].append(row)

    a_catches = sum(1 for r in receipt["runs"] if "arm_a" in r and r["arm_a"]["caught"])
    b_catches = sum(1 for r in receipt["runs"] if "arm_b" in r and r["arm_b"]["caught"])
    n = sum(1 for r in receipt["runs"] if "arm_a" in r)
    recoveries = [r.get("recovery", {}) for r in receipt["runs"] if "arm_b" in r]
    receipt["gate"] = {
        "injections": n,
        "arm_a_caught": a_catches, "arm_b_caught": b_catches,
        "arm_a_rate": a_catches / n if n else None, "arm_b_rate": b_catches / n if n else None,
        "false_refusals_arm_b": receipt["false_refusals_arm_b"],
        "clean_non_inferiority": receipt["clean_non_inferiority"],
        "recoveries_all_exact": all(r.get("byte_identical_to_clean") for r in recoveries) if recoveries else False,
        "kill_gate": {
            "arm_b_below_95pct": (b_catches / n < 0.95) if n else True,
            "any_false_refusal": bool(receipt["false_refusals_arm_b"]),
            "recovery_not_exact": not (all(r.get("byte_identical_to_clean") for r in recoveries) if recoveries else False),
            "arm_a_already_90pct": (a_catches / n >= 0.90) if n else False,
        },
    }
    receipt["gate"]["demoted"] = any(receipt["gate"]["kill_gate"].values())
    (work / "SUITE-RECEIPT.json").write_text(json.dumps(receipt, indent=2) + "\n")
    g = receipt["gate"]
    print(f"injections: {n}  Arm A caught {a_catches} ({g['arm_a_rate']:.0%})  "
          f"Arm B caught {b_catches} ({g['arm_b_rate']:.0%})")
    print(f"false refusals (Arm B, clean): {g['false_refusals_arm_b']}  "
          f"non-inferiority: {g['clean_non_inferiority']}  recoveries exact: {g['recoveries_all_exact']}")
    print(f"kill gate: {json.dumps(g['kill_gate'])}  DEMOTED: {g['demoted']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
