"""Tests for the declarative commissioning pipeline."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402
from helpers import (  # noqa: E402
    EXAMPLE_SCENE,
    plc_tags_from_scene,
    scene_copy,
    with_forced_tag,
    write_tags,
)

from factoryio_scene import cli  # noqa: E402
from factoryio_scene.pipeline import (  # noqa: E402
    describe_plan,
    load_plan,
    render,
    run_pipeline,
)

PY = sys.executable


def write_plan(steps: list, name: str = "test") -> str:
    fd, path = tempfile.mkstemp(prefix="plan-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"name": name, "steps": steps}, f, ensure_ascii=False)
    return path


def shell_ok(step_id: str = "ok", text: str = "hello") -> dict:
    return {"id": step_id, "type": "shell",
            "run": [PY, "-c", "print(%r)" % text]}


def shell_fail(step_id: str = "boom") -> dict:
    return {"id": step_id, "type": "shell",
            "run": [PY, "-c", "import sys; print('bad'); sys.exit(3)"]}


class TestPlanLoading(unittest.TestCase):
    def test_rejects_unknown_type(self):
        with self.assertRaises(ValueError):
            load_plan(write_plan([{"id": "x", "type": "teleport"}]))

    def test_rejects_duplicate_ids(self):
        with self.assertRaises(ValueError):
            load_plan(write_plan([shell_ok("dup"), shell_ok("dup")]))

    def test_rejects_shell_without_run(self):
        with self.assertRaises(ValueError):
            load_plan(write_plan([{"id": "x", "type": "shell"}]))

    def test_accepts_bare_list(self):
        fd, path = tempfile.mkstemp(prefix="plan-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump([shell_ok()], f)
        plan = load_plan(path)
        self.assertEqual(plan["steps"][0]["id"], "ok")

    def test_describe_plan_lists_steps(self):
        plan = load_plan(write_plan([shell_ok(), {"id": "v", "type": "validate",
                                                  "scene": EXAMPLE_SCENE}]))
        text = describe_plan(plan)
        self.assertIn("ok", text)
        self.assertIn("v", text)
        self.assertIn("shell", text)
        self.assertIn("validate", text)


class TestExecution(unittest.TestCase):
    def test_shell_success(self):
        result = run_pipeline(load_plan(write_plan([shell_ok()])))
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps"][0]["result"]["output"].strip(), "hello")
        self.assertGreaterEqual(result["steps"][0]["duration_ms"], 0)

    def test_failure_stops_the_run(self):
        result = run_pipeline(load_plan(write_plan(
            [shell_ok("a"), shell_fail("b"), shell_ok("c")])))
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed_step"], "b")
        self.assertEqual([s["id"] for s in result["steps"]], ["a", "b"])

    def test_optional_step_does_not_stop_the_run(self):
        plan = load_plan(write_plan([dict(shell_fail("b"), optional=True), shell_ok("c")]))
        result = run_pipeline(plan)
        self.assertEqual([s["id"] for s in result["steps"]], ["b", "c"])
        self.assertTrue(result["ok"])            # tolerated failure
        self.assertIsNone(result["failed_step"])
        self.assertEqual(result["optional_failures"], ["b"])
        self.assertTrue(result["degraded"])

    def test_optional_failure_renders_as_degraded(self):
        plan = load_plan(write_plan([dict(shell_fail("b"), optional=True)]))
        text = render(run_pipeline(plan))
        self.assertIn("PASS (degraded)", text)
        self.assertIn("tolerated failures: b", text)

    def test_validate_step_on_example_scene(self):
        plan = load_plan(write_plan([{"id": "v", "type": "validate", "scene": EXAMPLE_SCENE}]))
        result = run_pipeline(plan)
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps"][0]["result"]["error_count"], 0)

    def test_validate_step_reports_issues(self):
        bad = scene_copy(with_forced_tag)
        plan = load_plan(write_plan([{"id": "v", "type": "validate", "scene": bad}]))
        result = run_pipeline(plan)
        self.assertFalse(result["ok"])
        codes = [i["code"] for i in result["steps"][0]["result"]["issues"]]
        self.assertIn("TAG_FORCED", codes)

    def test_crosscheck_step(self):
        tags_path = write_tags(plc_tags_from_scene(EXAMPLE_SCENE))
        plan = load_plan(write_plan([
            {"id": "c", "type": "crosscheck", "scene": EXAMPLE_SCENE, "plc_tags": tags_path},
        ]))
        result = run_pipeline(plan)
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps"][0]["result"]["summary"]["matched"], 28)

    def test_only_filter(self):
        plan = load_plan(write_plan([shell_ok("a"), shell_ok("b")]))
        result = run_pipeline(plan, only=["b"])
        self.assertEqual([s["id"] for s in result["steps"]], ["b"])

    def test_only_filter_without_match_raises(self):
        plan = load_plan(write_plan([shell_ok("a")]))
        with self.assertRaises(ValueError):
            run_pipeline(plan, only=["nope"])

    def test_render_marks_failure(self):
        result = run_pipeline(load_plan(write_plan([shell_fail("b")])))
        text = render(result)
        self.assertIn("FAIL", text)
        self.assertIn("stopped at: b", text)
        self.assertIn("returncode=3", text)


class TestCli(unittest.TestCase):
    def test_dry_run_executes_nothing(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["pipeline", write_plan([shell_ok()]), "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("dry run", buffer.getvalue())

    def test_report_written(self):
        out_dir = tempfile.mkdtemp(prefix="report-")
        report = os.path.join(out_dir, "report.json")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["pipeline", write_plan([shell_ok()]), "--report", report])
        self.assertEqual(code, 0)
        with open(report, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertTrue(payload["ok"])

    def test_returns_nonzero_on_failure(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["pipeline", write_plan([shell_fail()])])
        self.assertEqual(code, 1)
        self.assertIn("FAIL", buffer.getvalue())

    def test_crosscheck_command(self):
        tags_path = write_tags(plc_tags_from_scene(EXAMPLE_SCENE))
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["crosscheck", EXAMPLE_SCENE, tags_path])
        self.assertEqual(code, 0)
        self.assertIn("PASS", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
