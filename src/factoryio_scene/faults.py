"""Runtime I/O control through the Factory I/O Web API.

The Web API is read-only in most projects — we only ever ``GET /api/tags``.
But Factory I/O (Ultimate) also accepts *writes*:

==========================  ==============================================
Endpoint                    Effect
==========================  ==============================================
``PUT /api/tag/values``            set a tag value (outputs only)
``PUT /api/tag/values-force``      force a tag to a value (``isForced``)
``PUT /api/tag/values-release``    release forced tags
``PUT /api/tag/values-alwaysoff``  mark a tag as *always off* (open circuit)
``PUT /api/tag/values-alwayson``   mark a tag as *always on* (short circuit)
==========================  ==============================================

``always off`` / ``always on`` are Factory I/O's own fault injection: the tag
reads as if its wire were cut or shorted, **without touching the PLC program**.
That is what makes them useful for commissioning — inject a sensor fault, watch
the PLC raise the alarm, then clear it.

Two different operations, and the distinction matters:

* :func:`set_fault` — *"this device is broken"* (wire cut / shorted).
* :func:`set_force` — *"I am holding this value by hand"* (manual override).

Both are **runtime** operations: they change the running simulation and are
lost when the scene restarts.  Nothing here edits the scene file, so
``UseForcedValue`` in the file and ``isForced`` at runtime are unrelated.

Safety rules enforced by this module:

1. ``dry_run`` defaults to ``True`` — nothing is written unless asked;
2. the tag is read **before** and **after** the write, and the write is only
   reported as applied when the flag actually changed;
3. every applied write is appended to an audit log (:func:`audit`);
4. :func:`clear_fault` / :func:`release_force` are always available so a test
   run can never leave the simulation stuck.
"""

from __future__ import annotations

import datetime
import json
import os
import urllib.error
import urllib.request
from typing import Dict, List, Optional

from . import values as values_mod

DEFAULT_BASE = values_mod.DEFAULT_BASE
DEFAULT_AUDIT = os.path.join(
    os.path.expanduser("~"), ".factoryio-scene", "audit.jsonl")

FAULT_MODES = ("always_off", "always_on")

#: ``mode`` -> (endpoint suffix, field on the tag object)
_MODE_ENDPOINT = {
    "always_off": ("values-alwaysoff", "openCircuit"),
    "always_on": ("values-alwayson", "shortCircuit"),
}


class WebApiError(RuntimeError):
    """Raised when the Web API cannot be reached or rejects a request."""


# ------------------------------------------------------------------ plumbing

def _request(method: str, url: str, payload=None, timeout: float = 5.0):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        raise WebApiError("cannot reach %s (%s): %s" % (method, url, exc)) from exc
    except urllib.error.HTTPError as exc:  # pragma: no cover - server side
        raise WebApiError("%s %s -> HTTP %s" % (method, url, exc.code)) from exc
    if not body.strip():
        return []
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return body


def _tags_by_name(base: str) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = {}
    for tag in values_mod.fetch_tags(base):
        out.setdefault(tag.get("name", ""), []).append(tag)
    return out


def _resolve(tag_name: str, base: str, kind: Optional[str] = None) -> dict:
    """Find exactly one tag by name (Factory I/O tag names are not unique)."""
    matches = _tags_by_name(base).get(tag_name, [])
    if kind:
        matches = [t for t in matches if (t.get("kind") or "").lower() == kind.lower()]
    if not matches:
        raise WebApiError("tag %r not found" % (tag_name,))
    if len(matches) > 1:
        raise WebApiError(
            "tag %r is ambiguous (%d matches: %s) — use an unambiguous name"
            % (tag_name, len(matches),
               ", ".join("%s/%s" % (t.get("kind"), t.get("address")) for t in matches)))
    return matches[0]


def _flag(tag: dict, field: str) -> bool:
    return bool(tag.get(field))


def _snapshot(tag: dict) -> dict:
    return {
        "id": tag.get("id"),
        "name": tag.get("name"),
        "kind": (tag.get("kind") or "").lower(),
        "address": tag.get("address"),
        "value": tag.get("value"),
        "isForced": bool(tag.get("isForced")),
        "forcedValue": tag.get("forcedValue"),
        "openCircuit": bool(tag.get("openCircuit")),
        "shortCircuit": bool(tag.get("shortCircuit")),
    }


# --------------------------------------------------------------------- audit

def audit(entry: dict, path: Optional[str] = None) -> dict:
    """Append *entry* to the audit log and return it with ``ts`` / ``seq``.

    The log is plain JSONL so it can be tailed or archived with the project.
    """
    target = path or DEFAULT_AUDIT
    directory = os.path.dirname(target)
    if directory:
        os.makedirs(directory, exist_ok=True)
    seq = 0
    if os.path.isfile(target):
        with open(target, encoding="utf-8") as f:
            seq = sum(1 for line in f if line.strip())
    entry = dict(entry)
    entry["ts"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry["seq"] = seq + 1
    with open(target, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


# --------------------------------------------------------------------- fault

def _apply_flag(tag_name: str, mode: str, flag: bool, base: Optional[str],
                dry_run: bool, kind: Optional[str], audit_path: Optional[str]) -> dict:
    if mode not in FAULT_MODES:
        raise WebApiError("mode must be one of %s" % ", ".join(FAULT_MODES))
    b = base or DEFAULT_BASE
    endpoint, field = _MODE_ENDPOINT[mode]

    tag = _resolve(tag_name, b, kind)
    before = _snapshot(tag)
    already = _flag(tag, field)

    result = {
        "ok": True,
        "op": "fault",
        "mode": mode,
        "action": "set" if flag else "clear",
        "dry_run": bool(dry_run),
        "base": b,
        "tag": tag_name,
        "before": before,
        "after": None,
        "changed": False,
    }
    if already == flag:
        result["note"] = "%s is already %s" % (field, flag)
        return result
    if dry_run:
        result["note"] = "dry run: %s would become %s" % (field, flag)
        return result

    payload = [{"id": tag.get("id"), "value": bool(flag)}]
    _request("PUT", b.rstrip("/") + "/api/tag/" + endpoint, payload)

    # write-then-read-back: a 200 does not prove the flag stuck
    check = _resolve(tag_name, b, kind)
    result["after"] = _snapshot(check)
    result["changed"] = _flag(check, field) == flag
    result["ok"] = result["changed"]
    if not result["changed"]:
        result["note"] = ("Factory I/O accepted the request but %s is still %s"
                          % (field, _flag(check, field)))

    audit({
        "tool": "fault",
        "action": result["action"],
        "mode": mode,
        "tag": tag_name,
        "base": b,
        "before": before.get(field),
        "after": result["after"].get(field) if result["after"] else None,
        "ok": result["ok"],
    }, audit_path)
    return result


def set_fault(tag_name: str, mode: str = "always_off", base: Optional[str] = None,
              dry_run: bool = True, kind: Optional[str] = None,
              audit_path: Optional[str] = None) -> dict:
    """Mark *tag_name* as *always off* / *always on* (device failure)."""
    return _apply_flag(tag_name, mode, True, base, dry_run, kind, audit_path)


def clear_fault(tag_name: str, mode: str = "always_off", base: Optional[str] = None,
                dry_run: bool = True, kind: Optional[str] = None,
                audit_path: Optional[str] = None) -> dict:
    """Remove an *always off* / *always on* fault from *tag_name*."""
    return _apply_flag(tag_name, mode, False, base, dry_run, kind, audit_path)


def clear_all_faults(base: Optional[str] = None, dry_run: bool = True,
                     audit_path: Optional[str] = None) -> dict:
    """Clear every ``openCircuit`` / ``shortCircuit`` flag in the scene."""
    b = base or DEFAULT_BASE
    tags = values_mod.fetch_tags(b)
    targets = [t for t in tags if t.get("openCircuit") or t.get("shortCircuit")]
    result = {"ok": True, "op": "clear_all_faults", "dry_run": bool(dry_run),
              "base": b, "found": len(targets), "cleared": [], "errors": []}
    if dry_run:
        result["note"] = "dry run: %d tag(s) carry a fault" % len(targets)
        return result
    for tag in targets:
        for mode, field in (("always_off", "openCircuit"), ("always_on", "shortCircuit")):
            if not tag.get(field):
                continue
            try:
                payload = [{"id": tag.get("id"), "value": False}]
                _request("PUT", b.rstrip("/") + "/api/tag/" + _MODE_ENDPOINT[mode][0], payload)
                result["cleared"].append({"name": tag.get("name"), "mode": mode})
            except WebApiError as exc:
                result["errors"].append({"name": tag.get("name"), "error": str(exc)})
    result["ok"] = not result["errors"]
    audit({"tool": "clear_all_faults", "cleared": result["cleared"],
           "errors": result["errors"], "base": b}, audit_path)
    return result


# --------------------------------------------------------------------- force

def set_force(tag_name: str, value, base: Optional[str] = None,
              dry_run: bool = True, kind: Optional[str] = None,
              audit_path: Optional[str] = None) -> dict:
    """Force *tag_name* to *value* (manual override; PLC output is ignored)."""
    b = base or DEFAULT_BASE
    tag = _resolve(tag_name, b, kind)
    before = _snapshot(tag)
    result = {"ok": True, "op": "force", "action": "set", "dry_run": bool(dry_run),
              "base": b, "tag": tag_name, "value": value,
              "before": before, "after": None, "changed": False}
    if dry_run:
        result["note"] = "dry run: %s would be forced to %r" % (tag_name, value)
        return result

    _request("PUT", b.rstrip("/") + "/api/tag/values-force",
             [{"id": tag.get("id"), "value": value}])
    check = _resolve(tag_name, b, kind)
    result["after"] = _snapshot(check)
    result["changed"] = bool(check.get("isForced")) and check.get("forcedValue") == value
    result["ok"] = result["changed"]
    if not result["changed"]:
        result["note"] = "Factory I/O accepted the request but the tag is not forced to %r" % (value,)
    audit({"tool": "force", "action": "set", "tag": tag_name, "value": value,
           "before": before.get("isForced"), "after": result["after"].get("isForced"),
           "base": b, "ok": result["ok"]}, audit_path)
    return result


def release_force(tag_name: str, base: Optional[str] = None, dry_run: bool = True,
                  kind: Optional[str] = None, audit_path: Optional[str] = None) -> dict:
    """Release a forced tag, giving control back to the PLC."""
    b = base or DEFAULT_BASE
    tag = _resolve(tag_name, b, kind)
    before = _snapshot(tag)
    result = {"ok": True, "op": "force", "action": "release", "dry_run": bool(dry_run),
              "base": b, "tag": tag_name, "before": before, "after": None, "changed": False}
    if not before["isForced"]:
        result["note"] = "tag is not forced"
        return result
    if dry_run:
        result["note"] = "dry run: force on %s would be released" % (tag_name,)
        return result

    _request("PUT", b.rstrip("/") + "/api/tag/values-release", [tag.get("id")])
    check = _resolve(tag_name, b, kind)
    result["after"] = _snapshot(check)
    result["changed"] = not check.get("isForced")
    result["ok"] = result["changed"]
    audit({"tool": "force", "action": "release", "tag": tag_name,
           "before": before.get("isForced"), "after": result["after"].get("isForced"),
           "base": b, "ok": result["ok"]}, audit_path)
    return result


# --------------------------------------------------------------------- report

def render(result: dict) -> str:
    """Render a control result as human readable text."""
    lines = ["=" * 74,
             "%s / %s%s" % (result.get("op"), result.get("action", ""),
                            "  (dry run)" if result.get("dry_run") else ""),
             "=" * 74,
             "tag  : %s" % result.get("tag", result.get("op")),
             "base : %s" % result.get("base", "")]
    if result.get("mode"):
        lines.append("mode : %s" % result["mode"])
    before = result.get("before") or {}
    after = result.get("after") or {}
    if before:
        lines.append("before: value=%s forced=%s open=%s short=%s"
                     % (before.get("value"), before.get("isForced"),
                        before.get("openCircuit"), before.get("shortCircuit")))
    if after:
        lines.append("after : value=%s forced=%s open=%s short=%s"
                     % (after.get("value"), after.get("isForced"),
                        after.get("openCircuit"), after.get("shortCircuit")))
    if result.get("note"):
        lines.append("note : %s" % result["note"])
    lines.append("=" * 74)
    lines.append("Result: %s" % ("OK" if result.get("ok") else "FAILED"))
    return "\n".join(lines)
