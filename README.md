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

## Tools (22)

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
| `crosscheck_tags` | **Scene ↔ PLC consistency**: every tag the scene uses vs the PLC tag table — missing, unused, moved, wrong direction, binding index off |
| `run_pipeline` | **Commissioning pipeline**: run a plan (shell / validate / crosscheck / values steps) in order, stop at the first failure; optional JUnit report |
| `fault_tag` | **Inject / clear a device fault at runtime** (`always_off` = open circuit, `always_on` = short circuit) — no PLC change needed; dry-run by default, read-back verified |
| `force_tag` | **Force a tag value** at runtime (manual override) or release it back to the PLC; dry-run by default |
| `analyze_geometry` | **Material-flow topology**: ordered stations, distances, travel times and **suggested delay/hold timer values** for every sorter (pure read) |
| `analyze_timing` | **Sequence vs feed interval**: flags `SEQUENCE_LONGER_THAN_FEED` when a branch's delay+hold outlasts the emitter interval (parts get missed) |
| `check_channels` | **I/O channel health**: flags analogue/numeric inputs that are known not to reach the PLC on this machine (S7-PLCSIM + Factory I/O 2.5.10), plus encoding/coverage warnings |
| `commissioning_session` | **Hash-chained session audit**: `start` (scene hash before) / `step` (lad-import, download, regression...) / `finish` (scene hash after + outcome) / `verify` (detects gaps and tampering) / `recent` |
| `commissioning_report` | **One-shot commissioning report**: scene hash, channel health, geometry + suggested timers, sequence-vs-feed (scene + LAD), LAD validation, optional live regression; returns JSON **and** a Markdown rendering for the thesis |
| `check_sequence_timing` | **Static sequence-vs-feed check**: reads the TON timers from a LAD export, sums delay+hold per branch and compares with the emitter interval; flags `SEQUENCE_LONGER_THAN_FEED` without running Factory I/O |
| `vision_sensor_modes` | **Component knowledge base** (version-bound): VisionSensor mode numbers (All Digital=9), All Digital bit encoding (blue=Bit0, green=Bit2, **metal=Bit1**), PivotArmSorter turn semantics and the gotchas behind real commissioning bugs |
| `regression_sorting` | **Sorting-line regression**: samples live tags and asserts every detected part is pushed by the right arm inside the delay window; reports misses / wrong-arm / late / pending; JUnit report |
| `validate_lad` | **LAD export validation before import**: one Powerrail per network, one `out` per wire, TON Q wired, optional symbol existence — catches what leaves a block inconsistent after a failed import |

---

## Resources

Next to the 22 tools the server exposes **7 read-only MCP resources** (advertised in
`initialize`, served by `resources/list` + `resources/read`). They hold information an
agent needs over and over, so a client can read it without calling a tool:

| URI | Content |
|---|---|
| `factoryio://component/all` | Full Factory I/O component knowledge base |
| `factoryio://component/vision` | VisionSensor modes, numeric codes, All Digital bit encoding |
| `factoryio://component/pivot-arm` | PivotArmSorter level semantics, limits, belt direction |
| `factoryio://channels/capability-matrix` | Analogue/numeric input problems measured on this machine |
| `factoryio://scene/metadata` | Current scene path, SHA-256, size, emitter intervals, forced tags |
| `factoryio://scene/tags` | Current scene tag list with PLC addresses and binding flags |
| `factoryio://scene/geometry` | Material-flow chain, distances, suggested timer values |

Resources are strictly read-only.

---

## Commissioning audit

A tuning cycle is "change scene/LAD → download → reload → regress". `session` records
it in a hash-chained JSONL file (`~/.factoryio-scene/commissioning-audit.jsonl`):

```bash
factoryio-scene session start  <scene> --note "tune arm timing"      # scene hash BEFORE
factoryio-scene session step   <scene> --session ID --step lad-import
factoryio-scene session step   <scene> --session ID --step regression
factoryio-scene session finish <scene> --session ID --outcome pass   # scene hash AFTER
factoryio-scene session verify                                       # chain intact?
```

`verify` reports `CHAIN_BREAK` (a gap or reordering) and `HASH_MISMATCH` (edited entry).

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
factoryio-scene crosscheck <scene> <plc_tags> [--driver NAME] [--strict-names] [--json]
factoryio-scene pipeline <plan.json> [--only ID ...] [--dry-run] [--report out.json] [--junit out.xml] [--json]
factoryio-scene fault    --set TAG [--mode always_off|always_on] [--clear TAG | --clear-all] [--apply] [--json]
factoryio-scene force    --set TAG --value true|false|N [--release TAG] [--apply] [--json]
factoryio-scene geometry <scene> [--belt-speed N] [--json]
factoryio-scene timing   <scene> [--branches JSON] [--json]
factoryio-scene channels <scene> [--driver NAME] [--json]
factoryio-scene lad <block.xml> [--symbols A,B,C] [--json]
factoryio-scene regression [--duration N] [--start] [--apply] [--junit out.xml] [--json]
factoryio-scene vision [--json]
factoryio-scene lad-timing <scene> <block.xml> [--json]
factoryio-scene report <scene> [--plc-tags JSON] [--lad BLOCK.xml] [--out REPORT.md] [--json]
factoryio-scene session start|step|finish|verify|recent [--session ID] [--step NAME] [--audit-file F]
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

## Scene ↔ PLC consistency

`validate_scene` only looks at the scene. `crosscheck` compares it with the **PLC tag
table**, which is where "the driver drives the wrong actuator" bugs actually live.

```bash
factoryio-scene crosscheck scene.factoryio plc_tags.json
factoryio-scene crosscheck scene.factoryio plc_tags.csv --strict-names
```

The PLC side is a plain tag list — no TIA export format to parse:

```json
{"tags": [{"name": "LidsEmitter", "kind": "output", "address": 4}]}
```

```csv
name,kind,address
LidsEmitter,output,4
```

`address` may also be a TIA absolute address (`"Q0.4"`); the kind is then taken from the
letter. Tags are matched by **`(kind, address)`** — the pair Factory I/O actually exchanges.
Tag names usually differ between the two tools (`LidsEmitter` vs `Lids emitter`), so a name
difference is recorded in `name_differences` and only becomes a warning with `--strict-names`.

| Code | Level | Meaning |
|---|---|---|
| `PLC_TAG_MISSING` | error | The scene uses an address the PLC never writes |
| `PLC_ADDRESS_MISMATCH` | error | Same tag name, different address |
| `PLC_KIND_MISMATCH` | error | Same tag name, input on one side, output on the other |
| `PLC_DUPLICATE_ADDRESS` / `PLC_DUPLICATE_NAME` | error | Two PLC tags collide |
| `SCENE_DUPLICATE_ADDRESS` | error | Two scene tags collide |
| `BINDING_INDEX_MISMATCH` | error | Driver binding index ≠ tag address (the `ISS-16` class) |
| `PLC_TAG_EXTRA` | warn | The PLC writes something the scene ignores |
| `PLC_NAME_DIFFERS` | warn | Same address, different name (`--strict-names` only) |

When a tag looks like it simply **moved**, the report pairs it up:

```text
[possible moves — the tag exists, but at another address]
    %Q0.7  Bases center (produce lids)  ->  %Q2.2  BasesCenterProduce   (similarity 0.90)
```

## Commissioning pipeline

Changing a program and reloading the scene is a fixed sequence — doing it by hand is how
one forgotten step turns into an afternoon of "why does nothing move".

```bash
factoryio-scene pipeline commissioning.json --dry-run     # show the plan, run nothing
factoryio-scene pipeline commissioning.json --report run.json
```

```json
{
  "name": "commissioning",
  "steps": [
    {"id": "preflight",  "type": "shell", "run": ["python", "scripts/preflight.py"]},
    {"id": "validate",   "type": "validate", "scene": "scene.factoryio"},
    {"id": "crosscheck", "type": "crosscheck", "scene": "scene.factoryio",
     "plc_tags": "plc_tags.json"},
    {"id": "download",   "type": "shell", "run": ["python", "scripts/download.py"]},
    {"id": "deploy",     "type": "shell", "run": ["python", "scripts/deploy_check.py"],
     "optional": true},
    {"id": "regression", "type": "shell", "run": ["python", "scripts/regression.py"]}
  ]
}
```

Step types: `shell` (any argv command — use it to call a TIA MCP or project script; the
pipeline never touches a GUI), `validate`, `crosscheck`, `values`. The run **stops at the
first non-optional failure** and prints the failing step's output, so you know which step to
re-run. `optional: true` / `continue_on_error: true` soften that per step or per plan.

## Runtime fault injection

`validate_scene` and `crosscheck` inspect *files*. `fault_tag` changes the **running
simulation**, which is what you need to prove that interlocks and alarms actually work.

```bash
# "the lids sensor wire is cut" — the PLC should raise the blockage alarm
factoryio-scene fault --set "Lids at entry" --mode always_off            # dry run
factoryio-scene fault --set "Lids at entry" --mode always_off --apply
factoryio-scene fault --clear "Lids at entry" --mode always_off --apply

# clear every injected fault in one go (safe to call before a test run)
factoryio-scene fault --clear-all --apply
```

Two different operations, and the distinction matters in a report:

| Operation | Meaning | Endpoint |
|---|---|---|
| `fault --mode always_off` | *this device is broken* (open circuit) | `PUT /api/tag/values-alwaysoff` |
| `fault --mode always_on` | *this device is broken* (short circuit) | `PUT /api/tag/values-alwayson` |
| `force --set TAG --value V` | *I am holding this value by hand* (manual override) | `PUT /api/tag/values-force` |
| `force --release TAG` | give control back to the PLC | `PUT /api/tag/values-release` |

Every applied write is **read back** (a `200` does not prove the flag stuck) and appended
to `~/.factoryio-scene/audit.jsonl`. These operations change the running simulation and are
lost when the scene restarts; they never edit the scene file, so `UseForcedValue` in the
file and `isForced` at runtime are unrelated.

Requires Factory I/O **Ultimate** with `app.web_server = True`.

## JUnit reports

```bash
factoryio-scene pipeline commissioning.json --junit report.xml
```

Each step becomes a `<testcase>`; a failed step is a `<failure>` carrying the step's raw
output, and a tolerated (`optional`) failure is a `<skipped>`. Drop the file into any CI
dashboard or paste it into a FAT/SAT table.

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
