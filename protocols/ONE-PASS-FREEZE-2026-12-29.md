# ONE PASS — protocol freeze

Frozen: 2026-12-30T05:52:56Z (before any One Pass build or run)
Design source: Knights PR #177, `handoffs/1097-eight/executioner-headturners.md` (Survivor 2).
Ruled in by Savage, 2026-12-29 ~21:30 PT ("of course"). This file is the
pre-registration: the fresh carve site, leave-out rule, dedupe rule,
arms, metrics, and thresholds below do not change after the first run.
Any change requires a new dated freeze.

## Claim under test (exact scope)

One command takes the June PHercParis4 mesh window below through the
stack — pinned staging with in-code hash checks → FoldFix fold-flag
quarantine → SheetKeeper topology prior + 4-hypothesis ensemble →
proposal surface + ranked disagreement queue + decision log — with
every stage handoff hash-sealed (a stage refuses a tampered or swapped
input and recovers by re-running from the last sealed stage). The
headline metric is human decisions per verified surface on FRESH sites,
against the same tools run sequentially. Substitutions, stated plainly:
the reconnect inside the ensemble is the Hermite-class fill SheetKeeper
already vendors (the #3120 substitute), not Scrollphase on CT — there
is no Paris 4 CT volume in custody, so no ink claim is made anywhere in
this protocol. One window, not 58 cubes. The topology prior does not
catch local folds; any fold refusal is by seam score, as in the demo.

## Pinned assets (hashed at freeze time from custody)

| asset | bytes | sha256 |
|---|---:|---|
| `foldfix-gate/june-mesh/20260623143441-on-20260411134726-2.4um.tifxyz/x.tif` | 88083206 | `0bbfe97a6da394c64b9fe6d51192fe73429d41d72c334901335409ca7d7b9025` |
| `foldfix-gate/june-mesh/20260623143441-on-20260411134726-2.4um.tifxyz/y.tif` | 88083206 | `f125923a504ba14bfcd6296a57bfaf421dfec0b9cfd2d01921fc3221c8a45009` |
| `foldfix-gate/june-mesh/20260623143441-on-20260411134726-2.4um.tifxyz/z.tif` | 88083206 | `200d2a8f9f3d6287a27ad4418b9ba7f4a9094d9d058ca5d1c8e437d55076b118` |
| `foldfix-gate/june-mesh/20260623143441-on-20260411134726-2.4um.tifxyz/meta.json` | 400 | `b5364f7190c8229288319c541dc1f54c2c0a7fb928a7d8b70c1f213c6e762780` |
| `sheetkeeper-v2/demo/run_demo.py` | 16477 | `7429ea5b4078c98b51ad6b2a89cb36f5c93d13b3fec0c63fe553efe70bfe9a21` |
| `sheetkeeper-v2/core/orchestrator.py` | 8671 | `ecb9701623f55cda3d0f86f82651f31666f378b4aed273c6b22b867a681babe0` |
| `sheetkeeper-v2/core/topology.py` | 16871 | `2f6afbff127d05829dac5f9863c2653f6037ea65267c0a78b9f76f90bc10323f` |
| `sheetkeeper-v2/core/uncertainty.py` | 9051 | `efafb1b50604c1068dbcfd8e91832f71376e7aec1717cf62ade29d9e89fc50f7` |
| `sheetkeeper-v2/core/measurement.py` | 3310 | `c5864ef5ce458a8c85b23b07c96806d6cd3c1eed682e37edb5ad014bef7327a5` |
| `foldfix-shipped/README.md` | 6257 | `e8b8b5eec7a1f1b1e98170ea79e999bcb69de415c6dd62b1de52d28a4096c739` |

June mesh identity: PHercParis4 `20260623143441-w038-045`, 2.4 µm,
grid 2376×9268 (FoldFix gate record). SheetKeeper v0.2 custody:
`~/workspace/vesuvius-builds/sheetkeeper-v2/` (identical to
knightssav/sheetkeeper per the v0.2 publish).

## Fresh carve site (frozen)

- Window: rows [300, 400) × cols [1000, 3350) of the June grid — the
  same shape as the tuned demo window (rows [1560, 1660) × cols
  [5800, 8150)) at a disjoint location. No SheetKeeper estimator,
  threshold, or harness parameter was tuned on this window.
- Mechanical fallback (pre-registered, not tuning): if the window's
  valid-vertex fraction is < 50%, shift the window down by +200 rows
  (same cols) once and record the shift in the run log.
- Leave-out: 6 holes of 2×8 vertices, positions drawn with
  `numpy.random.default_rng(20261229)` uniformly over interior window
  coordinates (16-vertex margin), drawn before the run and recorded in
  the run's freeze echo. Carved vertices are the held-out labels.
- Estimator and τ = 0.90 frozen as shipped in SheetKeeper v0.2
  (harness PROTOCOL.md). No re-tuning after seeing outcomes.

## Arms

- **Arm A (baseline):** the sequential tools chain on the same fresh
  window — SheetKeeper's Baseline B construction (the demo's
  `sequential_chain`): every disagreement / refusal / abstention site
  is presented to the operator.
- **Arm B:** ONE PASS as above (same components, Executor-sealed
  handoffs, SheetKeeper's ranked queue decides what is presented).

## Metrics

- **Interventions, deduped**: intervention regions that share >= 1
  vertex are merged and counted once (one region = one decision).
  Both arms counted by the same dedupe rule.
- **Intervention reduction**: 1 − (Arm B deduped / Arm A deduped) on
  the fresh window's leave-out cube; the main-cube rates are reported
  only where verified area is defined (never 0/∞ at zero area).
- **Verified-correct area** at equal interventions, and interventions
  per verified cm² on held-out labels only.
- **Unanimous-wrong**: leave-out elements pre-accepted by all
  hypotheses yet wrong by > 1 voxel — counted as losses in the
  headline table for both arms, not footnoted.
- **Tamper**: flip one byte in the stage-1 (quarantine) output;
  the next stage must refuse; recovery re-runs from the last sealed
  stage and must reproduce the proposal exactly (coordinate arrays
  compared bitwise).
- **Cold wall-clock**: fresh clone → proposal, recorded.

## Kill gate (any one demotes One Pass)

- Deduped intervention reduction < 40% on the fresh site (headline
  threshold 50%; the exact number is printed either way).
- Unanimous-wrong rate worse than Arm A's presented-site error rate.
- Verified area lower than Arm A at equal interventions.
- Fresh-clone cold run fails, or the run needs any custody path
  (mesh path is an argument; pins are checked by code).
- Tamper at any handoff is silently accepted.

## Honest losses carried in (not re-shipped as wins)

The prior demo numbers (16 vs 91 interventions) are the tuned-site
predecessor and are cited only as such. SheetKeeper's headline
conflation (81.8% pooled vs 82.4% leave-out) is not repeated: this
protocol reports the leave-out cube and the main cube separately,
deduped, with unanimous-wrong in the same table.
