# factoryio-scene-mcp

> 一个 MCP 服务器（同时提供 CLI），用来**校验并安全改写 Factory I/O 场景文件**。
> 零依赖，可接入任意 MCP 客户端，也可单独当命令行工具用。

[English](README.md)

---

## 为什么需要它

Factory I/O 的场景文件（`.factoryio`，本质是 XML）里有几类**肉眼极难发现、但会让整条产线"不听 PLC"**的问题：

| 问题 | 现象 | 本工具如何发现 |
|---|---|---|
| **点位被强制**（`UseForcedValue="True"`） | PLC 对该执行器完全失效，它保持上次强制值 | `validate_scene` → `TAG_FORCED` |
| **绑定错位**（点序号 ≠ 标签 `Address`） | 驱动按**点序号**交换 I/O，于是执行器被错误的 PLC 位驱动 | `validate_scene` → `BINDING_MISMATCH` |
| **I/O 点数不足** | `BitOutputCount` 小于实际使用的最大地址，高位点被**静默丢弃** | `validate_scene` → `*_COUNT_TOO_SMALL` |

本工具把这些检查变成 MCP 工具，并支持**带备份、可回滚**的安全改写。

---

## 十一个工具

| 工具 | 作用 |
|---|---|
| `read_scene` | 场景概览：Emitter 间隔、驱动 I/O 配置、绑定数量、强制点数量、SHA-256 |
| `validate_scene` | 结构化问题清单（`TAG_FORCED` / `BINDING_MISMATCH` / `*_COUNT_TOO_SMALL` / `EMITTER_TOO_FAST`） |
| `list_tags` | 所有二进制标签：方向、地址、换算后的 PLC 地址、是否绑定、是否强制 |
| `detect_loaded_scene` | 比对工作区文件与 `Documents/Factory IO/My Scenes` 副本，回答"Factory I/O 到底读的是哪份" |
| `patch_scene` | 安全改写（`emitter` / `unforce` / `fix_binding` / `set_count`）；**默认 dry-run**，写盘前备份、写盘后复验、失败自动回滚 |
| `snapshot_scene` | 场景（及可选附加文件）快照 + SHA-256 |
| `read_values` | 通过 Factory I/O Web API 读取实时标签值（需 `app.web_server = True`） |
| `diff_scene` | 两版场景的**语义** diff：Emitter 间隔、强制点、标签地址、点数、绑定顺序 |
| `history` | `snapshot_scene` 留下的快照时间线 |
| `crosscheck_tags` | **场景 ↔ PLC 一致性**：场景用到的每个点位对比 PLC 标签表 —— 缺失、多余、被挪动、方向错、绑定序号错位 |
| `run_pipeline` | **联调流水线**：按顺序执行一份计划（shell / validate / crosscheck / values 步骤），首步失败即停 |

---

## 快速开始

```bash
# 免安装直接跑
git clone https://github.com/5nahCIvoLaF/factoryio-scene-mcp.git
cd factoryio-scene-mcp
PYTHONPATH=src python -m factoryio_scene.cli validate examples/ProductionLine_Full.factoryio

# 或安装
pip install .
factoryio-scene validate path/to/scene.factoryio
factoryio-scene patch  path/to/scene.factoryio --emitter 1:5:6 --unforce   # 预览
factoryio-scene patch  path/to/scene.factoryio --emitter 1:5:6 --unforce --apply
```

### 接入 MCP 客户端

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

服务通过 stdio 讲 MCP 协议（JSON-RPC 2.0），**无任何第三方依赖**。

---

## 命令行

```text
factoryio-scene validate <scene> [<scene> ...] [--glob 模式] [--driver NAME] [--json] [--sarif [FILE|-]]
factoryio-scene patch    <scene> [--emitter N:MIN:MAX]... [--unforce] [--fix-binding]
                             [--set-count IN:OUT] [--actions JSON] [--apply] [--json]
factoryio-scene snapshot <scene> [--note TEXT] [--out-dir DIR]
factoryio-scene list-snapshots [--out-dir DIR]
factoryio-scene values   [--base URL] [--check] [--expect-file rules.json] [--json]
factoryio-scene diff <a> <b> [--driver NAME] [--json]
factoryio-scene history  [--out-dir DIR] [--json]
factoryio-scene crosscheck <scene> <plc_tags> [--driver NAME] [--strict-names] [--json]
factoryio-scene pipeline <plan.json> [--only ID ...] [--dry-run] [--report out.json] [--json]
factoryio-scene validate <scene> --sarif [FILE|-]   # 输出 SARIF 2.1.0 供 CI 使用
factoryio-scene mcp
```

退出码：`0` 成功 · `1` 失败 · `2` 断言失败（`values --check`）。

---

## 场景 ↔ PLC 点位一致性

`validate_scene` 只看场景本身；`crosscheck` 把场景和 **PLC 标签表**摆在一起比对 —— "驱动把输出点驱动到了错误执行机构"这类问题，根因都在这里。

```bash
factoryio-scene crosscheck scene.factoryio plc_tags.json
factoryio-scene crosscheck scene.factoryio plc_tags.csv --strict-names
```

PLC 侧就是一份普通点位表，不需要解析 TIA 导出格式：

```json
{"tags": [{"name": "LidsEmitter", "kind": "output", "address": 4}]}
```

```csv
name,kind,address
LidsEmitter,output,4
```

`address` 也可以直接写 TIA 绝对地址（`"Q0.4"`），方向由字母决定。比对主键是 **`(方向, 地址)`** —— 这才是 Factory I/O 真正交换的东西。两边命名习惯通常不同（TIA 里 `LidsEmitter`，场景里 `Lids emitter`），所以名称不同只记入 `name_differences`，只有加 `--strict-names` 才会报成告警。

| 代码 | 级别 | 含义 |
|---|---|---|
| `PLC_TAG_MISSING` | error | 场景用了某个地址，PLC 那边根本没有 |
| `PLC_ADDRESS_MISMATCH` | error | 同名标签，地址不同 |
| `PLC_KIND_MISMATCH` | error | 同名标签，一边输入一边输出 |
| `PLC_DUPLICATE_ADDRESS` / `PLC_DUPLICATE_NAME` | error | PLC 侧点位重名或重地址 |
| `SCENE_DUPLICATE_ADDRESS` | error | 场景侧点位重地址 |
| `BINDING_INDEX_MISMATCH` | error | 驱动绑定序号 ≠ 标签地址（就是 `ISS-16` 那一类） |
| `PLC_TAG_EXTRA` | warn | PLC 写了但场景没用的点 |
| `PLC_NAME_DIFFERS` | warn | 同地址不同名（仅 `--strict-names`） |

如果某个点看起来只是**被挪了位置**，报告会直接把两两配对出来：

```text
[possible moves — the tag exists, but at another address]
    %Q0.7  Bases center (produce lids)  ->  %Q2.2  BasesCenterProduce   (similarity 0.90)
```

## 联调流水线

改程序再重载场景是一串固定动作 —— 靠手工做，漏一步就会变成"为什么什么都不动"的半天排查。

```bash
factoryio-scene pipeline commissioning.json --dry-run     # 只打印计划，不执行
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

步骤类型：`shell`（任意 argv 命令 —— 用它调 TIA MCP 或工程脚本；流水线本身**不碰 GUI**）、`validate`、`crosscheck`、`values`。运行**在第一个非 optional 的失败处停下**并打印该步输出，方便直接从这一步重跑。`optional: true` / `continue_on_error: true` 可按步或按整份计划放宽。

---

## 改写动作

```json
[
  {"op": "emitter", "index": 1, "min": 5, "max": 6},
  {"op": "unforce"},
  {"op": "fix_binding"},
  {"op": "set_count", "in": 10, "out": 18}
]
```

`apply_actions()` 始终：

1. 只在内存里改文本（dry-run 绝不落盘）；
2. 写盘前生成 `.bak-<时间戳>` 备份；
3. 写盘后自动复验；
4. 复验失败**自动回滚**。

---

## 与其他项目的关系

| 项目 | 层次 | 关系 |
|---|---|---|
| [TIA Portal Openness MCP](https://github.com/bulaofen0036-coder/TIA_Portal_Openness_MCP) | TIA 工程（块、标签、编译、下载） | **互补**：它改 PLC 程序，本工具改 Factory I/O 场景 |
| [FactoryIO_MCP](https://github.com/silas-ouyang/FactoryIO_MCP) | Modbus 寄存器读写 | **不同层**：它连运行中的仿真，本工具检查场景文件本身 |

---

## 环境要求

- Python 3.9+
- Factory I/O 2.x（Web API 部分需要 **Ultimate** 版并开启 `app.web_server = True`）

## 许可

MIT，见 [LICENSE](LICENSE)。
