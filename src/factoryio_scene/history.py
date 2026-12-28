"""Snapshot timeline: read ``_snapshots/*/snapshot.json`` and render a history."""

from __future__ import annotations

import json
import os
from typing import List, Optional

DEFAULT_OUT_DIR = "_snapshots"


def load(out_dir: Optional[str] = None) -> List[dict]:
    """Return snapshot metadata sorted by id (oldest first)."""
    base = out_dir or os.path.join(os.getcwd(), DEFAULT_OUT_DIR)
    if not os.path.isdir(base):
        return []
    entries = []
    for name in sorted(os.listdir(base)):
        info = os.path.join(base, name, "snapshot.json")
        if not os.path.isfile(info):
            continue
        try:
            with open(info, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        entries.append({
            "id": data.get("id", name),
            "created_at": data.get("created_at", ""),
            "note": data.get("note", ""),
            "scene_sha256": (data.get("files", {}).get("scene", {}) or {}).get("sha256", ""),
            "file_count": len(data.get("files", {})),
            "dir": data.get("dir", os.path.join(base, name)),
        })
    return entries


def diff_between(entries: List[dict], older_id: str, newer_id: str) -> Optional[dict]:
    """Return which files changed between two snapshots."""
    by_id = {e["id"]: e for e in entries}
    if older_id not in by_id or newer_id not in by_id:
        return None
    return {
        "older": older_id,
        "newer": newer_id,
        "scene_changed": by_id[older_id]["scene_sha256"] != by_id[newer_id]["scene_sha256"],
    }


def render(entries: List[dict]) -> str:
    if not entries:
        return "no snapshots"
    lines = ["=" * 74, "Snapshot history (%d)" % len(entries), "=" * 74]
    for e in entries:
        lines.append("%s  %s  %s" % (
            e["id"], e["scene_sha256"][:12] or "-", e["note"] or "(no note)"))
    return "\n".join(lines)
