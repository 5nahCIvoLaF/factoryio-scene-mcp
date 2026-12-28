"""Tests for runtime fault injection and forcing (Factory I/O Web API writes)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mock_server  # noqa: E402

from factoryio_scene import faults  # noqa: E402


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = mock_server.start()
        cls.base = mock_server.base_url(cls.server)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        # every test starts from a pristine tag table
        self.server.RequestHandlerClass.tags = mock_server.fresh_tags()
        fd, self.audit = tempfile.mkstemp(prefix="audit-", suffix=".jsonl")
        os.close(fd)

    def tearDown(self):
        os.unlink(self.audit)

    def audit_lines(self):
        with open(self.audit, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]


class TestSetFault(_ServerCase):
    def test_dry_run_does_not_write(self):
        result = faults.set_fault("Lids emitter", "always_off", self.base,
                                  dry_run=True, audit_path=self.audit)
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["changed"])
        self.assertIsNone(result["after"])
        self.assertFalse(result["before"]["openCircuit"])
        # the tag on the server must be untouched
        tag = faults._resolve("Lids emitter", self.base)
        self.assertFalse(tag["openCircuit"])
        self.assertEqual(self.audit_lines(), [])

    def test_applies_and_reads_back(self):
        result = faults.set_fault("Lids emitter", "always_off", self.base,
                                  dry_run=False, audit_path=self.audit)
        self.assertTrue(result["ok"])
        self.assertTrue(result["changed"])
        self.assertFalse(result["dry_run"])
        self.assertFalse(result["before"]["openCircuit"])
        self.assertTrue(result["after"]["openCircuit"])
        lines = self.audit_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["tool"], "fault")
        self.assertEqual(lines[0]["action"], "set")
        self.assertEqual(lines[0]["tag"], "Lids emitter")
        self.assertEqual(lines[0]["seq"], 1)
        self.assertIn("ts", lines[0])

    def test_always_on_mode(self):
        result = faults.set_fault("Lids emitter", "always_on", self.base,
                                  dry_run=False, audit_path=self.audit)
        self.assertTrue(result["ok"])
        self.assertTrue(result["after"]["shortCircuit"])
        self.assertFalse(result["after"]["openCircuit"])

    def test_setting_an_already_set_fault_is_a_noop(self):
        faults.set_fault("Lids emitter", "always_off", self.base,
                         dry_run=False, audit_path=self.audit)
        again = faults.set_fault("Lids emitter", "always_off", self.base,
                                 dry_run=False, audit_path=self.audit)
        self.assertTrue(again["ok"])
        self.assertFalse(again["changed"])
        self.assertIn("already", again["note"])

    def test_clear_fault(self):
        faults.set_fault("Lids emitter", "always_off", self.base,
                         dry_run=False, audit_path=self.audit)
        cleared = faults.clear_fault("Lids emitter", "always_off", self.base,
                                     dry_run=False, audit_path=self.audit)
        self.assertTrue(cleared["ok"])
        self.assertTrue(cleared["changed"])
        self.assertFalse(cleared["after"]["openCircuit"])
        self.assertEqual([l["action"] for l in self.audit_lines()], ["set", "clear"])

    def test_clear_dry_run_keeps_the_fault(self):
        faults.set_fault("Lids emitter", "always_off", self.base,
                         dry_run=False, audit_path=self.audit)
        cleared = faults.clear_fault("Lids emitter", "always_off", self.base,
                                     dry_run=True, audit_path=self.audit)
        self.assertFalse(cleared["changed"])
        self.assertTrue(faults._resolve("Lids emitter", self.base)["openCircuit"])

    def test_invalid_mode_raises(self):
        with self.assertRaises(faults.WebApiError):
            faults.set_fault("Lids emitter", "on_fire", self.base, dry_run=True)

    def test_unknown_tag_raises(self):
        with self.assertRaises(faults.WebApiError):
            faults.set_fault("No such tag", "always_off", self.base, dry_run=True)

    def test_ambiguous_tag_raises(self):
        tags = mock_server.fresh_tags()
        tags.append(dict(tags[0], id="dup", address=44))
        self.server.RequestHandlerClass.tags = tags
        with self.assertRaises(faults.WebApiError):
            faults.set_fault("Lids emitter", "always_off", self.base, dry_run=True)

    def test_kind_disambiguates(self):
        tags = mock_server.fresh_tags()
        tags.append(dict(tags[3], id="dup-in", name="Lids emitter", kind="Input"))
        self.server.RequestHandlerClass.tags = tags
        result = faults.set_fault("Lids emitter", "always_off", self.base,
                                  dry_run=True, kind="output")
        self.assertTrue(result["ok"])


class TestClearAllFaults(_ServerCase):
    def test_clears_every_fault(self):
        faults.set_fault("Lids emitter", "always_off", self.base,
                         dry_run=False, audit_path=self.audit)
        faults.set_fault("Bases emitter", "always_on", self.base,
                         dry_run=False, audit_path=self.audit)
        result = faults.clear_all_faults(self.base, dry_run=False, audit_path=self.audit)
        self.assertTrue(result["ok"])
        self.assertEqual(result["found"], 2)
        self.assertEqual(len(result["cleared"]), 2)
        tags = {t["name"]: t for t in mock_server._Handler.tags}
        self.assertFalse(tags["Lids emitter"]["openCircuit"])
        self.assertFalse(tags["Bases emitter"]["shortCircuit"])

    def test_dry_run_reports_without_clearing(self):
        faults.set_fault("Lids emitter", "always_off", self.base,
                         dry_run=False, audit_path=self.audit)
        result = faults.clear_all_faults(self.base, dry_run=True)
        self.assertEqual(result["found"], 1)
        self.assertEqual(result["cleared"], [])
        self.assertTrue(faults._resolve("Lids emitter", self.base)["openCircuit"])


class TestForce(_ServerCase):
    def test_force_dry_run(self):
        result = faults.set_force("Lids emitter", True, self.base, dry_run=True)
        self.assertFalse(result["changed"])
        self.assertFalse(faults._resolve("Lids emitter", self.base)["isForced"])

    def test_force_and_release(self):
        forced = faults.set_force("Lids emitter", True, self.base,
                                  dry_run=False, audit_path=self.audit)
        self.assertTrue(forced["ok"])
        self.assertTrue(forced["changed"])
        tag = faults._resolve("Lids emitter", self.base)
        self.assertTrue(tag["isForced"])
        self.assertTrue(tag["forcedValue"])

        released = faults.release_force("Lids emitter", self.base,
                                        dry_run=False, audit_path=self.audit)
        self.assertTrue(released["ok"])
        self.assertTrue(released["changed"])
        self.assertFalse(faults._resolve("Lids emitter", self.base)["isForced"])

    def test_release_when_not_forced_is_a_noop(self):
        result = faults.release_force("Lids emitter", self.base,
                                      dry_run=False, audit_path=self.audit)
        self.assertTrue(result["ok"])
        self.assertFalse(result["changed"])
        self.assertIn("not forced", result["note"])

    def test_force_dry_run_does_not_write(self):
        result = faults.set_force("Lids emitter", False, self.base,
                                  dry_run=False, audit_path=self.audit)
        self.assertTrue(result["changed"])
        self.assertFalse(result["after"]["forcedValue"])


class TestRender(_ServerCase):
    def test_render_contains_state(self):
        result = faults.set_fault("Lids emitter", "always_off", self.base,
                                  dry_run=False, audit_path=self.audit)
        text = faults.render(result)
        self.assertIn("fault / set", text)
        self.assertIn("tag  : Lids emitter", text)
        self.assertIn("Result: OK", text)

    def test_render_dry_run_marker(self):
        result = faults.set_fault("Lids emitter", "always_off", self.base, dry_run=True)
        self.assertIn("(dry run)", faults.render(result))


if __name__ == "__main__":
    unittest.main()
