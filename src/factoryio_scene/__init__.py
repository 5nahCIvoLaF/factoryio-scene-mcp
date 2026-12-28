"""factoryio-scene-mcp — validate and safely patch Factory I/O scene files.

Zero dependencies.  The package can be used

* as a library (``from factoryio_scene import validate_scene``),
* as a CLI (``factoryio-scene validate scene.factoryio``), or
* as an MCP server (``factoryio-scene mcp``).
"""

from .diff import diff_scenes
from .history import load as load_history
from .patch import apply_actions
from .scene import emitter_intervals, forced_tags, parse_tags, sha256
from .validate import DEFAULT_DRIVER, collect_issues, render, to_sarif
from .values import check_forced, check_rules, fetch_summary, fetch_tags, plc_addr

__version__ = "0.3.0"
__all__ = [
    "apply_actions",
    "diff_scenes",
    "load_history",
    "to_sarif",
    "collect_issues",
    "render",
    "parse_tags",
    "emitter_intervals",
    "forced_tags",
    "sha256",
    "fetch_tags",
    "fetch_summary",
    "check_forced",
    "check_rules",
    "plc_addr",
    "DEFAULT_DRIVER",
    "__version__",
]
