"""Validation rules for Factory I/O scene files.

All checks return structured ``issues`` so the result can be consumed by a
CLI, an MCP client or CI (SARIF in the future).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import List, Optional

from . import scene as scene_mod

DEFAULT_DRIVER = "SiemensS7PLCSIM"

_POINT_IO_RE = re.compile(r'<PointIOCount BitInputCount="(\d+)" BitOutputCount="(\d+)"')


def collect_issues(path: str, driver: str = DEFAULT_DRIVER) -> dict:
    """Run every check against *path* and return a structured report.

    Issue ``code`` values:
      ``FILE_NOT_FOUND`` / ``DECODE_ERROR`` / ``XML_INVALID`` /
      ``TAG_FORCED`` / ``BINDING_MISMATCH`` / ``*_COUNT_TOO_SMALL`` /
      ``EMITTER_TOO_FAST`` / ``DRIVER_NOT_FOUND`` / ``NO_POINT_IO_COUNT``
    """
    result: dict = {
        "ok": False,
        "scene": path,
        "size": 0,
        "sha256": "",
        "xml_ok": False,
        "emitters": [],
        "forced": [],
        "drivers": [],
        "target": {},
        "issues": [],
    }

    try:
        meta = scene_mod.load_scene(path)
    except (OSError, FileNotFoundError) as exc:
        result["issues"].append({"level": "error", "code": "FILE_NOT_FOUND", "detail": str(exc)})
        return result

    text = meta["text"]
    result["size"] = meta["size"]
    result["sha256"] = meta["sha256"]

    try:
        ET.fromstring(text.encode("utf-8"))
        result["xml_ok"] = True
    except Exception as exc:  # noqa: BLE001
        result["issues"].append({"level": "error", "code": "XML_INVALID", "detail": str(exc)})
        return result

    tags = scene_mod.parse_tags(text)
    key2tag = {key: (kind, addr, name) for (kind, addr), (name, key) in tags.items()}

    for emitter in scene_mod.emitter_intervals(text):
        item = dict(emitter)
        if item["max"] <= 2:
            item["hint"] = "emitters fire faster than typical CNC cycle (lids 6s / bases 3s)"
            result["issues"].append({
                "level": "warn",
                "code": "EMITTER_TOO_FAST",
                "detail": "Emitter #%d interval %d~%ds" % (item["index"], item["min"], item["max"]),
            })
        result["emitters"].append(item)

    for forced in scene_mod.forced_tags(text):
        result["forced"].append(forced)
        result["issues"].append({
            "level": "error",
            "code": "TAG_FORCED",
            "detail": "%s is forced (PLC has no effect)" % forced["name"],
        })

    drivers = scene_mod.split_drivers(text)
    if not drivers:
        result["issues"].append({"level": "error", "code": "NO_DRIVERS",
                                 "detail": "no <Drivers> section found"})
        return result

    target_body: Optional[str] = None
    for name, body in drivers:
        count = _POINT_IO_RE.search(body)
        outs = re.findall(r'<BitOutput(\d+) PointIOKey="([^"]+)"', body)
        ins = re.findall(r'<BitInput(\d+) PointIOKey="([^"]+)"', body)
        result["drivers"].append({
            "name": name,
            "bit_input": int(count.group(1)) if count else None,
            "bit_output": int(count.group(2)) if count else None,
            "bound_input": len(ins),
            "bound_output": len(outs),
        })
        if name == driver:
            target_body = body

    if target_body is None:
        result["issues"].append({"level": "error", "code": "DRIVER_NOT_FOUND",
                                 "detail": "driver %s not present in scene" % driver})
        return result

    count = _POINT_IO_RE.search(target_body)
    if not count:
        result["issues"].append({"level": "error", "code": "NO_POINT_IO_COUNT",
                                 "detail": "%s has no PointIOCount" % driver})
        return result

    in_cnt, out_cnt = int(count.group(1)), int(count.group(2))
    outs = [(int(i), k) for i, k in re.findall(r'<BitOutput(\d+) PointIOKey="([^"]+)"', target_body)]
    ins = [(int(i), k) for i, k in re.findall(r'<BitInput(\d+) PointIOKey="([^"]+)"', target_body)]

    for kind, pairs in (("output", outs), ("input", ins)):
        for idx, key in pairs:
            tag = key2tag.get(key)
            if tag is None:
                detail = "not bound to any scene tag"
            elif tag[1] != idx:
                detail = "%s (Address=%d)" % (tag[2], tag[1])
            else:
                continue
            result["issues"].append({
                "level": "error",
                "code": "BINDING_MISMATCH",
                "detail": "Bit%s%-3d -> %s" % (kind.capitalize(), idx, detail),
            })

    max_in = max([a for (k, a) in tags if k == "Input"], default=-1)
    max_out = max([a for (k, a) in tags if k == "Output"], default=-1)
    coverage = {
        "input": {"count": in_cnt, "need": max_in + 1, "ok": in_cnt >= max_in + 1},
        "output": {"count": out_cnt, "need": max_out + 1, "ok": out_cnt >= max_out + 1},
    }
    if not coverage["input"]["ok"]:
        result["issues"].append({"level": "error", "code": "INPUT_COUNT_TOO_SMALL",
                                 "detail": "BitInputCount=%d < required %d" % (in_cnt, max_in + 1)})
    if not coverage["output"]["ok"]:
        result["issues"].append({"level": "error", "code": "OUTPUT_COUNT_TOO_SMALL",
                                 "detail": "BitOutputCount=%d < required %d" % (out_cnt, max_out + 1)})

    result["target"] = {
        "driver": driver,
        "point_io": {"bit_input": in_cnt, "bit_output": out_cnt},
        "bound": {"input": len(ins), "output": len(outs)},
        "coverage": coverage,
    }
    result["ok"] = not any(i["level"] == "error" for i in result["issues"])
    return result


def render(result: dict) -> str:
    """Render a report dictionary as human readable text."""
    lines: List[str] = []
    lines.append("=" * 74)
    lines.append("Scene: %s" % result["scene"])
    lines.append("Size : %d bytes   SHA-256: %s…" % (result["size"], result["sha256"][:16]))
    lines.append("=" * 74)
    lines.append("[XML] %s" % ("OK" if result["xml_ok"] else "INVALID"))

    lines.append("\n[1] Emitter intervals")
    if not result["emitters"]:
        lines.append("    (none)")
    for e in result["emitters"]:
        lines.append("    Emitter #%d: %ss ~ %ss%s" % (
            e["index"], e["min"], e["max"], ("  <- " + e["hint"]) if e.get("hint") else ""))

    lines.append("\n[2] Forced tags")
    if result["forced"]:
        for f in result["forced"]:
            lines.append("    [error] %s %s addr=%s value=%s"
                         % (f["kind"], f["name"], f["address"], f["forced_value"]))
    else:
        lines.append("    [OK] none")

    lines.append("\n[3] Drivers")
    for d in result["drivers"]:
        if not (d["bound_input"] or d["bound_output"]):
            continue
        mark = " <== target" if result["target"].get("driver") == d["name"] else ""
        lines.append("    %-26s in=%-3s out=%-3s bound in=%-3d out=%-3d%s" % (
            d["name"], d["bit_input"], d["bit_output"],
            d["bound_input"], d["bound_output"], mark))

    t = result["target"]
    if t:
        lines.append("\n[4] Target driver %s" % t["driver"])
        lines.append("    PointIOCount: BitInput=%s BitOutput=%s"
                     % (t["point_io"]["bit_input"], t["point_io"]["bit_output"]))
        lines.append("    bound: input=%d output=%d" % (t["bound"]["input"], t["bound"]["output"]))
        for kind in ("input", "output"):
            c = t["coverage"][kind]
            lines.append("    coverage %s: %s (count=%d, need=%d)"
                         % (kind, "OK" if c["ok"] else "TOO SMALL", c["count"], c["need"]))

    lines.append("\n[5] Issues")
    if not result["issues"]:
        lines.append("    (none)")
    for i in result["issues"]:
        lines.append("    [%-5s] %-22s %s" % (i["level"].upper(), i["code"], i["detail"]))

    errors = len([i for i in result["issues"] if i["level"] == "error"])
    lines.append("\n" + "=" * 74)
    lines.append("Result: %s" % ("PASS" if result["ok"] else "FAIL (%d error(s))" % errors))
    return "\n".join(lines)


# --------------------------------------------------------------------- SARIF

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

_RULE_HELP = {
    "FILE_NOT_FOUND": "Scene file does not exist",
    "DECODE_ERROR": "Scene file is not valid UTF-8",
    "XML_INVALID": "Scene file is not well-formed XML",
    "TAG_FORCED": "A tag is forced: Factory I/O ignores the PLC for it",
    "BINDING_MISMATCH": "Binding point index does not match the tag Address",
    "INPUT_COUNT_TOO_SMALL": "BitInputCount does not cover the highest used input address",
    "OUTPUT_COUNT_TOO_SMALL": "BitOutputCount does not cover the highest used output address",
    "EMITTER_TOO_FAST": "Emitter interval is shorter than the typical processing cycle",
    "DRIVER_NOT_FOUND": "The requested driver is not present in the scene",
    "NO_DRIVERS": "The scene has no <Drivers> section",
    "NO_POINT_IO_COUNT": "The driver has no PointIOCount element",
}


def to_sarif(result: dict, uri: str = "scene.factoryio", tool_version: str = "0.1.0") -> dict:
    """Convert a validation report into SARIF 2.1.0 (for CI / code scanning)."""
    level_map = {"error": "error", "warn": "warning", "info": "note"}
    rules = {}
    results = []
    for issue in result.get("issues", []):
        code = issue["code"]
        level = level_map.get(issue["level"], "note")
        if code not in rules:
            rules[code] = {
                "id": code,
                "name": code,
                "shortDescription": {"text": _RULE_HELP.get(code, code)},
                "defaultConfiguration": {"level": level},
            }
        results.append({
            "ruleId": code,
            "level": level,
            "message": {"text": issue["detail"]},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": 1},
                }
            }],
        })
    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "factoryio-scene-mcp",
                    "version": tool_version,
                    "informationUri": "https://github.com/5nahCIvoLaF/factoryio-scene-mcp",
                    "rules": list(rules.values()),
                }
            },
            "results": results,
        }],
    }
