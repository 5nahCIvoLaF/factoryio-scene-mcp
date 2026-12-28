# Changelog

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
