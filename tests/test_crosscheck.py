"""Tests for the scene <-> PLC tag table cross-check."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402
from helpers import (  # noqa: E402
    TARGET_DRIVER,
    plc_tags_from_scene,
    scene_copy,
    with_binding_mismatch,
    write_tags,
)

from factoryio_scene import scene  # noqa: E402
from factoryio_scene.crosscheck import (  # noqa: E402
    crosscheck_scene,
    crosscheck_tags,
    load_plc_tags,
    parse_address,
    plc_text,
    render,
)


def codes(result: dict) -> set:
    return {issue["code"] for issue in result["issues"]}


class TestCrosscheck(unittest.TestCase):
    # ------------------------------------------------------------- happy path

    def test_matching_tables_pass(self):
        path = scene_copy()
        result = crosscheck_scene(path, write_tags(plc_tags_from_scene(path)))
        self.assertTrue(result["ok"])
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["summary"]["matched"], 28)
        self.assertTrue(result["matched"][0]["plc"].startswith(("%Q", "%I")))

    def test_render_mentions_result(self):
        path = scene_copy()
        text = render(crosscheck_scene(path, write_tags(plc_tags_from_scene(path))))
        self.assertIn("PASS", text)
        self.assertIn("matched=28", text)

    # ---------------------------------------------------------- mismatch codes

    def test_missing_tag_in_plc(self):
        path = scene_copy()
        tags = [t for t in plc_tags_from_scene(path) if t["name"] != "Remover"]
        result = crosscheck_scene(path, write_tags(tags))
        self.assertFalse(result["ok"])
        self.assertIn("PLC_TAG_MISSING", codes(result))
        self.assertEqual(result["summary"]["missing"], 1)

    def test_extra_tag_in_plc_is_only_a_warning(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path) + [
            {"name": "Spare lamp", "kind": "output", "address": 20},
        ]
        result = crosscheck_scene(path, write_tags(tags))
        self.assertTrue(result["ok"])            # warn, not error
        self.assertIn("PLC_TAG_EXTRA", codes(result))
        self.assertEqual(result["summary"]["warns"], 1)

    def test_address_mismatch_is_detected(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        for tag in tags:
            if tag["name"] == "Remover":
                tag["address"] = 19
        result = crosscheck_scene(path, write_tags(tags))
        self.assertFalse(result["ok"])
        self.assertIn("PLC_ADDRESS_MISMATCH", codes(result))
        mismatch = result["mismatched"][0]
        self.assertEqual(mismatch["field"], "address")
        self.assertEqual(mismatch["scene"], "%Q0.6")
        self.assertEqual(mismatch["plc"], "%Q2.3")

    def test_kind_mismatch_is_detected(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        for tag in tags:
            if tag["name"] == "Remover":
                tag["kind"] = "input"
                tag["address"] = 6
        result = crosscheck_scene(path, write_tags(tags))
        self.assertIn("PLC_KIND_MISMATCH", codes(result))

    def test_duplicate_plc_name(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        tags.append({"name": "Remover", "kind": "output", "address": 30})
        result = crosscheck_scene(path, write_tags(tags))
        self.assertIn("PLC_DUPLICATE_NAME", codes(result))

    def test_possible_move_hint(self):
        """A tag that moved to another address is reported with a "did you mean"."""
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        for tag in tags:
            if tag["name"] == "Remover":
                tag["name"] = "RemoverDrive"        # renamed *and* moved
                tag["address"] = 19
        result = crosscheck_scene(path, write_tags(tags))
        self.assertEqual(result["summary"]["possible_moves"], 1)
        move = result["possible_moves"][0]
        self.assertEqual(move["scene_address"], "%Q0.6")
        self.assertEqual(move["plc_address"], "%Q2.3")
        self.assertGreater(move["similarity"], 0.7)

    def test_no_possible_moves_when_tables_match(self):
        path = scene_copy()
        result = crosscheck_scene(path, write_tags(plc_tags_from_scene(path)))
        self.assertEqual(result["possible_moves"], [])

    def test_binding_index_mismatch(self):
        path = scene_copy(with_binding_mismatch)
        result = crosscheck_tags(path, plc_tags_from_scene(path))
        self.assertIn("BINDING_INDEX_MISMATCH", codes(result))
        self.assertFalse(result["ok"])

    # --------------------------------------------------------------- names

    def test_name_differences_are_recorded_but_not_errors(self):
        path = scene_copy()
        tags = [dict(tag, name="PLC_" + tag["name"]) for tag in plc_tags_from_scene(path)]
        result = crosscheck_scene(path, write_tags(tags))
        self.assertTrue(result["ok"])
        self.assertEqual(result["summary"]["matched"], 28)
        self.assertEqual(result["summary"]["name_differences"], 28)
        self.assertNotIn("PLC_NAME_DIFFERS", codes(result))

    def test_strict_names_promotes_name_differences(self):
        path = scene_copy()
        tags = [dict(tag, name="PLC_" + tag["name"]) for tag in plc_tags_from_scene(path)]
        result = crosscheck_scene(path, write_tags(tags), strict_names=True)
        self.assertIn("PLC_NAME_DIFFERS", codes(result))
        self.assertTrue(result["ok"])            # still only a warning

    def test_matching_is_by_address_not_name(self):
        """The same address with a different name must not be reported as missing."""
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        for tag in tags:
            if tag["name"] == "Remover":
                tag["name"] = "LidsCenterProduce"     # a real TIA-style name
        result = crosscheck_scene(path, write_tags(tags))
        self.assertNotIn("PLC_TAG_MISSING", codes(result))
        self.assertEqual(result["summary"]["matched"], 28)

    # ------------------------------------------------------------ file formats

    def test_csv_input(self):
        path = scene_copy()
        result = crosscheck_scene(path, write_tags(plc_tags_from_scene(path), suffix=".csv"))
        self.assertTrue(result["ok"])

    def test_absolute_address_strings(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        for tag in tags:
            tag["address"] = plc_text(tag["kind"], tag["address"]).lstrip("%")
            del tag["kind"]                     # kind must come from the letter
        result = crosscheck_scene(path, write_tags(tags))
        self.assertTrue(result["ok"])

    def test_outputs_inputs_object_shape(self):
        path = scene_copy()
        tags = plc_tags_from_scene(path)
        payload = {
            "outputs": [dict(t) for t in tags if t["kind"] == "output"],
            "inputs": [dict(t) for t in tags if t["kind"] == "input"],
        }
        for tag in payload["outputs"] + payload["inputs"]:
            del tag["kind"]
        fd, plc_path = tempfile.mkstemp(prefix="plc-tags-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        self.assertTrue(crosscheck_scene(path, plc_path)["ok"])

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_plc_tags(os.path.join(tempfile.gettempdir(), "does-not-exist.json"))

    # ---------------------------------------------------------------- helpers

    def test_parse_address_variants(self):
        self.assertEqual(parse_address(7), (None, 7))
        self.assertEqual(parse_address("7"), (None, 7))
        self.assertEqual(parse_address("Q0.7"), ("output", 7))
        self.assertEqual(parse_address("%I1.3"), ("input", 11))
        with self.assertRaises(ValueError):
            parse_address("nope")

    def test_plc_text_roundtrip(self):
        self.assertEqual(plc_text("output", 7), "%Q0.7")
        self.assertEqual(plc_text("input", 10), "%I1.2")

    def test_scene_duplicate_address_is_reported(self):
        def duplicate(text):
            return text.replace('<BinaryOutput Name="Lids exit conveyor 1" Address="5"',
                                '<BinaryOutput Name="Lids exit conveyor 1" Address="6"')

        path = scene_copy(duplicate)
        result = crosscheck_tags(path, plc_tags_from_scene(path))
        self.assertIn("SCENE_DUPLICATE_ADDRESS", codes(result))

    def test_scene_path_is_reported(self):
        path = scene_copy()
        result = crosscheck_scene(path, write_tags(plc_tags_from_scene(path)),
                                  driver=TARGET_DRIVER)
        self.assertTrue(result["scene"].endswith("scene.factoryio"))


if __name__ == "__main__":
    unittest.main()
