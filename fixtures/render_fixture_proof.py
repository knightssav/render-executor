#!/usr/bin/env python3
"""Fixture render proof for the render-executor tool (fresh-checkout leg).

SYNTHETIC fixture data only. Builds a tiny seeded OME-Zarr volume + a
tiny synthetic tifxyz mesh, runs the staged VC3D AppDir's
vc_render_tifxyz TWICE through the same bwrap sandbox construction the
executor uses, and compares the two output stores byte-for-byte
(executor tree-hash algorithm). Also runs the tool's own runtime
dependency validator against the locally issued manifest and records
its decision verbatim.

Adapted from the PR #2993 package's determinism_renderer_proof.py to
the linked tool's layout: paths resolve from this file, the network
guard is the shipped pinned guard, and the validator leg exercises the
tool's issued bindings (the original leg invoked the legacy
authoring-host bundle, which is the defect this tool repairs).

Requires the staged AppDir (run setup.py first) and a Python with
numpy/zarr/tifffile for fixture construction.

Outputs: FIXTURE-PROOF-RECEIPT.json + FIXTURE-PROOF-REPORT.md next to
this script; scratch under ./fixture_work/.
"""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GATE = ROOT / "build/amended-gate-v3"
APPDIR = ROOT / "build/assets/vc3d-appdir"
GUARD_SO = GATE / "deny_inet_network.so"
GUARD_C = GATE / "deny_inet_network.c"
BWRAP = "/usr/bin/bwrap"
WORK = HERE / "fixture_work"
VOL_SHAPE = (48, 80, 112)      # z, y, x
VOL_CHUNKS = (16, 32, 32)
MESH_ROWS, MESH_COLS = 20, 28
SEED = 1203
TIMEOUT = 900

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            h.update(f"{p.relative_to(root).as_posix()}\0{sha256_file(p)}\0{p.stat().st_size}\n".encode())
    return h.hexdigest()

def roster(root: Path) -> list[dict]:
    return [{"path": p.relative_to(root).as_posix(), "sha256": sha256_file(p), "size": p.stat().st_size}
            for p in sorted(root.rglob("*")) if p.is_file()]

def build_fixture() -> dict:
    import numpy as np, tifffile, zarr
    if WORK.exists(): shutil.rmtree(WORK)
    vol_dir = WORK / "fixture_volume.zarr"; mesh_dir = WORK / "fixture_mesh.tifxyz"
    rng = np.random.default_rng(SEED)
    data = rng.integers(0, 256, size=VOL_SHAPE, dtype=np.uint8)
    store = zarr.DirectoryStore(str(vol_dir))
    grp = zarr.group(store=store, overwrite=True)
    grp.create_dataset("0", data=data, chunks=VOL_CHUNKS, dtype="|u1",
                       compressor=None, fill_value=0, overwrite=True)
    grp.attrs["multiscales"] = [{
        "version": "0.4", "name": "synthetic-fixture",
        "axes": [{"name": "z", "type": "space", "unit": "micrometer"},
                 {"name": "y", "type": "space", "unit": "micrometer"},
                 {"name": "x", "type": "space", "unit": "micrometer"}],
        "datasets": [{"path": "0", "coordinateTransformations":
                      [{"type": "scale", "scale": [9.362, 9.362, 9.362]}]}],
        "coordinateTransformations": [{"type": "scale", "scale": [9.362, 9.362, 9.362]}],
        "type": "gaussian", "metadata": {"method": "synthetic-seeded-rng", "version": "0"}}]
    (vol_dir / "metadata.json").write_text(json.dumps(
        {"synthetic": True, "seed": SEED, "shape_zyx": list(VOL_SHAPE),
         "note": "determinism fixture only; not target data"}, indent=2) + "\n")
    rr, cc = np.mgrid[0:MESH_ROWS, 0:MESH_COLS].astype(np.float32)
    x = 12.0 + cc * 3.2 + 1.5 * np.sin(rr / 3.0)
    y = 10.0 + rr * 3.0 + 1.5 * np.cos(cc / 4.0)
    z = 24.0 + 3.0 * np.sin(cc / 5.0) + 2.0 * np.cos(rr / 4.0)
    mesh_dir.mkdir(parents=True)
    # metadata=None: match the canonical crop's bare TIFF tag set.
    tifffile.imwrite(mesh_dir / "x.tif", x.astype(np.float32), metadata=None)
    tifffile.imwrite(mesh_dir / "y.tif", y.astype(np.float32), metadata=None)
    tifffile.imwrite(mesh_dir / "z.tif", z.astype(np.float32), metadata=None)
    tifffile.imwrite(mesh_dir / "generations.tif", np.ones((MESH_ROWS, MESH_COLS), dtype=np.uint16), metadata=None)
    # meta.json is REQUIRED by the VC tifxyz loader (diagnosed 2026-12-12).
    meta = {"format": "tifxyz", "type": "seg", "uuid": "synthetic-fixture",
            "scale": [0.05, 0.05], "seed": [0.0, 0.0, 0.0], "max_gen": 1,
            "area_cm2": 0.0, "area_vx2": 0.0,
            "bbox": [[float(x.min()), float(y.min()), float(z.min())],
                     [float(x.max()), float(y.max()), float(z.max())]],
            "date_last_modified": "20261212000000000", "elapsed_time_s": 0.0}
    (mesh_dir / "meta.json").write_text(json.dumps(meta, indent=4) + "\n")
    return {"volume_path": str(vol_dir), "volume_tree_sha256": tree_hash(vol_dir),
            "volume_shape_zyx": list(VOL_SHAPE), "volume_chunks_zyx": list(VOL_CHUNKS),
            "mesh_path": str(mesh_dir), "mesh_tree_sha256": tree_hash(mesh_dir),
            "mesh_nodes": [MESH_ROWS, MESH_COLS],
            "mesh_coord_ranges": {"x": [float(x.min()), float(x.max())],
                                  "y": [float(y.min()), float(y.max())],
                                  "z": [float(z.min()), float(z.max())]},
            "seed": SEED}

def ensure_guard() -> dict:
    pin = json.loads((GATE / "contract_template.json").read_text())["data_bindings"]["network_guard_so_sha256"]
    compiled = False
    if not GUARD_SO.exists():
        cc = shutil.which("cc") or shutil.which("gcc")
        r = subprocess.run([cc, "-shared", "-fPIC", "-o", str(GUARD_SO), str(GUARD_C), "-ldl"],
                           capture_output=True, text=True)
        if r.returncode != 0: raise SystemExit(f"GUARD_COMPILE_FAILED: {r.stderr[-1000:]}")
        compiled = True
    return {"guard_so": str(GUARD_SO), "guard_so_sha256": sha256_file(GUARD_SO),
            "contract_pinned_guard_sha256": pin,
            "matches_pinned": sha256_file(GUARD_SO) == pin,
            "compiled_from_shipped_source": compiled}

def run_once(fixture: dict, label: str) -> dict:
    run_root = WORK / label
    out_dir = run_root / "output"; tmp_dir = run_root / "sandbox_tmp"
    out_dir.mkdir(parents=True); tmp_dir.mkdir(parents=True)
    rlog = run_root / "renderer.log"; glog = run_root / "network_guard.log"
    for lp in (rlog, glog):
        fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644); os.close(fd)
    out_store = out_dir / "surface.zarr"
    renderer_cmd = [str(APPDIR / "AppRun"), "vc_render_tifxyz",
                    "--volume", fixture["volume_path"],
                    "--segmentation", fixture["mesh_path"],
                    "--scale", "1", "--group-idx", "0", "--num-slices", "31",
                    "--slice-step", "1", "--surface-interpolation", "bicubic",
                    "--voxel-size", "9.362", "--voxel-unit", "micrometer",
                    "--zarr-output", str(out_store),
                    "--zarr-compressor", "none", "--pyramid", "0"]
    inner_env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                 "TMPDIR": "/tmp", "XDG_CACHE_HOME": "/tmp/xdg",
                 "LD_PRELOAD": str(GUARD_SO), "SAVAGE_NET_GUARD_LOG": str(glog)}
    sandbox_cmd = [BWRAP, "--die-with-parent", "--new-session", "--unshare-pid", "--clearenv",
                   "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev",
                   "--bind", str(out_dir), str(out_dir),
                   "--bind", str(glog), str(glog),
                   "--bind", str(tmp_dir), "/tmp"]
    for k, v in inner_env.items(): sandbox_cmd += ["--setenv", k, v]
    sandbox_cmd += ["--"] + renderer_cmd
    t0 = time.time()
    with open(rlog, "ab") as logf:
        proc = subprocess.Popen(sandbox_cmd, stdout=logf, stderr=subprocess.STDOUT,
                                start_new_session=True, env={"PATH": "/usr/bin:/bin"})
        try: rc = proc.wait(timeout=TIMEOUT); timed_out = False
        except subprocess.TimeoutExpired:
            import signal; os.killpg(proc.pid, signal.SIGKILL); rc = proc.wait(); timed_out = True
    elapsed = time.time() - t0
    log_text = rlog.read_text(errors="replace")
    guard_text = glog.read_text(errors="replace")
    result = {"label": label, "exit_code": rc, "timed_out": timed_out,
              "elapsed_s": round(elapsed, 2), "sandbox_command": sandbox_cmd,
              "renderer_command": renderer_cmd,
              "renderer_log_tail": log_text.splitlines()[-25:],
              "renderer_log_sha256": sha256_file(rlog),
              "network_guard_log_lines": guard_text.splitlines(),
              "sandbox_tmp_empty_after": not any(tmp_dir.iterdir()),
              "output_store": str(out_store), "output_exists": out_store.exists()}
    if out_store.exists():
        result["output_tree_sha256"] = tree_hash(out_store)
        result["output_roster"] = roster(out_store)
    return result

def compare(r1: dict, r2: dict) -> dict:
    import numpy as np, zarr
    out = {"byte_identical": False}
    if not (r1.get("output_exists") and r2.get("output_exists")):
        out["reason"] = "output store missing in at least one run"; return out
    ros1 = {e["path"]: e for e in r1["output_roster"]}; ros2 = {e["path"]: e for e in r2["output_roster"]}
    diffs = []
    for p in sorted(set(ros1) | set(ros2)):
        if p not in ros1 or p not in ros2 or ros1[p]["sha256"] != ros2[p]["sha256"] or ros1[p]["size"] != ros2[p]["size"]:
            diffs.append(p)
    out["tree_hash_run1"] = r1["output_tree_sha256"]; out["tree_hash_run2"] = r2["output_tree_sha256"]
    out["differing_files"] = diffs
    out["byte_identical"] = (not diffs and r1["output_tree_sha256"] == r2["output_tree_sha256"])
    try:
        a1 = zarr.open_array(r1["output_store"] + "/0", mode="r")[:]
        a2 = zarr.open_array(r2["output_store"] + "/0", mode="r")[:]
        out["output_array_shape"] = list(a1.shape); out["output_dtype"] = str(a1.dtype)
        out["nonzero_voxels_run1"] = int((a1 != 0).sum()); out["nonzero_voxels_run2"] = int((a2 != 0).sum())
        out["max_abs_pixel_diff"] = int(np.abs(a1.astype(int) - a2.astype(int)).max()) if a1.shape == a2.shape else None
    except Exception as e:
        out["array_check_error"] = f"{type(e).__name__}: {e}"
    return out

def runtime_validator_leg() -> dict:
    manifest = GATE / "runtime-bundle/RUNTIME_DEPENDENCY_MANIFEST_V3.json"
    validator = GATE / "runtime-bundle/validate_runtime_dependencies.py"
    report = WORK / "runtime_validator_report.json"
    if not manifest.exists():
        return {"passed": False, "decision": None,
                "note": "locally issued runtime manifest absent; run setup.py first"}
    manifest_sha = sha256_file(manifest)
    cmd = [sys.executable, str(validator), "--manifest", str(manifest),
           "--trusted-manifest-sha256", manifest_sha,
           "--workspace-root", str(ROOT), "--report", str(report)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    res = {"command": cmd, "exit_code": r.returncode,
           "stdout_tail": r.stdout.splitlines()[-10:], "stderr_tail": r.stderr.splitlines()[-10:],
           "report_exists": report.exists(), "decision": None,
           "required_decision": "PASS_RUNTIME_IDENTITY_ONLY", "passed": False}
    if report.exists():
        try:
            rep = json.loads(report.read_text())
            res["decision"] = rep.get("decision")
            res["appdir_entry_count"] = rep.get("appdir_entry_count")
            res["fatal_count"] = rep.get("fatal_count")
            res["passed"] = rep.get("decision") == "PASS_RUNTIME_IDENTITY_ONLY"
        except Exception as e:
            res["report_parse_error"] = str(e)
    return res

def main() -> int:
    if not APPDIR.is_dir():
        print("APPDIR_NOT_STAGED: run setup.py first", file=sys.stderr)
        return 2
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    fixture = build_fixture()
    guard = ensure_guard()
    runs = [run_once(fixture, "run1"), run_once(fixture, "run2")]
    cmp = compare(runs[0], runs[1])
    validator = runtime_validator_leg()
    proof = {"schema": "savage-render-executor-fixture-proof/v1",
             "started_utc": started,
             "completed_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "synthetic_fixture_only": True, "target_data_touched": False,
             "renderer_binary": str(APPDIR / "usr/bin/vc_render_tifxyz"),
             "renderer_binary_sha256": sha256_file(APPDIR / "usr/bin/vc_render_tifxyz"),
             "bwrap_sha256": sha256_file(Path(BWRAP)),
             "fixture": fixture, "network_guard": guard,
             "runs": runs, "comparison": cmp, "runtime_validator": validator,
             "verdict_byte_identical": cmp.get("byte_identical", False)}
    (HERE / "FIXTURE-PROOF-RECEIPT.json").write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n")
    lines = ["# Fixture Render Proof — render-executor tool (synthetic fixture)", "",
             f"- Started (UTC): {started}",
             f"- Renderer: `{proof['renderer_binary']}` sha256 `{proof['renderer_binary_sha256']}`",
             f"- Fixture volume: shape {fixture['volume_shape_zyx']} chunks {fixture['volume_chunks_zyx']} seed {SEED}, tree `{fixture['volume_tree_sha256']}`",
             f"- Fixture mesh: {MESH_ROWS}x{MESH_COLS} synthetic wavy sheet",
             f"- Network guard: `{guard['guard_so']}` sha256 `{guard['guard_so_sha256']}` (contract-pinned {guard['contract_pinned_guard_sha256']}, match={guard['matches_pinned']})",
             ""]
    for r in runs:
        lines += [f"## {r['label']}", f"- exit_code: {r['exit_code']}  timed_out: {r['timed_out']}  elapsed_s: {r['elapsed_s']}",
                  f"- output tree sha256: {r.get('output_tree_sha256')}", f"- sandbox_tmp empty after: {r['sandbox_tmp_empty_after']}",
                  f"- guard log lines: {r['network_guard_log_lines']}",
                  "- renderer log tail:", "```"] + r["renderer_log_tail"] + ["```", ""]
    lines += ["## Comparison",
              f"- byte_identical: **{cmp.get('byte_identical')}**",
              f"- tree hashes: run1 `{cmp.get('tree_hash_run1')}` / run2 `{cmp.get('tree_hash_run2')}`",
              f"- output array: shape {cmp.get('output_array_shape')} dtype {cmp.get('output_dtype')}, nonzero run1={cmp.get('nonzero_voxels_run1')} run2={cmp.get('nonzero_voxels_run2')}, max_abs_pixel_diff={cmp.get('max_abs_pixel_diff')}",
              f"- differing files: {cmp.get('differing_files')}", "",
              "## Runtime validator (tool's issued bindings)",
              f"- exit_code: {validator['exit_code'] if 'exit_code' in validator else 'n/a'}  decision: {validator['decision']}  required: PASS_RUNTIME_IDENTITY_ONLY  passed: {validator['passed']}",
              f"- note: {validator.get('note', '')}", "",
              "## Verdict",
              ("MEASURED byte-identical across two fresh sandboxed runs." if cmp.get("byte_identical")
               else "NOT byte-identical or a run failed — see comparison/runs above for the exact difference.")]
    (HERE / "FIXTURE-PROOF-REPORT.md").write_text("\n".join(lines) + "\n")
    print(json.dumps({"byte_identical": cmp.get("byte_identical"),
                      "exit_codes": [r["exit_code"] for r in runs],
                      "tree1": cmp.get("tree_hash_run1"), "tree2": cmp.get("tree_hash_run2"),
                      "validator_decision": validator["decision"], "validator_passed": validator["passed"]}, indent=2))
    return 0 if (cmp.get("byte_identical") and all(r["exit_code"] == 0 for r in runs)) else 1

if __name__ == "__main__":
    sys.exit(main())
