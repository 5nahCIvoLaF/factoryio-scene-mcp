"""Safe patching of Factory I/O scene files.

Every write goes through :func:`apply_actions`, which

1. works on the decoded text only (never touches the file on a dry run),
2. writes a ``.bak-<timestamp>`` copy before touching the original,
3. re-runs :func:`factoryio_scene.validate.collect_issues` after writing and
4. restores the backup automatically when validation fails.

Supported actions::

    {"op": "emitter", "index": 1, "min": 5, "max": 6}
    {"op": "unforce"}
    {"op": "fix_binding"}
    {"op": "set_count", "in": 10, "out": 18}
"""

from __future__ import annotations

import datetime
import hashlib
import os
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

from . import scene as scene_mod
from .validate import DEFAULT_DRIVER, collect_issues

HERE = os.path.dirname(os.path.abspath(__file__))


def _read(path: str) -> Tuple[bytes, str]:
    with open(path, "rb") as f:
        raw = f.read()
    if not raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("scene file must be UTF-8 with BOM: %s" % path)
    return raw, raw.decode("utf-8-sig")


def _write(path: str, text: str) -> None:
    with open(path, "wb") as f:
        f.write(b"\xef\xbb\xbf" + text.encode("utf-8"))


def _driver_section(text: str, driver: str) -> Optional[Tuple[int, int]]:
    start = text.find("<%s>" % driver)
    end = text.find("</%s>" % driver)
    if start < 0 or end < 0:
        return None
    return start, end + len("</%s>" % driver)


def dominant_newline(text: str) -> str:
    """Return the line ending the document actually uses.

    Factory I/O saves scenes with CRLF; rebuilding a block with a bare ``\\n``
    would leave the file with mixed endings and change its hash for nothing.
    """
    crlf = text.count("\r\n")
    bare_lf = text.count("\n") - crlf
    return "\r\n" if crlf >= bare_lf else "\n"


# --------------------------------------------------------------------- actions

def patch_emitters(text: str, specs: List[Tuple[int, int, int]]) -> Tuple[str, List[str]]:
    """Set ``MinTimeToEmit``/``MaxTimeToEmit`` of 1-based emitter *specs*."""
    matches = list(re.finditer(r'<Emitter MinTimeToEmit="(\d+)" MaxTimeToEmit="(\d+)"', text))
    changes: List[str] = []
    for idx, mn, mx in sorted(specs, key=lambda s: -s[0]):  # back to front
        if not (1 <= idx <= len(matches)):
            raise ValueError("emitter #%d does not exist (found %d)" % (idx, len(matches)))
        m = matches[idx - 1]
        old, new = m.group(0), '<Emitter MinTimeToEmit="%d" MaxTimeToEmit="%d"' % (mn, mx)
        if old != new:
            text = text[:m.start()] + new + text[m.end():]
            changes.append("Emitter #%d: %s -> %s" % (idx, old, new))
    return text, changes


def unforce(text: str) -> Tuple[str, List[str]]:
    """Turn every ``UseForcedValue="True"`` into ``"False"``."""
    pattern = re.compile(
        r'(<Binary(?:Output|Input) Name="[^"]+" Address="\d+"[^>]*?)UseForcedValue="True"'
    )
    changes = ["unforce: %s" % re.search(r'Name="([^"]+)"', m.group(1)).group(1)
               for m in pattern.finditer(text)]
    new_text, _ = pattern.subn(r'\1UseForcedValue="False"', text)
    return new_text, changes


def set_count(text: str, driver: str, in_cnt: int, out_cnt: int) -> Tuple[str, List[str]]:
    """Set ``BitInputCount`` / ``BitOutputCount`` of *driver*."""
    sec = _driver_section(text, driver)
    if sec is None:
        raise ValueError("driver %s not found in scene" % driver)
    start, end = sec
    body = text[start:end]
    new_body, n = re.subn(
        r'BitInputCount="\d+" BitOutputCount="\d+"',
        'BitInputCount="%d" BitOutputCount="%d"' % (in_cnt, out_cnt),
        body, count=1,
    )
    if n == 0:
        raise ValueError("no PointIOCount in driver %s" % driver)
    return text[:start] + new_body + text[end:], [
        "%s point count -> BitInput=%d / BitOutput=%d" % (driver, in_cnt, out_cnt)
    ]


def fix_binding(text: str, driver: str) -> Tuple[str, List[str]]:
    """Reorder ``<BitInputN>`` / ``<BitOutputN>`` so index N matches tag address N.

    Factory I/O exchanges I/O by *point index*, not by the tag's ``Address``
    attribute, so a mismatched order silently drives the wrong actuator.
    """
    sec = _driver_section(text, driver)
    if sec is None:
        raise ValueError("driver %s not found in scene" % driver)
    start, end = sec
    body = text[start:end]

    key2addr: Dict[str, Tuple[str, int]] = {}
    for (kind, addr), (_name, key) in scene_mod.parse_tags(text).items():
        key2addr[key] = (kind, addr)

    max_in = max([a for (k, a) in scene_mod.parse_tags(text) if k == "Input"], default=-1)
    max_out = max([a for (k, a) in scene_mod.parse_tags(text) if k == "Output"], default=-1)

    indent = "      "
    # Point indices may be *sparse* (e.g. a sorting line whose inputs start at
    # 3 and whose outputs start at 0 but are interleaved with NumericInput).
    # Searching for BitInput0/BitOutput0 only works when both indices start at
    # zero, and in that sparse case the block boundary lands in the wrong
    # place -- the inputs get inserted twice.  Anchor on the first Bit* line.
    first = re.search(r'\n[ \t]*<Bit(?:Input|Output)\d+ ', body)
    if not first:
        raise ValueError("no <BitInput*>/<BitOutput*> in driver %s" % driver)
    m_indent = re.match(r'\r?\n([ \t]*)<Bit', body[first.start():])
    if m_indent:
        indent = m_indent.group(1)

    nl = dominant_newline(body)
    lines: List[str] = []
    for n in range(max_in + 1):
        key = next((k for k, (kind, addr) in key2addr.items()
                    if kind == "Input" and addr == n), None)
        if key:
            lines.append('%s<BitInput%d PointIOKey="%s" />' % (indent, n, key))
    for n in range(max_out + 1):
        key = next((k for k, (kind, addr) in key2addr.items()
                    if kind == "Output" and addr == n), None)
        if key:
            lines.append('%s<BitOutput%d PointIOKey="%s" />' % (indent, n, key))

    last = None
    for m in re.finditer(r'\r?\n[ \t]*<Bit(?:Input|Output)\d+ PointIOKey="[^"]+" />', body):
        last = m
    if last is None:
        raise ValueError("no binding lines in driver %s" % driver)

    head = body[:first.start()]
    if head.endswith("\r"):
        head = head[:-1]
    new_body = head + nl + nl.join(lines) + body[last.end():]
    return text[:start] + new_body + text[end:], [
        "%s binding reordered: %d inputs / %d outputs (by Address)" % (driver, max_in + 1, max_out + 1)
    ]


# ------------------------------------------------------------------ public API

def apply_actions(
    scene_path: str,
    actions: List[dict],
    driver: str = DEFAULT_DRIVER,
    dry_run: bool = True,
    verifier: Optional[str] = None,
) -> dict:
    """Apply *actions* to *scene_path*.

    Parameters
    ----------
    actions:
        List of action dictionaries (see module docstring).
    dry_run:
        When ``True`` (default) nothing is written.
    verifier:
        Optional path to a ``verify_scene``-like script executed after writing;
        when omitted the in-process :func:`collect_issues` is used.
    """
    raw, text = _read(scene_path)
    original = text
    changes: List[str] = []

    for action in actions:
        op = action.get("op")
        if op == "emitter":
            text, c = patch_emitters(text, [(int(action["index"]), int(action["min"]), int(action["max"]))])
        elif op == "unforce":
            text, c = unforce(text)
        elif op == "set_count":
            text, c = set_count(text, driver, int(action["in"]), int(action["out"]))
        elif op == "fix_binding":
            text, c = fix_binding(text, driver)
        else:
            raise ValueError("unknown action: %r" % (op,))
        changes += c

    result: dict = {
        "ok": True,
        "dry_run": dry_run,
        "changed": text != original,
        "changes": changes,
        "scene": os.path.abspath(scene_path),
        "sha256_before": hashlib.sha256(raw).hexdigest(),
        "sha256_after": None,
        "backup": None,
        "verify_ok": None,
        "verify_tail": [],
    }

    if text == original:
        result["changes"] = []
        result["sha256_after"] = result["sha256_before"]
        return result
    if dry_run:
        result["sha256_after"] = result["sha256_before"]
        return result

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = "%s.bak-%s" % (scene_path, stamp)
    shutil.copy2(scene_path, backup)
    result["backup"] = backup

    try:
        _write(scene_path, text)
        if verifier:
            proc = subprocess.run(
                [sys.executable, "-I", verifier, scene_path, "--driver", driver],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            result["verify_ok"] = proc.returncode == 0
            result["verify_tail"] = [
                line for line in (proc.stdout or "").strip().splitlines() if line.strip()
            ][-3:]
        else:
            report = collect_issues(scene_path, driver)
            result["verify_ok"] = report["ok"]
            result["verify_tail"] = [
                "%s: %s" % (i["level"], i["detail"]) for i in report["issues"]
            ][:3]
        if not result["verify_ok"]:
            shutil.copy2(backup, scene_path)
            result["ok"] = False
            result["rolled_back"] = True
    except Exception as exc:  # noqa: BLE001
        result["ok"] = False
        result["error"] = str(exc)
        if os.path.isfile(backup):
            shutil.copy2(backup, scene_path)
            result["rolled_back"] = True

    with open(scene_path, "rb") as f:
        result["sha256_after"] = hashlib.sha256(f.read()).hexdigest()
    return result
