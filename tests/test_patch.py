"""Tests for the safe patch engine (dry-run, backup, rollback)."""

from __future__ import annotations

import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402

from factoryio_scene import patch  # noqa: E402
from factoryio_scene.validate import collect_issues  # noqa: E402


def _sha(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class TestPatch(unittest.TestCase):
    def test_dry_run_does_not_write(self):
        path = helpers.scene_copy()
        before = _sha(path)
        result = patch.apply_actions(path, [{"op": "emitter", "index": 1, "min": 6, "max": 7}])
        self.assertTrue(result["dry_run"])
        self.assertTrue(result["changed"])
        self.assertEqual(result["sha256_after"], result["sha256_before"])
        self.assertIsNone(result["backup"])
        self.assertEqual(_sha(path), before)

    def test_apply_writes_and_verifies(self):
        path = helpers.scene_copy()
        result = patch.apply_actions(
            path, [{"op": "emitter", "index": 1, "min": 6, "max": 7}], dry_run=False
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["verify_ok"])
        self.assertIsNotNone(result["backup"])
        self.assertTrue(os.path.isfile(result["backup"]))
        self.assertNotEqual(result["sha256_before"], result["sha256_after"])
        self.assertEqual(
            [(e["min"], e["max"]) for e in collect_issues(path)["emitters"]],
            [(6, 7), (3, 4)],
        )

    def test_rollback_when_validation_fails(self):
        path = helpers.scene_copy()
        before = _sha(path)
        # BitOutputCount=2 无法覆盖 18 个输出 → 校验必然失败 → 自动回滚
        result = patch.apply_actions(
            path, [{"op": "set_count", "in": 10, "out": 2}], dry_run=False
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["rolled_back"])
        self.assertEqual(_sha(path), before)

    def test_unforce(self):
        path = helpers.scene_copy(helpers.with_forced_tag)
        self.assertTrue(collect_issues(path)["forced"])
        result = patch.apply_actions(path, [{"op": "unforce"}], dry_run=False)
        self.assertTrue(result["ok"])
        self.assertEqual(collect_issues(path)["forced"], [])

    def test_fix_binding_is_idempotent(self):
        path = helpers.scene_copy(helpers.with_binding_mismatch)
        self.assertFalse(collect_issues(path)["ok"])
        first = patch.apply_actions(path, [{"op": "fix_binding"}], dry_run=False)
        self.assertTrue(first["ok"])
        self.assertTrue(first["verify_ok"])
        digest = _sha(path)
        second = patch.apply_actions(path, [{"op": "fix_binding"}], dry_run=True)
        self.assertFalse(second["changed"])
        self.assertEqual(_sha(path), digest)

    def test_unknown_action_raises(self):
        path = helpers.scene_copy()
        with self.assertRaises(ValueError):
            patch.apply_actions(path, [{"op": "nope"}])

    def test_missing_emitter_raises(self):
        path = helpers.scene_copy()
        with self.assertRaises(ValueError):
            patch.apply_actions(path, [{"op": "emitter", "index": 99, "min": 1, "max": 2}])


class TestLineEndings(unittest.TestCase):
    """Factory I/O saves CRLF; a patch must not mix line endings."""

    def _crlf_scene(self, mutate=None) -> str:
        path = helpers.scene_copy(mutate)
        with open(path, "rb") as f:
            text = f.read().decode("utf-8-sig")
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + text.encode("utf-8"))
        return path

    def test_dominant_newline_detection(self):
        self.assertEqual(patch.dominant_newline("a\r\nb\r\n"), "\r\n")
        self.assertEqual(patch.dominant_newline("a\nb\n"), "\n")

    def test_fix_binding_keeps_crlf(self):
        path = self._crlf_scene()
        with open(path, "rb") as f:
            before = f.read()
        patch.apply_actions(path, [{"op": "fix_binding"}], dry_run=False)
        with open(path, "rb") as f:
            after = f.read()
        self.assertEqual(after.count(b"\r\n"), after.count(b"\n"),
                         "found a bare LF in a CRLF document")
        self.assertEqual(after, before,
                         "an already ordered binding table must be a no-op")

    def test_fix_binding_repairs_crlf_scene(self):
        path = self._crlf_scene(helpers.with_binding_mismatch)
        patch.apply_actions(path, [{"op": "fix_binding"}], dry_run=False)
        with open(path, "rb") as f:
            after = f.read()
        self.assertEqual(after.count(b"\r\n"), after.count(b"\n"))
        self.assertTrue(collect_issues(path)["ok"])


if __name__ == "__main__":
    unittest.main()
