"""Declarative commissioning pipeline.

Changing a PLC program and reloading the scene is a fixed sequence of steps
(close Factory I/O → download → reload the scene → verify).  Doing it by hand
means one forgotten step turns into a "why does nothing move" afternoon.

A *plan* is a JSON file listing steps; the runner executes them in order and
**stops at the first failure**, returning the raw output of the failing step::

    {
      "name": "commissioning",
      "steps": [
        {"id": "preflight",  "type": "shell", "run": ["python", "scripts/preflight.py"]},
        {"id": "validate",   "type": "validate", "scene": "scene.factoryio"},
        {"id": "crosscheck", "type": "crosscheck", "scene": "scene.factoryio",
         "plc_tags": "plc_tags.json"},
        {"id": "deploy",     "type": "shell", "run": ["python", "scripts/deploy_check.py"]},
        {"id": "regression", "type": "shell", "run": ["python", "scripts/regression.py"]}
      ]
    }

Step types:

``shell``
    Run an external command (``run``: argv list).  Use it to call the TIA
    Portal MCP or project scripts — the pipeline never touches a GUI itself.
``validate``
    Run :func:`factoryio_scene.validate.collect_issues`.
``crosscheck``
    Run :func:`factoryio_scene.crosscheck.crosscheck_scene`.
``values``
    Read the Factory I/O Web API (``check`` + ``expect_file`` for assertions).

Every step may set ``optional: true`` (a failure is reported but does not stop
the run) and ``timeout`` (seconds, shell steps only).
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from typing import List, Optional

from . import values as values_mod
from .crosscheck import crosscheck_scene
from .validate import DEFAULT_DRIVER, collect_issues

STEP_TYPES = ("shell", "validate", "crosscheck", "values")
DEFAULT_TIMEOUT = 600


def load_plan(path: str) -> dict:
    """Load and sanity-check a pipeline plan."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, encoding="utf-8-sig") as f:
        plan = json.load(f)
    if isinstance(plan, list):
        plan = {"steps": plan}
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise ValueError("plan must be an object with a 'steps' list")
    if not plan["steps"]:
        raise ValueError("plan has no steps")
    seen = set()
    for step in plan["steps"]:
        step_type = step.get("type")
        if step_type not in STEP_TYPES:
            raise ValueError("unknown step type %r (expected one of %s)"
                             % (step_type, ", ".join(STEP_TYPES)))
        step_id = step.get("id") or step_type
        if step_id in seen:
            raise ValueError("duplicate step id %r" % (step_id,))
        seen.add(step_id)
        step.setdefault("id", step_id)
        if step_type == "shell":
            run = step.get("run")
            if not isinstance(run, list) or not run:
                raise ValueError("shell step %r needs a 'run' argv list" % (step_id,))
    return plan


def describe_plan(plan: dict) -> str:
    """Render a plan as human readable text (used by ``--dry-run``)."""
    lines = ["pipeline: %s" % plan.get("name", "(unnamed)"),
             "steps: %d" % len(plan["steps"])]
    for i, step in enumerate(plan["steps"], 1):
        detail = ""
        if step["type"] == "shell":
            detail = " ".join(step["run"])
        elif step["type"] == "validate":
            detail = step.get("scene", "(default scene)")
        elif step["type"] == "crosscheck":
            detail = "%s  <->  %s" % (step.get("scene", "(default)"), step.get("plc_tags", "?"))
        elif step["type"] == "values":
            detail = step.get("base", values_mod.DEFAULT_BASE)
        flags = []
        if step.get("optional"):
            flags.append("optional")
        if step.get("continue_on_error"):
            flags.append("continue_on_error")
        suffix = "  [%s]" % ", ".join(flags) if flags else ""
        lines.append("  %d. %-12s %-10s %s%s" % (i, step["id"], step["type"], detail, suffix))
    return "\n".join(lines)


# --------------------------------------------------------------------- steps

def _run_validate(step: dict) -> tuple:
    result = collect_issues(step.get("scene") or _default_scene(),
                            step.get("driver") or DEFAULT_DRIVER)
    return result["ok"], {"issues": result["issues"],
                          "sha256": result["sha256"],
                          "error_count": len([i for i in result["issues"]
                                              if i["level"] == "error"])}


def _run_crosscheck(step: dict) -> tuple:
    if not step.get("plc_tags"):
        raise ValueError("crosscheck step needs 'plc_tags'")
    result = crosscheck_scene(step.get("scene") or _default_scene(),
                              step["plc_tags"],
                              step.get("driver") or DEFAULT_DRIVER)
    return result["ok"], {"summary": result["summary"], "issues": result["issues"]}


def _run_values(step: dict) -> tuple:
    rules = None
    if step.get("expect_file"):
        rules = values_mod.load_rules(step["expect_file"])
    result = values_mod.fetch_summary(base=step.get("base"),
                                      check=step.get("check", True) or bool(rules),
                                      rules=rules)
    ok = result.get("check", {}).get("ok", True)
    return ok, result


def _run_shell(step: dict) -> tuple:
    timeout = step.get("timeout") or DEFAULT_TIMEOUT
    proc = subprocess.run(
        [str(a) for a in step["run"]],
        cwd=step.get("cwd") or None,
        capture_output=True,
        text=True,
        timeout=timeout,
        shell=False,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, {"returncode": proc.returncode, "output": output}


def _default_scene() -> str:
    from .mcp_server import DEFAULT_SCENE
    return DEFAULT_SCENE


_RUNNERS = {
    "validate": _run_validate,
    "crosscheck": _run_crosscheck,
    "values": _run_values,
    "shell": _run_shell,
}


# ------------------------------------------------------------------- runner

def run_pipeline(plan: dict, only: Optional[List[str]] = None) -> dict:
    """Execute *plan* and return a structured run report.

    Steps are executed in order; the first non-optional failure stops the run
    and is recorded in ``failed_step``.
    """
    steps = plan["steps"]
    if only:
        wanted = set(only)
        steps = [s for s in steps if s.get("id") in wanted]
        if not steps:
            raise ValueError("no step matched --only %s" % ", ".join(sorted(wanted)))

    result: dict = {
        "ok": True,
        "name": plan.get("name", "(unnamed)"),
        "steps": [],
        "failed_step": None,
        "optional_failures": [],
        "degraded": False,
    }
    continue_on_error = bool(plan.get("continue_on_error"))

    for step in steps:
        started = time.time()
        record = {"id": step.get("id"), "type": step["type"], "ok": True,
                  "skipped": False, "duration_ms": 0}
        runner = _RUNNERS[step["type"]]
        try:
            ok, payload = runner(step)
            record["ok"] = bool(ok)
            record["result"] = payload
        except subprocess.TimeoutExpired:
            record["ok"] = False
            record["result"] = {"error": "timeout after %ss" % (step.get("timeout") or DEFAULT_TIMEOUT)}
        except Exception as exc:  # noqa: BLE001
            record["ok"] = False
            record["result"] = {"error": str(exc)}
        record["duration_ms"] = int((time.time() - started) * 1000)

        result["steps"].append(record)
        if record["ok"]:
            continue

        if step.get("optional") or step.get("continue_on_error") or continue_on_error:
            # tolerated: the run goes on, but the caller is told something failed
            record["tolerated"] = True
            result["optional_failures"].append(record["id"])
            continue

        result["ok"] = False
        result["failed_step"] = record["id"]
        break

    result["degraded"] = bool(result["optional_failures"])
    return result


def render(result: dict) -> str:
    """Render a pipeline run report as human readable text."""
    lines = ["=" * 74, "pipeline: %s" % result["name"], "=" * 74]
    for step in result["steps"]:
        status = "SKIP" if step.get("skipped") else ("OK  " if step["ok"] else "FAIL")
        lines.append("  [%s] %-14s %-10s %d ms" % (status, step["id"], step["type"],
                                                   step["duration_ms"]))
        payload = step.get("result") or {}
        if not step["ok"]:
            if payload.get("error"):
                lines.append("         %s" % payload["error"])
            for issue in payload.get("issues", [])[:10]:
                lines.append("         [%s] %s: %s"
                             % (issue.get("level", "?").upper(), issue.get("code"), issue.get("detail")))
            if payload.get("returncode") is not None:
                lines.append("         returncode=%s" % payload["returncode"])
                out = (payload.get("output") or "").strip()
                if out:
                    for line in out.splitlines()[-15:]:
                        lines.append("         | " + line)
    if result["failed_step"]:
        lines.append("\nstopped at: %s" % result["failed_step"])
    if result["optional_failures"]:
        lines.append("\ntolerated failures: %s" % ", ".join(result["optional_failures"]))
    lines.append("=" * 74)
    if result["ok"] and result["degraded"]:
        lines.append("Result: PASS (degraded)")
    else:
        lines.append("Result: %s" % ("PASS" if result["ok"] else "FAIL"))
    return "\n".join(lines)
