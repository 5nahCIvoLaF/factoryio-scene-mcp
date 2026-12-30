"""Commissioning session audit: hash-chained record of one tuning cycle.

Why: a sorting-line tuning cycle is "change the scene or the LAD -> download
-> reload -> regress".  Without a record of it you cannot later answer *which*
parameters were in force when a particular regression passed.  This module
appends one JSON object per event to ``~/.factoryio-scene/commissioning-audit.jsonl``
and chains each entry to the previous one by SHA-256, so tampering or gaps are
detectable.

The chain is the same idea the TIA MCP already uses for its own audit log, so
``audit verify`` can be run over either file.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Dict, List, Optional

from . import scene as scene_mod

DEFAULT_AUDIT = os.path.join(os.path.expanduser("~"), ".factoryio-scene",
                             "commissioning-audit.jsonl")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _append(path: str, entry: dict) -> dict:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    prev = last_hash(path)
    row = {
        "ts": _now(),
        "seq": (read_entries(path)[-1]["seq"] + 1) if os.path.isfile(path) else 1,
        "prev": prev,
    }
    row.update(entry)
    row["hash"] = hashlib.sha256(
        json.dumps(row, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def read_entries(path: Optional[str] = None) -> List[dict]:
    p = path or DEFAULT_AUDIT
    if not os.path.isfile(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def last_hash(path: Optional[str] = None) -> str:
    rows = read_entries(path)
    return rows[-1]["hash"] if rows else "GENESIS"


def start_session(scene_path: str, note: str = "", meta: Optional[dict] = None,
                  path: Optional[str] = None) -> dict:
    """Open a session: record the scene identity before any change."""
    scene_path = os.path.abspath(scene_path)
    entry = {
        "kind": "session-start",
        "session": uuid.uuid4().hex[:12],
        "scene": scene_path,
        "scene_sha256": scene_mod.sha256(scene_path) if os.path.isfile(scene_path) else None,
        "note": note,
        "meta": meta or {},
    }
    return _append(path or DEFAULT_AUDIT, entry)


def record_step(session: str, step: str, result: Optional[dict] = None,
                params: Optional[dict] = None, note: str = "",
                path: Optional[str] = None) -> dict:
    """Record one step of the cycle (lad-import / download / regression / ...)."""
    entry = {
        "kind": "step",
        "session": session,
        "step": step,
        "params": params or {},
        "result": result or {},
        "note": note,
    }
    return _append(path or DEFAULT_AUDIT, entry)


def finish_session(session: str, scene_path: str, outcome: str,
                   note: str = "", path: Optional[str] = None) -> dict:
    """Close a session and record the scene hash *after* the changes."""
    scene_path = os.path.abspath(scene_path)
    entry = {
        "kind": "session-end",
        "session": session,
        "scene_sha256_after": scene_mod.sha256(scene_path) if os.path.isfile(scene_path) else None,
        "outcome": outcome,
        "note": note,
    }
    return _append(path or DEFAULT_AUDIT, entry)


def verify(path: Optional[str] = None) -> dict:
    """Recompute the hash chain and report the first break, if any."""
    rows = read_entries(path)
    problems: List[dict] = []
    prev = "GENESIS"
    for row in rows:
        if row.get("prev") != prev:
            problems.append({"seq": row.get("seq"), "code": "CHAIN_BREAK",
                             "expected_prev": prev, "actual_prev": row.get("prev")})
            break
        body = {k: v for k, v in row.items() if k != "hash"}
        recomputed = hashlib.sha256(
            json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if recomputed != row.get("hash"):
            problems.append({"seq": row.get("seq"), "code": "HASH_MISMATCH"})
            break
        prev = row["hash"]
    sessions: Dict[str, dict] = {}
    for row in rows:
        sid = row.get("session")
        if not sid:
            continue
        s = sessions.setdefault(sid, {"session": sid, "steps": [], "start": None, "end": None})
        if row.get("kind") == "session-start":
            s["start"] = row
        elif row.get("kind") == "session-end":
            s["end"] = row
        elif row.get("kind") == "step":
            s["steps"].append(row.get("step"))
    changed = []
    for sid, s in sessions.items():
        st = (s.get("start") or {}).get("scene_sha256")
        en = (s.get("end") or {}).get("scene_sha256_after")
        changed.append({
            "session": sid,
            "scene_changed": bool(st and en and st != en),
            "steps": s["steps"],
            "outcome": (s.get("end") or {}).get("outcome"),
        })
    return {
        "ok": not problems,
        "file": os.path.abspath(path or DEFAULT_AUDIT),
        "entries": len(rows),
        "sessions": len(sessions),
        "problems": problems,
        "sessions_detail": changed,
    }


def recent(path: Optional[str] = None, limit: int = 10) -> List[dict]:
    rows = read_entries(path)
    return rows[-limit:]
