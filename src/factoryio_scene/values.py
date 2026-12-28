"""Read live tag values through the Factory I/O Web API.

The Web API is only available in Factory I/O *Ultimate* and has to be enabled
(``app.web_server = True``).  It exposes every scene tag with its current
``value`` and ``isForced`` flag, which makes it the only read path that does
not require touching the PLC.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Dict, List, Optional

DEFAULT_BASE = "http://127.0.0.1:7410"


def plc_addr(kind: str, address: int) -> str:
    """Convert a Factory I/O bit address into a TIA-style absolute address."""
    if kind == "output":
        return "%%Q%d.%d" % (address // 8, address % 8)
    if kind == "input":
        return "%%I%d.%d" % (address // 8, address % 8)
    return ""


def fetch_tags(base: str = DEFAULT_BASE, timeout: float = 5.0) -> List[dict]:
    """Return the raw ``/api/tags`` payload."""
    url = base.rstrip("/") + "/api/tags"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def enrich(tags: List[dict], names: Optional[Dict[str, Dict[int, str]]] = None) -> List[dict]:
    """Add ``_kind`` / ``_plc`` / ``_known`` helper fields to each tag.

    ``names`` optionally maps ``{"input": {addr: label}, "output": {...}}`` so
    callers can attach project-specific names without hard-coding them here.
    """
    names = names or {}
    out = []
    for tag in tags:
        item = dict(tag)
        kind = (item.get("kind") or "").lower()
        item["_kind"] = kind
        item["_plc"] = plc_addr(kind, item.get("address", 0)) if item.get("type") == "Bit" else ""
        item["_known"] = (names.get(kind) or {}).get(item.get("address"), "")
        out.append(item)
    return out


def check_forced(tags: List[dict]) -> List[str]:
    """Return the names of tags that are forced (PLC has no effect on them)."""
    return [t.get("name", "?") for t in tags if t.get("isForced")]


def check_rules(tags: List[dict], rules: Optional[List[dict]] = None) -> List[str]:
    """Evaluate *rules* against *tags* and return human readable failures.

    A rule is ``{"plc": "%Q0.7", "expect": False, "desc": "..."}``.  ``expect``
    may be a bool or a number.
    """
    if not rules:
        return []
    by_plc = {t["_plc"]: t for t in tags if t.get("_plc")}
    fails: List[str] = []
    for rule in rules:
        addr = rule["plc"]
        expect = rule["expect"]
        desc = rule.get("desc", "")
        tag = by_plc.get(addr)
        if tag is None:
            fails.append("missing tag %s" % addr)
            continue
        value = tag.get("value")
        if isinstance(expect, bool):
            ok = bool(value) is expect
        else:
            ok = value == expect
        if not ok:
            fails.append("%s (%s) = %r, expected %r%s"
                         % (addr, tag.get("name", ""), value, expect,
                            (" - " + desc) if desc else ""))
    return fails


def fetch_summary(base: Optional[str] = None, check: bool = False,
                  rules: Optional[List[dict]] = None) -> dict:
    """One-shot summary used by ``preflight`` / ``deploy_check`` style callers."""
    b = base or DEFAULT_BASE
    tags = enrich(fetch_tags(b))
    result: dict = {
        "ok": True,
        "base": b,
        "count": len(tags),
        "forced": check_forced(tags),
    }
    if check:
        fails = check_rules(tags, rules)
        result["check"] = {"ok": not fails, "fails": fails}
    return result


def load_rules(path: str) -> List[dict]:
    """Load assertion rules from a JSON file.

    Accepted shapes::

        [{"plc": "%Q0.7", "expect": false, "desc": "bases produce bases"}, ...]
        {"rules": [ ... ]}

    Raises ``ValueError`` when the file is malformed or a rule lacks ``plc``.
    """
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    rules = data.get("rules") if isinstance(data, dict) else data
    if not isinstance(rules, list):
        raise ValueError("rules file must contain a list or an object with a 'rules' key")
    for rule in rules:
        if "plc" not in rule or "expect" not in rule:
            raise ValueError("each rule needs 'plc' and 'expect': %r" % (rule,))
    return rules
