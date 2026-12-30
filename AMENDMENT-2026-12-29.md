# Amendment 2026-12-29 — linked-tool repair of the PR #2993 executor

Authorized by Savage, 2026-12-29. This amendment publishes the repaired
executor as a separate linked tool (knightssav/render-executor), per the
villa-review bot's repeated recommendation on PR #2993, and answers its
Dec 20 blocker list point by point. No evidence file, number, or result
from the PR-head package was altered: the allowlist, roster, crop,
guard, receipts, and the certified render evidence are byte-identical
to the PR head (tree aa33155). What changed is the machinery around
them, itemized below with before/after SHA-256.

## Changed files

### executor_v2_amended.py — the canonical executor
- before: `c02ac51948a46e586c2f854437a6019c4391be84f4808caa8f5f167667410993`
- after: `a0f68790ccb6f204bc05700210fff35fef7f045a064495406379e9f3de5f851f`
- LT-1: `STATE_ROOT` is workspace-local (`runs/state` under the tool
  root); the shipped copy hardcoded the authoring host's
  `/root/scrolls/evidence-v3-state`.
- LT-2: the post-render validator is loaded from the setup-issued bound
  copy (`validate_postrender_bound.py`), never the checked-in template.
- LT-3: refuse-before-launch receipt gate — `render` loads and validates
  the prefetch receipt BEFORE creating any runtime or log file in the
  run root; absent/partial/invalid receipts produce named journaled
  refusals (`PREFETCH_RECEIPT_ABSENT` / `_INCOMPLETE` / `_INVALID`).
  The shipped order raised an uncaught exception after file creation,
  with no refusal record.
- LT-4: resource samples are attempt-scoped — preflight opens an
  attempt, journaled samples carry its id, and the resource audit
  assembles only the current attempt's samples. The shipped assembly
  took the first precreate sample in the journal regardless of attempt.
  (Attempt ids carry a nanosecond component: an early version of this
  amendment collided two attempts opened within one second; the shipped
  test suite caught it, and the id format was fixed before release.)
- LT-5: the prefetch receipt is written atomically (temp + rename).

### validate_postrender_opaque_v2amended_v3.py — now the template
- before: `3ea6bb02ecb51dd6832736adc160127b40109ccc106cc1c7639f922b511fa37a`
- after: `bc72234591cda5579b52b88367fa11955a2175e3e08c7fa0b3f3a0c2f8f94ab5`
- Its host-binding constants are `PENDING_LOCAL_*` placeholders. The
  shipped package bound one authoring host's runtime manifest, bundle
  manifest, and bwrap binary into the checked-in validator, so no fresh
  checkout could satisfy it. `finalize_bindings.py` issues the runnable
  copy (`validate_postrender_bound.py`) at setup. No check logic changed.

### finalize_bindings.py — rewritten
- superseded: `a00c2a9a47d6cd6c65674da32c61dd44c755d20f8e3eb68180bf565dba327b73`
  (required the legacy authoring-host bundle under
  `build/assets/PHERC1203_RUNTIME_DEPENDENCY_BUNDLE_2026-11-27/` and
  pre-replaced validator placeholders)
- new: `a25b79638b97827c90c7d455465440369acc80b20e8d7f7ec0d0ea32f98e4bd7`
- Derives every host binding locally: AppDir verified against
  `APPDIR_REFERENCE_ROSTER.json` (carried verbatim from the PR-head
  runtime manifest), runtime manifest re-issued in the same schema,
  externals and loader closure measured on the local host (ELF static
  tags + bundled loader `--list`), bound validator and executor
  contract issued from `contract_template.json`, all recorded in
  `BINDINGS-RECEIPT.json`, self-checked (runtime validator must return
  PASS_RUNTIME_IDENTITY_ONLY; bound-validator and executor contract
  cross-checked on every shared binding).

### pixel_instruments.py — F3 repair
- before: `d9102ea7d79e5048a7ed35cb0b4eb5345385ef521eb431b3a3e61bd6e7990c2e`
- after: `453cb2f34d8c2b46001d9d10e41fbe3b525c95054386a47729c68f1db9811816`
- F3's mesh-cell fallback imported tifffile and never read the grid, so
  `mesh_cells` was None on the shipped crop (and fabricated 0 when
  tifffile was absent). F3 now reads the coordinate TIFF's page shape
  (shipped crop: 94×119 points → 10,974 cells), cross-checks the meta
  crop window (`grid_matches_meta_window`), and falls back to the meta
  record only when no TIFF is readable. F5's midrank Spearman (Phase A
  correction) is unchanged and covered by the shipped scipy-checked
  tests.

## New files

- `setup.py` — documented fresh-checkout setup (AppImage pin verified
  by download measurement on 2026-12-29: 137,734,648 bytes, sha256
  `dec11bcd6b62f65fdd0f15105c6fa0fceec26fae05936b50ae20faeccff9a0b1`).
- `build/amended-gate-v3/contract_template.json` — machine-independent
  bindings, generated programmatically from the PR-head contract.
- `build/amended-gate-v3/runtime-bundle/APPDIR_REFERENCE_ROSTER.json` —
  the AppDir extraction target, carried verbatim from the PR-head
  runtime manifest.
- `build/amended-gate-v3/runtime-bundle/build_content_addressed_manifest.py`
  — tool content manifest with declared scope (see README).
- Tests: `test_receipt_gate.py`, `tests/test_receipt_gate_e2e.py`,
  `tests/test_content_manifest.py`, `fixtures/render_fixture_proof.py`;
  the shipped Phase A suites are carried unchanged.

## Disclosure — a defect this amendment caught in itself

The first draft of `contract_template.json` was transcribed from a
working record whose hash values were corrupted past the eighth hex
character (the first eight matched everywhere; the remainder did not).
The pre-release pin audit — every template pin re-hashed against the
shipped files — caught all ten mismatches before anything was
published, and the template was regenerated programmatically from the
PR-head contract. The audit is now part of the build record
(`evidence/`), and the template header forbids hand-editing hashes.
No corrupted value reached the PR, the tool repo, or any run.

## Disclosure — the fresh-clone proof caught three more defects (fixed in v2)

The first fresh-clone proof (a real `git clone` of the published v1
repo, documented setup run end-to-end) failed at the setup stage. The
clone proof did its job; three defects in the new tool code — none in
the carried PR-head code — were found and fixed before resubmission:

1. `setup.py` and `finalize_bindings.py` called a runtime-validator
   helper under a guessed name (`snapshot_appdir`) and a guessed hash
   helper (`canonical_json_bytes`). The validator's real API is
   `snapshot_tree(appdir)` + `canonical_sha(...)`. Both callers were
   rewritten against the real API, including the exact `appdir_tree`
   summary the validator recomputes.
2. The issued runtime manifest used an invented schema string and
   status and a wrong target-data-boundary dict. The validator requires
   schema `savage-pherc1203-renderer-runtime-dependency-manifest/v1`,
   status `FROZEN_TARGET_BLIND_RUNTIME_CLOSURE`, and the exact
   five-key zero boundary. The issuer now emits exactly those.
3. The loader-closure derivation recorded the loader's un-normalized
   `usr/bin/../lib/...` spellings (and symlink paths) as bundled rows;
   the validator checks bundled rows against the tree's regular-file
   rows. The derivation now normalizes each path and resolves symlinks
   to the regular file actually mapped. Two smaller defects in the
   same pass: the bound-validator substitution check tripped on the
   template's own banner text (now checks the exact binding tokens),
   the module loader did not register loaded modules in `sys.modules`
   (dataclasses require it), two cross-check attribute names were
   corrected to the validator's real Contract fields (`guard_sha256`,
   `runtime_appdir_tree_sha256`), and the content-manifest builder now
   excludes `.git/` (a clone's version-control metadata is not shipped
   content; without the exclusion the manifest failed verification in
   any real clone).

After the fixes, in the source tree: setup completes
(`BINDINGS_ISSUED`, runtime validator `PASS_RUNTIME_IDENTITY_ONLY`,
922 AppDir entries, 22 external entries), the production preflight
runs every gate and refuses before launch on this machine's real
resource floor (2.0 GB available vs the contract's 4 GiB minimum —
`RESOURCE_GATE_FAILED_PRECREATE`, no launch), and the fixture render
proof passes with the validator accepting the pair's own receipts.

Changed files, before (v1, commit c0aede68) → after (v2):
- `setup.py`: c4c3584a81ccf8406c4c17c8fdc53d72fde02a95578512269bc88f04cdc5d679 → 0aa21fed543a882df5c901336b1d5755bfc3ea84e1001e4ef85a4edfe3cb4d39
- `build/amended-gate-v3/finalize_bindings.py`: a25b79638b97827c90c7d455465440369acc80b20e8d7f7ec0d0ea32f98e4bd7 → 3c24c5b8e7c97c531501c35cecf4ee96581ff69ca66480b70b384d3cb1373726
- `build/amended-gate-v3/runtime-bundle/build_content_addressed_manifest.py`: f67ae27c2df8c34f8b16890ed4311ae6a4c6b45ae62c1e8ca72c3efba869d12f → f7ac19aef8807dec69abe988b128650e212c0164dc56d9b3e68ace4bd827fdb2

Full record: `evidence/FRESH-CHECKOUT-TRANSCRIPT.md`.
