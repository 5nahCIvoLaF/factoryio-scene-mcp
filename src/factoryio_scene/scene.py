"""Scene file parsing helpers for Factory I/O ``.factoryio`` files.

The file is a UTF-8 (with BOM) XML document.  This module only performs
*parsing* — no validation rules and no modification live here.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Dict, List, Tuple

DEFAULT_SCENE_NAME = "ProductionLine_Full.factoryio"

_TAG_RE = re.compile(r'<Binary(Output|Input) Name="([^"]+)" Address="(\d+)" Key="([^"]+)"')
_DRIVER_RE = re.compile(r"\n    <([A-Za-z0-9_]+)>(.*?)</\1>", re.S)


def sha256(path: str) -> str:
    """Return the SHA-256 hex digest of *path*."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path: str) -> str:
    """Read a scene file, tolerating the UTF-8 BOM Factory I/O writes."""
    with open(path, "rb") as f:
        raw = f.read()
    return raw.decode("utf-8-sig")


def parse_tags(text: str) -> Dict[Tuple[str, int], Tuple[str, str]]:
    """Map ``(kind, address)`` -> ``(name, key)``.

    ``kind`` is ``"Output"`` or ``"Input"``; ``address`` is the integer tag
    address Factory I/O uses (bit index within the driver's I/O image).

    Because the result is keyed by address, two tags that share an address
    collapse into one entry.  Use :func:`parse_tag_list` when duplicates have
    to stay visible.
    """
    tags: Dict[Tuple[str, int], Tuple[str, str]] = {}
    for m in _TAG_RE.finditer(text):
        tags[(m.group(1), int(m.group(3)))] = (m.group(2), m.group(4))
    return tags


def parse_tag_list(text: str) -> List[Tuple[str, int, str, str]]:
    """Return ``[(kind, address, name, key), ...]`` in document order.

    Unlike :func:`parse_tags` this keeps duplicate names and duplicate
    addresses, which is what the consistency checks need.
    """
    return [(m.group(1), int(m.group(3)), m.group(2), m.group(4))
            for m in _TAG_RE.finditer(text)]


def split_drivers(text: str) -> List[Tuple[str, str]]:
    """Return ``[(driver_name, driver_xml_body), ...]`` from ``<Drivers>``."""
    start = text.find("<Drivers")
    end = text.find("</Drivers>")
    if start < 0 or end < 0:
        return []
    block = text[start:end]
    return [(m.group(1), m.group(2)) for m in _DRIVER_RE.finditer(block)]


def load_scene(path: str) -> dict:
    """Load a scene file and return a small metadata dictionary."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    return {
        "path": os.path.abspath(path),
        "size": os.path.getsize(path),
        "sha256": sha256(path),
        "text": read_text(path),
    }


def emitter_intervals(text: str) -> List[dict]:
    """Return ``[{"index": 1, "min": 5, "max": 6}, ...]``."""
    out = []
    pattern = re.compile(r'<Emitter MinTimeToEmit="(\d+)" MaxTimeToEmit="(\d+)"')
    for i, m in enumerate(pattern.finditer(text), 1):
        out.append({"index": i, "min": int(m.group(1)), "max": int(m.group(2))})
    return out


def forced_tags(text: str) -> List[dict]:
    """Return tags whose ``UseForcedValue`` is ``True`` (PLC is bypassed)."""
    out = []
    pattern = re.compile(
        r'<Binary(Output|Input) Name="([^"]+)" Address="(\d+)"[^>]*'
        r'UseForcedValue="True"[^>]*ForcedValue="(\w+)"'
    )
    for m in pattern.finditer(text):
        out.append({
            "kind": m.group(1).lower(),
            "name": m.group(2),
            "address": int(m.group(3)),
            "forced_value": m.group(4),
        })
    return out
