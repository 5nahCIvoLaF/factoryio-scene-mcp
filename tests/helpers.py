"""Shared helpers for the test-suite."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
EXAMPLES = os.path.join(ROOT, "examples")
EXAMPLE_SCENE = os.path.join(EXAMPLES, "ProductionLine_Full.factoryio")

if SRC not in sys.path:
    sys.path.insert(0, SRC)

TARGET_DRIVER = "SiemensS7PLCSIM"


def scene_copy(mutate=None) -> str:
    """Copy the example scene into a temp dir and optionally mutate its text."""
    tmp = tempfile.mkdtemp(prefix="fio-scene-")
    target = os.path.join(tmp, "scene.factoryio")
    shutil.copy2(EXAMPLE_SCENE, target)
    if mutate:
        with open(target, "rb") as f:
            text = f.read().decode("utf-8-sig")
        new_text = mutate(text)
        with open(target, "wb") as f:
            f.write(b"\xef\xbb\xbf" + new_text.encode("utf-8"))
    return target


def _driver_span(text: str, name: str = TARGET_DRIVER):
    start = text.find("<%s>" % name)
    if start < 0:
        raise AssertionError("driver %s not found in example scene" % name)
    end = text.find("</%s>" % name, start)
    return start, end


def _mutate_driver(text: str, fn, name: str = TARGET_DRIVER) -> str:
    start, end = _driver_span(text, name)
    return text[:start] + fn(text[start:end]) + text[end:]


def with_forced_tag(text: str) -> str:
    """Force the ``Lids emitter`` output (PLC loses control of it)."""
    import re
    pattern = re.compile(r'(<BinaryOutput Name="Lids emitter"[^>]*?)UseForcedValue="False"')
    new_text, n = pattern.subn(r'\1UseForcedValue="True"', text, count=1)
    if n == 0:
        raise AssertionError("Lids emitter not found or already forced")
    return new_text


def with_binding_mismatch(text: str) -> str:
    """Swap two output bindings inside the target driver only."""
    import re

    def swap(body: str) -> str:
        pairs = re.findall(r'<BitOutput(\d+) PointIOKey="([^"]+)"', body)
        if len(pairs) < 2:
            raise AssertionError("expected at least two BitOutput bindings")
        (i1, k1), (i2, k2) = pairs[0], pairs[1]
        body = body.replace('<BitOutput%s PointIOKey="%s"' % (i1, k1),
                            '<BitOutput%s PointIOKey="__TMP__"' % i1)
        body = body.replace('<BitOutput%s PointIOKey="%s"' % (i2, k2),
                            '<BitOutput%s PointIOKey="%s"' % (i2, k1))
        return body.replace('<BitOutput%s PointIOKey="__TMP__"' % i1,
                            '<BitOutput%s PointIOKey="%s"' % (i1, k2))

    return _mutate_driver(text, swap)


def with_small_output_count(text: str) -> str:
    """Shrink the target driver's ``BitOutputCount`` so high addresses are dropped."""
    import re
    return _mutate_driver(
        text,
        lambda body: re.sub(r'BitOutputCount="\d+"', 'BitOutputCount="4"', body, count=1),
    )


def plc_tags_from_scene(path: str) -> list:
    """Build a PLC tag list that matches *path* exactly (name / kind / address)."""
    from factoryio_scene import scene

    text = scene.read_text(path)
    return [
        {"name": name, "kind": kind.lower(), "address": addr}
        for kind, addr, name, _key in scene.parse_tag_list(text)
    ]


def write_tags(tags: list, suffix: str = ".json") -> str:
    """Write *tags* as a PLC tag file (JSON by default, CSV with ``.csv``)."""
    import json

    fd, path = tempfile.mkstemp(prefix="plc-tags-", suffix=suffix)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        if suffix == ".csv":
            f.write("name,kind,address\n")
            for tag in tags:
                f.write("%s,%s,%s\n" % (tag["name"], tag["kind"], tag["address"]))
        else:
            json.dump({"tags": tags}, f, ensure_ascii=False)
    return path
