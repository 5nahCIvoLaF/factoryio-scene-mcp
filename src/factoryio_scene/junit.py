"""JUnit XML reports for pipeline runs.

A commissioning run is a test suite as far as the documentation is concerned:
each step is a test case, a failed step is a failure with its raw output, and a
tolerated (``optional``) failure is a skipped test.  Emitting JUnit makes the
result consumable by CI dashboards and by the FAT/SAT tables a project hands
over with the machine.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Optional


def _seconds(duration_ms: int) -> str:
    return "%.3f" % (max(duration_ms, 0) / 1000.0)


def _detail(payload: dict) -> str:
    """Pull the most useful text out of a step payload."""
    if not isinstance(payload, dict):
        return str(payload or "")
    if payload.get("error"):
        return str(payload["error"])
    lines = []
    if payload.get("returncode") is not None:
        lines.append("returncode=%s" % payload["returncode"])
    output = (payload.get("output") or "").strip()
    if output:
        lines.append(output)
    for issue in payload.get("issues", [])[:10]:
        lines.append("[%s] %s: %s" % (issue.get("level", "?").upper(),
                                      issue.get("code"), issue.get("detail")))
    summary = payload.get("summary")
    if summary:
        lines.append("summary: %s" % summary)
    return "\n".join(lines)


def to_element(result: dict, suite_name: Optional[str] = None) -> ET.Element:
    """Convert a :func:`factoryio_scene.pipeline.run_pipeline` report to JUnit."""
    steps = result.get("steps", [])
    failures = len([s for s in steps if not s["ok"] and not s.get("tolerated")])
    skipped = len([s for s in steps if s.get("tolerated")])
    total_ms = sum(int(s.get("duration_ms") or 0) for s in steps)

    suite = ET.Element("testsuite", {
        "name": suite_name or result.get("name", "pipeline"),
        "tests": str(len(steps)),
        "failures": str(failures),
        "skipped": str(skipped),
        "errors": "0",
        "time": _seconds(total_ms),
    })

    for step in steps:
        tolerated = bool(step.get("tolerated"))
        case = ET.SubElement(suite, "testcase", {
            "classname": "factoryio_scene.%s" % step.get("type", "step"),
            "name": str(step.get("id")),
            "time": _seconds(int(step.get("duration_ms") or 0)),
        })
        if step["ok"]:
            continue
        detail = _detail(step.get("result") or {})
        if tolerated:
            ET.SubElement(case, "skipped", {"message": "tolerated failure"})
            continue
        failure = ET.SubElement(case, "failure", {
            "message": "step %s failed" % step.get("id"),
            "type": "StepFailure",
        })
        failure.text = detail

    return suite


def to_xml(result: dict, suite_name: Optional[str] = None) -> str:
    """Serialise a pipeline report to a JUnit XML document."""
    suite = to_element(result, suite_name)
    ET.indent(suite, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(suite, encoding="unicode")


def write_report(result: dict, path: str, suite_name: Optional[str] = None) -> str:
    """Write the JUnit report to *path* and return the XML text."""
    xml = to_xml(result, suite_name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    return xml
