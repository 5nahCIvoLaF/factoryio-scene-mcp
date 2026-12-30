"""Sequence-vs-feed timing analysis for Factory I/O scenes.

The classic commissioning bug this catches: the controller latches "part
seen" for the whole sorting sequence, so if the sequence is longer than the
emitter interval the next part arrives while the latch is still set and its
rising edge is swallowed -- the part is silently missed.

Rule of thumb: ``sequence_s <= emitter_min_s`` must hold for every branch.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

_EMITTER_RE = re.compile(r'<Emitter MinTimeToEmit="(\d+)" MaxTimeToEmit="(\d+)"')

#: Default sequence lengths (seconds) when the caller does not supply them.
#: metal branch = delay + hold, non-metal branch = delay + hold.
DEFAULT_BRANCHES = {
    "metal": {"delay": 2.2, "hold": 2.8},
    "non_metal": {"delay": 4.6, "hold": 2.9},
}


def parse_emitters(text: str) -> List[dict]:
    return [{"index": i, "min": int(m.group(1)), "max": int(m.group(2))}
            for i, m in enumerate(_EMITTER_RE.finditer(text), 1)]


def analyze_timing(text: str, branches: Optional[Dict[str, dict]] = None,
                   geometry: Optional[dict] = None) -> dict:
    """Compare every branch's sequence length with the emitter interval."""
    emitters = parse_emitters(text)
    branches = branches or DEFAULT_BRANCHES

    if not emitters:
        return {
            "ok": False,
            "error": "scene has no <Emitter>; cannot evaluate feed interval",
            "emitters": [],
            "branches": [],
            "conflicts": [],
        }

    feed_min = min(e["min"] for e in emitters)
    feed_max = max(e["max"] for e in emitters)

    rows: List[dict] = []
    conflicts: List[dict] = []
    for name, spec in branches.items():
        seq = float(spec.get("delay", 0)) + float(spec.get("hold", 0))
        row = {
            "branch": name,
            "delay_s": spec.get("delay"),
            "hold_s": spec.get("hold"),
            "sequence_s": round(seq, 1),
            "feed_min_s": feed_min,
            "feed_max_s": feed_max,
            "margin_s": round(feed_min - seq, 1),
            "ok": seq <= feed_min,
        }
        rows.append(row)
        if seq > feed_min:
            conflicts.append({
                "code": "SEQUENCE_LONGER_THAN_FEED",
                "level": "error",
                "branch": name,
                "message": ("序列 %s s > 供料最小间隔 %s s："
                            "锁存期间新料无法触发上升沿，会漏检"
                            % (round(seq, 1), feed_min)),
                "suggestion": ("把 Emitter 间隔调到 >= %s s，或把序列缩到 <= %s s"
                               % (round(seq + 1, 1), feed_min)),
            })
        elif seq > feed_min - 1.0:
            conflicts.append({
                "code": "SEQUENCE_MARGIN_TIGHT",
                "level": "warn",
                "branch": name,
                "message": ("序列 %s s 与供料间隔 %s s 只差 %s s，余量偏小"
                            % (round(seq, 1), feed_min, round(feed_min - seq, 1))),
                "suggestion": "建议把供料间隔加大 1-2 s 或缩短保持时间",
            })

    return {
        "ok": not any(c["level"] == "error" for c in conflicts),
        "emitters": emitters,
        "feed_min_s": feed_min,
        "feed_max_s": feed_max,
        "branches": rows,
        "conflicts": conflicts,
    }
