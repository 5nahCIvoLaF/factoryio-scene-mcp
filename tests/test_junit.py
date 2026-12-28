"""Tests for the JUnit report writer and the fault/force CLI commands."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mock_server  # noqa: E402
from helpers import EXAMPLE_SCENE, plc_tags_from_scene, write_tags  # noqa: E402

from factoryio_scene import cli, junit  # noqa: E402
from factoryio_scene.pipeline import load_plan, run_pipeline  # noqa: E402

PY = sys.executable


def write_plan(steps: list, name: str = "test") -> str:
    fd, path = tempfile.mkstemp(prefix="plan-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"name": name, "steps": steps}, f, ensure_ascii=False)
    return path


def shell_ok(step_id="ok"):
    return {"id": step_id, "type": "shell",
            "run": [PY, "-c", "print('fine')"]}


def shell_fail(step_id="boom"):
    return {"id": step_id, "type": "shell",
            "run": [PY, "-c", "import sys; print('bad'); sys.exit(3)"]}


class TestJUnit(unittest.TestCase):
    def test_all_pass(self):
        result = run_pipeline(load_plan(write_plan([shell_ok("a"), shell_ok("b")])))
        suite = junit.to_element(result)
        self.assertEqual(suite.get("tests"), "2")
        self.assertEqual(suite.get("failures"), "0")
        self.assertEqual(suite.get("skipped"), "0")
        self.assertEqual(len(suite.findall("testcase")), 2)

    def test_failure_carries_output(self):
        result = run_pipeline(load_plan(write_plan([shell_ok("a"), shell_fail("b")])))
        suite = junit.to_element(result)
        self.assertEqual(suite.get("failures"), "1")
        case = suite.findall("testcase")[1]
        failure = case.find("failure")
        self.assertIsNotNone(failure)
        self.assertIn("returncode=3", failure.text)
        self.assertIn("bad", failure.text)

    def test_optional_failure_becomes_skipped(self):
        steps = [dict(shell_fail("b"), optional=True), shell_ok("c")]
        result = run_pipeline(load_plan(write_plan(steps)))
        suite = junit.to_element(result)
        self.assertEqual(suite.get("failures"), "0")
        self.assertEqual(suite.get("skipped"), "1")
        self.assertIsNotNone(suite.findall("testcase")[0].find("skipped"))

    def test_xml_is_parseable(self):
        result = run_pipeline(load_plan(write_plan([shell_ok()])))
        root = ET.fromstring(junit.to_xml(result))
        self.assertEqual(root.tag, "testsuite")
        self.assertTrue(root.get("time").endswith("0") or float(root.get("time")) >= 0)

    def test_suite_name_defaults_to_plan_name(self):
        result = run_pipeline(load_plan(write_plan([shell_ok()], name="commissioning")))
        self.assertEqual(junit.to_element(result).get("name"), "commissioning")

    def test_write_report(self):
        result = run_pipeline(load_plan(write_plan([shell_ok()])))
        fd, path = tempfile.mkstemp(prefix="junit-", suffix=".xml")
        os.close(fd)
        try:
            junit.write_report(result, path)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertTrue(text.startswith('<?xml version="1.0" encoding="UTF-8"?>'))
            ET.fromstring(text)
        finally:
            os.unlink(path)

    def test_validate_step_failure_includes_issue_codes(self):
        from helpers import scene_copy, with_forced_tag
        bad = scene_copy(with_forced_tag)
        result = run_pipeline(load_plan(
            write_plan([{"id": "v", "type": "validate", "scene": bad}])))
        failure = junit.to_element(result).findall("testcase")[0].find("failure")
        self.assertIn("TAG_FORCED", failure.text)


class _FaultCliCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = mock_server.start()
        cls.base = mock_server.base_url(cls.server)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.RequestHandlerClass.tags = mock_server.fresh_tags()

    def run_cli(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()


class TestFaultCli(_FaultCliCase):
    def test_dry_run_by_default(self):
        code, out = self.run_cli(["fault", "--set", "Lids emitter", "--base", self.base])
        self.assertEqual(code, 0)
        self.assertIn("dry run", out)
        self.assertIn("(dry run — pass --apply to write)", out)

    def test_apply_writes(self):
        code, out = self.run_cli(["fault", "--set", "Lids emitter", "--base", self.base,
                                  "--apply"])
        self.assertEqual(code, 0)
        self.assertIn("Result: OK", out)

    def test_clear_all_requires_flag(self):
        code, out = self.run_cli(["fault", "--base", self.base])
        self.assertEqual(code, 1)
        self.assertIn("exactly one", out)

    def test_unknown_tag_fails(self):
        code, out = self.run_cli(["fault", "--set", "Nope", "--base", self.base, "--apply"])
        self.assertEqual(code, 1)
        self.assertIn("not found", out)


class TestForceCli(_FaultCliCase):
    def test_force_value_parsing(self):
        code, _ = self.run_cli(["force", "--set", "Lids emitter", "--value", "false",
                                "--base", self.base, "--apply"])
        self.assertEqual(code, 0)
        tags = {t["name"]: t for t in mock_server._Handler.tags}
        self.assertFalse(tags["Lids emitter"]["forcedValue"])

    def test_release(self):
        self.run_cli(["force", "--set", "Lids emitter", "--base", self.base, "--apply"])
        code, out = self.run_cli(["force", "--release", "Lids emitter", "--base", self.base,
                                  "--apply"])
        self.assertEqual(code, 0)
        self.assertIn("Result: OK", out)

    def test_needs_exactly_one_action(self):
        code, out = self.run_cli(["force", "--base", self.base])
        self.assertEqual(code, 1)
        self.assertIn("exactly one", out)


class TestPipelineJunitCli(unittest.TestCase):
    def test_junit_flag_writes_file(self):
        fd, path = tempfile.mkstemp(prefix="junit-", suffix=".xml")
        os.close(fd)
        try:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main(["pipeline", write_plan([shell_ok()]), "--junit", path])
            self.assertEqual(code, 0)
            self.assertIn("JUnit report written", buffer.getvalue())
            self.assertGreater(os.path.getsize(path), 0)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
