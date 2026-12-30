#!/usr/bin/env python3
"""Issue LOCAL bindings for the render-executor tool (2026-12-29).

Supersedes the PR #2993 head finalize_bindings.py (sha256
a00c2a9a47d6cd6c65674da32c61dd44c755d20f8e3eb68180bf565dba327b73), which
stopped on any machine except the authoring host: it required the legacy
bundle under build/assets/PHERC1203_RUNTIME_DEPENDENCY_BUNDLE_2026-11-27/
and expected the checked-in validator's placeholders to have been
replaced by that host's values in advance (villa-review[bot],
2026-12-20: "the rebinding/finalize script stops at the missing legacy
manifest and expects placeholders to already have been replaced in the
checked-in validator").

This version derives every host binding from the local machine:

  * the AppDir staged by setup.py is verified against
    runtime-bundle/APPDIR_REFERENCE_ROSTER.json (the extraction target
    carried verbatim from the PR-head runtime manifest) — canonical rows
    hash and every entry must match, or binding stops loud;
  * the runtime dependency manifest is RE-ISSUED locally in the same
    schema: same AppDir entries (content-pinned), the local runtime
    path chain, the local external tools and their loader closure,
    and a dependency closure derived by ELF static tags plus the
    bundled loader's --list (the renderer main is not executed);
  * the post-render validator is issued as a BOUND COPY
    (validate_postrender_bound.py) from the checked-in template, with
    the local manifest / validator / bundle / bwrap hashes and entry
    counts substituted for the template's PENDING_LOCAL_* placeholders;
  * the executor contract is issued from contract_template.json (all
    machine-independent data bindings) plus the local measurements.

The runtime validator then verifies the issued manifest on this host
exactly as it did on the authoring host: decision
PASS_RUNTIME_IDENTITY_ONLY is required before this script exits 0, and
the bound validator's production contract is cross-checked against the
issued executor contract. All issued artifacts are recorded in
BINDINGS-RECEIPT.json. Nothing here copies, decodes, or views target
data. Stdlib only.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import platform
import shutil
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

GATE = Path(__file__).resolve().parent
ROOT = GATE.parents[1]
BUNDLE = GATE / "runtime-bundle"
APPDIR_REL = "build/assets/vc3d-appdir"
APPDIR = ROOT / APPDIR_REL
ROSTER_PATH = BUNDLE / "APPDIR_REFERENCE_ROSTER.json"
RTV_PATH = BUNDLE / "validate_runtime_dependencies.py"
TEMPLATE_PATH = GATE / "contract_template.json"
VALIDATOR_TEMPLATE_PATH = GATE / "validate_postrender_opaque_v2amended_v3.py"
BOUND_VALIDATOR_PATH = GATE / "validate_postrender_bound.py"
RUNTIME_MANIFEST_PATH = BUNDLE / "RUNTIME_DEPENDENCY_MANIFEST_V3.json"
BUNDLE_MANIFEST_PATH = BUNDLE / "BUNDLE_MANIFEST_V3.json"
CONTRACT_PATH = GATE / "EXECUTOR_RECEIPT_CONTRACT_V2_AMENDED_V3.json"
BINDINGS_RECEIPT_PATH = GATE / "BINDINGS-RECEIPT.json"
HOST_TOOLS = ["/bin/bash", "/usr/bin/bwrap", "/usr/bin/basename", "/usr/bin/dirname", "/usr/bin/readlink"]


def die(message: str) -> None:
    print(f"finalize_bindings: REFUSED: {message}", file=sys.stderr)
    raise SystemExit(1)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical_json_bytes(obj) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def write_frozen(path: Path, data: bytes) -> None:
    if path.exists():
        path.chmod(0o644)
    path.write_bytes(data)
    import os
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    path.chmod(0o444)


def load_module(name: str, path: Path):
    import sys as _sys
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    _sys.modules[name] = module  # dataclasses resolve cls.__module__ via sys.modules
    spec.loader.exec_module(module)
    return module


def appdir_tree(rtv, entries: list, appdir: Path) -> dict:
    """The appdir_tree summary exactly as the runtime validator recomputes
    it (validate_runtime_dependencies.verify_manifest)."""
    import stat as _stat
    content_rows = [{k: row[k] for k in ("path", "type", "size", "sha256", "target") if k in row}
                    for row in entries]
    return {
        "entry_count": len(entries),
        "file_count": sum(r["type"] == "file" for r in entries),
        "directory_count": sum(r["type"] == "directory" for r in entries),
        "symlink_count": sum(r["type"] == "symlink" for r in entries),
        "special_count": sum(r["type"] == "special" for r in entries),
        "regular_file_bytes": sum(r.get("size", 0) for r in entries if r["type"] == "file"),
        "root_mode": f"{_stat.S_IMODE(appdir.lstat().st_mode):04o}",
        "canonical_rows_sha256": rtv.canonical_sha(entries),
        "content_identity_sha256": rtv.canonical_sha(content_rows),
    }


# ---------------- ELF static tags ----------------

def elf_dynamic(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError(f"not an ELF64 little-endian file: {path}")
    phoff = struct.unpack_from("<Q", data, 0x20)[0]
    phentsize = struct.unpack_from("<H", data, 0x36)[0]
    phnum = struct.unpack_from("<H", data, 0x38)[0]
    loads, dynamic, interp = [], None, None
    for i in range(phnum):
        off = phoff + i * phentsize
        p_type = struct.unpack_from("<I", data, off)[0]
        p_offset, p_vaddr, _pa, p_filesz = struct.unpack_from("<QQQQ", data, off + 8)
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dynamic = (p_offset, p_filesz)
        elif p_type == 3:
            end = data.index(b"\0", p_offset)
            interp = data[p_offset:end].decode()
    if dynamic is None:
        return {"interpreter": interp, "needed": [], "soname": None, "runpath_or_rpath": []}

    def v2o(vaddr: int) -> int:
        for v, o, sz in loads:
            if v <= vaddr < v + sz:
                return o + (vaddr - v)
        raise ValueError(f"vaddr {vaddr:#x} not in any PT_LOAD of {path}")

    tags: dict[int, list[int]] = {}
    off, size = dynamic
    for j in range(0, size, 16):
        tag, val = struct.unpack_from("<qQ", data, off + j)
        if tag == 0:
            break
        tags.setdefault(tag, []).append(val)
    strtab = v2o(tags[5][0]) if 5 in tags else None

    def string(offset: int) -> str:
        end = data.index(b"\0", strtab + offset)
        return data[strtab + offset:end].decode()

    return {
        "interpreter": interp,
        "needed": [string(o) for o in tags.get(1, [])],
        "soname": string(tags[14][0]) if 14 in tags else None,
        "runpath_or_rpath": [p for o in tags.get(29, tags.get(15, [])) for p in string(o).split(":") if p],
    }


def loader_list(appdir: Path, entries: list) -> tuple[list[dict], str]:
    """Resolve the renderer's loader closure with the bundled loader's
    --list (the renderer main is not executed), mirroring the method the
    PR-head manifest records. Falls back to a DT_NEEDED walk if --list
    is unavailable. Bundled rows carry the NORMALIZED, symlink-resolved
    AppDir-relative path of the regular file actually mapped: the loader
    prints un-normalized usr/bin/../lib spellings, and the runtime
    validator checks bundled rows against the tree's regular-file rows."""
    import os as _os
    renderer = appdir / "usr/bin/vc_render_tifxyz"
    loader = appdir / "usr/lib/ld-linux-x86-64.so.2"
    file_paths = {e["path"] for e in entries if e["type"] == "file"}
    link_targets = {e["path"]: e["target"] for e in entries if e["type"] == "symlink"}

    def resolve_bundled(rel: str):
        rel = _os.path.normpath(rel)
        seen = set()
        while rel in link_targets and rel not in seen:
            seen.add(rel)
            rel = _os.path.normpath(_os.path.join(_os.path.dirname(rel), link_targets[rel]))
        return rel if rel in file_paths else None

    rows: dict[tuple[str, str], dict] = {}
    try:
        proc = subprocess.run([str(loader), "--list", str(renderer)],
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip()[:200])
        for line in proc.stdout.splitlines():
            line = line.strip()
            if "=>" in line:
                soname, rest = line.split("=>", 1)
                resolved = rest.strip().split(" ")[0]
                soname = soname.strip()
            elif line.startswith("/") and " (" in line:
                resolved = line.split(" ")[0]
                if Path(resolved) == renderer:
                    continue
                soname = Path(resolved).name
            else:
                continue
            p = Path(resolved)
            if p.is_absolute() and str(p).startswith(str(appdir)):
                rel_raw = p.relative_to(appdir).as_posix()
                rel = resolve_bundled(rel_raw)
                if rel is None:
                    rows[(soname, rel_raw)] = {"soname": soname, "origin": "bundled-unresolved",
                                               "loader_spelling": rel_raw,
                                               "note": "loader-resolved AppDir path did not end at a regular file row"}
                else:
                    rows[(soname, rel)] = {"soname": soname, "origin": "bundled",
                                           "appdir_relative_path": rel}
            elif p.is_absolute():
                rows[(soname, resolved)] = {"soname": soname, "origin": "host", "logical_path": resolved}
        rows[("linux-vdso.so.1", "")] = {"soname": "linux-vdso.so.1", "origin": "kernel_virtual"}
        method = "ELF static tags plus bundled ld-linux --list only; renderer main was not executed"
        return sorted(rows.values(), key=lambda r: (r["soname"], r.get("appdir_relative_path", r.get("logical_path", "")))), method
    except Exception as exc:
        # Fallback: BFS over DT_NEEDED, resolving inside the AppDir first.
        libdirs = ["usr/lib", "usr/lib/x86_64-linux-gnu", "lib", "lib/x86_64-linux-gnu"]
        seen: dict[str, dict] = {}
        queue = [renderer]
        while queue:
            current = queue.pop(0)
            try:
                dyn = elf_dynamic(current)
            except Exception:
                continue
            for soname in dyn["needed"]:
                if soname in seen:
                    continue
                hit = None
                for d in libdirs:
                    cand = appdir / d / soname
                    if cand.exists() or cand.is_symlink():
                        hit = cand
                        break
                if hit is not None:
                    rel = resolve_bundled(hit.relative_to(appdir).as_posix())
                    if rel is None:
                        seen[soname] = {"soname": soname, "origin": "bundled-unresolved",
                                        "loader_spelling": hit.relative_to(appdir).as_posix(),
                                        "note": "DT_NEEDED hit did not resolve to a regular file row"}
                    else:
                        seen[soname] = {"soname": soname, "origin": "bundled",
                                        "appdir_relative_path": rel}
                    queue.append(hit.resolve() if hit.is_symlink() else hit)
                else:
                    seen[soname] = {"soname": soname, "origin": "host-unresolved",
                                    "note": "not present in AppDir; host resolution not derivable by fallback"}
        seen["linux-vdso.so.1"] = {"soname": "linux-vdso.so.1", "origin": "kernel_virtual"}
        return sorted(seen.values(), key=lambda r: r["soname"]), \
            f"DT_NEEDED walk fallback (bundled loader --list failed: {exc})"


def ldd_closure(tool: str) -> set[str]:
    proc = subprocess.run(["ldd", tool], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        die(f"ldd failed for {tool}: {proc.stderr.strip()[:200]}")
    found = set()
    for line in proc.stdout.splitlines():
        line = line.strip()
        if "=>" in line:
            resolved = line.split("=>", 1)[1].strip().split(" ")[0]
            if resolved.startswith("/"):
                found.add(resolved)
        elif line.startswith("/") and " (" in line:
            found.add(line.split(" ")[0])
    return found


def main() -> int:
    for required in (ROSTER_PATH, RTV_PATH, TEMPLATE_PATH, VALIDATOR_TEMPLATE_PATH):
        if not required.exists():
            die(f"missing tool input: {required.relative_to(ROOT)}")
    if not APPDIR.is_dir():
        die("AppDir is not staged; run setup.py first (it downloads and extracts the pinned AppImage)")

    template = json.loads(TEMPLATE_PATH.read_text())
    pins = template["data_bindings"]
    rtv = load_module("rtv_local", RTV_PATH)

    # Guard + template self-consistency (fail before issuing anything).
    guard = GATE / "deny_inet_network.so"
    if sha256_file(guard) != pins["network_guard_so_sha256"]:
        die("tracked network guard deny_inet_network.so does not match the contract template pin")

    # 1) AppDir staging verification against the reference roster, using
    # the runtime validator's own snapshot (snapshot_tree + canonical_sha).
    roster = json.loads(ROSTER_PATH.read_text())
    entries = rtv.snapshot_tree(APPDIR)
    tree = appdir_tree(rtv, entries, APPDIR)
    if entries != roster["appdir_entries"] or tree["canonical_rows_sha256"] != roster["appdir_tree"]["canonical_rows_sha256"]:
        mine = {e["path"]: e for e in entries}
        theirs = {e["path"]: e for e in roster["appdir_entries"]}
        diffs = [p for p in sorted(set(mine) | set(theirs)) if mine.get(p) != theirs.get(p)][:10]
        die(f"staged AppDir does not match the reference roster; canonical rows "
            f"{tree['canonical_rows_sha256']} != {roster['appdir_tree']['canonical_rows_sha256']}; "
            f"first differing entries: {diffs}")
    if tree["canonical_rows_sha256"] != pins["runtime_appdir_tree_sha256"]:
        die("staged AppDir canonical rows hash does not match the contract template pin")

    # 2) Loader closure + externals (local host measurements).
    loader_rows, method = loader_list(APPDIR, entries)
    externals_paths = set(HOST_TOOLS)
    for tool in HOST_TOOLS:
        if not Path(tool).exists():
            die(f"required host tool missing: {tool}")
        externals_paths |= ldd_closure(tool)
    for row in loader_rows:
        if row.get("origin") == "host":
            externals_paths.add(row["logical_path"])
    externals = [rtv.external_identity(Path(p)) for p in sorted(externals_paths)]

    renderer = APPDIR / "usr/bin/vc_render_tifxyz"
    try:
        tags = elf_dynamic(renderer)
        dynamic_tags = {"needed": tags["needed"], "interpreter": tags["interpreter"],
                        "runpath_or_rpath": tags["runpath_or_rpath"]}
    except Exception as exc:
        dynamic_tags = {"needed": [], "interpreter": None, "runpath_or_rpath": [],
                        "error": f"{type(exc).__name__}: {exc}"}

    # 3) Issue the local runtime dependency manifest (the validator's
    # schema: savage-pherc1203-renderer-runtime-dependency-manifest/v1,
    # status FROZEN_TARGET_BLIND_RUNTIME_CLOSURE, exact boundary dict).
    manifest = {
        "schema": "savage-pherc1203-renderer-runtime-dependency-manifest/v1",
        "status": "FROZEN_TARGET_BLIND_RUNTIME_CLOSURE",
        "amendment_note": (
            "Issued locally by finalize_bindings.py (knightssav/render-executor, 2026-12-29) "
            "in the schema of the PR #2993 head manifest. AppDir entries are the pinned "
            "extraction, verified against APPDIR_REFERENCE_ROSTER.json; the path chain, "
            "external entries, and dependency closure are measured on this host. The legacy "
            "authoring-host bundle is not required and is not used."),
        "appdir_root": APPDIR_REL,
        "appdir_entries": entries,
        "appdir_tree": tree,
        "runtime_path_chain": rtv.runtime_path_chain(ROOT),
        "external_runtime_entries": externals,
        "dependency_closure": {
            "renderer_loader_list": loader_rows,
            "renderer_dynamic_tags": dynamic_tags,
            "host_apprun_tool_loader_lists": [{"logical_path": t} for t in HOST_TOOLS],
            "resolution_method": method,
        },
        "entrypoint": template["entrypoint"],
        "target_data_boundary": {"target_chunk_bodies_read": 0,
                                 "target_pixels_decoded": 0,
                                 "target_pixels_viewed": 0,
                                 "renderer_runs": 0,
                                 "model_forward_passes": 0},
    }
    write_frozen(RUNTIME_MANIFEST_PATH, canonical_json_bytes(manifest))
    manifest_sha = sha256_file(RUNTIME_MANIFEST_PATH)
    rtv_sha = sha256_file(RTV_PATH)

    # 4) Issue the bundle manifest.
    bundle = {
        "schema": "savage-pherc1203-runtime-bundle-manifest/v3",
        "issued_by": "finalize_bindings.py (knightssav/render-executor, 2026-12-29 local binding)",
        "counts": {"appdir_entries": len(entries), "external_entries": len(externals)},
        "paths": {
            "runtime_manifest": "build/amended-gate-v3/runtime-bundle/RUNTIME_DEPENDENCY_MANIFEST_V3.json",
            "runtime_validator": "build/amended-gate-v3/runtime-bundle/validate_runtime_dependencies.py",
            "bundle_manifest": "build/amended-gate-v3/runtime-bundle/BUNDLE_MANIFEST_V3.json",
            "postrender_validator_template": "build/amended-gate-v3/validate_postrender_opaque_v2amended_v3.py",
            "postrender_validator_bound": "build/amended-gate-v3/validate_postrender_bound.py",
        },
        "sha256": {"runtime_manifest": manifest_sha, "runtime_validator": rtv_sha},
        "derivation": (
            "AppDir staged from the pinned AppImage (see contract_template.json appimage pin and "
            "BINDINGS-RECEIPT.json) and verified against APPDIR_REFERENCE_ROSTER.json; externals and "
            "the loader closure measured on this host. No legacy authoring-host bundle is used."),
    }
    write_frozen(BUNDLE_MANIFEST_PATH, canonical_json_bytes(bundle))
    bundle_sha = sha256_file(BUNDLE_MANIFEST_PATH)

    # 5) Issue the bound post-render validator from the template.
    bwrap_path = template["paths"]["bwrap"]
    if not Path(bwrap_path).exists():
        found = shutil.which("bwrap")
        if not found:
            die("bubblewrap (bwrap) not found on this host; it is a setup requirement")
        bwrap_path = found
    bwrap_sha = sha256_file(Path(bwrap_path))
    text = VALIDATOR_TEMPLATE_PATH.read_text()
    subs = {
        '"PENDING_LOCAL_RUNTIME_MANIFEST_SHA256"': json.dumps(manifest_sha),
        '"PENDING_LOCAL_RUNTIME_VALIDATOR_SHA256"': json.dumps(rtv_sha),
        '"PENDING_LOCAL_RUNTIME_BUNDLE_MANIFEST_SHA256"': json.dumps(bundle_sha),
        '"PENDING_LOCAL_BWRAP_SHA256"': json.dumps(bwrap_sha),
        '"PENDING_LOCAL_APPDIR_ENTRY_COUNT"': str(len(entries)),
        '"PENDING_LOCAL_EXTERNAL_ENTRY_COUNT"': str(len(externals)),
    }
    for old, new in subs.items():
        if text.count(old) != 1:
            die(f"validator template placeholder {old} found {text.count(old)} times (expected 1); template drift")
        text = text.replace(old, new)
    if any(tok in text for tok in subs):
        die("validator template still contains unsubstituted PENDING_LOCAL binding tokens")
    write_frozen(BOUND_VALIDATOR_PATH, text.encode())
    bound_sha = sha256_file(BOUND_VALIDATOR_PATH)

    # 6) Issue the executor contract.
    bindings = dict(pins)
    bindings.update({
        "runtime_dependency_manifest_sha256": manifest_sha,
        "runtime_validator_sha256": rtv_sha,
        "runtime_bundle_manifest_sha256": bundle_sha,
        "bwrap_sha256": bwrap_sha,
        "postrender_validator_sha256": bound_sha,
        "postrender_python_sha256": sha256_file(Path(sys.executable)),
    })
    paths = dict(template["paths"])
    paths["bwrap"] = bwrap_path
    contract = {
        "schema": "savage-pherc1203-executor-receipt-contract/v2-amended-v3",
        "bindings": bindings,
        "paths": paths,
        "source_contract": template["source_contract"],
        "finalization": template["finalization"],
    }
    write_frozen(CONTRACT_PATH, canonical_json_bytes(contract))
    contract_sha = sha256_file(CONTRACT_PATH)

    # 7) Self-checks: runtime validator must PASS the issued manifest, and
    # the bound validator's production contract must agree with the
    # executor contract on every shared binding.
    verdict = rtv.verify_manifest(RUNTIME_MANIFEST_PATH, manifest_sha, ROOT)
    if verdict.get("decision") != "PASS_RUNTIME_IDENTITY_ONLY":
        die(f"runtime validator rejected the locally issued manifest: {json.dumps(verdict)[:400]}")
    pv = load_module("pv_bound", BOUND_VALIDATOR_PATH)
    pc = pv.production_contract()
    checks = {
        "runtime_manifest_sha256": pc.runtime_manifest_sha256 == manifest_sha,
        "runtime_validator_sha256": pc.runtime_validator_sha256 == rtv_sha,
        "runtime_bundle_manifest_sha256": pc.runtime_bundle_manifest_sha256 == bundle_sha,
        "bwrap_sha256": pc.bwrap_sha256 == bwrap_sha,
        "appdir_entry_count": pc.runtime_appdir_entry_count == len(entries),
        "external_entry_count": pc.runtime_external_entry_count == len(externals),
        "allowlist_sha256": pc.allowlist_sha256 == bindings["allowlist_sha256"],
        "guard_sha256": pc.guard_sha256 == bindings["network_guard_so_sha256"],
        "appdir_tree_sha256": pc.runtime_appdir_tree_sha256 == bindings["runtime_appdir_tree_sha256"],
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        die(f"bound validator / executor contract disagreement on: {failed}")

    setup_receipt = {}
    sr_path = ROOT / "build/setup-receipt.json"
    if sr_path.exists():
        try:
            setup_receipt = json.loads(sr_path.read_text())
        except Exception:
            setup_receipt = {}
    receipt = {
        "schema": "savage-render-executor-bindings-receipt/v1",
        "issued_utc": datetime.now(timezone.utc).isoformat(),
        "tool": "knightssav/render-executor (linked tool for villa PR #2993)",
        "host": {"platform": platform.platform(), "machine": platform.machine(),
                 "python": sys.version.split()[0], "workspace_root": str(ROOT)},
        "appimage": setup_receipt.get("appimage"),
        "appdir": {"entries": len(entries), "canonical_rows_sha256": tree["canonical_rows_sha256"],
                   "content_identity_sha256": tree["content_identity_sha256"],
                   "verified_against": "build/amended-gate-v3/runtime-bundle/APPDIR_REFERENCE_ROSTER.json"},
        "externals": {"count": len(externals), "paths": sorted(externals_paths)},
        "bwrap": {"path": bwrap_path, "sha256": bwrap_sha},
        "issued": {"runtime_manifest_sha256": manifest_sha, "runtime_validator_sha256": rtv_sha,
                   "runtime_bundle_manifest_sha256": bundle_sha, "bound_validator_sha256": bound_sha,
                   "executor_contract_sha256": contract_sha},
        "runtime_validator_decision": verdict["decision"],
        "pair_cross_checks": checks,
        "supersedes": "PR #2993 head finalize_bindings.py (sha256 a00c2a9a47d6cd6c65674da32c61dd44c755d20f8e3eb68180bf565dba327b73), which required the legacy authoring-host bundle under build/assets/PHERC1203_RUNTIME_DEPENDENCY_BUNDLE_2026-11-27/",
    }
    BINDINGS_RECEIPT_PATH.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"decision": "BINDINGS_ISSUED", "runtime_validator_decision": verdict["decision"],
                      "appdir_entries": len(entries), "external_entries": len(externals),
                      "runtime_manifest_sha256": manifest_sha, "bound_validator_sha256": bound_sha,
                      "executor_contract_sha256": contract_sha}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
