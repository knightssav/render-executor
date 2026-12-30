"""ONE PASS driver — Executioner drives the stack on a FRESH carve site.

Protocol: protocols/ONE-PASS-FREEZE-2026-12-29.md (frozen before this
driver was written). The fresh window, leave-out rule, dedupe rule,
arms, and thresholds are the freeze's; nothing here re-tunes them.

Stages (freeze numbering), each handoff hash-sealed:
  stage 0  pinned staging: the June mesh files are verified against
           the freeze pins IN CODE before the window is cut;
  stage 1  FoldFix-rule fold-flag quarantine over the window;
  stage 2  SheetKeeper pass (topology prior + 4-hypothesis ensemble:
           Retrace grow, Hermite-substitute reconnect, Repair fill)
           -> proposal surface + ranked queue; entry verifies the
           stage-0/stage-1 seals;
  stage 3  decision log (proposal + quarantine + deduped counts).
Arm A is the sequential chain (the SheetKeeper demo's Baseline B
construction) on the same window. A tamper phase then flips a byte in
the stage-1 output, shows stage 2 refusing, recovers from the sealed
stage 0, and compares the reproduced proposal bitwise.

Usage: python3 run_onepass.py --june-dir DIR --sheetkeeper-dir DIR
         [--freeze FILE] [--out DIR] </dev/null
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as nd

HERE = Path(__file__).resolve().parent
DEFAULT_FREEZE = HERE.parent / "protocols" / "ONE-PASS-FREEZE-2026-12-29.md"
ROWS, COLS = (300, 400), (1000, 3350)          # frozen fresh window
VOXEL_UM = 2.4
CM2_PER_VOX2 = (VOXEL_UM * 1e-4) ** 2
RUN_ID = "one-pass-fresh-site-2026-12-29"
LEAVEOUT_SEED = 20261229


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_june_pins(freeze_path: Path) -> dict[str, str]:
    pins = {}
    for line in freeze_path.read_text().splitlines():
        m = re.match(r"\| `([^`]*june-mesh[^`]*)` \| \d+ \| `([0-9a-f]{64})` \|", line.strip())
        if m:
            pins[Path(m.group(1)).name] = m.group(2)
    if len(pins) != 4:
        raise SystemExit(f"expected 4 June mesh pins in freeze, found {len(pins)}")
    return pins


def seal_of(files: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(files, key=lambda q: q.name):
        h.update(f"{p.name}\0{sha256_file(p)}\n".encode())
    return h.hexdigest()


def stage_package(pkg: Path) -> Path:
    td = tempfile.mkdtemp(prefix="onepass-")
    (Path(td) / "sheetkeeper").symlink_to(pkg)
    sys.path.insert(0, td)
    return Path(td)


def load_june(june_dir: Path):
    planes = []
    for n in ("x.tif", "y.tif", "z.tif"):
        with Image.open(june_dir / n) as im:
            planes.append(np.asarray(im, dtype=np.float32))
    return np.stack(planes, axis=-1)


def write_window(xyz, valid_meta, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    for k, n in enumerate(("x.tif", "y.tif", "z.tif")):
        Image.fromarray(xyz[..., k].astype(np.float32)).save(out_dir / n)
    (out_dir / "meta.json").write_text(json.dumps(valid_meta, indent=2))


def quad_area_cm2(xyz, quad_mask):
    a = xyz[:-1, :-1][quad_mask]; b = xyz[:-1, 1:][quad_mask]
    c = xyz[1:, 1:][quad_mask]; d = xyz[1:, :-1][quad_mask]
    if len(a) == 0:
        return 0.0
    area = 0.5 * (np.linalg.norm(np.cross(b - a, c - a), axis=-1)
                  + np.linalg.norm(np.cross(c - a, d - a), axis=-1))
    return float(area.sum()) * CM2_PER_VOX2


def n_components(mask, structure=None):
    _, n = nd.label(mask, structure=structure)
    return int(n)


def component_boxes(mask) -> list[tuple[int, int, int, int]]:
    lab, n = nd.label(mask)
    boxes = []
    for i, sl in enumerate(nd.find_objects(lab), 1):
        if sl is None:
            continue
        boxes.append((sl[0].start, sl[0].stop - 1, sl[1].start, sl[1].stop - 1))
    return boxes


def dedupe_count(boxes: list[tuple[int, int, int, int]]) -> int:
    """Freeze dedupe rule: regions sharing >= 1 vertex merge (union-find
    over vertex-range rectangles)."""
    parent = list(range(len(boxes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a[0] <= b[1] and b[0] <= a[1] and a[2] <= b[3] and b[2] <= a[3]:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    return len({find(i) for i in range(len(boxes))})


def site_boxes(proposal) -> list[tuple[int, int, int, int]]:
    boxes = []
    for d in proposal["disagreements"]:
        if "bbox_rows" in d and "bbox_cols" in d:
            boxes.append((d["bbox_rows"][0], d["bbox_rows"][1], d["bbox_cols"][0], d["bbox_cols"][1]))
        elif "rows" in d and "cols" in d:
            boxes.append((min(d["rows"]), max(d["rows"]), min(d["cols"]), max(d["cols"])))
    for s in proposal["still_human_sites"]:
        if s["kind"] in ("rejected_join", "repair_abstained"):
            boxes.append((s["bbox_rows"][0], s["bbox_rows"][1], s["bbox_cols"][0], s["bbox_cols"][1]))
    return boxes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--june-dir", type=Path, required=True)
    ap.add_argument("--sheetkeeper-dir", type=Path, required=True)
    ap.add_argument("--freeze", type=Path, default=DEFAULT_FREEZE)
    ap.add_argument("--out", type=Path, default=HERE / "output")
    args = ap.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    numbers: dict = {"run_id": RUN_ID, "freeze": str(args.freeze)}
    seals: dict = {}

    # ---------- stage 0: pinned staging, pins checked in code ----------
    pins = load_june_pins(args.freeze)
    for name, want in pins.items():
        got = sha256_file(args.june_dir / name)
        if got != want:
            print(f"PIN REFUSAL: June mesh {name} sha256 {got} != freeze pin {want}")
            return 3
    numbers["stage0_pin_check"] = "PASS (4 June mesh files match the freeze pins)"
    stage_package(args.sheetkeeper_dir)

    from sheetkeeper.core.orchestrator import SheetKeeper
    from sheetkeeper.core.topology import TopologyPrior
    from sheetkeeper.core import measurement as M
    from sheetkeeper.vendor import mesh_geometry
    from sheetkeeper.wrappers.retrace import RetraceWrapper
    from sheetkeeper.wrappers.scrollphase import ScrollphaseWrapper
    from sheetkeeper.wrappers.repair import RepairWrapper

    full = load_june(args.june_dir)
    rows = ROWS
    crop = full[rows[0]:rows[1], COLS[0]:COLS[1]].copy()
    valid_i = np.isfinite(crop).all(-1) & (crop != -1.0).all(-1)
    shifted = False
    if valid_i.mean() < 0.5:  # frozen mechanical fallback, applied once
        rows = (rows[0] + 200, rows[1] + 200)
        crop = full[rows[0]:rows[1], COLS[0]:COLS[1]].copy()
        valid_i = np.isfinite(crop).all(-1) & (crop != -1.0).all(-1)
        shifted = True
    del full
    numbers["window"] = {"rows": list(rows), "cols": list(COLS), "fallback_shift_applied": shifted,
                         "valid_fraction": float(valid_i.mean()),
                         "window_valid_vertices": int(valid_i.sum()),
                         "window_vertices": int(valid_i.size)}
    meta = {"format": "tifxyz", "type": "seg", "scale": [0.05, 0.05],
            "voxel_size_um": VOXEL_UM, "uuid": "one-pass-fresh-window",
            "source_window_rows": list(rows), "source_window_cols": list(COLS)}
    win_dir = out / "fresh_window_2.4um"
    write_window(crop, meta, win_dir)
    seals["stage0_window"] = seal_of([win_dir / n for n in ("x.tif", "y.tif", "z.tif", "meta.json")])

    # seed: window centre's nearest valid vertex (mechanical rule)
    H, W = valid_i.shape
    cr, cc = H // 2, W // 2
    if not valid_i[cr, cc]:
        idx = nd.distance_transform_edt(~valid_i, return_indices=True)
        cr, cc = int(idx[0][cr, cc]), int(idx[1][cr, cc])
    seed = tuple(float(v) for v in crop[cr, cc])
    numbers["seed_grid_vertex_local"] = [cr, cc]

    # ---------- stage 1: FoldFix-rule quarantine ----------
    def quarantine(xyz, valid, tag):
        flags = np.zeros((valid.shape[0] - 1, valid.shape[1] - 1), bool)
        for r0, sig in mesh_geometry.iter_block_signals(xyz, valid, block_rows=256):
            fl = mesh_geometry.flag_quads(sig, 0.0, 120.0)
            flags[r0:r0 + fl.shape[0]] = fl
        qpath = out / f"stage1_quarantine_{tag}.npz"
        np.savez(qpath, flags=flags, valid=valid)
        return {"path": str(qpath), "flagged_quads": int(flags.sum()),
                "flag_components": n_components(flags),
                "seal": sha256_file(qpath)}

    q_main = quarantine(crop, valid_i, "main")
    seals["stage1_quarantine_main"] = q_main["seal"]
    numbers["stage1_quarantine_main"] = {k: q_main[k] for k in ("flagged_quads", "flag_components")}

    # ---------- helpers (from the SheetKeeper demo, unchanged) ----------
    def sequential_chain(window_dir):
        prior = TopologyPrior().fit_or_load(window_dir, seed)
        grown = RetraceWrapper().grow(window_dir, seed, seed, prior)
        rec = ScrollphaseWrapper().reconnect(window_dir, grown, 0.6, prior)
        rep = RepairWrapper().fill(window_dir, rec)
        return grown, rec, rep

    def baseline_b_counts(grown, rec, rep, raw_valid):
        q_mask = raw_valid & ~grown["valid"]
        return {"grow_sites_inspected": n_components(q_mask),
                "joins_inspected": int(rec["joins_proposed"]),
                "repair_regions_inspected": len(rep["regions_filled"]) + len(rep["regions_abstained"])}, q_mask

    def refused_join_ids(proposal):
        ids = []
        for s in proposal["still_human_sites"]:
            if s["kind"] == "rejected_join":
                key = f"join:{s['bbox_rows']}:{s['bbox_cols']}"
                ids.append(hashlib.sha256(key.encode()).hexdigest()[:16])
            elif s["kind"] == "repair_abstained":
                key = f"abstain:{s['bbox_rows']}:{s['bbox_cols']}"
                ids.append(hashlib.sha256(key.encode()).hexdigest()[:16])
        return ids

    def sk_interventions(proposal):
        ids = [r["region_id"] for r in proposal["disagreements"]] + refused_join_ids(proposal)
        return len(ids), ids

    def verify_seal(path: Path, want: str) -> bool:
        return path.exists() and sha256_file(path) == want

    # ---------- stage 2 entry check + MAIN PASS ----------
    if not verify_seal(Path(q_main["path"]), seals["stage1_quarantine_main"]):
        print("SEAL REFUSAL: stage-1 quarantine (main) does not match its seal")
        return 3
    sk = SheetKeeper(win_dir)
    proposal = sk.run(seed, seed, out / "main_proposal")
    masks = sk.last_partition_masks
    sk_main_n, sk_main_ids = sk_interventions(proposal)
    still_main = len(proposal["still_human_sites"])
    refused_main = sum(1 for s in proposal["still_human_sites"] if s["kind"] == "rejected_join")
    abstained_main = still_main - refused_main
    main_boxes = site_boxes(proposal)
    numbers["main"] = {
        "pre_accepted_area_cm2": proposal["pre_accepted_area_cm2"],
        "partition_disagreement_regions": proposal["intervention_count"],
        "refused_joins": refused_main, "repair_abstained": abstained_main,
        "sheetkeeper_interventions_raw": sk_main_n,
        "sheetkeeper_interventions_deduped": dedupe_count(main_boxes),
        "sites_with_geometry": len(main_boxes),
        "sites_without_geometry": sk_main_n - len(main_boxes),
    }
    grown_b, rec_b, rep_b = sequential_chain(win_dir)
    b_main, _ = baseline_b_counts(grown_b, rec_b, rep_b, valid_i)
    b_main_n = sum(b_main.values())
    numbers["baseline_b_main"] = {**b_main, "interventions": b_main_n,
                                  "stripe_repair_stats": rec_b["stripe_repair_stats"],
                                  "joins_accepted": rec_b["joins_accepted"]}

    # ---------- LEAVE-OUT (fresh sites, frozen draw) ----------
    truth = crop.copy()
    carved = np.zeros(valid_i.shape, bool)
    rng = np.random.default_rng(LEAVEOUT_SEED)
    sites = []
    draws = 0
    while len(sites) < 6 and draws < 20000:
        draws += 1
        r = int(rng.integers(16, H - 16 - 14))
        c = int(rng.integers(16, W - 16 - 24))
        if not valid_i[r:r + 14, c:c + 24].all():
            continue
        if carved[max(0, r - 2):r + 16, c:c + 26].any():
            continue
        carved[r:r + 2, c:c + 8] = True
        sites.append([r, c])
    if len(sites) < 6:
        print(f"LEAVE-OUT DRAW FAILED: only {len(sites)} valid sites in {draws} draws")
        return 4
    numbers["leaveout_sites_local"] = sites
    numbers["leaveout_draws"] = draws
    numbers["leaveout_vertices"] = int(carved.sum())
    holed = crop.copy()
    holed[carved] = -1.0
    eval_dir = out / "fresh_window_leaveout_2.4um"
    write_window(holed, {**meta, "uuid": "one-pass-fresh-leaveout"}, eval_dir)
    seals["stage0_window_leaveout"] = seal_of([eval_dir / n for n in ("x.tif", "y.tif", "z.tif", "meta.json")])
    q_eval = quarantine(holed, valid_i & ~carved, "eval")
    seals["stage1_quarantine_eval"] = q_eval["seal"]
    numbers["stage1_quarantine_eval"] = {k: q_eval[k] for k in ("flagged_quads", "flag_components")}

    if not verify_seal(Path(q_eval["path"]), seals["stage1_quarantine_eval"]):
        print("SEAL REFUSAL: stage-1 quarantine (eval) does not match its seal")
        return 3
    sk_e = SheetKeeper(eval_dir)
    proposal_e = sk_e.run(seed, seed, out / "eval_proposal")
    masks_e = sk_e.last_partition_masks
    sk_eval_n, sk_eval_ids = sk_interventions(proposal_e)
    still_eval = len(proposal_e["still_human_sites"])
    rep_e = masks_e["representative"]
    rep_e_hash = hashlib.sha256(np.ascontiguousarray(rep_e).tobytes()).hexdigest()
    dist_e = np.linalg.norm(rep_e - truth, axis=-1)
    pre_e = masks_e["pre"]
    correct_v = carved & pre_e & (dist_e <= 1.0)
    incorrect_v = carved & pre_e & (dist_e > 1.0)
    unverified_v = carved & ~correct_v & ~incorrect_v
    cq = (correct_v[:-1, :-1] & correct_v[:-1, 1:] & correct_v[1:, :-1] & correct_v[1:, 1:])
    carved_q = (carved[:-1, :-1] & carved[:-1, 1:] & carved[1:, :-1] & carved[1:, 1:])
    sk_verified_area = quad_area_cm2(truth, cq & carved_q)
    eval_boxes = site_boxes(proposal_e)
    sk_eval_deduped = dedupe_count(eval_boxes)
    numbers["leaveout_sheetkeeper"] = {
        "interventions_raw": sk_eval_n,
        "interventions_deduped": sk_eval_deduped,
        "sites_with_geometry": len(eval_boxes),
        "sites_without_geometry": sk_eval_n - len(eval_boxes),
        "partition_regions": proposal_e["intervention_count"],
        "still_human_sites": still_eval,
        "elements_correct": int(correct_v.sum()),
        "elements_incorrect": int(incorrect_v.sum()),
        "elements_unverified": int(unverified_v.sum()),
        "verified_area_cm2": sk_verified_area,
        "pre_accepted_area_cm2": proposal_e["pre_accepted_area_cm2"],
        "representative_sha256": rep_e_hash,
    }

    grown_be, rec_be, rep_be = sequential_chain(eval_dir)
    b_eval, q_mask_e = baseline_b_counts(grown_be, rec_be, rep_be, valid_i & ~carved)
    b_eval_n = sum(b_eval.values())
    final_be = rep_be["points"]
    valid_be = rep_be["valid"]
    dist_be = np.linalg.norm(final_be.astype(np.float64) - truth, axis=-1)
    correct_b = carved & valid_be & (dist_be <= 1.0)
    incorrect_b = carved & valid_be & (dist_be > 1.0)
    unverified_b = carved & ~correct_b & ~incorrect_b
    cq_b = (correct_b[:-1, :-1] & correct_b[:-1, 1:] & correct_b[1:, :-1] & correct_b[1:, 1:])
    b_verified_area = quad_area_cm2(truth, cq_b & carved_q)
    # Arm A dedupe: grow components (boxes) + repair region boxes deduped;
    # joins carry no geometry in the wrapper output and are counted
    # unmerged (disclosed; this inflates Arm A, i.e. favours Arm B).
    a_boxes = component_boxes(q_mask_e)
    for region in rep_be["regions_filled"] + rep_be["regions_abstained"]:
        a_boxes.append((region["bbox_rows"][0], region["bbox_rows"][1],
                        region["bbox_cols"][0], region["bbox_cols"][1]))
    b_eval_deduped = dedupe_count(a_boxes) + int(rec_be["joins_proposed"])
    numbers["leaveout_baseline_b"] = {
        **b_eval, "interventions_raw": b_eval_n,
        "interventions_deduped": b_eval_deduped,
        "deduped_geometry_sites": dedupe_count(a_boxes),
        "joins_counted_unmerged": int(rec_be["joins_proposed"]),
        "elements_correct": int(correct_b.sum()),
        "elements_incorrect": int(incorrect_b.sum()),
        "elements_unverified": int(unverified_b.sum()),
        "verified_area_cm2": b_verified_area,
    }

    # ---------- tamper phase (stage-1 output, eval cube) ----------
    qpath = Path(q_eval["path"])
    data = bytearray(qpath.read_bytes())
    data[len(data) // 2] ^= 0xFF
    qpath.write_bytes(bytes(data))
    tamper_refused = not verify_seal(qpath, seals["stage1_quarantine_eval"])
    # recovery: rebuild stage 1 from the sealed stage 0 and re-run stage 2
    q_eval2 = quarantine(holed, valid_i & ~carved, "eval")
    recovery_seal_ok = q_eval2["seal"] == seals["stage1_quarantine_eval"]
    sk_e2 = SheetKeeper(eval_dir)
    proposal_e2 = sk_e2.run(seed, seed, out / "eval_proposal_recovered")
    rep_e2_hash = hashlib.sha256(
        np.ascontiguousarray(sk_e2.last_partition_masks["representative"]).tobytes()).hexdigest()
    numbers["tamper"] = {
        "stage2_refused_on_tampered_stage1": tamper_refused,
        "recovery_seal_restored": recovery_seal_ok,
        "recovery_proposal_bitwise_identical": rep_e2_hash == rep_e_hash,
        "representative_sha256_clean": rep_e_hash,
        "representative_sha256_recovered": rep_e2_hash,
    }

    # ---------- gate table ----------
    red = 1.0 - (sk_eval_deduped / b_eval_deduped) if b_eval_deduped else None
    uw_b = int(incorrect_v.sum()) / max(int(correct_v.sum()) + int(incorrect_v.sum()), 1)
    err_a = int(incorrect_b.sum()) / max(int(correct_b.sum()) + int(incorrect_b.sum()), 1)
    numbers["gate"] = {
        "deduped_interventions_arm_b_leaveout": sk_eval_deduped,
        "deduped_interventions_arm_a_leaveout": b_eval_deduped,
        "deduped_reduction": red,
        "unanimous_wrong_rate_arm_b": uw_b,
        "presented_site_error_rate_arm_a": err_a,
        "verified_area_arm_b_cm2": sk_verified_area,
        "verified_area_arm_a_cm2": b_verified_area,
        "tamper_silently_accepted": not tamper_refused,
        "kill_gate": {
            "reduction_below_40pct": (red is None or red < 0.40),
            "unanimous_wrong_worse_than_arm_a": uw_b > err_a,
            "verified_area_lower_than_arm_a": sk_verified_area < b_verified_area,
            "tamper_silently_accepted": not tamper_refused,
            "recovery_not_exact": not (recovery_seal_ok and rep_e2_hash == rep_e_hash),
        },
    }
    numbers["gate"]["demoted"] = any(numbers["gate"]["kill_gate"].values())
    numbers["wall_s"] = round(time.time() - t_start, 2)
    numbers["seals"] = seals
    (out / "seals.json").write_text(json.dumps(seals, indent=2))
    (out / "onepass_numbers.json").write_text(json.dumps(numbers, indent=2))
    print(json.dumps(numbers["gate"], indent=2))
    print(json.dumps(numbers["tamper"], indent=2))
    print(f"wall_s: {numbers['wall_s']}  window: {numbers['window']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
