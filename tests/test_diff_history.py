"""Tests for semantic diff, snapshot history and SARIF output."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402

from factoryio_scene import diff as diff_mod  # noqa: E402
from factoryio_scene import history  # noqa: E402
from factoryio_scene import snapshot  # noqa: E402
from factoryio_scene.validate import collect_issues, to_sarif  # noqa: E402


class TestDiff(unittest.TestCase):
    def test_same_file_is_identical(self):
        result = diff_mod.diff_scenes(helpers.EXAMPLE_SCENE, helpers.EXAMPLE_SCENE)
        self.assertTrue(result["identical"])
        self.assertEqual(result["changes"], [])

    def test_detects_emitter_change(self):
        other = helpers.scene_copy(lambda t: t.replace(
            '<Emitter MinTimeToEmit="5" MaxTimeToEmit="6"',
            '<Emitter MinTimeToEmit="6" MaxTimeToEmit="7"', 1))
        result = diff_mod.diff_scenes(helpers.EXAMPLE_SCENE, other)
        self.assertFalse(result["identical"])
        kinds = {c["kind"] for c in result["changes"]}
        self.assertIn("emitter", kinds)

    def test_detects_forced_tag(self):
        other = helpers.scene_copy(helpers.with_forced_tag)
        result = diff_mod.diff_scenes(helpers.EXAMPLE_SCENE, other)
        kinds = {c["kind"] for c in result["changes"]}
        self.assertIn("forced", kinds)

    def test_render_mentions_changes(self):
        other = helpers.scene_copy(helpers.with_forced_tag)
        text = diff_mod.render(diff_mod.diff_scenes(helpers.EXAMPLE_SCENE, other))
        self.assertIn("Changes:", text)


class TestHistory(unittest.TestCase):
    def test_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(history.load(tmp), [])

    def test_lists_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot.create_snapshot(helpers.EXAMPLE_SCENE, out_dir=tmp, note="first")
            snapshot.create_snapshot(helpers.EXAMPLE_SCENE, out_dir=tmp, note="second")
            entries = history.load(tmp)
            self.assertEqual(len(entries), 2)
            self.assertEqual({e["note"] for e in entries}, {"first", "second"})
            self.assertTrue(all(e["scene_sha256"] for e in entries))

    def test_diff_between(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = snapshot.create_snapshot(helpers.EXAMPLE_SCENE, out_dir=tmp, note="a")
            b = snapshot.create_snapshot(helpers.EXAMPLE_SCENE, out_dir=tmp, note="b")
            entries = history.load(tmp)
            result = history.diff_between(entries, a["id"], b["id"])
            self.assertFalse(result["scene_changed"])


class TestSarif(unittest.TestCase):
    def test_clean_scene_has_no_results(self):
        report = collect_issues(helpers.EXAMPLE_SCENE)
        sarif = to_sarif(report, uri="scene.factoryio")
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["results"], [])

    def test_forced_tag_produces_result(self):
        path = helpers.scene_copy(helpers.with_forced_tag)
        report = collect_issues(path)
        sarif = to_sarif(report, uri="bad.factoryio")
        results = sarif["runs"][0]["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["ruleId"], "TAG_FORCED")
        self.assertEqual(results[0]["level"], "error")

    def test_sarif_is_json_serialisable(self):
        report = collect_issues(helpers.EXAMPLE_SCENE)
        json.dumps(to_sarif(report))


if __name__ == "__main__":
    unittest.main()
