"""Sorting-line regression: assert that every detected part is actually sorted.

The commissioning loop used to be "start the line and watch the arms".  This
module turns that into an assertion:

1. sample the live tags through the Factory I/O Web API
2. group consecutive samples into *part detections* (a run of non-zero vision
   bits) and *arm actions* (a run of ``Sorter N turn`` = TRUE)
3. pair every detection with the arm action that follows it, inside the
   expected delay window
4. report misses (no arm action), wrong-arm hits (metal pushed by arm 2) and
   late hits

Nothing is written unless ``start=True`` (which pulses the Start tag once).
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from . import faults as faults_mod
from . import values as values_mod

#: Vision bit patterns for the SortingLine project (All Digital mode 9).
DEFAULT_PATTERNS = {
    "metal": (True, True, True),
    "blue": (True, False, False),
    "green": (False, False, True),
}

#: Which arm each material must be pushed by.
DEFAULT_ARM = {"metal": 1, "blue": 2, "green": 2}

#: Accepted delay window (seconds) from detection to the arm pulse.
DEFAULT_WINDOWS = {"metal": (1.5, 4.5), "non_metal": (3.0, 7.0)}


def _bits(tags: List[dict], names: Tuple[str, str, str]) -> Optional[Tuple[bool, bool, bool]]:
    by_name = {t.get("name"): t.get("value") for t in tags}
    try:
        return (bool(by_name[names[0]]), bool(by_name[names[1]]), bool(by_name[names[2]]))
    except KeyError:
        return None


def _runs(samples: List[dict], key: str) -> List[Tuple[float, float]]:
    """Return ``[(start_t, end_t), ...]`` for consecutive True values of *key*."""
    out: List[Tuple[float, float]] = []
    cur_start: Optional[float] = None
    for s in samples:
        if s[key]:
            if cur_start is None:
                cur_start = s["t"]
        else:
            if cur_start is not None:
                out.append((cur_start, s["t"]))
                cur_start = None
    if cur_start is not None:
        out.append((cur_start, samples[-1]["t"]))
    return out


def _classify(bits: Tuple[bool, bool, bool], patterns: Dict[str, Tuple[bool, bool, bool]]) -> Optional[str]:
    for name, pat in patterns.items():
        if bits == pat:
            return name
    return None


def run_regression(base: Optional[str] = None, duration: float = 60.0,
                   interval: float = 0.1, start: bool = False,
                   patterns: Optional[Dict[str, Tuple[bool, bool, bool]]] = None,
                   arm_map: Optional[Dict[str, int]] = None,
                   windows: Optional[Dict[str, Tuple[float, float]]] = None,
                   bit_names: Tuple[str, str, str] = ("Vision Bit0", "Vision Bit1", "Vision Bit2"),
                   turn1: str = "Sorter 1 turn", turn2: str = "Sorter 2 turn",
                   dry_run: bool = True) -> dict:
    """Sample the line and assert that every detected part is sorted."""
    b = base or values_mod.DEFAULT_BASE
    patterns = patterns or DEFAULT_PATTERNS
    arm_map = arm_map or DEFAULT_ARM
    windows = windows or DEFAULT_WINDOWS

    result: dict = {
        "ok": False,
        "base": b,
        "duration_s": duration,
        "started": False,
        "detections": [],
        "arm_actions": [],
        "pairs": [],
        "misses": [],
        "wrong_arm": [],
        "late": [],
        "issues": [],
    }

    try:
        tags = values_mod.fetch_tags(b)
    except Exception as exc:  # noqa: BLE001
        result["issues"].append({"code": "WEB_API_UNREACHABLE", "level": "error",
                                 "message": "Factory I/O Web API 不可达：%s" % exc})
        return result

    names = {t.get("name") for t in tags}
    for n in list(bit_names) + [turn1, turn2]:
        if n not in names:
            result["issues"].append({"code": "TAG_MISSING", "level": "error",
                                     "message": "场景里没有标签 %r" % n})
    if result["issues"]:
        return result

    if start and not dry_run:
        try:
            faults_mod.set_force("Start", True, b, dry_run=False)
            time.sleep(1.6)
            faults_mod.release_force("Start", b, dry_run=False)
            result["started"] = True
        except Exception as exc:  # noqa: BLE001
            result["issues"].append({"code": "START_FAILED", "level": "warn",
                                     "message": "给启动信号失败：%s" % exc})
    elif start:
        result["issues"].append({"code": "DRY_RUN", "level": "info",
                                 "message": "dry_run=True，未真正给启动信号"})

    samples: List[dict] = []
    t0 = time.time()
    while time.time() - t0 < duration:
        try:
            tags = values_mod.fetch_tags(b)
        except Exception:  # noqa: BLE001
            continue
        by_name = {t.get("name"): t.get("value") for t in tags}
        bits = _bits(tags, bit_names)
        if bits is None:
            continue
        samples.append({
            "t": time.time() - t0,
            "bits": bits,
            "material": _classify(bits, patterns),
            "turn1": bool(by_name.get(turn1)),
            "turn2": bool(by_name.get(turn2)),
        })
        time.sleep(interval)

    if not samples:
        result["issues"].append({"code": "NO_SAMPLES", "level": "error",
                                 "message": "没有采到任何样本"})
        return result

    detections: List[dict] = []
    cur: Optional[dict] = None
    for s in samples:
        if s["material"]:
            if cur is None:
                cur = {"material": s["material"], "start": s["t"], "end": s["t"]}
            else:
                cur["end"] = s["t"]
        else:
            if cur is not None:
                detections.append(cur)
                cur = None
    if cur is not None:
        detections.append(cur)

    arm_actions = [{"arm": 1, "start": a, "end": b_} for a, b_ in _runs(samples, "turn1")]
    arm_actions += [{"arm": 2, "start": a, "end": b_} for a, b_ in _runs(samples, "turn2")]
    arm_actions.sort(key=lambda x: x["start"])

    pairs: List[dict] = []
    for d in detections:
        want_arm = arm_map.get(d["material"])
        win = windows.get("metal" if d["material"] == "metal" else "non_metal")
        hit = None
        for a in arm_actions:
            if a["arm"] != want_arm:
                continue
            delta = a["start"] - d["start"]
            if win[0] <= delta <= win[1]:
                hit = a
                break
        row = {
            "material": d["material"],
            "detected_at": round(d["start"], 2),
            "want_arm": want_arm,
            "window": list(win),
            "hit": None if hit is None else {
                "arm": hit["arm"], "at": round(hit["start"], 2),
                "delay": round(hit["start"] - d["start"], 2),
            },
        }
        pairs.append(row)
        if hit is None:
            # a detection close to the end of the sampling window may simply
            # not have had time to be sorted yet -- report it as pending
            if duration - d["start"] < win[1]:
                row["pending"] = True
                pairs[-1] = row
                continue
            same_arm_late = [a for a in arm_actions
                             if a["arm"] == want_arm and a["start"] > d["start"]]
            if same_arm_late:
                result["late"].append({
                    "material": d["material"], "detected_at": round(d["start"], 2),
                    "delay": round(same_arm_late[0]["start"] - d["start"], 2),
                    "window": list(win),
                })
            else:
                result["misses"].append({
                    "material": d["material"], "detected_at": round(d["start"], 2),
                })
        elif hit["arm"] != want_arm:
            result["wrong_arm"].append(row)

    result["detections"] = [{"material": d["material"], "at": round(d["start"], 2)}
                            for d in detections]
    result["arm_actions"] = [{"arm": a["arm"], "at": round(a["start"], 2),
                              "duration": round(a["end"] - a["start"], 2)}
                             for a in arm_actions]
    result["pairs"] = pairs
    result["ok"] = not (result["misses"] or result["wrong_arm"] or result["late"]
                        or [i for i in result["issues"] if i["level"] == "error"])
    return result


def to_junit(result: dict, suite_name: str = "sorting-regression"):
    """Build a JUnit ``<testsuite>`` element from a regression result."""
    import xml.etree.ElementTree as ET

    pairs = result.get("pairs") or []
    suite = ET.Element("testsuite", {
        "name": suite_name,
        "tests": str(len(pairs)),
        "failures": str(len(result.get("misses", [])) + len(result.get("wrong_arm", []))
                        + len(result.get("late", []))),
        "errors": "0",
        "skipped": str(len([p for p in pairs if p.get("pending")])),
    })
    for p in pairs:
        name = "%s@%.1fs" % (p["material"], p["detected_at"])
        case = ET.SubElement(suite, "testcase", {"name": name, "classname": suite_name})
        if p.get("pending"):
            ET.SubElement(case, "skipped", {"message": "sampling window ended"})
            continue
        hit = p.get("hit")
        if hit is None:
            ET.SubElement(case, "failure", {"message": "no arm action for %s" % p["material"]})
            continue
        if hit["arm"] != p["want_arm"]:
            ET.SubElement(case, "failure", {
                "message": "pushed by arm %s, expected %s" % (hit["arm"], p["want_arm"])})
            continue
        case.set("time", "%.2f" % hit["delay"])
        ET.SubElement(case, "system-out").text = (
            "arm %s at %.2fs, delay %.2fs" % (hit["arm"], hit["at"], hit["delay"]))
    for issue in result.get("issues", []):
        if issue.get("level") == "error":
            ET.SubElement(suite, "error", {"message": issue.get("message", "")})
    return suite


def write_junit(result: dict, path: str, suite_name: str = "sorting-regression") -> str:
    """Write the regression result as a JUnit XML report."""
    import xml.etree.ElementTree as ET

    suite = to_junit(result, suite_name=suite_name)
    tree = ET.ElementTree(suite)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return path
