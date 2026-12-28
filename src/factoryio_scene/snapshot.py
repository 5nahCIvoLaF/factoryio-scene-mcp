"""Snapshot helpers: copy a scene (and optional extra files) plus hashes."""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
from typing import Dict, Iterable, List, Optional

DEFAULT_OUT_DIR = "_snapshots"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_snapshot(
    scene_path: str,
    extra_files: Optional[Iterable[str]] = None,
    out_dir: Optional[str] = None,
    note: str = "",
    verifier: Optional[str] = None,
) -> dict:
    """Copy *scene_path* (and *extra_files*) into ``<out_dir>/<timestamp>/``.

    Returns a dictionary with ``id`` / ``dir`` / ``files`` / ``scene_check``.
    """
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = out_dir or os.path.join(os.getcwd(), DEFAULT_OUT_DIR)
    dest = os.path.join(base, stamp)
    # 同一秒内多次快照时避免覆盖：追加 -2 / -3 ...
    counter = 2
    while os.path.exists(dest):
        dest = os.path.join(base, "%s-%d" % (stamp, counter))
        counter += 1
    os.makedirs(dest, exist_ok=True)
    stamp = os.path.basename(dest)

    files: Dict[str, dict] = {}

    if scene_path and os.path.isfile(scene_path):
        target = os.path.join(dest, os.path.basename(scene_path))
        shutil.copy2(scene_path, target)
        files["scene"] = {"sha256": sha256(scene_path), "size": os.path.getsize(scene_path)}

    for src in extra_files or []:
        if not os.path.isfile(src):
            continue
        target = os.path.join(dest, os.path.basename(src))
        shutil.copy2(src, target)
        files[os.path.basename(src)] = {"sha256": sha256(src), "size": os.path.getsize(src)}

    scene_check = {"ok": None, "message": "skipped"}
    if verifier and scene_path and os.path.isfile(scene_path):
        import subprocess
        import sys
        proc = subprocess.run(
            [sys.executable, "-I", verifier, scene_path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        tail = [l.strip() for l in (proc.stdout or "").splitlines() if l.strip()]
        scene_check = {"ok": proc.returncode == 0, "message": tail[-1] if tail else ""}

    data = {
        "ok": True,
        "id": stamp,
        "dir": dest,
        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": note,
        "scene_check": scene_check,
        "files": files,
    }
    with open(os.path.join(dest, "snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def list_snapshots(out_dir: Optional[str] = None) -> List[dict]:
    """Return snapshots sorted by id (newest last)."""
    base = out_dir or os.path.join(os.getcwd(), DEFAULT_OUT_DIR)
    if not os.path.isdir(base):
        return []
    items = []
    for name in sorted(os.listdir(base)):
        info = os.path.join(base, name, "snapshot.json")
        if os.path.isfile(info):
            with open(info, encoding="utf-8") as f:
                items.append(json.load(f))
    return items
