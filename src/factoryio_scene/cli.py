"""Command line interface: ``factoryio-scene <command>``."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys

from . import channels as channels_mod
from . import geometry as geometry_mod
from . import junit as junit_mod
from . import ladcheck as ladcheck_mod
from . import ladtiming as ladtiming_mod
from . import regression as regression_mod
from . import report as report_mod
from . import session as session_mod
from . import scene as scene_mod
from . import timing as timing_mod
from . import values as values_mod
from . import vision as vision_mod
from .crosscheck import crosscheck_scene, render as render_crosscheck
from .diff import diff_scenes, render as render_diff
from .faults import (clear_all_faults, clear_fault, release_force, render as render_fault,
                     set_fault, set_force)
from .history import load as load_history, render as render_history
from .mcp_server import DEFAULT_SCENE, serve_stdio
from .patch import apply_actions
from .pipeline import describe_plan, load_plan, render as render_pipeline, run_pipeline
from .snapshot import create_snapshot, list_snapshots
from .validate import DEFAULT_DRIVER, collect_issues, render, to_sarif


def _expand_scenes(args) -> list:
    """Expand positional paths + optional --glob into a list of scene paths."""
    import glob as _glob
    paths = list(args.scene or [])
    if args.glob:
        paths.extend(sorted(_glob.glob(args.glob)))
    if not paths:
        paths = [DEFAULT_SCENE]
    # 去重并保持顺序
    seen, out = set(), []
    for p in paths:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _cmd_validate(args) -> int:
    paths = _expand_scenes(args)
    results = [collect_issues(p, args.driver) for p in paths]
    all_ok = all(r["ok"] for r in results)

    if args.sarif:
        # 多场景时合并 runs
        runs = []
        for path, result in zip(paths, results):
            sarif = to_sarif(result, uri=os.path.basename(path))
            runs.extend(sarif["runs"])
        payload = {"$schema": to_sarif(results[0])["$schema"], "version": "2.1.0", "runs": runs}
        if args.sarif == "-":
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            with open(args.sarif, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            print("SARIF written to %s" % args.sarif)
    elif args.json:
        if len(results) == 1:
            print(json.dumps(results[0], ensure_ascii=False, indent=2))
        else:
            print(json.dumps({"ok": all_ok, "results": results}, ensure_ascii=False, indent=2))
    else:
        for path, result in zip(paths, results):
            if len(paths) > 1:
                print()
                print("#" * 74)
                print("# %s" % path)
                print("#" * 74)
            print(render(result))
    return 0 if all_ok else 1


def _cmd_patch(args) -> int:
    actions = json.loads(args.actions) if args.actions else []
    if args.emitter:
        for spec in args.emitter:
            idx, mn, mx = (int(x) for x in spec.split(":"))
            actions.append({"op": "emitter", "index": idx, "min": mn, "max": mx})
    if args.unforce:
        actions.append({"op": "unforce"})
    if args.fix_binding:
        actions.append({"op": "fix_binding"})
    if args.set_count:
        i, o = (int(x) for x in args.set_count.split(":"))
        actions.append({"op": "set_count", "in": i, "out": o})
    if not actions:
        print("nothing to do: pass --emitter/--unforce/--fix-binding/--set-count or --actions")
        return 1

    result = apply_actions(args.scene, actions, args.driver, dry_run=not args.apply)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("changed:", result["changed"])
        for change in result["changes"]:
            print("  -", change)
        if result["backup"]:
            print("backup:", result["backup"])
        print("sha256_before:", result["sha256_before"])
        print("sha256_after :", result["sha256_after"])
        if result.get("verify_ok") is not None:
            print("verify:", "OK" if result["verify_ok"] else "FAILED")
        if result.get("rolled_back"):
            print("rolled back to backup")
        if not args.apply:
            print("(dry run — pass --apply to write)")
    return 0 if result["ok"] else 1


def _cmd_snapshot(args) -> int:
    result = create_snapshot(args.scene, out_dir=args.out_dir, note=args.note)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_values(args) -> int:
    rules = None
    if getattr(args, "expect_file", None):
        try:
            rules = values_mod.load_rules(args.expect_file)
        except Exception as exc:  # noqa: BLE001
            print("cannot load rules file (%s): %s" % (args.expect_file, exc))
            return 1
    try:
        result = values_mod.fetch_summary(base=args.base, check=args.check or bool(rules),
                                          rules=rules)
    except Exception as exc:  # noqa: BLE001
        print("cannot reach Factory I/O Web API (%s): %s" % (args.base, exc))
        print("enable it in the Factory I/O console: app.web_server = True")
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("tags: %d   forced: %s" % (result["count"], result["forced"] or "none"))
        if "check" in result:
            print("check:", "PASS" if result["check"]["ok"] else "FAIL")
            for fail in result["check"]["fails"]:
                print("  -", fail)
    return 0 if result.get("check", {}).get("ok", True) else 2


def _cmd_diff(args) -> int:
    result = diff_scenes(args.a, args.b, args.driver)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_diff(result))
    return 0


def _cmd_history(args) -> int:
    entries = load_history(args.out_dir)
    if args.json:
        print(json.dumps(entries, ensure_ascii=False, indent=2))
    else:
        print(render_history(entries))
    return 0


def _cmd_crosscheck(args) -> int:
    try:
        result = crosscheck_scene(args.scene, args.plc_tags, args.driver,
                                  strict_names=args.strict_names)
    except Exception as exc:  # noqa: BLE001
        print("crosscheck failed: %s" % exc)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_crosscheck(result))
    return 0 if result["ok"] else 1


def _parse_value(text: str):
    """``"true"`` -> True, ``"3.5"`` -> 3.5, anything else stays a string."""
    lowered = text.strip().lower()
    if lowered in ("true", "1", "on"):
        return True
    if lowered in ("false", "0", "off"):
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def _cmd_fault(args) -> int:
    actions = [bool(args.set_tag), bool(args.clear_tag), bool(args.clear_all)]
    if sum(actions) != 1:
        print("pick exactly one of --set / --clear / --clear-all")
        return 1
    try:
        if args.clear_all:
            result = clear_all_faults(args.base, dry_run=not args.apply)
        elif args.set_tag:
            result = set_fault(args.set_tag, args.mode, args.base, dry_run=not args.apply)
        else:
            result = clear_fault(args.clear_tag, args.mode, args.base, dry_run=not args.apply)
    except Exception as exc:  # noqa: BLE001
        print("fault failed: %s" % exc)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_fault(result))
        if not args.apply:
            print("(dry run — pass --apply to write)")
    return 0 if result["ok"] else 1


def _cmd_force(args) -> int:
    if bool(args.set_tag) == bool(args.release_tag):
        print("pick exactly one of --set / --release")
        return 1
    try:
        if args.set_tag:
            result = set_force(args.set_tag, _parse_value(args.value), args.base,
                               dry_run=not args.apply)
        else:
            result = release_force(args.release_tag, args.base, dry_run=not args.apply)
    except Exception as exc:  # noqa: BLE001
        print("force failed: %s" % exc)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_fault(result))
        if not args.apply:
            print("(dry run — pass --apply to write)")
    return 0 if result["ok"] else 1


def _cmd_pipeline(args) -> int:
    try:
        plan = load_plan(args.plan)
    except Exception as exc:  # noqa: BLE001
        print("cannot load plan %s: %s" % (args.plan, exc))
        return 1

    if args.dry_run:
        print(describe_plan(plan))
        print("\n(dry run — nothing was executed)")
        return 0

    try:
        result = run_pipeline(plan, only=args.only)
    except Exception as exc:  # noqa: BLE001
        print("pipeline failed: %s" % exc)
        return 1

    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print("report written to %s" % args.report)

    if args.junit:
        from .junit import write_report
        write_report(result, args.junit)
        print("JUnit report written to %s" % args.junit)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_pipeline(result))
    return 0 if result["ok"] else 1


def _cmd_list_snapshots(args) -> int:
    items = list_snapshots(args.out_dir)
    if not items:
        print("no snapshots")
        return 0
    for item in items:
        print("%s  %s  %s" % (item["id"], item.get("note", ""), item["dir"]))
    return 0


def _cmd_session(args) -> int:
    sub = (args.action or "verify").lower()
    if sub == "start":
        r = session_mod.start_session(args.scene, note=args.note or "", path=args.audit_file)
    elif sub == "step":
        if not args.session or not args.step:
            print("step 需要 --session 和 --step", file=sys.stderr)
            return 2
        r = session_mod.record_step(args.session, args.step,
                                    params={"raw": args.params} if args.params else None,
                                    note=args.note or "", path=args.audit_file)
    elif sub == "finish":
        if not args.session:
            print("finish 需要 --session", file=sys.stderr)
            return 2
        r = session_mod.finish_session(args.session, args.scene,
                                       outcome=args.outcome or "unknown",
                                       note=args.note or "", path=args.audit_file)
    elif sub == "verify":
        r = session_mod.verify(args.audit_file)
    elif sub == "recent":
        r = {"ok": True, "entries": session_mod.recent(args.audit_file, args.limit)}
    else:
        print("action 必须是 start / step / finish / verify / recent", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        if sub == "verify":
            print("审计文件: %s   条目 %s   会话 %s   %s"
                  % (r["file"], r["entries"], r["sessions"],
                     "链完整" if r["ok"] else "链有问题"))
            for pr in r["problems"]:
                print("  [错误] %s: %s" % (pr.get("seq"), pr.get("code")))
            for d in r["sessions_detail"]:
                print("  会话 %s: 场景%s 步骤 %s  结果 %s"
                      % (d["session"], "已变更" if d["scene_changed"] else "未变",
                         ",".join(d["steps"]) or "-", d["outcome"]))
        elif sub == "recent":
            for e in r["entries"]:
                print("  #%s %s %s %s" % (e.get("seq"), e.get("ts"),
                                          e.get("kind"), e.get("session", "")))
        else:
            print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok", True) else 1


def _cmd_report(args) -> int:
    r = report_mod.build_report(
        scene_path=args.scene, driver=args.driver, plc_tags_path=args.plc_tags or "",
        lad_path=args.lad or "", base=args.base, regression_duration=args.regression)
    md = report_mod.render_markdown(r)
    if args.out:
        report_mod.write_report(r, args.out)
        print("报告已写入 %s" % args.out)
    if args.json:
        r["markdown_text"] = md
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print(md)
    return 0 if r.get("ok") else 1


def _cmd_ladtiming(args) -> int:
    scene_text = scene_mod.read_text(args.scene)
    lad_xml = io.open(args.file, encoding="utf-8").read()
    r = ladtiming_mod.check_sequence_timing(scene_text, lad_xml)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print("供料间隔: %s-%s s   LAD 定时器: %s 个"
          % (r["feed_min_s"], r["emitters"][0]["max"] if r["emitters"] else "?",
             r["timer_count"]))
    for b in r["branches"]:
        print("  %-12s 序列 %5.1fs  余量 %s"
              % (b["branch"], b["sequence_s"],
                 ("%.1fs" % b["margin_s"]) if b["margin_s"] is not None else "-"))
        for t in b["timers"]:
            print("      %-14s %s (net %s)" % (t["member"], t["pt"], t["network"]))
    if r["issues"]:
        print("\n问题:")
        for i in r["issues"]:
            print("  [%s] %s: %s" % (i["level"].upper(), i["code"], i["message"]))
            if i.get("suggestion"):
                print("        建议: %s" % i["suggestion"])
    else:
        print("  无问题")
    return 0 if r["ok"] else 1


def _cmd_vision(args) -> int:
    r = vision_mod.describe_all()
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    print("Factory I/O 版本（已核实）: %s" % r["verified_factoryio_version"])
    print("\nVisionSensor 操作模式（0 起索引）:")
    for m in r["vision"]["modes"]:
        io_hint = "/".join(m["io"])
        print("  %2d  %-22s %-22s [%s] %s"
              % (m["index"], m["name"], m["key"], m["kind"], io_hint))
    print("\nAll Numerical 数值编码:")
    for c in r["vision"]["numeric_codes"]:
        print("  %2d -> %s" % (c["value"], c["meaning"]))
    print("\nAll Digital 原料位编码:")
    for name, bits in r["vision"]["all_digital_raw_material_bits"].items():
        print("  %-6s %s" % (name, bits))
    print("  有料 = %s ; 金属 = %s"
          % (r["vision"]["formulas"]["any_part"], r["vision"]["metal_raw_bit"]))
    print("\nPivotArmSorter:")
    print("  臂速 %s°/s，摆到 45° 约 %.1fs" % (r["pivot_arm"]["arm_speed_deg_s"],
                                            r["pivot_arm"]["swing_to_45_s"]))
    print("  %s" % r["pivot_arm"]["left"]["turn_true"])
    print("  %s" % r["pivot_arm"]["left"]["turn_false"])
    print("\n已知坑:")
    for g in r["gotchas"]:
        print("  [%s] %s" % (g["code"], g["text"]))
    return 0


def _cmd_regression(args) -> int:
    r = regression_mod.run_regression(duration=args.duration, start=args.start,
                                      dry_run=not args.apply, base=args.base)
    if args.junit:
        regression_mod.write_junit(r, args.junit, suite_name="sorting-regression")
        print("JUnit written to %s" % args.junit)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print("采样 %ss   检测 %s 个   摆臂 %s 次"
          % (r["duration_s"], len(r["detections"]), len(r["arm_actions"])))
    for p in r["pairs"]:
        if p.get("pending"):
            print("  %-6s @%6.1fs  -> 待观察（采样窗口结束）" % (p["material"], p["detected_at"]))
        elif p["hit"]:
            print("  %-6s @%6.1fs  -> %d 号臂 @%6.1fs（延时 %.1fs）%s"
                  % (p["material"], p["detected_at"], p["hit"]["arm"],
                     p["hit"]["at"], p["hit"]["delay"],
                     "" if p["hit"]["arm"] == p["want_arm"] else "  [错误臂!]"))
        else:
            print("  %-6s @%6.1fs  -> 漏检" % (p["material"], p["detected_at"]))
    if r["misses"]:
        print("\n漏检: %s" % ", ".join("%s@%.1fs" % (m["material"], m["detected_at"]) for m in r["misses"]))
    if r["late"]:
        print("偏晚: %s" % ", ".join("%s@%.1fs(%.1fs)" % (m["material"], m["detected_at"], m["delay"]) for m in r["late"]))
    if r["wrong_arm"]:
        print("错误臂: %s" % ", ".join("%s@%.1fs" % (m["material"], m["detected_at"]) for m in r["wrong_arm"]))
    for i in r["issues"]:
        print("  [%s] %s: %s" % (i["level"].upper(), i["code"], i["message"]))
    print("\n结论: %s" % ("PASS" if r["ok"] else "FAIL"))
    return 0 if r["ok"] else 1


def _cmd_lad(args) -> int:
    xml = io.open(args.file, encoding="utf-8").read()
    known = None
    if args.symbols:
        known = [x.strip() for x in args.symbols.split(",") if x.strip()]
    r = ladcheck_mod.validate_lad(xml, known_symbols=known)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print("网络数: %s   问题: %s（错误 %s）"
          % (r["network_count"], r["issue_count"], r["error_count"]))
    for i in r["issues"]:
        where = ("网络 %s" % i["network"]) if i.get("network") else "-"
        print("  [%s] %s %s: %s" % (i["level"].upper(), i["code"], where, i["message"]))
        if i.get("suggestion"):
            print("        建议: %s" % i["suggestion"])
    if not r["issues"]:
        print("  无问题")
    return 0 if r["ok"] else 1


def _cmd_channels(args) -> int:
    text = scene_mod.read_text(args.scene)
    r = channels_mod.check_channels(text, args.driver)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    c = r.get("counts") or {}
    print("驱动: %s   输入: Bit %s / Int %s / Numeric %s / Float %s"
          % (r["driver"], c.get("bit_in"), c.get("int_in"),
             c.get("numeric_in"), c.get("float_in")))
    print("输出: Bit %s / Int %s / Numeric %s / Float %s   UseWords=%s"
          % (c.get("bit_out"), c.get("int_out"),
             c.get("numeric_out"), c.get("float_out"), r.get("use_words")))
    if r["issues"]:
        print("\n问题:")
        for i in r["issues"]:
            print("  [%s] %s: %s" % (i["level"].upper(), i["code"], i["message"]))
            if i.get("suggestion"):
                print("        建议: %s" % i["suggestion"])
    else:
        print("  无问题")
    return 0 if r["ok"] else 1


def _cmd_geometry(args) -> int:
    text = scene_mod.read_text(args.scene)
    r = geometry_mod.analyze_geometry(text, belt_speed=args.belt_speed)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print("流向: %s%s   皮带速度: %s 单位/s   对象数: %s"
          % (r["flow_axis"], "+" if r["flow_sign"] > 0 else "-", r["belt_speed"], r["object_count"]))
    if r["emitters"]:
        e = r["emitters"][0]
        print("供料间隔: %s-%s s" % (e["min"], e["max"]))
    print("\n物料流链路:")
    for o in r["objects"]:
        print("  %-14s z=%s" % (o["label"], o["z"]))
    print("\n建议定时器:")
    for t in r["suggested_timers"]:
        if t.get("suggested_delay_s") is None:
            print("  z=%s: %s" % (t["sorter_z"], t["note"]))
        else:
            print("  z=%-6s 距传感器 %5.1f 单位  行进 %4.1fs  建议延时 %4.1fs  保持 %4.1fs"
                  % (t["sorter_z"], t["distance"], t["travel_s"],
                     t["suggested_delay_s"], t["suggested_hold_s"]))
    return 0


def _cmd_timing(args) -> int:
    text = scene_mod.read_text(args.scene)
    branches = None
    if args.branches:
        branches = json.loads(args.branches)
    r = timing_mod.analyze_timing(text, branches=branches)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1
    print("供料间隔: %s-%s s" % (r["feed_min_s"], r["feed_max_s"]))
    for b in r["branches"]:
        print("  %-10s 序列 %4.1fs (延时 %ss + 保持 %ss)  余量 %4.1fs  %s"
              % (b["branch"], b["sequence_s"], b["delay_s"], b["hold_s"],
                 b["margin_s"], "OK" if b["ok"] else "TOO LONG"))
    if r["conflicts"]:
        print("\n问题:")
        for c in r["conflicts"]:
            print("  [%s] %s: %s" % (c["level"].upper(), c["code"], c["message"]))
            print("        建议: %s" % c["suggestion"])
    return 0 if r["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="factoryio-scene",
        description="Validate and safely patch Factory I/O scene files.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="validate one or more scene files")
    p_val.add_argument("scene", nargs="*", default=None)
    p_val.add_argument("--glob", default=None, help="glob pattern, e.g. 'FactoryIO_Scenes/*.factoryio'")
    p_val.add_argument("--driver", default=DEFAULT_DRIVER)
    p_val.add_argument("--json", action="store_true")
    p_val.add_argument("--sarif", nargs="?", const="-",
                       help="write SARIF 2.1.0 (use - for stdout)")
    p_val.set_defaults(func=_cmd_validate)

    p_patch = sub.add_parser("patch", help="safely patch a scene file")
    p_patch.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_patch.add_argument("--driver", default=DEFAULT_DRIVER)
    p_patch.add_argument("--emitter", action="append", default=[], metavar="N:MIN:MAX")
    p_patch.add_argument("--unforce", action="store_true")
    p_patch.add_argument("--fix-binding", action="store_true")
    p_patch.add_argument("--set-count", metavar="IN:OUT")
    p_patch.add_argument("--actions", help="JSON array of actions")
    p_patch.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    p_patch.add_argument("--json", action="store_true")
    p_patch.set_defaults(func=_cmd_patch)

    p_snap = sub.add_parser("snapshot", help="snapshot a scene")
    p_snap.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_snap.add_argument("--note", default="")
    p_snap.add_argument("--out-dir", default=None)
    p_snap.set_defaults(func=_cmd_snapshot)

    p_list = sub.add_parser("list-snapshots", help="list snapshots")
    p_list.add_argument("--out-dir", default=None)
    p_list.set_defaults(func=_cmd_list_snapshots)

    p_val2 = sub.add_parser("values", help="read live tag values via the Web API")
    p_val2.add_argument("--base", default=values_mod.DEFAULT_BASE)
    p_val2.add_argument("--check", action="store_true")
    p_val2.add_argument("--expect-file", default=None,
                        help="JSON file with assertion rules: [{\"plc\": \"%%Q0.7\", \"expect\": false}]")
    p_val2.add_argument("--json", action="store_true")
    p_val2.set_defaults(func=_cmd_values)

    p_diff = sub.add_parser("diff", help="semantic diff between two scenes")
    p_diff.add_argument("a")
    p_diff.add_argument("b")
    p_diff.add_argument("--driver", default=DEFAULT_DRIVER)
    p_diff.add_argument("--json", action="store_true")
    p_diff.set_defaults(func=_cmd_diff)

    p_hist = sub.add_parser("history", help="list snapshots")
    p_hist.add_argument("--out-dir", default=None)
    p_hist.add_argument("--json", action="store_true")
    p_hist.set_defaults(func=_cmd_history)

    p_cross = sub.add_parser("crosscheck",
                             help="compare scene tags with the PLC tag table")
    p_cross.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_cross.add_argument("plc_tags", help="JSON or CSV tag list (name, kind, address)")
    p_cross.add_argument("--driver", default=DEFAULT_DRIVER)
    p_cross.add_argument("--strict-names", action="store_true",
                         help="report a different tag name at the same address as a warning")
    p_cross.add_argument("--json", action="store_true")
    p_cross.set_defaults(func=_cmd_crosscheck)

    p_pipe = sub.add_parser("pipeline",
                            help="run a commissioning pipeline plan, stop at first failure")
    p_pipe.add_argument("plan", help="pipeline plan JSON")
    p_pipe.add_argument("--only", nargs="*", default=None, metavar="STEP_ID")
    p_pipe.add_argument("--dry-run", action="store_true", help="print the plan, run nothing")
    p_pipe.add_argument("--report", default=None, help="write the run report as JSON")
    p_pipe.add_argument("--junit", default=None, help="write a JUnit XML report")
    p_pipe.add_argument("--json", action="store_true")
    p_pipe.set_defaults(func=_cmd_pipeline)

    p_fault = sub.add_parser("fault", help="inject or clear a device fault at runtime")
    p_fault.add_argument("--set", dest="set_tag", default=None, metavar="TAG")
    p_fault.add_argument("--clear", dest="clear_tag", default=None, metavar="TAG")
    p_fault.add_argument("--clear-all", action="store_true")
    p_fault.add_argument("--mode", default="always_off", choices=["always_off", "always_on"],
                         help="always_off = open circuit, always_on = short circuit")
    p_fault.add_argument("--base", default=values_mod.DEFAULT_BASE)
    p_fault.add_argument("--apply", action="store_true", help="write (default: dry run)")
    p_fault.add_argument("--json", action="store_true")
    p_fault.set_defaults(func=_cmd_fault)

    p_force = sub.add_parser("force", help="force a tag value at runtime (manual override)")
    p_force.add_argument("--set", dest="set_tag", default=None, metavar="TAG")
    p_force.add_argument("--value", default="true", help="true / false / number")
    p_force.add_argument("--release", dest="release_tag", default=None, metavar="TAG")
    p_force.add_argument("--base", default=values_mod.DEFAULT_BASE)
    p_force.add_argument("--apply", action="store_true", help="write (default: dry run)")
    p_force.add_argument("--json", action="store_true")
    p_force.set_defaults(func=_cmd_force)

    p_sess = sub.add_parser("session", help="hash-chained commissioning session audit")
    p_sess.add_argument("action", choices=["start", "step", "finish", "verify", "recent"])
    p_sess.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_sess.add_argument("--session", default="", help="session id (from start)")
    p_sess.add_argument("--step", default="", help="step name (lad-import/download/regression)")
    p_sess.add_argument("--params", default="", help="free-form step parameters")
    p_sess.add_argument("--note", default="")
    p_sess.add_argument("--outcome", default="")
    p_sess.add_argument("--audit-file", default=None, help="alternate audit file")
    p_sess.add_argument("--limit", type=int, default=10)
    p_sess.add_argument("--json", action="store_true")
    p_sess.set_defaults(func=_cmd_session)

    p_rep = sub.add_parser("report", help="one-shot commissioning report (Markdown)")
    p_rep.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_rep.add_argument("--driver", default=DEFAULT_DRIVER)
    p_rep.add_argument("--plc-tags", default="", help="PLC tag table JSON (optional)")
    p_rep.add_argument("--lad", default="", help="exported LAD block .xml (optional)")
    p_rep.add_argument("--out", default="", help="write the Markdown report here")
    p_rep.add_argument("--base", default=None, help="Factory I/O Web API base (optional)")
    p_rep.add_argument("--regression", type=float, default=0.0,
                       help="embed a live regression of N seconds (0 = skip)")
    p_rep.add_argument("--json", action="store_true")
    p_rep.set_defaults(func=_cmd_report)

    p_lt = sub.add_parser("lad-timing", help="compare LAD timer sequences with the scene feed interval")
    p_lt.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_lt.add_argument("file", help="exported LAD block .xml")
    p_lt.add_argument("--json", action="store_true")
    p_lt.set_defaults(func=_cmd_ladtiming)

    p_vis = sub.add_parser("vision", help="show version-bound component knowledge (modes, bit codes)")
    p_vis.add_argument("--json", action="store_true")
    p_vis.set_defaults(func=_cmd_vision)

    p_reg = sub.add_parser("regression", help="assert every detected part is sorted by the right arm")
    p_reg.add_argument("--duration", type=float, default=60.0)
    p_reg.add_argument("--base", default=values_mod.DEFAULT_BASE)
    p_reg.add_argument("--start", action="store_true", help="pulse the Start tag first")
    p_reg.add_argument("--apply", action="store_true", help="allow the Start pulse (default: dry run)")
    p_reg.add_argument("--junit", default=None, help="write a JUnit XML report")
    p_reg.add_argument("--json", action="store_true")
    p_reg.set_defaults(func=_cmd_regression)

    p_lad = sub.add_parser("lad", help="validate a SimaticML LAD block export before import")
    p_lad.add_argument("file", help="path to the exported .xml block")
    p_lad.add_argument("--symbols", default=None, help="comma separated known tag names")
    p_lad.add_argument("--json", action="store_true")
    p_lad.set_defaults(func=_cmd_lad)

    p_ch = sub.add_parser("channels", help="check I/O channel health (analogue input risks)")
    p_ch.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_ch.add_argument("--driver", default=DEFAULT_DRIVER)
    p_ch.add_argument("--json", action="store_true")
    p_ch.set_defaults(func=_cmd_channels)

    p_geo = sub.add_parser("geometry", help="analyse scene geometry and suggest timer values")
    p_geo.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_geo.add_argument("--belt-speed", type=float, default=geometry_mod.DEFAULT_BELT_SPEED)
    p_geo.add_argument("--json", action="store_true")
    p_geo.set_defaults(func=_cmd_geometry)

    p_tim = sub.add_parser("timing", help="check sequence length vs emitter interval")
    p_tim.add_argument("scene", nargs="?", default=DEFAULT_SCENE)
    p_tim.add_argument("--branches", default=None,
                       help='JSON like {"metal":{"delay":2.2,"hold":2.8}}')
    p_tim.add_argument("--json", action="store_true")
    p_tim.set_defaults(func=_cmd_timing)

    p_mcp = sub.add_parser("mcp", help="run the MCP server on stdio")
    p_mcp.set_defaults(func=lambda _a: serve_stdio() or 0)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
