# factoryio-scene-mcp

> An MCP server (and CLI) that **validates and safely patches Factory I/O scene files**.
> Zero dependencies. Works with any MCP client, or standalone.

[中文文档](README.zh-CN.md)

---

## Why

Factory I/O scene files (`.factoryio`, plain XML) silently hide three classes of bugs that cost
hours to find by eye:

| Problem | Symptom | Detected by |
|---|---|---|
| **Forced tags** — `UseForcedValue="True"` | The PLC has no effect on that actuator; it keeps its last value | `validate_scene` → `TAG_FORCED` |
| **Binding mismatch** — point index ≠ tag `Address` | The driver exchanges I/O by *point index*, so an actuator gets driven by the wrong PLC bit | `validate_scene` → `BINDING_MISMATCH` |
| **I/O count too small** | `BitOutputCount` below the highest used address silently drops points | `validate_scene` → `*_COUNT_TOO_SMALL` |

`factoryio-scene-mcp` turns these checks into MCP tools, and patches scenes with
**backup + re-validation + automatic rollback**.

---

## Tools (7)

| Tool | What it does |
|---|---|
| `read_scene` | Scene overview: emitters, driver I/O config, binding counts, forced count, SHA-256 |
| `validate_scene` | Structured issues (`TAG_FORCED`, `BINDING_MISMATCH`, `*_COUNT_TOO_SMALL`, `EMITTER_TOO_FAST`) |
| `list_tags` | Every binary tag: direction, address, PLC address, bound / forced flags |
| `detect_loaded_scene` | Compares the workspace file with `Documents/Factory IO/My Scenes` — answers "which file is Factory I/O actually loading?" |
| `patch_scene` | Safe patch (`emitter` / `unforce` / `fix_binding` / `set_count`); **dry-run by default**, backup + re-validate + rollback |
| `snapshot_scene` | Snapshot the scene (and optional extra files) with SHA-256 hashes |
| `read_values` | Live tag values through the Factory I/O Web API (`app.web_server = True`) |
| `diff_scene` | **Semantic diff** between two scenes: emitter intervals, forced tags, tag addresses, point counts, binding order |
| `history` | Snapshot timeline recorded by `snapshot_scene` |

---

## Quick start

```bash
# run without installing
git clone https://github.com/5nahCIvoLaF/factoryio-scene-mcp.git
cd factoryio-scene-mcp
PYTHONPATH=src python -m factoryio_scene.cli validate examples/ProductionLine_Full.factoryio

# or install
pip install .
factoryio-scene validate path/to/scene.factoryio
factoryio-scene patch  path/to/scene.factoryio --emitter 1:5:6 --unforce   # dry run
factoryio-scene patch  path/to/scene.factoryio --emitter 1:5:6 --unforce --apply
```

### MCP client configuration

```json
{
  "mcpServers": {
    "factoryio-scene": {
      "command": "factoryio-scene",
      "args": ["mcp"]
    }
  }
}
```

The server speaks MCP over stdio (JSON-RPC 2.0) and has **no third-party dependencies**.

---

## CLI reference

```text
factoryio-scene validate <scene> [<scene> ...] [--glob PATTERN] [--driver NAME] [--json] [--sarif [FILE|-]]
factoryio-scene patch    <scene> [--emitter N:MIN:MAX]... [--unforce] [--fix-binding]
                             [--set-count IN:OUT] [--actions JSON] [--apply] [--json]
factoryio-scene snapshot <scene> [--note TEXT] [--out-dir DIR]
factoryio-scene list-snapshots [--out-dir DIR]
factoryio-scene values   [--base URL] [--check] [--expect-file rules.json] [--json]
factoryio-scene diff <a> <b> [--driver NAME] [--json]
factoryio-scene history  [--out-dir DIR] [--json]
factoryio-scene validate <scene> --sarif [FILE|-]   # SARIF 2.1.0 for CI
factoryio-scene mcp
```

Exit codes: `0` success · `1` failure · `2` assertion failed (`values --check`).

---

## Batch validation

```bash
# several scenes at once (de-duplicated), fail if any of them has errors
factoryio-scene validate scenes/*.factoryio
factoryio-scene validate --glob "FactoryIO_Scenes/*.factoryio" --sarif results.sarif
```

## Assertion rules

```bash
factoryio-scene values --check --expect-file examples/rules.json
```

```json
{"rules": [{"plc": "%Q0.7", "expect": false, "desc": "bases center produces bases"}]}
```

## CI friendly

```bash
factoryio-scene validate scene.factoryio --sarif results.sarif   # upload to code scanning
```

## Patch actions

```json
[
  {"op": "emitter", "index": 1, "min": 5, "max": 6},
  {"op": "unforce"},
  {"op": "fix_binding"},
  {"op": "set_count", "in": 10, "out": 18}
]
```

`apply_actions()` always:

1. works on the decoded text (a dry run never touches the file),
2. writes a `.bak-<timestamp>` copy before touching the original,
3. re-runs validation after writing, and
4. restores the backup automatically when validation fails.

---

## Relationship with other projects

| Project | Layer | Relationship |
|---|---|---|
| [TIA Portal Openness MCP](https://github.com/bulaofen0036-coder/TIA_Portal_Openness_MCP) | TIA project (blocks, tags, compile, download) | **Complementary** — it edits the PLC program, this edits the Factory I/O scene |
| [FactoryIO_MCP](https://github.com/silas-ouyang/FactoryIO_MCP) | Modbus register read/write | **Different layer** — it talks to a running simulation; this inspects the scene file itself |

---

## Requirements

- Python 3.9+
- Factory I/O 2.x (the Web API part needs **Ultimate** and `app.web_server = True`)

## License

MIT — see [LICENSE](LICENSE).
