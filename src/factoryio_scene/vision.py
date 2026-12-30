"""Factory I/O component knowledge base (version-bound constants).

Everything in this module was established by reading the shipped component
assembly (``Factory IO_Data/Managed/Assembly-CSharp.dll``) and by testing the
real scene on this machine.  It is **bound to the Factory I/O version** noted
below; re-verify after an upgrade.

Sources:

* operating-mode order: confirmed against the Factory I/O UI dropdown and the
  scene's ``$C_VisionSensor_OM_*`` description keys
* All Digital bit encoding: decompiled ``VisionSensorDetectsAllBinary.Update``
* pivot arm semantics: decompiled ``PivotArmSorterLeft.Update`` /
  ``PivotArmSorterRight.Update`` and ``PivotArmSorter.InternalTick``
"""

from __future__ import annotations

from typing import Dict, List, Optional

#: Factory I/O build this knowledge base was verified against.
VERIFIED_VERSION = "2.5.10"

#: VisionSensor operating modes, **0-based index** -> mode key.
#: Order confirmed against the Factory I/O UI dropdown (2026-12-30).
VISION_MODES: List[dict] = [
    {"index": 0, "key": "DetectsBlueBases", "name": "Blue Base",
     "io": ["BitInput"], "kind": "single"},
    {"index": 1, "key": "DetectsGreenBases", "name": "Green Base",
     "io": ["BitInput"], "kind": "single"},
    {"index": 2, "key": "DetectsMetalBases", "name": "Metal Base",
     "io": ["BitInput"], "kind": "single"},
    {"index": 3, "key": "DetectsBlueLids", "name": "Blue Lid",
     "io": ["BitInput"], "kind": "single"},
    {"index": 4, "key": "DetectsGreenLids", "name": "Green Lid",
     "io": ["BitInput"], "kind": "single"},
    {"index": 5, "key": "DetectsMetalLids", "name": "Metal Lid",
     "io": ["BitInput"], "kind": "single"},
    {"index": 6, "key": "DetectsBlueRawMaterial", "name": "Blue Raw Material",
     "io": ["BitInput"], "kind": "single"},
    {"index": 7, "key": "DetectsGreenRawMaterial", "name": "Green Raw Material",
     "io": ["BitInput"], "kind": "single"},
    {"index": 8, "key": "DetectsMetalRawMaterial", "name": "Metal Raw Material",
     "io": ["BitInput"], "kind": "single"},
    {"index": 9, "key": "DetectsAllBinary", "name": "All Digital",
     "io": ["BitInput", "BitInput", "BitInput", "BitInput"], "kind": "binary"},
    {"index": 10, "key": "DetectsAllNumerical", "name": "All Numerical",
     "io": ["IntInput"], "kind": "numeric"},
    {"index": 11, "key": "DetectsAllID", "name": "All ID",
     "io": ["IntInput"], "kind": "numeric"},
]

#: Item codes reported by ``All Numerical`` (index 10), verified against the
#: built-in ``Sorting Station`` scene and the shipped assembly.
VISION_NUMERIC_CODES: Dict[int, str] = {
    0: "no part",
    1: "blue raw material",
    2: "green raw material",
    4: "metal raw material",
    5: "blue product base",
    6: "green product base",
    7: "metal product base",
}

#: ``All Digital`` (index 9) bit encoding for **raw materials**.
#: Derived from ``VisionSensorDetectsAllBinary.Update`` where
#: ``flag6 = base``, ``flag7 = lid``, ``flag8 = raw material``,
#: ``flag9 = blue``, ``flag10 = green``, ``flag11 = metal``.
RAW_MATERIAL_BITS: Dict[str, Dict[str, int]] = {
    "blue":  {"Bit0": 1, "Bit1": 0, "Bit2": 0, "Bit3": 0},
    "green": {"Bit0": 0, "Bit1": 0, "Bit2": 1, "Bit3": 0},
    "metal": {"Bit0": 1, "Bit1": 1, "Bit2": 1, "Bit3": 0},
}

#: ``All Digital`` bit encoding for product bases / lids (for completeness).
BASE_LID_BITS: Dict[str, Dict[str, int]] = {
    "blue_base":  {"Bit0": 1, "Bit1": 1, "Bit2": 0, "Bit3": 0},
    "green_base": {"Bit0": 0, "Bit1": 1, "Bit2": 1, "Bit3": 0},
    "metal_base": {"Bit0": 1, "Bit1": 0, "Bit2": 1, "Bit3": 1},
    "blue_lid":   {"Bit0": 1, "Bit1": 0, "Bit2": 1, "Bit3": 0},
    "green_lid":  {"Bit0": 0, "Bit1": 1, "Bit2": 1, "Bit3": 0},
    "metal_lid":  {"Bit0": 0, "Bit1": 0, "Bit2": 0, "Bit3": 1},
}

#: Which ``All Digital`` bit reliably identifies metal **raw material**.
METAL_RAW_BIT = "Bit1"

#: PivotArmSorter semantics, from the decompiled operating modes.
PIVOT_ARM = {
    "left": {
        "operating_mode_key": "$C_PivotArmSorter_OM_TurnLeft_NAME",
        "limits": [0.0, 45.0],
        "turn_true": "RotateDirection = +1 (swings toward the high limit, 45 deg)",
        "turn_false": "RotateDirection = -1 (returns toward 0 deg)",
        "belt": "BeltTargetSpeed = (Rotate XOR Reverse) ? +/-beltSpeed : 0",
        "note": "Turn is a LEVEL: hold it while the part is at the arm, release to return",
    },
    "right": {
        "operating_mode_key": "$C_PivotArmSorter_OM_TurnRight_NAME",
        "limits": [-45.0, 0.0],
        "turn_true": "RotateDirection = -1 (swings toward the low limit, -45 deg)",
        "turn_false": "RotateDirection = +1 (returns toward 0 deg)",
        "belt": "BeltTargetSpeed = (Rotate XOR Reverse) ? +/-beltSpeed : 0",
        "note": "Turn is a LEVEL: hold it while the part is at the arm, release to return",
    },
    "arm_speed_deg_s": 50.0,
    "swing_to_45_s": 0.9,
}

#: Gotchas learned during commissioning (each tied to the failure it caused).
GOTCHAS: List[dict] = [
    {
        "code": "REVERSE_GROUP_IS_BELT_REVERSE",
        "component": "PivotArmSorter",
        "text": ("`Reverse` GroupIO 是**臂皮带反转**，不是「臂回位」。"
                 "把诊断信号镜像到 Sorter*Reverse 会让皮带反转并干扰推料。"),
    },
    {
        "code": "TURN_IS_A_LEVEL",
        "component": "PivotArmSorter",
        "text": ("Turn 是电平：`Turn=TRUE` 期间臂持续转向限位，`Turn=FALSE` 回位。"
                 "必须保持到料被推走，且要在料到达**之前**开始摆"
                 "（摆到 45° 约需 0.9 s）。"),
    },
    {
        "code": "ALL_DIGITAL_IS_A_BINARY_CODE",
        "component": "VisionSensor",
        "text": ("All Digital 的 4 个 Bit 是物料类型的**二进制编码**，不是「一位一颜色」。"
                 "金属原料会同时置位 Bit0/Bit1/Bit2，**金属判断必须用 Bit1**。"),
    },
    {
        "code": "MODE_INDEX_IS_ZERO_BASED",
        "component": "VisionSensor",
        "text": ("操作模式号是 **0 起索引**。All Digital=9、All Numerical=10、All ID=11；"
                 "模式 12 越界会抛 IndexOutOfRangeException。"),
    },
]


def describe_vision() -> dict:
    """Return the VisionSensor knowledge base."""
    return {
        "ok": True,
        "verified_factoryio_version": VERIFIED_VERSION,
        "modes": VISION_MODES,
        "numeric_codes": [{"value": k, "meaning": v} for k, v in sorted(VISION_NUMERIC_CODES.items())],
        "all_digital_raw_material_bits": RAW_MATERIAL_BITS,
        "all_digital_base_lid_bits": BASE_LID_BITS,
        "metal_raw_bit": METAL_RAW_BIT,
        "formulas": {
            "any_part": "Bit0 OR Bit1 OR Bit2",
            "metal_raw_material": METAL_RAW_BIT,
        },
        "gotchas": [g for g in GOTCHAS if g["component"] == "VisionSensor"],
    }


def describe_pivot_arm() -> dict:
    """Return the PivotArmSorter knowledge base."""
    return {
        "ok": True,
        "verified_factoryio_version": VERIFIED_VERSION,
        **PIVOT_ARM,
        "gotchas": [g for g in GOTCHAS if g["component"] == "PivotArmSorter"],
    }


def describe_all() -> dict:
    return {
        "ok": True,
        "verified_factoryio_version": VERIFIED_VERSION,
        "vision": describe_vision(),
        "pivot_arm": describe_pivot_arm(),
        "gotchas": GOTCHAS,
    }


def classify_all_digital(bits: Dict[str, bool]) -> Optional[str]:
    """Map an All Digital bit dict to a raw material name (or ``None``)."""
    for name, pat in RAW_MATERIAL_BITS.items():
        if all(bool(bits.get(k)) == bool(v) for k, v in pat.items()):
            return name
    return None
