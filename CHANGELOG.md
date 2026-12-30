# Changelog

## 0.11.1 — 2026-12-30

Bug fix: `fix_binding` on sparse point indices.

- `fix_binding` anchored the block on `<BitInput0>` / `<BitOutput0>`. When the
  point indices are **sparse** — e.g. the SortingLine scene binds its inputs at
  3..12 and its outputs at 0..11 — the anchor lands on `BitOutput0`, which comes
  *after* the inputs, so the inputs were inserted a second time and the file grew
  from 79 423 B to 80 126 B.
- Fixed by anchoring on the first `<Bit(?:Input|Output)\d+>` line instead.
  Re-running `fix_binding` on a scrambled copy now restores the baseline
  **byte for byte** (same SHA-256, empty diff).
- tests: 182 (unchanged)

## 0.11.0 — 2026-12-30

D1/D2: MCP resources and hash-chained commissioning audit.

- **Resources** (new capability `resources`): 7 read-only URIs
  - `factoryio://component/all` — full component knowledge base
  - `factoryio://component/vision` — VisionSensor modes / numeric codes / bit encoding
  - `factoryio://component/pivot-arm` — PivotArmSorter level semantics + belt direction
  - `factoryio://channels/capability-matrix` — measured analogue-input problems
  - `factoryio://scene/metadata` — path / SHA-256 / size / emitters / forced tags
  - `factoryio://scene/tags` — tag list with PLC addresses and binding flags
  - `factoryio://scene/geometry` — material-flow chain, distances, suggested timers
  - `initialize` now advertises `"resources": {"subscribe": false, "listChanged": false}`
  - added `resources/list`, `resources/templates/list`, `resources/read`
- New MCP tool: `commissioning_session` (22 tools total)
- New CLI command: `session` (`start` / `step` / `finish` / `verify` / `recent`)
- `session.py`: hash-chained JSONL audit at
  `~/.factoryio-scene/commissioning-audit.jsonl`. Each entry carries
  `seq`, `prev` and its own `hash`, so `verify` detects gaps and tampering.
  `start` records the scene hash **before** any change, `finish` records it
  **after**, and the report shows whether the scene actually changed.
- tests: 182 (up from 172)

## 0.10.0 — 2026-12-30

C2: one-shot commissioning report.

- New MCP tool: `commissioning_report` (21 tools total)
- New CLI command: `report`
- Aggregates every **offline** check into one document:
  1. scene path / SHA-256 / size / tag count / emitter interval
  2. channel health (Bit/Int/Numeric/Float in+out, `UseWords`, analogue risk)
  3. material-flow geometry with **suggested delay/hold timers** per sorter
  4. sequence-vs-feed from the scene parameters
  5. sequence-vs-feed read from the LAD timers
  6. LAD structural validation
  7. optional live regression (pass `base` + `regression_duration`)
  8. consolidated issue list with per-source attribution
- Returns structured JSON **and** a thesis-ready Markdown rendering
  (`render_markdown` / `write_report` / `out_md`)
- `plc_tags_path` accepts the tag-table JSON (`items` / `tags` / `declarations`)
- tests: 172 (up from 165)

## 0.9.0 — 2026-12-30

B3: static sequence-vs-feed check.

- New MCP tool: `check_sequence_timing` (20 tools total)
- New CLI command: `lad-timing`
- Reads the TON timers **straight out of a SimaticML LAD export**, sums
  delay + hold per branch (grouped by timer name prefix, e.g. `TS1Delay` +
  `TS1Hold` → `TS1`) and compares with the scene's emitter interval
- Reports `SEQUENCE_LONGER_THAN_FEED` (error) and `SEQUENCE_MARGIN_TIGHT`
  (warn); no Factory I/O run needed
- `parse_time` handles `T#2.2s`, `T#700ms`, `T#1m30s`, `T#1m` (fixed a bug
  where `700ms` was parsed as 700 minutes)
- complements `analyze_timing`: that one takes branch lengths as a parameter,
  this one reads them from the program
- tests: 165 (up from 159)

## 0.8.0 — 2026-12-30

A3: version-bound component knowledge base.

- New MCP tool: `vision_sensor_modes` (19 tools total)
- New CLI command: `vision`
- `vision.py` records knowledge established by decompiling the shipped
  assembly and testing the real scene, with the Factory I/O version attached:
  - **VisionSensor operating modes** (0-based): Blue Base 0 ... Metal Raw 8,
    **All Digital 9**, All Numerical 10, All ID 11 (12 is out of range)
  - **All Digital bit encoding**: blue = Bit0, green = Bit2, **metal = Bit1**
    (metal raw sets Bit0/Bit1/Bit2 together), plus base/lid codes
  - **All Numerical codes**: 0 none, 1 blue raw, 2 green raw, 4 metal raw,
    5/6/7 product bases
  - **PivotArmSorter semantics**: `Turn` is a *level* (swings to the limit while
    TRUE, returns when FALSE), `Reverse` is the **arm belt** direction,
    `armSpeed = 50 deg/s` so a 45 deg swing takes ~0.9 s
  - **Four gotchas** tied to the real failures (reverse-is-belt, turn-is-level,
    all-digital-is-a-binary-code, mode-index-is-zero-based)
- tests: 159 (up from 152)

## 0.7.0 — 2026-12-30

C1: automated sorting-line regression.

- New MCP tool: `regression_sorting` (18 tools total)
- New CLI command: `regression`
- Samples the live tags through the Factory I/O Web API and asserts that
  **every detected part is pushed by the right arm inside the expected delay
  window**:
  - `metal` (Bit0+Bit1+Bit2) → arm 1, window 1.5-4.5 s
  - `blue` / `green` → arm 2, window 3.0-7.0 s
- Reports `misses` (no arm action), `wrong_arm` (metal pushed by arm 2),
  `late` (outside the window) and `pending` (detection too close to the end of
  the sampling window to be judged)
- `start=True` + `dry_run=False` pulses the Start tag first (write path,
  audited like every other write)
- JUnit report via `regression.write_junit` / `--junit out.xml`; pending
  detections become `<skipped>`, misses/wrong-arm/late become `<failure>`
- tests: 152 (up from 146)

## 0.6.0 — 2026-12-30

A1/A2/B1/B2: scene understanding and pre-import validation.

- New MCP tools: `analyze_geometry`, `analyze_timing`, `check_channels`,
  `validate_lad` (17 tools total)
- New CLI commands: `geometry`, `timing`, `channels`, `lad`
- `analyze_geometry`: material-flow topology from the scene XML — ordered
  stations, distances, travel times and **suggested delay/hold timer values**
  for every sorter (calibrated against the SortingLine project)
- `analyze_timing`: compares each branch's sequence length (delay + hold) with
  the emitter interval; `SEQUENCE_LONGER_THAN_FEED` when parts would be missed
- `check_channels`: flags analogue/numeric inputs that are known not to reach
  the PLC on this machine (S7-PLCSIM + Factory I/O 2.5.10, `ISS-28`), plus
  encoding and coverage warnings
- `validate_lad`: structural validation of a SimaticML LAD export **before**
  `ImportPlcBlock` — one Powerrail per network, one `out` per wire, TON Q
  wired, optional symbol existence. Reproduces the exact failure that left
  `FC_SortingControl` inconsistent (`OUT_USED_MULTIPLE_TIMES`)
- tests: 146 (up from 132)

## 0.5.0 — 2026-12-28

A: runtime I/O control and JUnit reports.

- New MCP tools: `fault_tag`, `force_tag` (13 tools total)
- New CLI commands: `fault`, `force`; `pipeline --junit`
- `set_fault` / `clear_fault`: Factory I/O's own **fault injection** —
  `always_off` (open circuit) and `always_on` (short circuit) — so interlocks and
  alarms can be exercised without touching the PLC program
- `set_force` / `release_force`: manual override, distinct from a fault
- every applied write is read back (`200` does not prove the flag stuck) and
  appended to `~/.factoryio-scene/audit.jsonl`
- `clear_all_faults()` for a clean start before a test run
- `junit.to_element` / `write_report`: one `<testcase>` per pipeline step, failed
  steps carry the raw output, tolerated failures become `<skipped>`
- tests: 132 (up from 99)


## 0.4.0 — 2026-12-28

C: scene ↔ PLC consistency check and a declarative commissioning pipeline.

- New MCP tools: `crosscheck_tags`, `run_pipeline` (11 tools total)
- New CLI commands: `crosscheck`, `pipeline`
- `crosscheck_scene()` matches scene tags with the PLC tag table by
  `(kind, address)` — the pair Factory I/O actually exchanges — and reports
  `PLC_TAG_MISSING`, `PLC_ADDRESS_MISMATCH`, `PLC_KIND_MISMATCH`,
  `PLC_TAG_EXTRA`, duplicate names/addresses and `BINDING_INDEX_MISMATCH`
- A moved tag gets a "possible moves" hint pairing the missing scene tag with
  the similar PLC tag at another address (the `ISS-16` fingerprint)
- Tag names may differ between the two tools; `--strict-names` promotes that to
  a warning instead of an informational note
- PLC tag lists can be JSON (`{"tags": [...]}` / `{"outputs": [], "inputs": []}`)
  or CSV (`name,kind,address`); `address` accepts a bit index or `Q0.4`
- `pipeline` runs a JSON plan of `shell` / `validate` / `crosscheck` / `values`
  steps in order and stops at the first non-optional failure
- `scene.parse_tag_list()` keeps duplicate names and addresses visible
  (`parse_tags()` still returns the address-keyed map)
- Tests: 94 (up from 56)


## 0.3.0 — 2026-12-28

M2 wrap-up: batch validation and external assertion rules.

- `validate` accepts multiple scene paths and `--glob`; de-duplicates them
- `--sarif` merges multiple scenes into a single SARIF file
- `values --expect-file rules.json` loads assertion rules from a file
- `examples/rules.json` ships with the project's own rules
- Tests: 56 (up from 51)


## 0.2.0 — 2026-12-28

M2: semantic diff, snapshot history and SARIF export.

- New MCP tools: `diff_scene`, `history` (9 tools total)
- New CLI commands: `diff`, `history`, `validate --sarif`
- `diff_scenes()` compares emitter intervals, forced tags, tag addresses, driver
  point counts and binding order — not just raw text
- `history.load()` turns `_snapshots/` into a timeline
- `to_sarif()` emits SARIF 2.1.0 for CI / code scanning
- Snapshot ids no longer collide when two snapshots are taken in the same second
- Tests: 51 (up from 41)


## 0.1.0 — 2026-12-28

Initial release.

- Seven MCP tools: `read_scene`, `validate_scene`, `list_tags`, `detect_loaded_scene`,
  `patch_scene`, `snapshot_scene`, `read_values`
- CLI: `validate`, `patch`, `snapshot`, `list-snapshots`, `values`, `mcp`
- Validation rules: forced tags, binding index/address mismatch, I/O count coverage,
  emitter interval hint
- Safe patching: dry-run by default, timestamped backup, re-validation, automatic rollback
- Zero third-party dependencies; MCP server implemented on the standard library
- 41 unit tests
