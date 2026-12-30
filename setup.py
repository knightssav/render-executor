#!/usr/bin/env python3
"""Fresh-checkout setup for the render-executor tool.

The PR #2993 package had no working fresh-checkout setup: the pinned
AppImage (AppRun) was absent from the checkout, staging it died on a
bubblewrap binding, and the rebinding script required a legacy bundle
that only existed on the authoring host (villa-review[bot], 2026-12-20).
This script is the documented, self-contained setup:

  python3 setup.py [--appimage PATH]

Steps, each fail-loud:
  1. Platform checks (Linux x86_64, Python >= 3.10, /usr/bin/bwrap).
  2. Obtain the pinned VC3D AppImage (contract_template.json): download
     from the pinned ScrollPrize/villa release URL, or use --appimage
     for a local copy. SHA-256 and byte size must match the pin.
  3. Extract it (--appimage-extract; no FUSE needed) and stage the tree
     at build/assets/vc3d-appdir, restoring the reference roster modes.
  4. Verify the staged tree against
     runtime-bundle/APPDIR_REFERENCE_ROSTER.json (canonical rows hash
     and every entry) and verify the shipped data pins (network guard,
     crop files).
  5. Run finalize_bindings.py, which issues the machine-local runtime
     manifest, bundle manifest, bound post-render validator, and
     executor contract, and self-checks them (runtime validator must
     return PASS_RUNTIME_IDENTITY_ONLY).
  6. Verify the tool content manifest (CONTENT_MANIFEST.json) over its
     declared scope.
  7. Write build/setup-receipt.json and print a summary.

After setup, the supported entry points are:
  python3 build/amended-gate-v3/executor_v2_amended.py {preflight|prefetch|render|finalize}
  python3 build/amended-gate-v3/validate_postrender_bound.py <run-root>
Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GATE = ROOT / "build/amended-gate-v3"
BUNDLE = GATE / "runtime-bundle"
APPDIR = ROOT / "build/assets/vc3d-appdir"
DOWNLOADS = ROOT / "build/downloads"
TEMPLATE = json.loads((GATE / "contract_template.json").read_text())


def die(message: str) -> None:
    print(f"setup: REFUSED: {message}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def force_remove(path: Path) -> None:
    if not path.exists() and not path.is_symlink():
        return
    for dirpath, dirnames, filenames in os.walk(path):
        os.chmod(dirpath, 0o755)
        for name in filenames:
            p = Path(dirpath) / name
            if not p.is_symlink():
                os.chmod(p, 0o644)
    shutil.rmtree(path)


def obtain_appimage(local: Path | None) -> tuple[Path, str]:
    pin = TEMPLATE["appimage"]
    dest = DOWNLOADS / pin["asset"]
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    if local is not None:
        if not local.exists():
            die(f"--appimage path does not exist: {local}")
        if sha256_file(local) != pin["sha256"] or local.stat().st_size != pin["bytes"]:
            die(f"--appimage file does not match the pin (sha256/size): {local}")
        if local.resolve() != dest.resolve():
            shutil.copyfile(local, dest)
        return dest, f"local copy {local}"
    if dest.exists():
        if sha256_file(dest) == pin["sha256"] and dest.stat().st_size == pin["bytes"]:
            return dest, "already staged, pin verified"
        die(f"staged file at {dest} does not match the pin; refusing to overwrite — remove it or pass --appimage")
    part = dest.with_name(dest.name + ".part")
    print(f"setup: downloading {pin['url']}")
    req = urllib.request.Request(pin["url"], headers={"User-Agent": "render-executor-setup/1.0"})
    downloaded = 0
    with urllib.request.urlopen(req, timeout=120) as resp, open(part, "wb") as out:
        while True:
            block = resp.read(1024 * 1024)
            if not block:
                break
            out.write(block)
            downloaded += len(block)
            if downloaded % (32 * 1024 * 1024) < 1024 * 1024:
                print(f"setup:   {downloaded}/{pin['bytes']} bytes")
    if downloaded != pin["bytes"]:
        die(f"download size mismatch: got {downloaded}, pin says {pin['bytes']}")
    if sha256_file(part) != pin["sha256"]:
        die("downloaded AppImage SHA-256 does not match the pin; refusing to stage it")
    part.rename(dest)
    return dest, f"downloaded from pinned release {pin['release']}"


def stage_appdir(appimage: Path) -> dict:
    extract = DOWNLOADS / "extract"
    force_remove(extract)
    extract.mkdir(parents=True)
    os.chmod(appimage, 0o755)
    proc = subprocess.run([str(appimage), "--appimage-extract"], cwd=extract,
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        die(f"--appimage-extract failed ({proc.returncode}): {proc.stderr.strip()[:300]}")
    tree = extract / "squashfs-root"
    if not (tree / "AppRun").exists():
        die("extracted AppImage has no AppRun at its root")
    force_remove(APPDIR)
    APPDIR.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(tree), str(APPDIR))
    force_remove(extract)
    roster = json.loads((BUNDLE / "APPDIR_REFERENCE_ROSTER.json").read_text())
    os.chmod(APPDIR, int(roster["appdir_tree"]["root_mode"], 8))
    for entry in roster["appdir_entries"]:
        p = APPDIR / entry["path"]
        if entry["type"] in ("directory", "file"):
            os.chmod(p, int(entry["mode"], 8))
    os.chmod(APPDIR.parent, 0o555)
    spec = importlib.util.spec_from_file_location("rtv_setup", BUNDLE / "validate_runtime_dependencies.py")
    rtv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rtv)
    snapshot = rtv.snapshot_appdir(ROOT, "build/assets/vc3d-appdir")
    if snapshot["appdir_tree"]["canonical_rows_sha256"] != roster["appdir_tree"]["canonical_rows_sha256"]:
        mine = {e["path"]: e for e in snapshot["entries"]}
        theirs = {e["path"]: e for e in roster["appdir_entries"]}
        diffs = [p for p in sorted(set(mine) | set(theirs)) if mine.get(p) != theirs.get(p)][:10]
        die(f"staged AppDir mismatch vs reference roster; first differing entries: {diffs}")
    return {"entries": len(snapshot["entries"]),
            "canonical_rows_sha256": snapshot["appdir_tree"]["canonical_rows_sha256"]}


def verify_data_pins() -> None:
    pins = TEMPLATE["data_bindings"]
    if sha256_file(GATE / "deny_inet_network.so") != pins["network_guard_so_sha256"]:
        die("network guard hash does not match the template pin")
    crop = ROOT / TEMPLATE["paths"]["surface"]
    for name, want in pins["crop_file_sha256"].items():
        if sha256_file(crop / name) != want:
            die(f"crop file {name} does not match the template pin")


def run_step(argv: list[str], label: str) -> None:
    print(f"setup: {label}: {' '.join(argv)}")
    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=900)
    sys.stdout.write(proc.stdout)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        die(f"{label} failed with exit code {proc.returncode}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Fresh-checkout setup for the render-executor tool")
    ap.add_argument("--appimage", type=Path, default=None,
                    help="use a local copy of the pinned AppImage instead of downloading it")
    args = ap.parse_args()

    if platform.system() != "Linux" or platform.machine() != "x86_64":
        die(f"unsupported platform: {platform.system()} {platform.machine()} (need Linux x86_64)")
    if sys.version_info < (3, 10):
        die(f"Python >= 3.10 required, running {sys.version.split()[0]}")
    if not Path("/usr/bin/bwrap").exists() and not shutil.which("bwrap"):
        die("bubblewrap (bwrap) is required and was not found")

    appimage, source = obtain_appimage(args.appimage)
    pin = TEMPLATE["appimage"]
    print(f"setup: AppImage ready: {appimage.name} sha256={pin['sha256'][:16]}... ({source})")
    staged = stage_appdir(appimage)
    print(f"setup: AppDir staged: {staged['entries']} entries, canonical rows {staged['canonical_rows_sha256'][:16]}...")
    verify_data_pins()
    print("setup: shipped data pins verified (network guard, crop files)")

    receipt = {"schema": "savage-render-executor-setup-receipt/v1",
               "appimage": {"asset": pin["asset"], "release": pin["release"],
                            "sha256": pin["sha256"], "bytes": pin["bytes"], "source": source},
               "appdir": staged}
    (ROOT / "build/setup-receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")

    run_step([sys.executable, str(GATE / "finalize_bindings.py")], "issue local bindings")
    run_step([sys.executable, str(BUNDLE / "build_content_addressed_manifest.py"), "verify"],
             "verify tool content manifest")
    receipt["bindings"] = "issued (see build/amended-gate-v3/BINDINGS-RECEIPT.json)"
    receipt["content_manifest"] = "verified over declared scope (CONTENT_MANIFEST.json)"
    (ROOT / "build/setup-receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print("setup: COMPLETE — local bindings issued; run the test suites (see README) or the executor phases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
