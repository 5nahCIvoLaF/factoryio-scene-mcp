# Changelog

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
