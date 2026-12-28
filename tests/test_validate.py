"""Tests for scene parsing and validation."""

from __future__ import annotations

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402

from factoryio_scene import scene  # noqa: E402
from factoryio_scene.validate import collect_issues, render  # noqa: E402


class TestParsing(unittest.TestCase):
    def test_parse_tags_returns_28_binary_tags(self):
        text = scene.read_text(helpers.EXAMPLE_SCENE)
        tags = scene.parse_tags(text)
        self.assertEqual(len(tags), 28)
        self.assertIn(("Output", 0), tags)
        self.assertEqual(tags[("Output", 0)][0], "Lids center (produce lids)")

    def test_emitter_intervals(self):
        text = scene.read_text(helpers.EXAMPLE_SCENE)
        emitters = scene.emitter_intervals(text)
        self.assertEqual(len(emitters), 2)
        self.assertEqual((emitters[0]["min"], emitters[0]["max"]), (5, 6))
        self.assertEqual((emitters[1]["min"], emitters[1]["max"]), (3, 4))

    def test_forced_tags_empty_on_baseline(self):
        text = scene.read_text(helpers.EXAMPLE_SCENE)
        self.assertEqual(scene.forced_tags(text), [])

    def test_sha256_is_stable(self):
        self.assertEqual(scene.sha256(helpers.EXAMPLE_SCENE), scene.sha256(helpers.EXAMPLE_SCENE))


class TestValidate(unittest.TestCase):
    def test_baseline_passes(self):
        result = collect_issues(helpers.EXAMPLE_SCENE)
        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["target"]["point_io"], {"bit_input": 10, "bit_output": 18})
        self.assertEqual(result["target"]["bound"], {"input": 10, "output": 18})

    def test_forced_tag_is_reported(self):
        path = helpers.scene_copy(helpers.with_forced_tag)
        result = collect_issues(path)
        self.assertFalse(result["ok"])
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("TAG_FORCED", codes)

    def test_binding_mismatch_is_reported(self):
        path = helpers.scene_copy(helpers.with_binding_mismatch)
        result = collect_issues(path)
        self.assertFalse(result["ok"])
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("BINDING_MISMATCH", codes)

    def test_small_output_count_is_reported(self):
        path = helpers.scene_copy(helpers.with_small_output_count)
        result = collect_issues(path)
        self.assertFalse(result["ok"])
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("OUTPUT_COUNT_TOO_SMALL", codes)

    def test_multi_scene_validate(self):
        import subprocess
        import sys
        second = helpers.scene_copy()
        r = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "factoryio_scene.cli", "validate",
             helpers.EXAMPLE_SCENE, second, "--json"],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONPATH": helpers.SRC},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["results"]), 2)

    def test_duplicate_paths_are_deduplicated(self):
        import subprocess
        import sys
        r = subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "factoryio_scene.cli", "validate",
             helpers.EXAMPLE_SCENE, helpers.EXAMPLE_SCENE, "--json"],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONPATH": helpers.SRC},
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        # 去重后只剩一个场景 → 直接返回单个结果对象
        self.assertIn("scene", data)

    def test_missing_file(self):
        result = collect_issues(os.path.join("nope", "missing.factoryio"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["code"], "FILE_NOT_FOUND")

    def test_render_contains_result_line(self):
        text = render(collect_issues(helpers.EXAMPLE_SCENE))
        self.assertIn("Result: PASS", text)
        self.assertIn("PointIOCount", text)


if __name__ == "__main__":
    unittest.main()
