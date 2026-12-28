"""Zero-dependency MCP server (stdio JSON-RPC 2.0) for Factory I/O scenes.

Run with::

    python -m factoryio_scene.mcp_server

The server exposes thirteen tools; every tool returns a JSON object with an
``ok`` flag so an agent can branch on it.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Optional

from . import faults as faults_mod
from . import scene as scene_mod
from . import values as values_mod
from .crosscheck import crosscheck_scene
from .diff import diff_scenes, render as render_diff
from .history import load as load_history
from .patch import apply_actions
from .pipeline import load_plan, run_pipeline
from .snapshot import create_snapshot
from .validate import DEFAULT_DRIVER, collect_issues

SERVER_NAME = "factoryio-scene-mcp"
SERVER_VERSION = "0.5.0"
PROTOCOL_VERSION = "2024-11-05"

DEFAULT_SCENE = os.environ.get("FACTORYIO_SCENE", "ProductionLine_Full.factoryio")


def _resolve(path: Optional[str]) -> str:
    return os.path.abspath(path or DEFAULT_SCENE)


# --------------------------------------------------------------------- tools

def tool_read_scene(path: Optional[str] = None) -> dict:
    p = _resolve(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": "scene file not found: %s" % p}
    text = scene_mod.read_text(p)
    drivers = scene_mod.split_drivers(text)
    target = next((d for d in drivers if d[0] == DEFAULT_DRIVER), None)
    return {
        "ok": True,
        "scene": p,
        "sha256": scene_mod.sha256(p),
        "size": os.path.getsize(p),
        "emitters": scene_mod.emitter_intervals(text),
        "forced_count": len(scene_mod.forced_tags(text)),
        "target_driver": target[0] if target else None,
    }


def tool_validate_scene(path: Optional[str] = None, driver: Optional[str] = None) -> dict:
    r = collect_issues(_resolve(path), driver or DEFAULT_DRIVER)
    return {
        "ok": r["ok"],
        "scene": r["scene"],
        "sha256": r["sha256"],
        "issues": r["issues"],
        "error_count": len([i for i in r["issues"] if i["level"] == "error"]),
        "warn_count": len([i for i in r["issues"] if i["level"] == "warn"]),
    }


def tool_list_tags(path: Optional[str] = None) -> dict:
    p = _resolve(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": "scene file not found: %s" % p}
    text = scene_mod.read_text(p)
    tags = scene_mod.parse_tags(text)
    bound_keys = set()
    for name, body in scene_mod.split_drivers(text):
        if name != DEFAULT_DRIVER:
            continue
        import re
        for m in re.finditer(r'<Bit(?:Output|Input)\d+ PointIOKey="([^"]+)"', body):
            bound_keys.add(m.group(1))
    forced_keys = {t["name"] for t in scene_mod.forced_tags(text)}

    out = []
    for (kind, addr), (name, key) in sorted(tags.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        out.append({
            "name": name,
            "kind": kind.lower(),
            "address": addr,
            "plc": values_mod.plc_addr(kind.lower(), addr),
            "bound": key in bound_keys,
            "forced": name in forced_keys,
        })
    return {"ok": True, "scene": p, "count": len(out), "tags": out}


def tool_detect_loaded_scene() -> dict:
    """Compare the working copy with the ``Documents/Factory IO/My Scenes`` copy."""
    workspace = _resolve(None)
    my_scenes = os.path.join(
        os.path.expanduser("~"), "Documents", "Factory IO", "My Scenes",
        os.path.basename(workspace),
    )
    info = {"workspace": None, "my_scenes": None}
    for key, path in (("workspace", workspace), ("my_scenes", my_scenes)):
        if os.path.isfile(path):
            import datetime
            info[key] = {
                "path": path,
                "sha256": scene_mod.sha256(path),
                "size": os.path.getsize(path),
                "mtime": datetime.datetime.fromtimestamp(
                    os.path.getmtime(path)).strftime("%Y-%m-%d %H:%M:%S"),
            }
    same = bool(info["workspace"] and info["my_scenes"]
                and info["workspace"]["sha256"] == info["my_scenes"]["sha256"])
    if info["my_scenes"] and not same:
        hint = ("The two files differ. If Factory I/O behaves unexpectedly, it is "
                "probably loading the My Scenes copy — use File > Open and point it "
                "at the workspace file.")
    elif info["my_scenes"]:
        hint = "Both files are identical."
    else:
        hint = "No copy found under Documents/Factory IO/My Scenes."
    return {"ok": True, "identical": same, "hint": hint, **info}


def tool_patch_scene(actions, path: Optional[str] = None, driver: Optional[str] = None,
                     dry_run: bool = True) -> dict:
    p = _resolve(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": "scene file not found: %s" % p}
    try:
        result = apply_actions(p, actions, driver or DEFAULT_DRIVER, dry_run=bool(dry_run))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    result["hint"] = ("dry_run: nothing was written." if dry_run
                      else "Written. Reload the scene in Factory I/O to apply.")
    return result


def tool_snapshot_scene(path: Optional[str] = None, note: str = "",
                        out_dir: Optional[str] = None) -> dict:
    p = _resolve(path)
    if not os.path.isfile(p):
        return {"ok": False, "error": "scene file not found: %s" % p}
    return create_snapshot(p, out_dir=out_dir, note=note)


def tool_read_values(base: Optional[str] = None, check: bool = False) -> dict:
    try:
        return values_mod.fetch_summary(base=base, check=check)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": "cannot reach Factory I/O Web API (%s): %s" % (base or values_mod.DEFAULT_BASE, exc),
            "hint": "enable it in the Factory I/O console: app.web_server = True",
        }


def tool_diff_scene(a: str, b: str, driver: Optional[str] = None) -> dict:
    """Semantic diff between two scene files."""
    try:
        return diff_scenes(_resolve(a), _resolve(b), driver or DEFAULT_DRIVER)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def tool_history(out_dir: Optional[str] = None) -> dict:
    """List snapshots recorded under ``out_dir`` (default ``_snapshots``)."""
    entries = load_history(out_dir)
    return {"ok": True, "count": len(entries), "snapshots": entries}


def tool_crosscheck_tags(path: Optional[str] = None, plc_tags: str = "",
                         driver: Optional[str] = None,
                         strict_names: bool = False) -> dict:
    """Compare the scene tags with the PLC tag table (JSON or CSV)."""
    if not plc_tags:
        return {"ok": False, "error": "plc_tags is required (JSON or CSV tag list)"}
    try:
        return crosscheck_scene(_resolve(path), plc_tags, driver or DEFAULT_DRIVER,
                                strict_names=bool(strict_names))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc),
                "hint": "plc_tags needs 'name' + 'kind'/'direction' + 'address' columns"}


def tool_run_pipeline(plan: str, only: Optional[list] = None,
                      junit: Optional[str] = None) -> dict:
    """Execute a commissioning pipeline plan (stops at the first failure)."""
    try:
        parsed = load_plan(plan)
        result = run_pipeline(parsed, only=only)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    if junit:
        try:
            from .junit import write_report
            write_report(result, junit)
            result["junit"] = os.path.abspath(junit)
        except Exception as exc:  # noqa: BLE001
            result["junit_error"] = str(exc)
    return result


def tool_fault_tag(action: str = "set", tag: str = "", mode: str = "always_off",
                   base: Optional[str] = None, kind: Optional[str] = None,
                   dry_run: bool = True) -> dict:
    """Inject or clear a device fault (always_off = open circuit, always_on = short)."""
    try:
        if action == "clear_all":
            return faults_mod.clear_all_faults(base, dry_run=bool(dry_run))
        if not tag:
            return {"ok": False, "error": "tag is required for action=%r" % (action,)}
        if action == "set":
            return faults_mod.set_fault(tag, mode, base, dry_run=bool(dry_run), kind=kind)
        if action == "clear":
            return faults_mod.clear_fault(tag, mode, base, dry_run=bool(dry_run), kind=kind)
        return {"ok": False, "error": "action must be set / clear / clear_all"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc),
                "hint": "is the Factory I/O Web API enabled? app.web_server = True"}


def tool_force_tag(action: str = "set", tag: str = "", value=True,
                   base: Optional[str] = None, kind: Optional[str] = None,
                   dry_run: bool = True) -> dict:
    """Force a tag value (manual override) or release it back to the PLC."""
    try:
        if not tag:
            return {"ok": False, "error": "tag is required"}
        if action == "set":
            return faults_mod.set_force(tag, value, base, dry_run=bool(dry_run), kind=kind)
        if action == "release":
            return faults_mod.release_force(tag, base, dry_run=bool(dry_run), kind=kind)
        return {"ok": False, "error": "action must be set / release"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc),
                "hint": "is the Factory I/O Web API enabled? app.web_server = True"}


TOOL_FUNCS = {
    "read_scene": tool_read_scene,
    "validate_scene": tool_validate_scene,
    "list_tags": tool_list_tags,
    "detect_loaded_scene": tool_detect_loaded_scene,
    "patch_scene": tool_patch_scene,
    "snapshot_scene": tool_snapshot_scene,
    "read_values": tool_read_values,
    "diff_scene": tool_diff_scene,
    "history": tool_history,
    "crosscheck_tags": tool_crosscheck_tags,
    "run_pipeline": tool_run_pipeline,
    "fault_tag": tool_fault_tag,
    "force_tag": tool_force_tag,
}

TOOLS = [
    {
        "name": "read_scene",
        "description": "Scene overview: emitter intervals, driver I/O config, binding counts, forced tags, SHA-256.",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
    },
    {
        "name": "validate_scene",
        "description": ("Structured validation: forced tags, binding index/address mismatches, "
                        "I/O count coverage. Returns issues[] with machine readable codes."),
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}, "driver": {"type": "string"}}},
    },
    {
        "name": "list_tags",
        "description": "List every binary tag with direction, address, PLC address, bound and forced flags.",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}},
    },
    {
        "name": "detect_loaded_scene",
        "description": ("Compare the working copy with Documents/Factory IO/My Scenes to find out "
                        "which file Factory I/O is likely to load."),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "patch_scene",
        "description": ("Safely patch a scene. actions: emitter(index,min,max) / unforce / "
                        "fix_binding / set_count(in,out). dry_run defaults to true; writes a "
                        "backup, re-validates and rolls back on failure."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "actions": {"type": "array", "items": {"type": "object"}},
                "path": {"type": "string"},
                "driver": {"type": "string"},
                "dry_run": {"type": "boolean"},
            },
            "required": ["actions"],
        },
    },
    {
        "name": "snapshot_scene",
        "description": "Snapshot the scene (and optional extra files) with SHA-256 hashes.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string"}, "note": {"type": "string"}, "out_dir": {"type": "string"}}},
    },
    {
        "name": "read_values",
        "description": ("Read live tag values through the Factory I/O Web API "
                        "(enable with app.web_server = True)."),
        "inputSchema": {"type": "object", "properties": {
            "base": {"type": "string"}, "check": {"type": "boolean"}}},
    },
    {
        "name": "diff_scene",
        "description": ("Semantic diff between two scene files: emitter intervals, forced tags, "
                        "tag addresses, driver point counts and binding order."),
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"},
                           "driver": {"type": "string"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "history",
        "description": "List snapshots recorded under the snapshot directory.",
        "inputSchema": {"type": "object", "properties": {"out_dir": {"type": "string"}}},
    },
    {
        "name": "crosscheck_tags",
        "description": ("Compare scene tags with the PLC tag table (JSON or CSV: name, "
                        "kind, address). Matches by (kind, address) — the pair Factory I/O "
                        "actually exchanges — and reports missing / extra / re-addressed "
                        "tags plus binding index mismatches. Tag names may differ between "
                        "the two tools; strict_names turns that into a warning."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "plc_tags": {"type": "string", "description": "JSON or CSV tag list"},
                "driver": {"type": "string"},
                "strict_names": {"type": "boolean"},
            },
            "required": ["plc_tags"],
        },
    },
    {
        "name": "run_pipeline",
        "description": ("Run a commissioning pipeline plan (JSON): shell / validate / "
                        "crosscheck / values steps, executed in order, stopping at the "
                        "first non-optional failure. Optionally writes a JUnit XML report."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "path to the pipeline plan JSON"},
                "only": {"type": "array", "items": {"type": "string"},
                         "description": "restrict the run to these step ids"},
                "junit": {"type": "string", "description": "write a JUnit XML report here"},
            },
            "required": ["plan"],
        },
    },
    {
        "name": "fault_tag",
        "description": ("Inject or clear a device fault at runtime, WITHOUT touching the "
                        "PLC program: always_off = the wire is cut (open circuit), "
                        "always_on = the wire is shorted. Requires the Factory I/O Web API "
                        "(app.web_server = True). dry_run defaults to true; applied writes "
                        "are read back and appended to the audit log."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["set", "clear", "clear_all"],
                           "description": "set / clear / clear_all"},
                "tag": {"type": "string", "description": "tag name (Factory I/O names are not unique)"},
                "mode": {"type": "string", "enum": ["always_off", "always_on"]},
                "base": {"type": "string"},
                "kind": {"type": "string", "description": "output / input, to disambiguate a name"},
                "dry_run": {"type": "boolean"},
            },
        },
    },
    {
        "name": "force_tag",
        "description": ("Force a tag value at runtime (manual override; the PLC output is "
                        "ignored while forced) or release it back to the PLC. This is NOT a "
                        "fault: use fault_tag for that. dry_run defaults to true."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["set", "release"]},
                "tag": {"type": "string"},
                "value": {"description": "true / false / number"},
                "base": {"type": "string"},
                "kind": {"type": "string"},
                "dry_run": {"type": "boolean"},
            },
            "required": ["tag"],
        },
    },
]


# ------------------------------------------------------------------- protocol

def handle_request(req: dict) -> Optional[dict]:
    method = req.get("method")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = TOOL_FUNCS.get(name)
        if fn is None:
            return {"content": [{"type": "text", "text": "unknown tool: %s" % name}], "isError": True}
        try:
            result = fn(**args)
        except TypeError as exc:
            return {"content": [{"type": "text", "text": "bad arguments: %s" % exc}], "isError": True}
        except Exception as exc:  # noqa: BLE001
            return {"content": [{"type": "text", "text": "failed: %s" % exc}], "isError": True}
        ok = result.get("ok", True) if isinstance(result, dict) else True
        return {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
            "isError": not ok,
        }
    return {"error": {"code": -32601, "message": "method not found: %s" % method}}


def serve_stdio() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            _write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        resp = handle_request(req)
        if resp is None:
            continue
        _write({"jsonrpc": "2.0", "id": req.get("id"), "result": resp})


def _write(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    serve_stdio()
    return 0


if __name__ == "__main__":
    sys.exit(main())
