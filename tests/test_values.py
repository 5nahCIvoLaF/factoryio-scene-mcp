"""Tests for the Factory I/O Web API reader."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402
import mock_server  # noqa: E402

from factoryio_scene import values  # noqa: E402


class TestPlcAddress(unittest.TestCase):
    def test_bit_addresses(self):
        self.assertEqual(values.plc_addr("output", 0), "%Q0.0")
        self.assertEqual(values.plc_addr("output", 7), "%Q0.7")
        self.assertEqual(values.plc_addr("output", 8), "%Q1.0")
        self.assertEqual(values.plc_addr("output", 17), "%Q2.1")
        self.assertEqual(values.plc_addr("input", 0), "%I0.0")
        self.assertEqual(values.plc_addr("input", 9), "%I1.1")

    def test_non_bit_has_no_address(self):
        self.assertEqual(values.plc_addr("output", 0), "%Q0.0")
        self.assertEqual(values.plc_addr("analog", 3), "")


class TestFetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = mock_server.start()
        cls.base = mock_server.base_url(cls.server)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_fetch_tags(self):
        tags = values.fetch_tags(self.base)
        self.assertEqual(len(tags), len(mock_server.TAGS))
        self.assertIn("isForced", tags[0])

    def test_enrich_adds_plc_address(self):
        tags = values.enrich(values.fetch_tags(self.base))
        by = {t["name"]: t for t in tags}
        self.assertEqual(by["Lids emitter"]["_plc"], "%Q0.4")
        self.assertEqual(by["Bases emitter"]["_plc"], "%Q1.3")
        self.assertEqual(by["Lids center (busy)"]["_plc"], "%I0.0")

    def test_enrich_with_custom_names(self):
        tags = values.enrich(
            values.fetch_tags(self.base),
            names={"output": {4: "LidsEmitter"}},
        )
        by = {t["name"]: t for t in tags}
        self.assertEqual(by["Lids emitter"]["_known"], "LidsEmitter")

    def test_check_forced(self):
        self.assertEqual(values.check_forced(values.fetch_tags(self.base)), [])

    def test_check_rules(self):
        tags = values.enrich(values.fetch_tags(self.base))
        rules = [{"plc": "%Q0.7", "expect": False, "desc": "bases produce bases"}]
        self.assertEqual(values.check_rules(tags, rules), [])
        bad = [{"plc": "%Q0.7", "expect": True, "desc": "should fail"}]
        fails = values.check_rules(tags, bad)
        self.assertEqual(len(fails), 1)
        self.assertIn("%Q0.7", fails[0])

    def test_fetch_summary(self):
        summary = values.fetch_summary(self.base, check=True)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["count"], len(mock_server.TAGS))
        self.assertEqual(summary["forced"], [])
        self.assertTrue(summary["check"]["ok"])

    def test_load_rules(self):
        import json
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "rules.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"rules": [{"plc": "%Q0.7", "expect": False}]}, f)
        rules = values.load_rules(path)
        self.assertEqual(rules, [{"plc": "%Q0.7", "expect": False}])

    def test_load_rules_rejects_bad_shape(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "bad.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"rules": [{"plc": "%Q0.7"}]}')
        with self.assertRaises(ValueError):
            values.load_rules(path)

    def test_example_rules_file(self):
        rules = values.load_rules(os.path.join(helpers.EXAMPLES, "rules.json"))
        self.assertTrue(rules)
        self.assertTrue(all("plc" in r and "expect" in r for r in rules))

    def test_unreachable_raises(self):
        with self.assertRaises(Exception):
            values.fetch_tags("http://127.0.0.1:1", timeout=1)


if __name__ == "__main__":
    unittest.main()
