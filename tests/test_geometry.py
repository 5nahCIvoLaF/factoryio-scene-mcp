"""Tests for scene geometry analysis (A1) and sequence timing (A2)."""

from __future__ import annotations

import io
import json
import os
import unittest

from factoryio_scene import geometry, scene, timing

SCENE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "..", "27\u5c39\u9171\u6bd5\u8bbe", "FactoryIO_Scenes", "SortingLine.factoryio",
)
SCENE = os.path.normpath(SCENE)


def _text() -> str:
    if not os.path.isfile(SCENE):
        raise unittest.SkipTest("SortingLine scene not available")
    return scene.read_text(SCENE)


class TestGeometry(unittest.TestCase):
    def test_parse_objects(self):
        objs = geometry.parse_objects(_text())
        self.assertGreaterEqual(len(objs), 8)
        names = {o["prefab"] for o in objs}
        self.assertIn("VisionSensor", names)
        self.assertIn("PivotArmSorter", names)

    def test_flow_axis_is_negative_z(self):
        objs = geometry.parse_objects(_text())
        axis, sign = geometry.flow_axis(objs)
        self.assertEqual(axis, "z")
        self.assertEqual(sign, -1.0)

    def test_chain_is_ordered(self):
        r = geometry.analyze_geometry(_text())
        zs = [o["z"] for o in r["objects"]]
        self.assertEqual(zs, sorted(zs, reverse=True))

    def test_suggested_timers_positive(self):
        r = geometry.analyze_geometry(_text())
        self.assertTrue(r["suggested_timers"])
        for t in r["suggested_timers"]:
            self.assertIsNotNone(t["suggested_delay_s"])
            self.assertGreaterEqual(t["suggested_delay_s"], 0.0)

    def test_belt_speed_scales_travel(self):
        text = _text()
        fast = geometry.analyze_geometry(text, belt_speed=12.4)
        slow = geometry.analyze_geometry(text, belt_speed=3.1)
        self.assertLess(fast["suggested_timers"][0]["travel_s"],
                        slow["suggested_timers"][0]["travel_s"])


class TestTiming(unittest.TestCase):
    def test_current_scene_has_no_error(self):
        r = timing.analyze_timing(_text())
        self.assertTrue(r["ok"])
        self.assertFalse([c for c in r["conflicts"] if c["level"] == "error"])

    def test_old_interval_is_flagged(self):
        text = _text().replace('MinTimeToEmit="8" MaxTimeToEmit="10"',
                               'MinTimeToEmit="5" MaxTimeToEmit="7"')
        r = timing.analyze_timing(text)
        self.assertFalse(r["ok"])
        codes = {c["code"] for c in r["conflicts"]}
        self.assertIn("SEQUENCE_LONGER_THAN_FEED", codes)

    def test_custom_branches(self):
        r = timing.analyze_timing(_text(), branches={"x": {"delay": 10.0, "hold": 1.0}})
        self.assertFalse(r["ok"])


class TestChannels(unittest.TestCase):
    def test_current_scene_has_no_analogue_inputs(self):
        from factoryio_scene import channels
        r = channels.check_channels(_text(), "SiemensS7PLCSIM")
        self.assertTrue(r["ok"])
        self.assertEqual(r["counts"]["numeric_in"], 0)

    def test_numeric_scene_is_flagged(self):
        from factoryio_scene import channels
        text = _text().replace(
            '<PointIOCount BitInputCount="13" BitOutputCount="12" FloatInputCount="0" '
            'FloatOutputCount="0" IntInputCount="0" IntOutputCount="0" '
            'NumericInputCount="0" NumericOutputCount="0" />',
            '<PointIOCount BitInputCount="13" BitOutputCount="12" FloatInputCount="0" '
            'FloatOutputCount="0" IntInputCount="0" IntOutputCount="0" '
            'NumericInputCount="1" NumericOutputCount="0" />')
        r = channels.check_channels(text, "SiemensS7PLCSIM")
        self.assertFalse(r["ok"])
        codes = {i["code"] for i in r["issues"]}
        self.assertIn("ANALOGUE_INPUT_KNOWN_BROKEN", codes)

    def test_missing_driver(self):
        from factoryio_scene import channels
        r = channels.check_channels(_text(), "NoSuchDriver")
        self.assertFalse(r["ok"])
        self.assertEqual(r["issues"][0]["code"], "DRIVER_NOT_FOUND")


class TestLadCheck(unittest.TestCase):
    def _lad(self, name):
        p = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "..", "27\u5c39\u9171\u6bd5\u8bbe", "_work", "tia_lad", name)
        p = os.path.normpath(p)
        if not os.path.isfile(p):
            raise unittest.SkipTest("LAD export not available: %s" % p)
        with io.open(p, encoding="utf-8") as f:
            return f.read()

    def test_good_lad_passes(self):
        from factoryio_scene import ladcheck
        r = ladcheck.validate_lad(self._lad("FC_SortingControl_v22.xml"))
        self.assertTrue(r["ok"])
        self.assertEqual(r["network_count"], 14)

    def test_broken_lad_is_flagged(self):
        from factoryio_scene import ladcheck
        r = ladcheck.validate_lad(self._lad("FC_SortingControl_v20.xml"))
        self.assertFalse(r["ok"])
        codes = {i["code"] for i in r["issues"]}
        self.assertIn("OUT_USED_MULTIPLE_TIMES", codes)

    def test_empty_xml(self):
        from factoryio_scene import ladcheck
        r = ladcheck.validate_lad("<Document/>")
        self.assertFalse(r["ok"])
        self.assertEqual(r["issues"][0]["code"], "NO_NETWORKS")


class TestRegression(unittest.TestCase):
    """Unit tests with a scripted tag sequence (no live Factory I/O needed)."""

    def _script(self, events, total=30.0, step=0.1):
        """events: [(t_start, t_end, material, turn1, turn2), ...]"""
        frames = []
        t = 0.0
        while t < total:
            material = "-"
            t1 = t2 = False
            for (a, b, mat, x1, x2) in events:
                if a <= t < b:
                    material = mat
                    t1 = x1
                    t2 = x2
            bits = {"metal": (True, True, True), "blue": (True, False, False),
                    "green": (False, False, True), "-": (False, False, False)}[material]
            frames.append({
                "t": t, "bits": bits, "material": None if material == "-" else material,
                "turn1": t1, "turn2": t2,
            })
            t += step
        return frames

    def _run(self, frames, **kw):
        from factoryio_scene import regression
        calls = {"n": 0}

        import time as _time
        t_start = _time.time()

        def fake_fetch(base=None, timeout=5.0):
            # index by elapsed time so a fast polling loop still walks the script
            i = int((_time.time() - t_start) / 0.1)
            if i >= len(frames):
                i = len(frames) - 1
            f = frames[i]
            return [
                {"name": "Vision Bit0", "value": f["bits"][0]},
                {"name": "Vision Bit1", "value": f["bits"][1]},
                {"name": "Vision Bit2", "value": f["bits"][2]},
                {"name": "Sorter 1 turn", "value": f["turn1"]},
                {"name": "Sorter 2 turn", "value": f["turn2"]},
            ]

        orig = regression.values_mod.fetch_tags
        regression.values_mod.fetch_tags = fake_fetch
        try:
            return regression.run_regression(duration=len(frames) * 0.1, interval=0.02, **kw)
        finally:
            regression.values_mod.fetch_tags = orig

    def test_metal_goes_to_arm1(self):
        frames = self._script([
            (2.0, 2.5, "metal", False, False),
            (4.0, 6.0, "-", True, False),
        ], total=12.0)
        r = self._run(frames)
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(r["pairs"]), 1)
        self.assertEqual(r["pairs"][0]["hit"]["arm"], 1)

    def test_blue_goes_to_arm2(self):
        frames = self._script([
            (2.0, 2.5, "blue", False, False),
            (6.0, 8.0, "-", False, True),
        ], total=14.0)
        r = self._run(frames)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["pairs"][0]["hit"]["arm"], 2)

    def test_miss_is_detected(self):
        frames = self._script([(2.0, 2.5, "metal", False, False)], total=14.0)
        r = self._run(frames)
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["misses"]), 1)

    def test_late_is_detected(self):
        frames = self._script([
            (2.0, 2.5, "metal", False, False),
            (8.0, 10.0, "-", True, False),
        ], total=16.0)
        r = self._run(frames)
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["late"]), 1)

    def test_pending_near_window_end(self):
        frames = self._script([(9.5, 10.0, "metal", False, False)], total=10.0)
        r = self._run(frames)
        self.assertEqual(len(r["misses"]), 0)
        self.assertTrue(r["pairs"][0].get("pending"))

    def test_junit_has_one_case_per_detection(self):
        from factoryio_scene import regression
        frames = self._script([
            (2.0, 2.5, "metal", False, False),
            (4.0, 6.0, "-", True, False),
        ], total=12.0)
        r = self._run(frames)
        suite = regression.to_junit(r)
        self.assertEqual(suite.get("tests"), "1")
        self.assertEqual(suite.get("failures"), "0")


class TestVisionKnowledge(unittest.TestCase):
    def test_mode_index_is_zero_based(self):
        from factoryio_scene import vision
        modes = {m["name"]: m["index"] for m in vision.VISION_MODES}
        self.assertEqual(modes["All Digital"], 9)
        self.assertEqual(modes["All Numerical"], 10)
        self.assertEqual(modes["All ID"], 11)

    def test_all_digital_has_four_bits(self):
        from factoryio_scene import vision
        m = [x for x in vision.VISION_MODES if x["name"] == "All Digital"][0]
        self.assertEqual(len(m["io"]), 4)

    def test_metal_raw_material_uses_bit1(self):
        from factoryio_scene import vision
        self.assertEqual(vision.METAL_RAW_BIT, "Bit1")
        self.assertEqual(vision.RAW_MATERIAL_BITS["metal"]["Bit1"], 1)

    def test_classify(self):
        from factoryio_scene import vision
        self.assertEqual(
            vision.classify_all_digital({"Bit0": True, "Bit1": True, "Bit2": True, "Bit3": False}),
            "metal")
        self.assertEqual(
            vision.classify_all_digital({"Bit0": True, "Bit1": False, "Bit2": False, "Bit3": False}),
            "blue")
        self.assertEqual(
            vision.classify_all_digital({"Bit0": False, "Bit1": False, "Bit2": True, "Bit3": False}),
            "green")
        self.assertIsNone(
            vision.classify_all_digital({"Bit0": False, "Bit1": False, "Bit2": False, "Bit3": False}))

    def test_pivot_arm_turn_is_a_level(self):
        from factoryio_scene import vision
        self.assertIn("LEVEL", vision.PIVOT_ARM["left"]["note"])
        self.assertAlmostEqual(vision.PIVOT_ARM["swing_to_45_s"], 0.9)

    def test_gotchas_present(self):
        from factoryio_scene import vision
        codes = {g["code"] for g in vision.GOTCHAS}
        self.assertIn("REVERSE_GROUP_IS_BELT_REVERSE", codes)
        self.assertIn("ALL_DIGITAL_IS_A_BINARY_CODE", codes)

    def test_verified_version_recorded(self):
        from factoryio_scene import vision
        self.assertEqual(vision.VERIFIED_VERSION, "2.5.10")


class TestLadTiming(unittest.TestCase):
    def test_parse_time(self):
        from factoryio_scene import ladtiming
        self.assertAlmostEqual(ladtiming.parse_time("T#700ms"), 0.7)
        self.assertAlmostEqual(ladtiming.parse_time("T#2.2s"), 2.2)
        self.assertAlmostEqual(ladtiming.parse_time("T#1m30s"), 90.0)
        self.assertAlmostEqual(ladtiming.parse_time("T#1m"), 60.0)
        self.assertIsNone(ladtiming.parse_time("nonsense"))

    def _lad(self, name):
        p = os.path.normpath(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "..", "27\u5c39\u9171\u6bd5\u8bbe", "_work", "tia_lad", name))
        if not os.path.isfile(p):
            raise unittest.SkipTest("LAD export not available: %s" % p)
        with io.open(p, encoding="utf-8") as f:
            return f.read()

    def test_branch_sequences(self):
        from factoryio_scene import ladtiming
        r = ladtiming.check_sequence_timing(_text(), self._lad("FC_SortingControl_v22.xml"))
        seqs = {b["branch"]: b["sequence_s"] for b in r["branches"]}
        self.assertAlmostEqual(seqs["TS1"], 5.0)
        self.assertAlmostEqual(seqs["TS2"], 7.5)

    def test_current_feed_has_no_error(self):
        from factoryio_scene import ladtiming
        r = ladtiming.check_sequence_timing(_text(), self._lad("FC_SortingControl_v22.xml"))
        self.assertTrue(r["ok"])
        self.assertFalse([i for i in r["issues"] if i["level"] == "error"])

    def test_short_feed_is_flagged(self):
        from factoryio_scene import ladtiming
        short = _text().replace('MinTimeToEmit="8" MaxTimeToEmit="10"',
                                'MinTimeToEmit="5" MaxTimeToEmit="7"')
        r = ladtiming.check_sequence_timing(short, self._lad("FC_SortingControl_v22.xml"))
        self.assertFalse(r["ok"])
        codes = {i["code"] for i in r["issues"]}
        self.assertIn("SEQUENCE_LONGER_THAN_FEED", codes)

    def test_v19_has_only_short_timers(self):
        from factoryio_scene import ladtiming
        r = ladtiming.check_sequence_timing(_text(), self._lad("FC_SortingControl_v19.xml"))
        self.assertTrue(r["ok"])
        self.assertEqual(r["timer_count"], 2)

    def test_missing_emitter(self):
        from factoryio_scene import ladtiming
        r = ladtiming.check_sequence_timing("<FactoryIO/>", self._lad("FC_SortingControl_v22.xml"))
        self.assertFalse(r["ok"])
        self.assertEqual(r["issues"][0]["code"], "NO_EMITTER")


class TestCommissioningReport(unittest.TestCase):
    def _build(self, **kw):
        from factoryio_scene import report
        kw.setdefault("scene_path", _norm_scene())
        return report.build_report(**kw)

    def test_report_ok_and_sections(self):
        r = self._build()
        self.assertTrue(r["ok"])
        self.assertEqual(r["summary"]["errors"], 0)
        self.assertIsNotNone(r["scene"])
        self.assertIsNotNone(r["channels"])
        self.assertIsNotNone(r["geometry"])
        self.assertIsNotNone(r["timing"])

    def test_scene_hash_recorded(self):
        from factoryio_scene import scene as scene_mod
        r = self._build()
        self.assertEqual(r["scene"]["sha256"], scene_mod.sha256(_norm_scene()))

    def test_lad_sections_when_export_present(self):
        r = self._build(lad_path=_norm_lad("FC_SortingControl_v22.xml"))
        self.assertIsNotNone(r["lad_validation"])
        self.assertIsNotNone(r["lad_timing"])
        self.assertEqual(r["lad_validation"]["network_count"], 14)
        seqs = {b["branch"]: b["sequence_s"] for b in r["lad_timing"]["branches"]}
        self.assertAlmostEqual(seqs["TS1"], 5.0)
        self.assertAlmostEqual(seqs["TS2"], 7.5)

    def test_missing_scene(self):
        r = self._build(scene_path="/nonexistent/scene.factoryio")
        self.assertFalse(r["ok"])
        self.assertEqual(r["issues"][0]["code"], "SCENE_NOT_FOUND")

    def test_markdown_has_all_sections(self):
        from factoryio_scene import report
        r = self._build(lad_path=_norm_lad("FC_SortingControl_v22.xml"))
        md = report.render_markdown(r)
        for heading in ("# 联调报告", "## 1. 场景", "## 2. 通道健康",
                        "## 3. 物料流几何", "## 4. 序列 vs 供料",
                        "## 5. 序列 vs 供料（LAD 定时器）",
                        "## 6. LAD 导入前校验", "## 8. 问题汇总"):
            self.assertIn(heading, md)

    def test_markdown_written(self):
        import tempfile
        from factoryio_scene import report
        r = self._build()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.md")
            report.write_report(r, out)
            self.assertTrue(os.path.isfile(out))
            self.assertGreater(os.path.getsize(out), 200)

    def test_plc_tag_count_from_tags_key(self):
        r = self._build(plc_tags_path=_norm_tags())
        self.assertIsNotNone(r["plc_tags"])
        self.assertGreater(r["plc_tags"]["count"], 0)


# ---------------------------------------------------------------- test fixture
# A minimal Factory I/O scene, checked into the repo so the tests never depend
# on the author's thesis workspace.  Only the elements the parsers look at are
# present; DriverSection carries the point counts/offsets.
FIXTURE_SCENE = """<?xml version="1.0" encoding="utf-8"?>
<FactoryIO Version="20.0.0.0">
  <Object Locked="False"><Proxy PrefabName="Emitter" Key="k-e"><Position X="0" Y="9" Z="169" /><Rotation X="0" Y="0" Z="0" W="1" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="0" Y="0" Z="-1" /></Proxy><ComponentIO Index="1" CurrentOperatingMode="0" /><OperatingMode Description="$C_Emitter_OM_Default_NAME"><GroupIO Description="Default"><BinaryOutput Name="Emitter" Address="0" Key="k-e" /></GroupIO></OperatingMode><Emitter MinTimeToEmit="8" MaxTimeToEmit="10" UpTo="0" RandomPartPosition="False" RandomPartOrientation="False"><Bases /><Parts RawMaterialBlue="True" RawMaterialGreen="True" RawMaterialMetal="True" /></Emitter></Object>
  <Object Locked="False"><Proxy PrefabName="BeltConveyor4M" Key="k-b1"><Position X="0" Y="3" Z="157" /><Rotation X="0" Y="-1" Z="0" W="0" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="0" Y="0" Z="-1" /></Proxy><ComponentIO Index="1" CurrentOperatingMode="0" /><OperatingMode Description="$C_BeltConveyor_OM_SingleBinary_NAME"><GroupIO Description="Default"><BinaryOutput Name="Belt" Address="1" Key="k-b1" /></GroupIO></OperatingMode></Object>
  <Object Locked="False"><Proxy PrefabName="VisionSensor" Key="k-v"><Position X="0" Y="15" Z="143" /><Rotation X="0" Y="0" Z="0" W="1" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="0" Y="0" Z="1" /></Proxy><ComponentIO Index="1" CurrentOperatingMode="9" /><OperatingMode Description="$C_VisionSensor_OM_DetectsAllBinary_NAME"><GroupIO Description="Default"><BinaryInput Name="Vision Bit0" Address="9" Key="k-v0" /><BinaryInput Name="Vision Bit1" Address="10" Key="k-v1" /><BinaryInput Name="Vision Bit2" Address="11" Key="k-v2" /><BinaryInput Name="Vision Bit3" Address="12" Key="k-v3" /></GroupIO></OperatingMode></Object>
  <Object Locked="False"><Proxy PrefabName="PivotArmSorter" Key="k-s1"><Position X="0" Y="6" Z="126" /><Rotation X="0" Y="-1" Z="0" W="0" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="0" Y="0" Z="-1" /></Proxy><ComponentIO Index="1" CurrentOperatingMode="0" /><OperatingMode Description="$C_PivotArmSorter_OM_TurnLeft_NAME"><GroupIO Description="Turn"><BinaryOutput Name="Sorter 1 turn" Address="4" Key="k-s1" /></GroupIO><GroupIO Description="Rotate"><BinaryOutput Name="Sorter 1 belt" Address="5" Key="k-s1b" /></GroupIO><GroupIO Description="Reverse"><BinaryOutput Name="Sorter 1 reverse" Address="6" Key="k-s1r" /></GroupIO></OperatingMode></Object>
  <Object Locked="False"><Proxy PrefabName="PivotArmSorter" Key="k-s2"><Position X="0" Y="6" Z="115" /><Rotation X="0" Y="-1" Z="0" W="0" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="0" Y="0" Z="-1" /></Proxy><ComponentIO Index="0" CurrentOperatingMode="0" /><OperatingMode Description="$C_PivotArmSorter_OM_TurnLeft_NAME"><GroupIO Description="Turn"><BinaryOutput Name="Sorter 2 turn" Address="8" Key="k-s2" /></GroupIO><GroupIO Description="Rotate"><BinaryOutput Name="Sorter 2 belt" Address="9" Key="k-s2b" /></GroupIO><GroupIO Description="Reverse"><BinaryOutput Name="Sorter 2 reverse" Address="10" Key="k-s2r" /></GroupIO></OperatingMode></Object>
  <Object Locked="False"><Proxy PrefabName="Remover" Key="k-r"><Position X="16" Y="1" Z="115" /><Rotation X="0" Y="0" Z="0" W="-1" /><FineRotation>0</FineRotation><FinePosition>0</FinePosition><Forward X="1" Y="0" Z="0" /></Proxy><ComponentIO Index="1" CurrentOperatingMode="0" /><OperatingMode Description="$C_Remover_OM_Default_NAME"><GroupIO Description="Default"><BinaryOutput Name="Remover" Address="11" Key="k-r" /></GroupIO></OperatingMode></Object>
  <Drivers CurrentDriver="8192">
    <SiemensS7PLCSIM>
      <PointIOCount BitInputCount="13" BitOutputCount="12" FloatInputCount="0" FloatOutputCount="0" IntInputCount="0" IntOutputCount="0" NumericInputCount="0" NumericOutputCount="0" />
      <PointIOOffset BitInputOffset="0" BitOutputOffset="0" FloatInputOffset="0" FloatOutputOffset="0" IntInputOffset="0" IntOutputOffset="0" NumericInputOffset="0" NumericOutputOffset="0" />
      <Properties UseWords="False" InstanceName="factoryio" />
    </SiemensS7PLCSIM>
  </Drivers>
</FactoryIO>
"""

_FIXTURE_DIR = None


def _fixture_scene_path():
    """Write FIXTURE_SCENE once and return its path (works on any machine)."""
    global _FIXTURE_DIR
    if _FIXTURE_DIR is None:
        import tempfile
        _FIXTURE_DIR = tempfile.mkdtemp(prefix="fio-scene-fixture-")
        path = os.path.join(_FIXTURE_DIR, "FixtureScene.factoryio")
        with io.open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(FIXTURE_SCENE)
    return os.path.join(_FIXTURE_DIR, "FixtureScene.factoryio")


def _norm_scene():
    """Prefer the author's SortingLine scene, fall back to the checked-in fixture."""
    p = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..", "27\u5c39\u9171\u6bd5\u8bbe", "FactoryIO_Scenes", "SortingLine.factoryio"))
    if os.path.isfile(p):
        return p
    return _fixture_scene_path()


def _norm_lad(name):
    p = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..", "27\u5c39\u9171\u6bd5\u8bbe", "_work", "tia_lad", name))
    if not os.path.isfile(p):
        raise unittest.SkipTest("LAD export not available: %s" % p)
    return p


def _norm_tags():
    p = os.path.normpath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "..", "27\u5c39\u9171\u6bd5\u8bbe", "plc_tags_sorting.json"))
    if not os.path.isfile(p):
        raise unittest.SkipTest("PLC tag table not available: %s" % p)
    return p


class TestResources(unittest.TestCase):
    def test_list_has_expected_uris(self):
        from factoryio_scene import resources
        uris = {r["uri"] for r in resources.list_resources()}
        for u in (resources.URI_COMPONENT_ALL, resources.URI_COMPONENT_VISION,
                  resources.URI_COMPONENT_PIVOT, resources.URI_CHANNELS_MATRIX,
                  resources.URI_SCENE_META, resources.URI_SCENE_TAGS,
                  resources.URI_SCENE_GEOMETRY):
            self.assertIn(u, uris)

    def test_component_resources_need_no_scene(self):
        from factoryio_scene import resources
        for uri in (resources.URI_COMPONENT_ALL, resources.URI_COMPONENT_VISION,
                    resources.URI_COMPONENT_PIVOT, resources.URI_CHANNELS_MATRIX):
            r = resources.read_resource(uri)
            self.assertEqual(r["uri"], uri)
            self.assertIn("text", r)

    def test_scene_resource_returns_tags(self):
        from factoryio_scene import resources
        r = resources.read_resource(resources.URI_SCENE_TAGS, _norm_scene())
        payload = json.loads(r["text"])
        self.assertGreater(payload["count"], 0)
        self.assertTrue(all("plc" in t for t in payload["tags"]))

    def test_unknown_uri_raises(self):
        from factoryio_scene import resources
        with self.assertRaises(KeyError):
            resources.read_resource("factoryio://nope", _norm_scene())

    def test_missing_scene_raises(self):
        from factoryio_scene import resources
        with self.assertRaises(FileNotFoundError):
            resources.read_resource(resources.URI_SCENE_META, "/nonexistent/x.factoryio")


class TestSessionAudit(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.audit = os.path.join(self._tmp.name, "audit.jsonl")

    def tearDown(self):
        self._tmp.cleanup()

    def test_chain_verifies(self):
        from factoryio_scene import session
        s = session.start_session(_norm_scene(), note="t", path=self.audit)
        session.record_step(s["session"], "lad-import", {"ok": True}, path=self.audit)
        session.finish_session(s["session"], _norm_scene(), "pass", path=self.audit)
        v = session.verify(self.audit)
        self.assertTrue(v["ok"])
        self.assertEqual(v["entries"], 3)
        self.assertEqual(v["sessions"], 1)

    def test_tamper_is_detected(self):
        from factoryio_scene import session
        s = session.start_session(_norm_scene(), note="t", path=self.audit)
        session.record_step(s["session"], "download", path=self.audit)
        with io.open(self.audit, encoding="utf-8") as f:
            lines = f.readlines()
        tampered = json.loads(lines[1])
        tampered["result"] = {"ok": True}
        lines[1] = json.dumps(tampered, ensure_ascii=False) + "\n"
        with io.open(self.audit, "w", encoding="utf-8", newline="") as f:
            f.writelines(lines)
        v = session.verify(self.audit)
        self.assertFalse(v["ok"])
        self.assertEqual(v["problems"][0]["code"], "HASH_MISMATCH")

    def test_scene_change_detected(self):
        from factoryio_scene import session
        s = session.start_session(_norm_scene(), path=self.audit)
        # emulate a scene edit by re-recording with a different hash
        rows = session.read_entries(self.audit)
        rows[0]["scene_sha256"] = "deadbeef"
        with io.open(self.audit, "w", encoding="utf-8", newline="") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        v = session.verify(self.audit)
        self.assertFalse(v["ok"])  # chain is now broken, which is the point

    def test_recent(self):
        from factoryio_scene import session
        s = session.start_session(_norm_scene(), path=self.audit)
        session.record_step(s["session"], "regression", path=self.audit)
        self.assertEqual(len(session.recent(self.audit, limit=1)), 1)

    def test_empty_file_verifies(self):
        from factoryio_scene import session
        v = session.verify(self.audit)
        self.assertTrue(v["ok"])
        self.assertEqual(v["entries"], 0)


if __name__ == "__main__":
    unittest.main()
