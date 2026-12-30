"""Static sequence-vs-feed check: read the LAD timers, compare with the scene.

Complements ``analyze_timing`` (which takes the branch lengths as a parameter):

* ``analyze_timing``  — scene side: "is the feed interval long enough?"
* ``check_sequence_timing`` — **program side**: "how long is the sequence the
  PLC actually runs?"  Read straight out of the LAD export, no commissioning
  run and no Factory I/O needed.

The classic failure it catches: the controller latches "part seen" for the
whole sorting sequence, so a sequence longer than the emitter interval
swallows the next part's rising edge.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

#: ``T#2.9s`` / ``T#500ms`` / ``T#1m30s`` -> seconds
_TIME_RE = re.compile(r"T#(?:(?P<m>\d+)m(?!s))?(?:(?P<s>\d+(?:\.\d+)?)s(?!m))?(?:(?P<ms>\d+)ms)?")

#: ``TS1Delay`` / ``TS1Hold`` -> ``TS1``
_TIMER_GROUP_RE = re.compile(r"^(.*?[A-Za-z])(\d+)")

#: One network = one ``SW.Blocks.CompileUnit``.
_NET_RE = re.compile(r"<SW\.Blocks\.CompileUnit\b.*?</SW\.Blocks\.CompileUnit>", re.S)
_TITLE_RE = re.compile(r'CompositionName="Title".*?<Text>([^<]*)</Text>', re.S)
_INSTANCE_RE = re.compile(
    r'<Part Name="TON"[^>]*>\s*<Instance Scope="GlobalVariable"[^>]*>\s*'
    r'<Component Name="([^"]+)"\s*/>\s*<Component Name="([^"]+)"\s*/>\s*</Instance>',
    re.S,
)
_PT_RE = re.compile(
    r'<Access Scope="TypedConstant"[^>]*>\s*<Constant>(.*?)</Constant>\s*</Access>',
    re.S,
)
_PT_VALUE_RE = re.compile(r"<ConstantValue>([^<]+)</ConstantValue>")
_EMITTER_RE = re.compile(r'<Emitter MinTimeToEmit="(\d+)" MaxTimeToEmit="(\d+)"')


def parse_time(text: str) -> Optional[float]:
    """``T#2.9s`` -> 2.9, ``T#500ms`` -> 0.5, ``T#1m30s`` -> 90.0."""
    m = _TIME_RE.search(text.strip())
    if not m:
        return None
    total = 0.0
    if m.group("m"):
        total += int(m.group("m")) * 60.0
    if m.group("s"):
        total += float(m.group("s"))
    if m.group("ms"):
        total += int(m.group("ms")) / 1000.0
    return round(total, 3)


def parse_timers(lad_xml: str) -> List[dict]:
    """Return ``[{"network": n, "title": ..., "db": ..., "member": ..., "pt_s": ...}]``."""
    out: List[dict] = []
    for idx, net in enumerate(_NET_RE.findall(lad_xml), 1):
        title_m = _TITLE_RE.search(net)
        title = title_m.group(1).strip() if title_m else ""
        inst = _INSTANCE_RE.search(net)
        pt_text = None
        pt = _PT_RE.search(net)
        if pt:
            vm = _PT_VALUE_RE.search(pt.group(1))
            if vm:
                pt_text = vm.group(1).strip()
        if not inst:
            continue
        out.append({
            "network": idx,
            "title": title,
            "db": inst.group(1),
            "member": inst.group(2),
            "pt": pt_text,
            "pt_s": parse_time(pt_text) if pt_text else None,
        })
    return out


def group_branches(timers: List[dict]) -> Dict[str, List[dict]]:
    """Group timers by their name prefix (``TS1Delay`` + ``TS1Hold`` -> ``TS1``)."""
    groups: Dict[str, List[dict]] = {}
    for t in timers:
        m = _TIMER_GROUP_RE.match(t["member"])
        key = m.group(0) if m else t["member"]
        groups.setdefault(key, []).append(t)
    return groups


def check_sequence_timing(scene_text: str, lad_xml: str,
                          max_extra_s: float = 1.5) -> dict:
    """Compare the PLC's sequence lengths with the scene's feed interval."""
    emitters = [{"index": i, "min": int(m.group(1)), "max": int(m.group(2))}
                for i, m in enumerate(_EMITTER_RE.finditer(scene_text), 1)]
    timers = parse_timers(lad_xml)
    groups = group_branches(timers)

    issues: List[dict] = []
    if not emitters:
        issues.append({"code": "NO_EMITTER", "level": "error",
                       "message": "场景里没有 <Emitter>，无法评估供料间隔"})
    if not timers:
        issues.append({"code": "NO_TIMERS", "level": "warn",
                       "message": "LAD 里没有 TON 定时器，无法评估序列长度"})

    feed_min = min((e["min"] for e in emitters), default=None)
    rows: List[dict] = []
    for key, group in sorted(groups.items()):
        total = sum((t["pt_s"] or 0.0) for t in group)
        row = {
            "branch": key,
            "timers": [{"member": t["member"], "pt": t["pt"], "pt_s": t["pt_s"],
                        "network": t["network"]} for t in group],
            "sequence_s": round(total, 2),
            "feed_min_s": feed_min,
            "margin_s": None if feed_min is None else round(feed_min - total, 2),
        }
        rows.append(row)
        if feed_min is not None:
            if total > feed_min:
                issues.append({
                    "code": "SEQUENCE_LONGER_THAN_FEED", "level": "error",
                    "branch": key,
                    "message": ("%s 序列 %.1f s > 供料最小间隔 %s s："
                                "锁存期间新料无法触发上升沿，会漏检"
                                % (key, total, feed_min)),
                    "suggestion": ("把 Emitter 间隔调到 >= %.1f s，或把 %s 缩短到合计 <= %.1f s"
                                   % (total + 1, key, feed_min)),
                })
            elif total > feed_min - max_extra_s:
                issues.append({
                    "code": "SEQUENCE_MARGIN_TIGHT", "level": "warn",
                    "branch": key,
                    "message": ("%s 序列 %.1f s 与供料间隔 %s s 只差 %.1f s，余量偏小"
                                % (key, total, feed_min, feed_min - total)),
                    "suggestion": "建议把供料间隔加大 1-2 s 或缩短保持时间",
                })

    return {
        "ok": not any(i["level"] == "error" for i in issues),
        "emitters": emitters,
        "feed_min_s": feed_min,
        "timer_count": len(timers),
        "timers": timers,
        "branches": rows,
        "issues": issues,
    }
