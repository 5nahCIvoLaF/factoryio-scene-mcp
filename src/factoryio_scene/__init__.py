"""factoryio-scene-mcp — validate and safely patch Factory I/O scene files.

Zero dependencies.  The package can be used

* as a library (``from factoryio_scene import validate_scene``),
* as a CLI (``factoryio-scene validate scene.factoryio``), or
* as an MCP server (``factoryio-scene mcp``).
"""

from .crosscheck import (
    crosscheck_scene,
    crosscheck_tags,
    load_plc_tags,
    parse_address,
)
from .diff import diff_scenes
from .faults import clear_fault, release_force, set_fault, set_force
from .history import load as load_history
from .junit import write_report as write_junit_report
from .patch import apply_actions
from .pipeline import load_plan, run_pipeline
from .scene import emitter_intervals, forced_tags, parse_tags, sha256
from .validate import DEFAULT_DRIVER, collect_issues, render, to_sarif
from .values import check_forced, check_rules, fetch_summary, fetch_tags, plc_addr

__version__ = "0.5.0"
__all__ = [
    "apply_actions",
    "crosscheck_scene",
    "crosscheck_tags",
    "diff_scenes",
    "set_fault",
    "clear_fault",
    "set_force",
    "release_force",
    "write_junit_report",
    "load_history",
    "load_plan",
    "load_plc_tags",
    "parse_address",
    "run_pipeline",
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
