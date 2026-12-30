"""I/O channel health checks for Factory I/O scenes.

Why this exists: on this machine (Factory I/O 2.5.10 + Siemens S7-PLCSIM
driver) the **analogue / numeric input channel never reaches the PLC's I
image**, while the Bool channel works fine.  Eight combinations of channel
type x offset x encoding x tag address were tried and all failed (see the
project's ``ISS-28``).  This check flags that risk *before* commissioning so
the engineer does not burn an hour on offset guessing.

The knowledge is version-bound: it is recorded for Factory I/O 2.5.10 and
the ``SiemensS7PLCSIM`` driver.  Other drivers/versions may behave
differently, so every finding carries the evidence string.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

#: Drivers with a *measured* analogue-input problem on this machine.
#: key = driver element name, value = evidence string.
ANALOGUE_INPUT_BROKEN = {
    "SiemensS7PLCSIM": (
        "本机实测（Factory I/O 2.5.10）：S7-PLCSIM 驱动的 Numeric/Int 输入"
        "不写 PLC 的 I 映像，8 组组合全部失败（ISS-28）"
    ),
}

_DRIVER_RE = re.compile(r"<([A-Za-z0-9_]+)>(.*?)</\1>", re.S)
_COUNT_RE = re.compile(
    r'<PointIOCount BitInputCount="(\d+)" BitOutputCount="(\d+)" '
    r'FloatInputCount="(\d+)" FloatOutputCount="(\d+)" '
    r'IntInputCount="(\d+)" IntOutputCount="(\d+)" '
    r'NumericInputCount="(\d+)" NumericOutputCount="(\d+)"'
)
_OFFSET_RE = re.compile(
    r'<PointIOOffset BitInputOffset="(\d+)" BitOutputOffset="(\d+)" '
    r'FloatInputOffset="(\d+)" FloatOutputOffset="(\d+)" '
    r'IntInputOffset="(\d+)" IntOutputOffset="(\d+)" '
    r'NumericInputOffset="(\d+)" NumericOutputOffset="(\d+)"'
)
_USEWORDS_RE = re.compile(r'<Properties[^>]*UseWords="(True|False)"')


def parse_driver(text: str, driver: str) -> Optional[dict]:
    """Return the target driver's I/O configuration, or ``None``.

    The search is scoped to the ``<Drivers>`` section: scanning the whole
    document made the non-greedy tag regex swallow everything from the first
    attribute-less element, so a driver could go unnoticed.
    """
    start = text.find("<Drivers")
    end = text.find("</Drivers>")
    scope = text[start:end] if start >= 0 <= end else text
    for m in _DRIVER_RE.finditer(scope):
        if m.group(1) != driver:
            continue
        body = m.group(2)
        cnt = _COUNT_RE.search(body)
        off = _OFFSET_RE.search(body)
        uw = _USEWORDS_RE.search(body)
        return {
            "driver": driver,
            "counts": {
                "bit_in": int(cnt.group(1)), "bit_out": int(cnt.group(2)),
                "float_in": int(cnt.group(3)), "float_out": int(cnt.group(4)),
                "int_in": int(cnt.group(5)), "int_out": int(cnt.group(6)),
                "numeric_in": int(cnt.group(7)), "numeric_out": int(cnt.group(8)),
            } if cnt else None,
            "offsets": {
                "bit_in": int(off.group(1)), "bit_out": int(off.group(2)),
                "float_in": int(off.group(3)), "float_out": int(off.group(4)),
                "int_in": int(off.group(5)), "int_out": int(off.group(6)),
                "numeric_in": int(off.group(7)), "numeric_out": int(off.group(8)),
            } if off else None,
            "use_words": (uw.group(1) == "True") if uw else None,
        }
    return None


def check_channels(text: str, driver: str) -> dict:
    """Return channel findings for one scene + driver."""
    cfg = parse_driver(text, driver)
    issues: List[dict] = []
    if cfg is None:
        return {
            "ok": False,
            "driver": driver,
            "issues": [{
                "code": "DRIVER_NOT_FOUND", "level": "error",
                "message": "场景里找不到驱动 <%s>" % driver,
            }],
        }

    c = cfg["counts"]
    if c is None:
        return {"ok": False, "driver": driver,
                "issues": [{"code": "NO_POINTIOCOUNT", "level": "error",
                            "message": "驱动段缺少 <PointIOCount>"}]}

    analogue_in = c["int_in"] + c["numeric_in"] + c["float_in"]
    if analogue_in and driver in ANALOGUE_INPUT_BROKEN:
        issues.append({
            "code": "ANALOGUE_INPUT_KNOWN_BROKEN",
            "level": "error",
            "message": ("驱动 %s 配置了 %d 个模拟量输入（Int %d + Numeric %d + Float %d），"
                        "但%s。建议改用 Bool 通道（如 VisionSensor All Digital "
                        "的 4 个 BinaryInput）或到位传感器。"
                        % (driver, analogue_in, c["int_in"], c["numeric_in"], c["float_in"],
                           ANALOGUE_INPUT_BROKEN[driver])),
            "suggestion": ("把模拟量传感器换成 Bool 输出；若必须用数值，"
                           "先用 force_tag 验证一次再继续"),
            "evidence": ANALOGUE_INPUT_BROKEN[driver],
        })

    if c["numeric_in"] and cfg["use_words"] is False:
        issues.append({
            "code": "NUMERIC_DWORD_ENCODING",
            "level": "info",
            "message": ("Numeric 输入 %d 个，UseWords=False（DWORD 32 位）。"
                        "PLC 标签必须是 DInt @ %%ID<offset>，偏移单位需与驱动一致。"
                        % c["numeric_in"]),
        })

    if c["bit_in"] == 0 and c["int_in"] == 0 and c["numeric_in"] == 0:
        issues.append({
            "code": "NO_INPUTS", "level": "warn",
            "message": "驱动没有任何输入点，场景无法把传感器状态送进 PLC",
        })

    if c["bit_out"] == 0:
        issues.append({
            "code": "NO_OUTPUTS", "level": "warn",
            "message": "驱动没有任何输出点，PLC 无法驱动执行器",
        })

    return {
        "ok": not any(i["level"] == "error" for i in issues),
        "driver": driver,
        "counts": c,
        "offsets": cfg["offsets"],
        "use_words": cfg["use_words"],
        "analogue_inputs": analogue_in,
        "issues": issues,
    }
