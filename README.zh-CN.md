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

## 七个工具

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
factoryio-scene validate <scene> --sarif [FILE|-]   # 输出 SARIF 2.1.0 供 CI 使用
factoryio-scene mcp
```

退出码：`0` 成功 · `1` 失败 · `2` 断言失败（`values --check`）。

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
