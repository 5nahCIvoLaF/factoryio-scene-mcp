"""Semantic diff between two Factory I/O scene files.

Unlike a text diff, this compares the *meaningful* pieces: emitter intervals,
forced tags, tag addresses, driver point counts and binding order.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from . import scene as scene_mod
from .validate import DEFAULT_DRIVER

_CHANGE_KINDS = (
    "emitter",
    "forced",
    "binding",
    "point_io",
    "current_driver",
    "objects",
    "tag_address",
)


def _prefab_counts(text: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for m in re.finditer(r'<Proxy PrefabName="([^"]+)"', text):
        counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    return counts


def _current_driver(text: str) -> Optional[str]:
    m = re.search(r'<Drivers\s+CurrentDriver="(\d+)"', text)
    return m.group(1) if m else None


def _binding(text: str, driver: str) -> List[dict]:
    drivers = dict(scene_mod.split_drivers(text))
    body = drivers.get(driver)
    if body is None:
        return []
    out = []
    for m in re.finditer(r'<Bit(Output|Input)(\d+) PointIOKey="([^"]+)"', body):
        out.append({"kind": m.group(1).lower(), "index": int(m.group(2)), "key": m.group(3)})
    return out


def _forced_map(text: str) -> Dict[str, bool]:
    return {f["name"]: True for f in scene_mod.forced_tags(text)}


def _tag_map(text: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for m in re.finditer(r'<Binary(?:Output|Input) Name="([^"]+)" Address="(\d+)"', text):
        out[m.group(1)] = int(m.group(2))
    return out


def diff_scenes(path_a: str, path_b: str, driver: str = DEFAULT_DRIVER) -> dict:
    """Compare two scene files and return a structured change list."""
    a = scene_mod.load_scene(path_a)
    b = scene_mod.load_scene(path_b)

    changes: List[dict] = []

    # 1) emitter intervals
    ea = scene_mod.emitter_intervals(a["text"])
    eb = scene_mod.emitter_intervals(b["text"])
    for i in range(max(len(ea), len(eb))):
        left = ea[i] if i < len(ea) else None
        right = eb[i] if i < len(eb) else None
        if left is None or right is None:
            changes.append({"kind": "emitter", "index": i + 1,
                            "field": "presence",
                            "old": left, "new": right})
            continue
        for field in ("min", "max"):
            if left[field] != right[field]:
                changes.append({"kind": "emitter", "index": i + 1, "field": field,
                                "old": left[field], "new": right[field]})

    # 2) forced tags
    fa, fb = _forced_map(a["text"]), _forced_map(b["text"])
    for name in sorted(set(fa) | set(fb)):
        if fa.get(name) != fb.get(name):
            changes.append({"kind": "forced", "name": name,
                            "old": fa.get(name, False), "new": fb.get(name, False)})

    # 3) tag addresses
    ta, tb = _tag_map(a["text"]), _tag_map(b["text"])
    for name in sorted(set(ta) | set(tb)):
        if ta.get(name) != tb.get(name):
            changes.append({"kind": "tag_address", "name": name,
                            "old": ta.get(name), "new": tb.get(name)})

    # 4) driver point counts + binding order
    da = next((d for d in scene_mod.split_drivers(a["text"]) if d[0] == driver), None)
    db = next((d for d in scene_mod.split_drivers(b["text"]) if d[0] == driver), None)
    if da is None or db is None:
        changes.append({"kind": "point_io", "field": "driver_presence",
                        "old": da is not None, "new": db is not None})
    else:
        ca = re.search(r'BitInputCount="(\d+)" BitOutputCount="(\d+)"', da[1])
        cb = re.search(r'BitInputCount="(\d+)" BitOutputCount="(\d+)"', db[1])
        if ca and cb:
            for idx, field in ((1, "bit_input"), (2, "bit_output")):
                if ca.group(idx) != cb.group(idx):
                    changes.append({"kind": "point_io", "field": field,
                                    "old": int(ca.group(idx)), "new": int(cb.group(idx))})
        ba, bb = _binding(a["text"], driver), _binding(b["text"], driver)
        if ba != bb:
            map_a = {(x["kind"], x["index"]): x["key"] for x in ba}
            map_b = {(x["kind"], x["index"]): x["key"] for x in bb}
            for key in sorted(set(map_a) | set(map_b)):
                if map_a.get(key) != map_b.get(key):
                    changes.append({"kind": "binding", "dir": key[0], "index": key[1],
                                    "old": map_a.get(key), "new": map_b.get(key)})

    # 5) current driver
    cda, cdb = _current_driver(a["text"]), _current_driver(b["text"])
    if cda != cdb:
        changes.append({"kind": "current_driver", "old": cda, "new": cdb})

    # 6) object inventory
    pa, pb = _prefab_counts(a["text"]), _prefab_counts(b["text"])
    for name in sorted(set(pa) | set(pb)):
        if pa.get(name, 0) != pb.get(name, 0):
            changes.append({"kind": "objects", "prefab": name,
                            "old": pa.get(name, 0), "new": pb.get(name, 0)})

    by_kind: Dict[str, int] = {}
    for change in changes:
        by_kind[change["kind"]] = by_kind.get(change["kind"], 0) + 1

    return {
        "ok": True,
        "a": {"path": a["path"], "sha256": a["sha256"], "size": a["size"]},
        "b": {"path": b["path"], "sha256": b["sha256"], "size": b["size"]},
        "identical": not changes,
        "summary": {"total": len(changes), "by_kind": by_kind},
        "changes": changes,
    }


def render(diff: dict) -> str:
    """Render a diff dictionary as human readable text."""
    lines = [
        "=" * 74,
        "A: %s  (%s…)" % (diff["a"]["path"], diff["a"]["sha256"][:12]),
        "B: %s  (%s…)" % (diff["b"]["path"], diff["b"]["sha256"][:12]),
        "=" * 74,
    ]
    if diff["identical"]:
        lines.append("No semantic differences.")
        return "\n".join(lines)

    lines.append("Changes: %d  %s" % (diff["summary"]["total"], diff["summary"]["by_kind"]))
    for c in diff["changes"]:
        kind = c["kind"]
        if kind == "emitter":
            lines.append("  [emitter #%s] %s: %s -> %s" % (c["index"], c["field"], c["old"], c["new"]))
        elif kind == "forced":
            lines.append("  [forced] %s: %s -> %s" % (c["name"], c["old"], c["new"]))
        elif kind == "tag_address":
            lines.append("  [address] %s: %s -> %s" % (c["name"], c["old"], c["new"]))
        elif kind == "binding":
            lines.append("  [binding] %s[%s]: %s -> %s"
                         % (c["dir"], c["index"], (c["old"] or "-")[:8], (c["new"] or "-")[:8]))
        elif kind == "point_io":
            lines.append("  [point_io] %s: %s -> %s" % (c["field"], c["old"], c["new"]))
        elif kind == "current_driver":
            lines.append("  [current_driver] %s -> %s" % (c["old"], c["new"]))
        elif kind == "objects":
            lines.append("  [objects] %s: %s -> %s" % (c["prefab"], c["old"], c["new"]))
        else:
            lines.append("  [%s] %s" % (kind, c))
    return "\n".join(lines)
