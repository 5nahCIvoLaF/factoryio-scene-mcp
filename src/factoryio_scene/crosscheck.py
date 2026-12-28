"""Cross-check Factory I/O scene tags against the PLC tag table.

The scene and the PLC program are edited independently, so they drift apart:
a tag is renamed in TIA, an address is re-used by another device, or a binding
index stops matching the address it points at (``ISS-16``).  This module
compares the two sources **by ``(kind, address)``** — the pair Factory I/O
actually exchanges — and reports every divergence with a machine readable
code.  Tag *names* usually differ between the two tools (``LidsEmitter`` in
TIA vs ``Lids emitter`` in the scene), so a name difference is recorded but is
not an error unless ``strict_names`` is enabled.

The PLC side is a plain tag list, either JSON or CSV, so the module does not
depend on any TIA Portal export format::

    // JSON
    {"tags": [{"name": "Lids emitter", "kind": "output", "address": 7}]}
    {"outputs": [{"name": "Lids emitter", "address": 7}],
     "inputs":  [{"name": "Start", "address": 0}]}

    // CSV
    name,kind,address
    Lids emitter,output,7
    Start,input,0

``address`` may be a Factory I/O bit index (``7``) or a TIA absolute address
(``"Q0.7"`` / ``"%Q0.7"``); the kind is then taken from the letter.
"""

from __future__ import annotations

import csv
import json
import os
import re
from typing import Dict, List, Optional, Tuple

from . import scene as scene_mod
from .validate import DEFAULT_DRIVER

_PLC_ADDR_RE = re.compile(r"^%?([QI])\s*(\d+)\.(\d+)$", re.I)
_BIT_BINDING_RE = re.compile(r'<Bit(Output|Input)(\d+) PointIOKey="([^"]+)"')

_KIND_ALIASES = {
    "output": "output", "outputs": "output", "out": "output", "o": "output", "q": "output",
    "input": "input", "inputs": "input", "in": "input", "i": "input",
}

CODES = {
    "PLC_TAG_MISSING": ("error", "Scene tag has no counterpart in the PLC tag table"),
    "PLC_TAG_EXTRA": ("warn", "PLC tag is not used by the scene"),
    "PLC_ADDRESS_MISMATCH": ("error", "Same tag name, different address in scene and PLC"),
    "PLC_KIND_MISMATCH": ("error", "Same tag name, different direction in scene and PLC"),
    "PLC_NAME_DIFFERS": ("warn", "Same address, different tag name (strict mode only)"),
    "PLC_DUPLICATE_NAME": ("error", "Two PLC tags share a name"),
    "PLC_DUPLICATE_ADDRESS": ("error", "Two PLC tags share an address"),
    "SCENE_DUPLICATE_NAME": ("warn", "Two scene tags share a name"),
    "SCENE_DUPLICATE_ADDRESS": ("error", "Two scene tags share an address"),
    "BINDING_INDEX_MISMATCH": ("error", "Driver binding index does not match the tag address"),
}


# ------------------------------------------------------------------ addresses

def parse_address(value) -> Tuple[Optional[str], Optional[int]]:
    """Return ``(kind, bit_index)`` from an int or a ``Q0.7``-style string."""
    if isinstance(value, bool):
        raise ValueError("address must not be a boolean")
    if isinstance(value, int):
        return None, value
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return None, int(text)
        m = _PLC_ADDR_RE.match(text)
        if not m:
            raise ValueError("cannot parse address %r" % (value,))
        kind = "output" if m.group(1).upper() == "Q" else "input"
        return kind, int(m.group(2)) * 8 + int(m.group(3))
    raise ValueError("cannot parse address %r" % (value,))


def plc_text(kind: str, address: int) -> str:
    """``("output", 7)`` -> ``"%Q0.7"``."""
    prefix = "Q" if kind == "output" else "I"
    return "%%%s%d.%d" % (prefix, address // 8, address % 8)


def _normalize_kind(value) -> Optional[str]:
    if value is None:
        return None
    return _KIND_ALIASES.get(str(value).strip().lower())


# --------------------------------------------------------------- PLC tag list

def _coerce_entry(raw: dict, default_kind: Optional[str] = None) -> dict:
    name = raw.get("name") or raw.get("tag") or raw.get("label")
    if not name:
        raise ValueError("tag entry without a name: %r" % (raw,))
    kind = _normalize_kind(raw.get("kind") or raw.get("direction") or raw.get("dir")) or default_kind
    addr_value = raw.get("address", raw.get("addr", raw.get("plc")))
    if addr_value is None:
        raise ValueError("tag %r has no address" % (name,))
    addr_kind, address = parse_address(addr_value)
    kind = addr_kind or kind
    if kind not in ("output", "input"):
        raise ValueError("tag %r needs kind output|input" % (name,))
    return {"name": name, "kind": kind, "address": address, "plc": plc_text(kind, address)}


def _load_json(path: str) -> List[dict]:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, dict):
        if "tags" in data:
            entries = [(t, None) for t in data["tags"]]
        else:
            entries = []
            for key, kind in (("outputs", "output"), ("inputs", "input")):
                for item in data.get(key, []):
                    entries.append((item, kind))
            if not entries:
                raise ValueError("JSON object needs 'tags' or 'outputs'/'inputs'")
    elif isinstance(data, list):
        entries = [(t, None) for t in data]
    else:
        raise ValueError("PLC tag file must be a list or an object")
    return [_coerce_entry(raw, kind) for raw, kind in entries]


def _load_csv(path: str) -> List[dict]:
    out: List[dict] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            raise ValueError("CSV file is empty")
        fields = {name.strip().lower(): name for name in reader.fieldnames if name}
        name_col = fields.get("name") or fields.get("tag")
        addr_col = fields.get("address") or fields.get("addr") or fields.get("plc")
        kind_col = fields.get("kind") or fields.get("direction")
        if not name_col or not addr_col:
            raise ValueError("CSV needs at least 'name' and 'address' columns")
        for row in reader:
            raw = {"name": row.get(name_col), "address": row.get(addr_col)}
            if kind_col:
                raw["kind"] = row.get(kind_col)
            if raw["name"] is None or raw["address"] is None:
                continue
            out.append(_coerce_entry(raw))
    return out


def load_plc_tags(path: str) -> List[dict]:
    """Load a PLC tag list from JSON or CSV (extension decides the parser)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".tsv"):
        return _load_csv(path)
    return _load_json(path)


# ------------------------------------------------------------------ crosscheck

def _scene_tags(text: str) -> List[dict]:
    """Scene tags as a list, keeping duplicate names and addresses visible."""
    out = []
    for kind, addr, name, key in scene_mod.parse_tag_list(text):
        out.append({
            "name": name,
            "kind": kind.lower(),
            "address": addr,
            "key": key,
            "plc": plc_text(kind.lower(), addr),
        })
    return out


def _similarity(a: str, b: str) -> float:
    """Compare two tag names ignoring case, spaces and punctuation."""
    from difflib import SequenceMatcher

    def norm(text: str) -> str:
        return re.sub(r"[^a-z0-9]", "", text.lower())

    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def _possible_moves(missing: List[dict], extra: List[dict]) -> List[dict]:
    """Pair up missing scene tags with unused PLC tags of a similar name.

    This is the fingerprint of ``ISS-16``: the tag still exists in the PLC
    table, but under another address.
    """
    remaining = list(extra)
    moves: List[dict] = []
    for tag in missing:
        best, best_ratio = None, 0.6
        for candidate in remaining:
            if candidate["kind"] != tag["kind"]:
                continue
            ratio = _similarity(tag["name"], candidate["name"])
            if ratio > best_ratio:
                best, best_ratio = candidate, ratio
        if best is None:
            continue
        remaining.remove(best)
        moves.append({
            "kind": tag["kind"],
            "scene": tag["name"],
            "scene_address": tag["plc"],
            "plc": best["name"],
            "plc_address": best["plc"],
            "similarity": round(best_ratio, 3),
        })
    return moves


def _binding_mismatches(text: str, driver: str, key2tag: Dict[str, dict]) -> List[dict]:
    drivers = dict(scene_mod.split_drivers(text))
    body = drivers.get(driver)
    if body is None:
        return []
    out = []
    for m in _BIT_BINDING_RE.finditer(body):
        kind, index, key = m.group(1).lower(), int(m.group(2)), m.group(3)
        tag = key2tag.get(key)
        if tag is None:
            out.append({"kind": kind, "index": index, "tag": None,
                        "detail": "binding %s[%d] -> no scene tag" % (kind, index)})
        elif tag["address"] != index:
            out.append({"kind": kind, "index": index, "tag": tag["name"],
                        "detail": "binding %s[%d] -> %s (address %d)"
                                  % (kind, index, tag["name"], tag["address"])})
    return out


def crosscheck_tags(scene_path: str, plc_tags: List[dict],
                    driver: str = DEFAULT_DRIVER, strict_names: bool = False) -> dict:
    """Compare *scene_path* against an already loaded PLC tag list.

    Tags are matched by ``(kind, address)`` — the address is what Factory I/O
    actually exchanges.  A different tag name at the same address is recorded
    in ``name_differences`` and only becomes an issue when *strict_names* is
    true.
    """
    meta = scene_mod.load_scene(scene_path)
    scene_tags = _scene_tags(meta["text"])

    issues: List[dict] = []

    def add(code: str, detail: str, **extra) -> None:
        level = CODES[code][0]
        item = {"level": level, "code": code, "detail": detail}
        item.update(extra)
        issues.append(item)

    # ---- scene side duplicates
    by_name: Dict[str, List[dict]] = {}
    for tag in scene_tags:
        by_name.setdefault(tag["name"], []).append(tag)
    for name, items in sorted(by_name.items()):
        if len(items) > 1:
            add("SCENE_DUPLICATE_NAME",
                "%s appears %d times in the scene" % (name, len(items)), name=name)
    by_addr: Dict[Tuple[str, int], List[dict]] = {}
    for tag in scene_tags:
        by_addr.setdefault((tag["kind"], tag["address"]), []).append(tag)
    for (kind, addr), items in sorted(by_addr.items()):
        if len(items) > 1:
            add("SCENE_DUPLICATE_ADDRESS",
                "%s address %d used by %s"
                % (kind, addr, ", ".join(i["name"] for i in items)),
                kind=kind, address=addr)

    # ---- PLC side duplicates
    plc_by_name: Dict[str, List[dict]] = {}
    for tag in plc_tags:
        plc_by_name.setdefault(tag["name"], []).append(tag)
    for name, items in sorted(plc_by_name.items()):
        if len(items) > 1:
            add("PLC_DUPLICATE_NAME",
                "%s appears %d times in the PLC tag table" % (name, len(items)), name=name)
    plc_by_addr: Dict[Tuple[str, int], List[dict]] = {}
    for tag in plc_tags:
        plc_by_addr.setdefault((tag["kind"], tag["address"]), []).append(tag)
    for (kind, addr), items in sorted(plc_by_addr.items()):
        if len(items) > 1:
            add("PLC_DUPLICATE_ADDRESS",
                "%s address %d used by %s"
                % (kind, addr, ", ".join(i["name"] for i in items)),
                kind=kind, address=addr)

    # ---- matching
    #
    # Address is the authoritative key: Factory I/O exchanges I/O by point
    # index, so "%Q0.4 is the lids emitter" is what actually matters.  Names
    # differ between the two tools in real projects ("LidsEmitter" in TIA vs
    # "Lids emitter" in the scene), so a name difference alone is *not* an
    # error — it is collected and only promoted to an issue in strict mode.
    matched: List[dict] = []
    missing: List[dict] = []
    mismatched: List[dict] = []
    name_differences: List[dict] = []

    for tag in scene_tags:
        at_address = plc_by_addr.get((tag["kind"], tag["address"]))
        if at_address:
            other = at_address[0]
            if other["name"] != tag["name"]:
                name_differences.append({
                    "scene": tag["name"], "plc": other["name"],
                    "kind": tag["kind"], "plc_address": tag["plc"],
                })
            matched.append(tag)
            continue

        # Nothing at that address: either the tag was renamed elsewhere in the
        # PLC table (same name, other address) or it is simply unused.
        same_name = plc_by_name.get(tag["name"])
        if same_name:
            other = same_name[0]
            field = "kind" if other["kind"] != tag["kind"] else "address"
            mismatched.append({
                "name": tag["name"], "field": field,
                "scene": tag["plc"] if field == "address" else tag["kind"],
                "plc": other["plc"] if field == "address" else other["kind"],
            })
            code = "PLC_KIND_MISMATCH" if field == "kind" else "PLC_ADDRESS_MISMATCH"
            add(code, "%s is %s in the scene but %s in the PLC"
                % (tag["name"], tag["plc"], other["plc"]), name=tag["name"])
            continue

        missing.append(tag)
        add("PLC_TAG_MISSING",
            "%s %s (%s) not found in the PLC tag table"
            % (tag["kind"], tag["name"], tag["plc"]), name=tag["name"])

    if strict_names:
        for item in name_differences:
            add("PLC_NAME_DIFFERS",
                "%s: scene calls it %r, the PLC calls it %r"
                % (item["plc_address"], item["scene"], item["plc"]),
                name=item["plc"])

    extra: List[dict] = []
    scene_addresses = {(t["kind"], t["address"]) for t in scene_tags}
    for tag in plc_tags:
        if (tag["kind"], tag["address"]) not in scene_addresses:
            extra.append(tag)
            add("PLC_TAG_EXTRA",
                "%s %s (%s) is not used by the scene"
                % (tag["kind"], tag["name"], tag["plc"]), name=tag["name"])

    # ---- "did you mean" hint: a missing tag whose PLC counterpart simply moved
    possible_moves = _possible_moves(missing, extra)

    # ---- binding order
    key2tag = {tag["key"]: tag for tag in scene_tags}
    binding = _binding_mismatches(meta["text"], driver, key2tag)
    for item in binding:
        add("BINDING_INDEX_MISMATCH", item["detail"], kind=item["kind"], index=item["index"])

    by_code: Dict[str, int] = {}
    for issue in issues:
        by_code[issue["code"]] = by_code.get(issue["code"], 0) + 1
    errors = [i for i in issues if i["level"] == "error"]

    return {
        "ok": not errors,
        "scene": meta["path"],
        "scene_sha256": meta["sha256"],
        "plc_tag_count": len(plc_tags),
        "scene_tag_count": len(scene_tags),
        "matched": matched,
        "missing": missing,
        "extra": extra,
        "mismatched": mismatched,
        "name_differences": name_differences,
        "possible_moves": possible_moves,
        "binding": binding,
        "summary": {
            "total": len(issues),
            "errors": len(errors),
            "warns": len(issues) - len(errors),
            "by_code": by_code,
            "matched": len(matched),
            "missing": len(missing),
            "extra": len(extra),
            "mismatched": len(mismatched),
            "name_differences": len(name_differences),
            "possible_moves": len(possible_moves),
            "missing": len(missing),
            "extra": len(extra),
            "mismatched": len(mismatched),
        },
        "issues": issues,
    }


def crosscheck_scene(scene_path: str, plc_tags_path: str,
                     driver: str = DEFAULT_DRIVER, strict_names: bool = False) -> dict:
    """Load the PLC tag list from *plc_tags_path* and cross-check the scene."""
    plc_tags = load_plc_tags(plc_tags_path)
    result = crosscheck_tags(scene_path, plc_tags, driver, strict_names=strict_names)
    result["plc"] = os.path.abspath(plc_tags_path)
    return result


def render(result: dict) -> str:
    """Render a crosscheck report as human readable text."""
    lines = [
        "=" * 74,
        "Scene : %s  (%s…)" % (result["scene"], result["scene_sha256"][:12]),
        "PLC   : %s" % result.get("plc", "(inline tag list)"),
        "=" * 74,
        "tags: scene=%d  plc=%d  matched=%d  name-differences=%d"
        % (result["scene_tag_count"], result["plc_tag_count"],
           result["summary"]["matched"], result["summary"]["name_differences"]),
    ]

    if result["mismatched"]:
        lines.append("\n[address / direction mismatches]")
        for item in result["mismatched"]:
            lines.append("    %-24s %s: scene=%s plc=%s"
                         % (item["name"], item["field"], item["scene"], item["plc"]))

    if result["name_differences"]:
        lines.append("\n[name differences at the same address]")
        for item in result["name_differences"]:
            lines.append("    %-8s %-24s <- %s"
                         % (item["plc_address"], item["scene"], item["plc"]))

    if result["missing"]:
        lines.append("\n[missing in PLC]")
        for tag in result["missing"]:
            lines.append("    %-6s %-24s %s" % (tag["kind"], tag["name"], tag["plc"]))

    if result["extra"]:
        lines.append("\n[not used by the scene]")
        for tag in result["extra"]:
            lines.append("    %-6s %-24s %s" % (tag["kind"], tag["name"], tag["plc"]))

    if result["possible_moves"]:
        lines.append("\n[possible moves — the tag exists, but at another address]")
        for move in result["possible_moves"]:
            lines.append("    %s  %s  ->  %s  %s   (similarity %.2f)"
                         % (move["scene_address"], move["scene"],
                            move["plc_address"], move["plc"], move["similarity"]))

    if result["binding"]:
        lines.append("\n[binding index]")
        for item in result["binding"]:
            lines.append("    " + item["detail"])

    lines.append("\n[issues]")
    if not result["issues"]:
        lines.append("    (none)")
    for issue in result["issues"]:
        lines.append("    [%-5s] %-24s %s"
                     % (issue["level"].upper(), issue["code"], issue["detail"]))

    lines.append("\n" + "=" * 74)
    lines.append("Result: %s" % ("PASS" if result["ok"] else "FAIL (%d error(s))"
                                 % result["summary"]["errors"]))
    return "\n".join(lines)
