"""Command line interface: ``factoryio-scene <command>``."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import values as values_mod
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

    p_mcp = sub.add_parser("mcp", help="run the MCP server on stdio")
    p_mcp.set_defaults(func=lambda _a: serve_stdio() or 0)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
