"""Scene geometry analysis for Factory I/O ``.factoryio`` files.

Answers the questions that used to be answered by hand during commissioning:

* where are the emitters / belts / sensors / sorters / removers?
* what is the material flow chain (ordered along the belt ``Forward`` axis)?
* how far is each station from the vision sensor, and how long does the part
  take to get there?
* what should the delay timers be so the arm swings *just before* the part
  arrives?

The module is pure parsing + arithmetic: it never writes a scene.
"""

from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple

#: Factory I/O scene units are centimetres in the shipped scenes; the belt
#: speed documented by Factory I/O is 0.45 m/s.  Calibrated against the
#: SortingLine project (metal 17 units -> 2.6 s, non-metal 28 units -> 4.7 s)
#: the effective speed is ~6.2 units/s, so we keep that as the default and
#: expose it as a parameter.
DEFAULT_BELT_SPEED = 6.2  # scene units per second

#: How long a ``PivotArmSorter`` needs to swing from 0 to 45 degrees
#: (``armSpeed = 50`` deg/s in the prefab).
ARM_SWING_S = 0.9

_OBJECT_RE = re.compile(
    r'<Proxy PrefabName="([^"]+)"[^>]*>\s*'
    r'<Position X="(-?[\d.]+)" Y="(-?[\d.]+)" Z="(-?[\d.]+)"\s*/>\s*'
    r'<Rotation[^>]*/>\s*'
    r'<FineRotation>[^<]*</FineRotation>\s*'
    r'<FinePosition>[^<]*</FinePosition>\s*'
    r'<Forward X="(-?[\d.]+)" Y="(-?[\d.]+)" Z="(-?[\d.]+)"',
    re.S,
)

_EMITTER_RE = re.compile(
    r'<Emitter MinTimeToEmit="(\d+)" MaxTimeToEmit="(\d+)"'
)

#: Prefabs that participate in the material flow, in the order they usually
#: appear along a line.
FLOW_PREFABS = (
    "Emitter",
    "BeltConveyor2M",
    "BeltConveyor4M",
    "BeltConveyor6M",
    "RollerConveyor2M",
    "RollerConveyor4M",
    "RollerConveyor6M",
    "VisionSensor",
    "DiffusePhotoelectricSensor",
    "RetroreflectivePhotoelectricSensor",
    "CapacitiveSensor",
    "InductiveSensor",
    "PivotArmSorter",
    "PopUpWheelSorter",
    "Turntable",
    "StopBlade",
    "ChuteConveyor",
    "Remover",
    "Pusher",
    "Elevator",
    "Palletizer",
    "StackerCrane",
)

#: Human labels for the prefabs above.
PREFAB_LABELS = {
    "Emitter": "发射器",
    "BeltConveyor2M": "皮带 2M",
    "BeltConveyor4M": "皮带 4M",
    "BeltConveyor6M": "皮带 6M",
    "RollerConveyor2M": "滚筒线 2M",
    "RollerConveyor4M": "滚筒线 4M",
    "RollerConveyor6M": "滚筒线 6M",
    "VisionSensor": "视觉传感器",
    "DiffusePhotoelectricSensor": "漫反射光电",
    "RetroreflectivePhotoelectricSensor": "反射式光电",
    "CapacitiveSensor": "电容传感器",
    "InductiveSensor": "电感传感器",
    "PivotArmSorter": "摆臂分拣",
    "PopUpWheelSorter": "弹出轮分拣",
    "Turntable": "转盘",
    "StopBlade": "挡料刀片",
    "ChuteConveyor": "溜槽",
    "Remover": "移除器",
    "Pusher": "推杆",
    "Elevator": "提升机",
    "Palletizer": "码垛机",
    "StackerCrane": "堆垛机",
}


def parse_objects(text: str) -> List[dict]:
    """Return every placed prefab with position and forward vector."""
    out: List[dict] = []
    for m in _OBJECT_RE.finditer(text):
        prefab = m.group(1)
        if prefab not in PREFAB_LABELS:
            continue
        out.append({
            "prefab": prefab,
            "label": PREFAB_LABELS[prefab],
            "x": float(m.group(2)),
            "y": float(m.group(3)),
            "z": float(m.group(4)),
            "forward": (float(m.group(5)), float(m.group(6)), float(m.group(7))),
        })
    return out


def flow_axis(objects: List[dict]) -> Tuple[str, float]:
    """Return ``(axis, sign)`` describing the dominant material flow.

    The axis is one of ``"x"``, ``"y"``, ``"z"``; ``sign`` is ``+1`` or ``-1``
    and says which way the parts travel along that axis.
    """
    belts = [o for o in objects if o["prefab"].startswith(("BeltConveyor", "RollerConveyor"))]
    if not belts:
        return "z", -1.0
    sx = sum(o["forward"][0] for o in belts)
    sy = sum(o["forward"][1] for o in belts)
    sz = sum(o["forward"][2] for o in belts)
    best = max((abs(sx), "x", sx), (abs(sy), "y", sy), (abs(sz), "z", sz))
    return best[1], (1.0 if best[2] >= 0 else -1.0)


def build_chain(objects: List[dict], axis: str, sign: float) -> List[dict]:
    """Order the flow objects along *axis* in travel order."""
    idx = {"x": 0, "y": 1, "z": 2}[axis]
    keyed = []
    for o in objects:
        pos = (o["x"], o["y"], o["z"])[idx]
        keyed.append((sign * pos, o))
    keyed.sort(key=lambda kv: kv[0])
    return [o for _, o in keyed]


def _dist(a: dict, b: dict) -> float:
    return math.sqrt((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 + (a["z"] - b["z"]) ** 2)


def analyze_geometry(text: str, belt_speed: float = DEFAULT_BELT_SPEED,
                     arm_swing_s: float = ARM_SWING_S) -> dict:
    """Full geometry report for one scene."""
    objects = parse_objects(text)
    axis, sign = flow_axis(objects)
    chain = build_chain(objects, axis, sign)

    emitters = [{"index": i, "min": int(m.group(1)), "max": int(m.group(2))}
                for i, m in enumerate(_EMITTER_RE.finditer(text), 1)]

    sensors = [o for o in chain if o["prefab"].endswith("Sensor")]
    sorters = [o for o in chain if o["prefab"] in ("PivotArmSorter", "PopUpWheelSorter", "Turntable")]
    removers = [o for o in chain if o["prefab"] == "Remover"]

    segments: List[dict] = []
    for a, b in zip(chain, chain[1:]):
        d = _dist(a, b)
        segments.append({
            "from": a["label"], "from_z": a["z"],
            "to": b["label"], "to_z": b["z"],
            "distance": round(d, 2),
            "travel_s": round(d / belt_speed, 2) if belt_speed else None,
        })

    # Suggested timers: for every sorter, the delay is
    #   (distance from the *nearest upstream sensor*) / speed - arm swing time
    suggested: List[dict] = []
    for s in sorters:
        upstream = [x for x in sensors if (sign * (x["z"] - s["z"])) < 0]
        ref = max(upstream, key=lambda x: sign * x["z"]) if upstream else None
        if ref is None:
            suggested.append({
                "sorter_z": s["z"],
                "sensor_z": None,
                "distance": None,
                "suggested_delay_s": None,
                "note": "上游没有传感器，无法估算延时",
            })
            continue
        d = _dist(ref, s)
        travel = d / belt_speed if belt_speed else 0.0
        delay = max(0.0, travel - arm_swing_s)
        suggested.append({
            "sorter_z": s["z"],
            "sensor_z": ref["z"],
            "distance": round(d, 2),
            "travel_s": round(travel, 2),
            "arm_swing_s": arm_swing_s,
            "suggested_delay_s": round(delay, 1),
            "suggested_hold_s": round(travel - delay + 0.5, 1),
        })

    return {
        "ok": True,
        "flow_axis": axis,
        "flow_sign": sign,
        "belt_speed": belt_speed,
        "emitters": emitters,
        "object_count": len(objects),
        "objects": [{"prefab": o["prefab"], "label": o["label"],
                     "x": o["x"], "y": o["y"], "z": o["z"]} for o in chain],
        "segments": segments,
        "sensors": [{"z": s["z"], "x": s["x"]} for s in sensors],
        "sorters": [{"z": s["z"], "x": s["x"]} for s in sorters],
        "removers": [{"z": s["z"], "x": s["x"]} for s in removers],
        "suggested_timers": suggested,
    }
