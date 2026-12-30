"""One-shot commissioning report: aggregate every offline check into one document.

Produces the data behind the thesis chapter "调试与联调" without hand-copying
hashes, tag counts and timer values out of five different tools.

The report is **offline by default** (scene XML + LAD export + optional PLC tag
table).  Pass ``base=`` to also embed a live regression result from the
Factory I/O Web API.
"""

from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

from . import channels as channels_mod
from . import geometry as geometry_mod
from . import ladcheck as ladcheck_mod
from . import ladtiming as ladtiming_mod
from . import regression as regression_mod
from . import scene as scene_mod
from . import timing as timing_mod


def _read_json(path: str) -> Optional[dict]:
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _read_text(path: str) -> Optional[str]:
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def build_report(scene_path: str, driver: str = "SiemensS7PLCSIM",
                 plc_tags_path: str = "", lad_path: str = "",
                 branches: Optional[dict] = None,
                 belt_speed: float = geometry_mod.DEFAULT_BELT_SPEED,
                 base: Optional[str] = None, regression_duration: float = 0.0) -> dict:
    """Aggregate every offline check into one report dict."""
    t0 = time.time()
    report: dict = {
        "ok": False,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "driver": driver,
        "scene": None,
        "lad": None,
        "plc_tags": None,
        "channels": None,
        "geometry": None,
        "timing": None,
        "lad_validation": None,
        "lad_timing": None,
        "regression": None,
        "summary": {"errors": 0, "warnings": 0, "infos": 0},
        "issues": [],
    }

    if not os.path.isfile(scene_path):
        report["issues"].append({"code": "SCENE_NOT_FOUND", "level": "error",
                                 "message": "场景文件不存在：%s" % scene_path})
        return report

    text = scene_mod.read_text(scene_path)
    report["scene"] = {
        "path": os.path.abspath(scene_path),
        "sha256": scene_mod.sha256(scene_path),
        "size": os.path.getsize(scene_path),
        "emitters": scene_mod.emitter_intervals(text),
        "forced_tags": scene_mod.forced_tags(text),
        "tag_count": len(scene_mod.parse_tag_list(text)),
    }

    # --- channel health ---
    ch = channels_mod.check_channels(text, driver)
    report["channels"] = ch
    for i in ch["issues"]:
        report["issues"].append(dict(i, source="channels"))

    # --- geometry ---
    geo = geometry_mod.analyze_geometry(text, belt_speed=belt_speed)
    report["geometry"] = geo

    # --- timing ---
    tim = timing_mod.analyze_timing(text, branches=branches)
    report["timing"] = tim
    for i in tim["conflicts"]:
        report["issues"].append(dict(i, source="timing"))

    # --- LAD export ---
    lad_xml = _read_text(lad_path or "")
    if lad_xml:
        report["lad"] = {
            "path": os.path.abspath(lad_path),
            "sha256": scene_mod.sha256(lad_path),
            "size": os.path.getsize(lad_path),
        }
        val = ladcheck_mod.validate_lad(lad_xml)
        report["lad_validation"] = val
        for i in val["issues"]:
            report["issues"].append(dict(i, source="lad_validation"))

        lt = ladtiming_mod.check_sequence_timing(text, lad_xml)
        report["lad_timing"] = lt
        for i in lt["issues"]:
            report["issues"].append(dict(i, source="lad_timing"))

    # --- PLC tag table (optional, only for the count) ---
    tags = _read_json(plc_tags_path)
    if tags is not None:
        items = None
        if isinstance(tags, dict):
            for key in ("items", "tags", "declarations"):
                if isinstance(tags.get(key), list):
                    items = tags[key]
                    break
        elif isinstance(tags, list):
            items = tags
        report["plc_tags"] = {
            "path": os.path.abspath(plc_tags_path),
            "count": len(items) if items is not None else 0,
            "names": ([t.get("name") for t in items if isinstance(t, dict)]
                      if items else []),
        }

    # --- live regression (optional) ---
    if base and regression_duration:
        try:
            report["regression"] = regression_mod.run_regression(
                base=base, duration=regression_duration, dry_run=True)
        except Exception as exc:  # noqa: BLE001
            report["issues"].append({"code": "REGRESSION_FAILED", "level": "warn",
                                     "message": "回归采样失败：%s" % exc,
                                     "source": "regression"})

    # --- summary ---
    counts = {"error": 0, "warn": 0, "info": 0}
    for i in report["issues"]:
        lvl = i.get("level", "info")
        if lvl in counts:
            counts[lvl] += 1
    report["summary"] = {"errors": counts["error"], "warnings": counts["warn"],
                         "infos": counts["info"]}
    report["ok"] = counts["error"] == 0
    report["elapsed_s"] = round(time.time() - t0, 2)
    return report


def render_markdown(report: dict) -> str:
    """Render the report as Markdown (thesis-friendly)."""
    lines: List[str] = []
    lines.append("# 联调报告")
    lines.append("")
    lines.append("- 生成时间：%s" % report.get("generated_at"))
    lines.append("- 目标驱动：`%s`" % report.get("driver"))
    lines.append("- 结论：**%s**" % ("PASS" if report.get("ok") else "FAIL"))
    s = report.get("summary") or {}
    lines.append("- 问题统计：错误 %s / 警告 %s / 提示 %s"
                 % (s.get("errors"), s.get("warnings"), s.get("infos")))
    lines.append("")

    sc = report.get("scene")
    if sc:
        lines.append("## 1. 场景")
        lines.append("")
        lines.append("| 项 | 值 |")
        lines.append("|---|---|")
        lines.append("| 路径 | `%s` |" % sc["path"])
        lines.append("| SHA-256 | `%s` |" % sc["sha256"])
        lines.append("| 大小 | %s B |" % sc["size"])
        lines.append("| 标签数 | %s |" % sc["tag_count"])
        if sc.get("emitters"):
            e = sc["emitters"][0]
            lines.append("| 供料间隔 | %s-%s s |" % (e["min"], e["max"]))
        lines.append("")

    ch = report.get("channels")
    if ch:
        c = ch.get("counts") or {}
        lines.append("## 2. 通道健康")
        lines.append("")
        lines.append("| 方向 | Bit | Int | Numeric | Float |")
        lines.append("|---|---|---|---|---|")
        lines.append("| 输入 | %s | %s | %s | %s |"
                     % (c.get("bit_in"), c.get("int_in"), c.get("numeric_in"), c.get("float_in")))
        lines.append("| 输出 | %s | %s | %s | %s |"
                     % (c.get("bit_out"), c.get("int_out"), c.get("numeric_out"), c.get("float_out")))
        lines.append("")
        lines.append("- `UseWords`：%s（%s）" % (ch.get("use_words"),
                                             "WORD 16 位" if ch.get("use_words") else "DWORD 32 位"))
        if ch["issues"]:
            for i in ch["issues"]:
                lines.append("- **[%s] %s**：%s" % (i["level"].upper(), i["code"], i["message"]))
        else:
            lines.append("- 无通道风险")
        lines.append("")

    geo = report.get("geometry")
    if geo:
        lines.append("## 3. 物料流几何")
        lines.append("")
        lines.append("流向：`%s%s`（皮带速度 %.1f 单位/s）"
                     % (geo["flow_axis"], "+" if geo["flow_sign"] > 0 else "-", geo["belt_speed"]))
        lines.append("")
        lines.append("| 站点 | Z 坐标 |")
        lines.append("|---|---|")
        for o in geo["objects"]:
            lines.append("| %s | %s |" % (o["label"], o["z"]))
        lines.append("")
        lines.append("**建议定时器**")
        lines.append("")
        lines.append("| 分拣臂 Z | 距传感器 | 行进 | 建议延时 | 建议保持 |")
        lines.append("|---|---|---|---|---|")
        for t in geo.get("suggested_timers", []):
            if t.get("suggested_delay_s") is None:
                lines.append("| %s | - | - | - | %s |" % (t["sorter_z"], t["note"]))
            else:
                lines.append("| %s | %.1f | %.1fs | **%.1fs** | %.1fs |"
                             % (t["sorter_z"], t["distance"], t["travel_s"],
                                t["suggested_delay_s"], t["suggested_hold_s"]))
        lines.append("")

    for title, key in (("4. 序列 vs 供料（场景参数）", "timing"),
                       ("5. 序列 vs 供料（LAD 定时器）", "lad_timing")):
        blk = report.get(key)
        if not blk:
            continue
        lines.append("## %s" % title)
        lines.append("")
        if key == "timing":
            lines.append("供料间隔：%s-%s s" % (blk.get("feed_min_s"), blk.get("feed_max_s")))
            lines.append("")
            lines.append("| 分支 | 延时 | 保持 | 序列 | 余量 |")
            lines.append("|---|---|---|---|---|")
            for b in blk["branches"]:
                lines.append("| %s | %ss | %ss | %.1fs | %.1fs |"
                             % (b["branch"], b["delay_s"], b["hold_s"],
                                b["sequence_s"], b["margin_s"]))
        else:
            lines.append("LAD 定时器：%s 个" % blk.get("timer_count"))
            lines.append("")
            lines.append("| 分支 | 序列 | 余量 | 定时器 |")
            lines.append("|---|---|---|---|")
            for b in blk["branches"]:
                names = ", ".join("%s=%s" % (t["member"], t["pt"]) for t in b["timers"])
                lines.append("| %s | %.1fs | %s | %s |"
                             % (b["branch"], b["sequence_s"],
                                b["margin_s"], names))
        if blk.get("conflicts"):
            lines.append("")
            for c in blk["conflicts"]:
                lines.append("- **[%s] %s**：%s" % (c["level"].upper(), c["code"], c["message"]))
        if blk.get("issues"):
            lines.append("")
            for i in blk["issues"]:
                lines.append("- **[%s] %s**：%s" % (i["level"].upper(), i["code"], i["message"]))
        lines.append("")

    val = report.get("lad_validation")
    if val:
        lines.append("## 6. LAD 导入前校验")
        lines.append("")
        lines.append("- 网络数：%s" % val["network_count"])
        lines.append("- 问题：%s（错误 %s）" % (val["issue_count"], val["error_count"]))
        if val["issues"]:
            for i in val["issues"]:
                where = ("网络 %s" % i["network"]) if i.get("network") else "-"
                lines.append("- **[%s] %s** %s：%s"
                             % (i["level"].upper(), i["code"], where, i["message"]))
        else:
            lines.append("- 无问题")
        lines.append("")

    reg = report.get("regression")
    if reg:
        lines.append("## 7. 联调回归")
        lines.append("")
        lines.append("- 采样：%ss，检测 %s 个，摆臂 %s 次"
                     % (reg["duration_s"], len(reg["detections"]), len(reg["arm_actions"])))
        lines.append("")
        lines.append("| 物料 | 检测时刻 | 目标臂 | 实际臂 | 延时 |")
        lines.append("|---|---|---|---|---|")
        for p in reg["pairs"]:
            if p.get("pending"):
                lines.append("| %s | %.1fs | %s | - | 待观察 |"
                             % (p["material"], p["detected_at"], p["want_arm"]))
            elif p["hit"]:
                lines.append("| %s | %.1fs | %s | %s | %.1fs |"
                             % (p["material"], p["detected_at"], p["want_arm"],
                                p["hit"]["arm"], p["hit"]["delay"]))
            else:
                lines.append("| %s | %.1fs | %s | **漏检** | - |"
                             % (p["material"], p["detected_at"], p["want_arm"]))
        lines.append("")

    lines.append("## 8. 问题汇总")
    lines.append("")
    if report["issues"]:
        for i in report["issues"]:
            src = ("%s / " % i["source"]) if i.get("source") else ""
            lines.append("- **[%s] %s%s**：%s"
                         % (i.get("level", "info").upper(), src, i.get("code"), i.get("message")))
    else:
        lines.append("无问题。")
    lines.append("")
    return "\n".join(lines)


def write_report(report: dict, path: str) -> str:
    """Write the Markdown report to *path*."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(render_markdown(report))
    return path
