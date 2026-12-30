"""MCP resources: expose component knowledge and scene metadata read-only.

MCP *resources* differ from *tools*: a client can subscribe, list and read
them without issuing an action.  That makes them the right place for
information an agent needs repeatedly:

* the Factory I/O component knowledge base (VisionSensor modes, All Digital
  bit codes, PivotArmSorter semantics, gotchas)
* the I/O driver capability matrix (which channels reach the PLC on this
  machine and which do not)
* metadata about the current scene (hash, emitters, tag list, geometry)

Everything here is strictly read-only; ``resources/read`` never mutates a
scene.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from . import channels as channels_mod
from . import geometry as geometry_mod
from . import scene as scene_mod
from . import values as values_mod
from . import vision as vision_mod

URI_COMPONENT_VISION = "factoryio://component/vision"
URI_COMPONENT_PIVOT = "factoryio://component/pivot-arm"
URI_COMPONENT_ALL = "factoryio://component/all"
URI_CHANNELS_MATRIX = "factoryio://channels/capability-matrix"
URI_SCENE_META = "factoryio://scene/metadata"
URI_SCENE_TAGS = "factoryio://scene/tags"
URI_SCENE_GEOMETRY = "factoryio://scene/geometry"

_URIS = [
    URI_COMPONENT_VISION,
    URI_COMPONENT_PIVOT,
    URI_COMPONENT_ALL,
    URI_CHANNELS_MATRIX,
    URI_SCENE_META,
    URI_SCENE_TAGS,
    URI_SCENE_GEOMETRY,
]


def _resolve(path: Optional[str], default_driver: str) -> str:
    if path:
        return os.path.abspath(path)
    from .mcp_server import DEFAULT_SCENE  # noqa: WPS433 (late import avoids cycle)
    return os.path.abspath(DEFAULT_SCENE)


def _text(uri: str, payload) -> dict:
    return {
        "uri": uri,
        "mimeType": "application/json",
        "text": json.dumps(payload, ensure_ascii=False, indent=2),
    }


def list_resources(default_driver: str = "SiemensS7PLCSIM") -> List[dict]:
    """Return the resource descriptors advertised to the client."""
    return [
        {
            "uri": URI_COMPONENT_ALL,
            "name": "Factory I/O component knowledge base",
            "title": "组件知识库（VisionSensor 模式/位编码、PivotArmSorter 语义、gotcha）",
            "description": ("Version-bound constants for Factory I/O 2.5.10: VisionSensor "
                            "operating modes, All Digital bit codes, PivotArmSorter turn "
                            "semantics and the four gotchas behind real commissioning bugs."),
            "mimeType": "application/json",
        },
        {
            "uri": URI_COMPONENT_VISION,
            "name": "VisionSensor knowledge",
            "title": "视觉传感器知识（模式号 / 位编码）",
            "description": "VisionSensor modes, All Numerical codes, All Digital bit encoding.",
            "mimeType": "application/json",
        },
        {
            "uri": URI_COMPONENT_PIVOT,
            "name": "PivotArmSorter knowledge",
            "title": "摆臂分拣语义（Turn 是电平 / Reverse 是皮带）",
            "description": "PivotArmSorter turn limits, level semantics, belt direction.",
            "mimeType": "application/json",
        },
        {
            "uri": URI_CHANNELS_MATRIX,
            "name": "Driver channel capability matrix",
            "title": "驱动通道能力矩阵（本机实测）",
            "description": ("Which analogue/numeric input channels are known to reach the PLC "
                            "on this machine, per driver element name."),
            "mimeType": "application/json",
        },
        {
            "uri": URI_SCENE_META,
            "name": "Scene metadata",
            "title": "场景元数据（路径 / 哈希 / 供料间隔 / 强制点）",
            "description": "Path, SHA-256, size, emitter intervals and forced tags of the current scene.",
            "mimeType": "application/json",
        },
        {
            "uri": URI_SCENE_TAGS,
            "name": "Scene tag list",
            "title": "场景点位表（方向 / 地址 / PLC 地址 / 是否绑定）",
            "description": "Every binary tag with direction, address, PLC address and binding.",
            "mimeType": "application/json",
        },
        {
            "uri": URI_SCENE_GEOMETRY,
            "name": "Scene geometry",
            "title": "场景物料流几何（链路 / 距离 / 建议定时器）",
            "description": "Material-flow chain, distances, travel times and suggested timer values.",
            "mimeType": "application/json",
        },
    ]


def read_resource(uri: str, path: Optional[str] = None,
                  default_driver: str = "SiemensS7PLCSIM") -> dict:
    """Read one resource.  Raises ``KeyError`` for an unknown URI."""
    if uri not in _URIS:
        raise KeyError(uri)

    p = _resolve(path, default_driver)

    if uri == URI_COMPONENT_ALL:
        return _text(uri, vision_mod.describe_all())
    if uri == URI_COMPONENT_VISION:
        return _text(uri, vision_mod.describe_vision())
    if uri == URI_COMPONENT_PIVOT:
        return _text(uri, vision_mod.describe_pivot_arm())
    if uri == URI_CHANNELS_MATRIX:
        return _text(uri, {
            "verified_factoryio_version": vision_mod.VERIFIED_VERSION,
            "analogue_input_broken": {
                k: {"evidence": v, "recommendation": "改用 Bool 通道（All Digital / 到位传感器）"}
                for k, v in channels_mod.ANALOGUE_INPUT_BROKEN.items()
            },
            "note": "only lists problems measured on this machine; absence is not proof of support",
        })

    # scene-bound resources need an existing file
    if not os.path.isfile(p):
        raise FileNotFoundError(p)
    text = scene_mod.read_text(p)

    if uri == URI_SCENE_META:
        return _text(uri, {
            "path": p,
            "sha256": scene_mod.sha256(p),
            "size": os.path.getsize(p),
            "emitters": scene_mod.emitter_intervals(text),
            "forced_tags": scene_mod.forced_tags(text),
            "tag_count": len(scene_mod.parse_tag_list(text)),
            "current_driver": scene_mod.split_drivers(text)[0][0] if scene_mod.split_drivers(text) else None,
        })
    if uri == URI_SCENE_TAGS:
        bound = set()
        for name, body in scene_mod.split_drivers(text):
            if name != default_driver:
                continue
            import re
            for m in re.finditer(r'<Bit(?:Output|Input)\d+ PointIOKey="([^"]+)"', body):
                bound.add(m.group(1))
        tags = scene_mod.parse_tag_list(text)
        return _text(uri, {
            "path": p,
            "count": len(tags),
            "tags": [
                {"kind": k.lower(), "address": a, "name": n,
                 "plc": values_mod.plc_addr(k.lower(), a), "bound": key in bound}
                for (k, a, n, key) in tags
            ],
        })
    if uri == URI_SCENE_GEOMETRY:
        return _text(uri, geometry_mod.analyze_geometry(text))
    raise KeyError(uri)
