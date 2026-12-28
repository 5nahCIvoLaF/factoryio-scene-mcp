# Changelog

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
