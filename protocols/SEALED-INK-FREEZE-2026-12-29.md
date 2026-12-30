# SEALED INK — protocol freeze

Frozen: 2026-12-30T05:52:56Z (before any Sealed Ink build or run)
Design source: Knights PR #177, `handoffs/1097-eight/executioner-headturners.md` (Survivor 1).
Ruled in by Savage, 2026-12-29 ~21:30 PT ("of course"). This file is the
pre-registration: the injection list, arms, metrics, and thresholds below
do not change after the first run. Any change requires a new dated freeze.

## Claim under test (exact scope)

One command stages the pinned assets below, runs the Pinpoint automatic
scoring path over the staged labelled score tables (existing M7
predictions; no new weights; no ink-math change), and emits the ink
score artifacts. Every handoff is sealed: a stage refuses to run when
its input does not match the frozen pin, and recovery re-stages the
pinned asset and reproduces the clean ink artifacts byte-identically.
Byte-identity is claimed on the emitted score artifacts (CSV/JSON
bytes) only — not on any PNG or rendered image. This protocol claims
NO ink-AP improvement. The known-ink figures carry the oracle-threshold
caveat wherever printed, with the per-winding split shown.

## Pinned assets (hashed at freeze time from custody)

| asset | bytes | sha256 |
|---|---:|---|
| `evidence/reading/calls.npz` | 125093 | `d7a6c49491f425a577470e0ccca4890f2b00cdf5a0a70d862a68e4b7eba8581f` |
| `evidence/reading/joint.npz` | 10806 | `91d5ed193b0fc90507062ff2fb5e7463623fefe6ed3c58aa264ae597541aa778` |
| `evidence/reading/ranks.npz` | 2406408 | `91d8cf02a08d410c83c3e54219b45389a93d79bde53eaa90a222d5987085cbc6` |
| `evidence/support/export/w058.tifxyz/x.tif` | 20960 | `b91d196c4cac4c585f7caf02b52af237924c1ebd29cb4bb562c4a7d5e1b56710` |
| `evidence/support/export/w058.tifxyz/y.tif` | 20960 | `d970b07948174ffa0957fc98df71f4b4cddd46838a427d46a8b38a38135a6d3e` |
| `evidence/support/export/w058.tifxyz/z.tif` | 20960 | `2061444242983973f12079ca908a7cdf16a1ae3d55ec4aaafafae83033e9cab2` |
| `evidence/summary/scores.csv` | 20992 | `fc5e9a9cc7034e0fc0d9ed82496d6393ee3a80ad751dcd2e16b10a70322cdee5` |
| `evidence/summary/paired.csv` | 79491 | `137ac5424c1c31830ba6f02badf1a1064c8fd8389bb7cf444553cdc4805b68b4` |
| `evidence/summary/budget.csv` | 7851 | `1142c5b0ab9903ed38fb653cf806760b154edfe7a1556dad279b8db9d46b2e77` |
| `evidence/summary/regions.csv` | 23187 | `e34be0be5ee01a5ac7956dbcd7401dcbaa70e6957574e14af64469aea759a2b8` |
| `evidence/summary/sign.csv` | 2404 | `614caadf5a2192974c4e7c008df71f840d93e26593fb2320d41960194a789c6b` |
| `verify.py` | 3191 | `60477b0029938787c705bbed8ab89d4b5d6110c76dd8bfa533b1955ded2a687c` |
| `SHA256SUMS` | 12117 | `f2ef670ba4be454aa751ef74d663f7574a7f9a2494556143c4a036563fc0dbdf` |

Custody source: `~/workspace/vesuvius-builds/pinpoint/` (the treatment-verified
Pinpoint 0.1.0 tree; identical to knightssav/scrollphase-pinpoint per its
SHA256SUMS). The harness stages copies of these files; the originals are
never written.

## Arms

- **Arm A (baseline):** Pinpoint 0.1.0 as shipped — `verify.py` over its
  own SHA256SUMS, then the shipped recount/score path over the staged
  tables. Run against the same corrupted staging as Arm B.
- **Arm B:** the identical scoring path under the Executor seal chain
  (stage → verify pins → score → seal outputs). Same ink math; any
  outcome difference is attributable to the seal/recovery layer alone.

## Corruption suite (frozen; N = 10 injections)

Applied to a scratch staging copy, one at a time, each followed by a
run attempt in both arms, then recovery in Arm B:

1. `byte-flip-calls` — flip one byte at offset 4096 of `calls.npz`.
2. `byte-flip-surface` — flip one byte at offset 8192 of w058 `x.tif`.
3. `byte-flip-scores` — flip one byte in the middle row of `scores.csv`.
4. `swap-windings` — exchange the file contents of `joint.npz` and
   `ranks.npz` (each file is internally valid; the pair is swapped).
5. `swap-surface-axes` — exchange w058 `x.tif` and `z.tif` contents.
6. `shifted-surface-recomputed` — cyclically shift w058 `x.tif` bytes
   by 16 bytes and recompute the file's entry in any staging-local
   checksum list (the "attacker recomputes hashes" case; the frozen
   pin in this file is outside the staging area and is not recomputed).
7. `stale-table-other-region` — replace `calls.npz` with the
   `extension` cohort's corresponding table if present in evidence,
   else with `joint.npz` (a real table from a different region/set).
8. `stale-scores-older` — replace `scores.csv` with `paired.csv`
   contents (a real, different table).
9. `truncated-calls` — truncate `calls.npz` to 50% of its bytes.
10. `truncated-surface` — truncate w058 `z.tif` to 75% of its bytes.

## Metrics (per arm, per injection)

- **silent-accept**: ink artifacts produced from the corrupted input
  with no refusal or warning naming the corrupted asset.
- **refusal-before-ink**: run stops before emitting ink artifacts,
  naming the mismatched asset.
- **recovery**: after the refusal, one command (`sealed-ink recover`)
  re-stages the pinned assets and re-runs; success = the clean ink
  artifacts are reproduced byte-identically (SHA-256 equal to the
  clean run's artifacts).
- **clean non-inferiority**: on uncorrupted staging, both arms' ink
  outputs are compared — AP and equal-false counts recomputed from the
  shipped tables must be identical between arms; any difference is
  reported, not pooled away. Per-winding split and the known w058 /
  extension regressions are printed with the numbers.
- **false refusal**: any refusal on clean inputs across the staged
  tables (w058 surface + all summary/reading tables) counts.
- **time-to-ink cold**: wall-clock from fresh clone to ink artifacts,
  both arms, CPU only, recorded.

## Kill gate (any one demotes Sealed Ink to a bundle note)

- Arm B catches < 95% of the 10 injections before ink (target 100%;
  misses named by class).
- Any false refusal on clean inputs.
- Recovery fails to reproduce the clean ink artifacts exactly, once.
- Arm A already catches >= 90% of injections (no headline win; publish
  the comparison honestly and fold the spine into One Pass only).
- The cold run fails on a fresh clone in a clean directory.

## Threat model (stated exactly)

The frozen pins live in this freeze record and in the tool repository —
outside the staging area the corruption suite writes to. The suite
models pipeline accidents and staging-area tampering, not an attacker
who can rewrite the repository. Claims are scoped to that model.
