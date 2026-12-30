# render-executor

**Deterministic, fail-loud render executor for VC3D tifxyz renders** —
the repaired executor from villa PR #2993, published as a separate
linked tool, exactly as the villa-review bot recommended there
("publish the repaired executor as a separate linked tool", 2026-12-20).

The executor drives the pinned VC3D renderer over the PHerc 1203 v5
chunk contract (485 chunks, 1,017,118,720 bytes) inside a bubblewrap
sandbox with a tracked network guard, and produces receipts that its
own post-render validator accepts: one canonical pair, one entry point.

**What the bot certified on #2993 (its words, Dec 19–20):** the
real-data evidence stands; all 489 source objects SHA-256 verified;
two direct PHerc 1203 renders matched the submitted sandboxed output
byte for byte. This tool does not re-claim that evidence — it repairs
the six defects the bot listed against the shipped package:

| Bot blocker (Dec 20) | Repair in this tool |
|---|---|
| Fresh-checkout setup missing; staging dies on a bubblewrap hash mismatch | `setup.py` downloads the pinned AppImage (SHA-256 pin in `contract_template.json`), extracts it, stages the AppDir, and verifies it against `APPDIR_REFERENCE_ROSTER.json` before any binding is issued |
| Rebinding script stops at a missing legacy manifest; validator expects placeholders already replaced | `finalize_bindings.py` (rewritten) derives every host binding locally and issues the runnable validator as a bound copy from the checked-in template — no legacy bundle anywhere |
| Submitted manifest omits the tracked network guard / fails its own default verify | `CONTENT_MANIFEST.json` covers every shipped file including `deny_inet_network.so`, with setup-generated artifacts excluded by declared scope and bound by `BINDINGS-RECEIPT.json`; `verify` passes on a fresh clone |
| Receipts its validator rejects (executor/validator not a matched pair) | Exactly one pair: `executor_v2_amended.py` + the setup-issued `validate_postrender_bound.py`; finalize cross-checks their shared bindings and the test suite runs executor receipts through the validator |
| Render can launch after a failed check; interrupted prefetch leaves no refusal record | Refuse-before-launch receipt gate (LT-3): an absent, partial, or invalid prefetch receipt produces a named, journaled refusal **before** any runtime or log file is created; resource samples are attempt-scoped (LT-4) so a restart never re-uses an earlier attempt's failed sample; the prefetch receipt is written atomically (LT-5) |
| F3 returns `mesh_cells: None` on the shipped crop; F5 Spearman tie handling | F3 reads the grid from the coordinate TIFF itself (shipped crop: 94×119 points → 10,974 cells, cross-checked against the meta crop window); F5 already used midranks in the amended pair — kept, with the scipy-checked regression tests shipped |

## Setup (fresh checkout)

```
python3 setup.py            # downloads the pinned AppImage
python3 setup.py --appimage /path/to/VC3D-....AppImage   # or stage a local copy
```

Requirements: Linux x86_64, Python ≥ 3.10, `bwrap` on the host.
Setup verifies the AppImage pin, stages and verifies the AppDir,
issues the local bindings (runtime manifest, bundle manifest, bound
validator, executor contract — recorded in
`build/amended-gate-v3/BINDINGS-RECEIPT.json`), and verifies the
content manifest. Every step fails loud.

## Run

```
python3 build/amended-gate-v3/executor_v2_amended.py preflight
python3 build/amended-gate-v3/executor_v2_amended.py prefetch
python3 build/amended-gate-v3/executor_v2_amended.py render
python3 build/amended-gate-v3/executor_v2_amended.py finalize
python3 build/amended-gate-v3/validate_postrender_bound.py <run-root>
```

The full production run fetches the PHerc 1203 source volume named by
the chunk allowlist; that volume is distributed by the Vesuvius
Challenge, not with this tool. The fresh-checkout proof shipped here
therefore covers setup, bindings, the refusal/validator behavior, and
a fixture-scale render through the same sandbox construction
(`fixtures/render_fixture_proof.py`, synthetic data only) — see
`evidence/` for the recorded transcript. The production byte-matched
renders are the #2993 record, certified there by the bot.

## Tests

```
python3 build/amended-gate-v3/test_refuse_before_launch.py   # shipped Phase A gate tests
python3 build/amended-gate-v3/test_receipt_gate.py           # LT-3/LT-4 refusal + attempt tests
python3 build/amended-gate-v3/test_roundtrip_contract_v3.py  # runtime-leg fixture round-trip
python3 tests/test_receipt_gate_e2e.py                       # CLI refusal/recovery, post-setup
python3 tests/test_content_manifest.py                       # manifest scope/drift behavior
# pixel instruments (need numpy; F5 checks also scipy, fixture proof zarr/tifffile):
python3 tests/test_phase_a_diagnostics.py
python3 tests/test_pixel_instruments_fixtures.py
python3 fixtures/render_fixture_proof.py
```

## Layout

- `setup.py` — the documented fresh-checkout setup (above).
- `build/amended-gate-v3/` — the gate: canonical executor, validator
  template + issued bound copy, `finalize_bindings.py`,
  `contract_template.json` (machine-independent pins), the runtime
  bundle (runtime validator, AppDir staging roster, content-manifest
  builder), the pinned evidence assets (allowlist, crop, guard).
- `pixel_instruments.py` — the F1–F6 measurement instruments (F3/F5
  repairs noted inline).
- `protocols/` — the dated protocol freezes for the two head-turner
  builds (Sealed Ink, One Pass), frozen before their runs.
- `evidence/` — the fresh-checkout transcript and run receipts for
  this build.
- `AMENDMENT-2026-12-29.md` — every change against the PR-head files,
  with before/after hashes, in the house amendment pattern.

Stdlib only for the executor, validator, setup, and finalize. The
pixel instruments require numpy (their shipped dependency).
