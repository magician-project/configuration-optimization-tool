"""
Readers for the upstream repositories that sit next to COT in the ``magician`` folder.

They only read files; nothing is imported or run from upstream. A test that needs an upstream
repository skips when it is not checked out there. The commits these were last checked against are
in docs/COT_integration_map.md ("Upstream baseline").
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Set

COT_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_ROOT = COT_ROOT.parent

GRABBER_COMMON_H = UPSTREAM_ROOT / "magician_grabber" / "src" / "common.h"
GRABBER_ROS_NODE = UPSTREAM_ROOT / "magician_grabber" / "src" / "ros_magician_grabber.cpp"
VISION_PRESET = UPSTREAM_ROOT / "magician_vision_classifier" / "recommended_configuration.json"
VISION_NODE = UPSTREAM_ROOT / "magician_vision_classifier" / "mvc" / "inference" / "live_torch_ros.py"

_FLAG_IN_PARSER = re.compile(r'strcmp\(\s*argv\[\w+\]\s*,\s*"(-[^"]+)"\s*\)')
_FLAG_IN_COT = re.compile(r"""["'](-{1,2}[A-Za-z0-9_][A-Za-z0-9_-]*)["']""")
_EXPOSURE_CAP = re.compile(r"#define\s+MAXIMUM_ALLOWED_EXPOSURE_IN_MICROSECONDS\s+(\d+)")
_DECLARED_PARAMETER = re.compile(r'declare_parameter(?:<[^>]*>)?\(\s*["\']([^"\']+)["\']')
_SRV_IMPORT = re.compile(r"^\s*from\s+(\w+)\.srv\s+import\s+(\w+)", re.MULTILINE)
_CREATE_SERVICE = re.compile(r'^\s*self\.create_service\(\s*(\w+)\s*,\s*"([^"]+)"', re.MULTILINE)


def declared_ros_parameters(source_dir: Path, *patterns: str) -> Set[str]:
    """Names the sources in ``source_dir`` declare as ROS 2 parameters (C++ sources unless ``patterns`` say otherwise)."""
    names: Set[str] = set()
    for pattern in patterns or ("*.cpp", "*.h"):
        for path in source_dir.glob(pattern):
            names |= set(_DECLARED_PARAMETER.findall(path.read_text(encoding="utf-8", errors="replace")))
    return names


def vision_services(node: Path = VISION_NODE) -> Dict[str, str]:
    """Service name to ``package/srv/Type`` for every service the classifier node creates."""
    text = node.read_text(encoding="utf-8", errors="replace")
    package_of = {name: package for package, name in _SRV_IMPORT.findall(text)}
    return {
        service: f"{package_of[type_name]}/srv/{type_name}"
        for type_name, service in _CREATE_SERVICE.findall(text)
        if type_name in package_of
    }



def grabber_parser_flags(common_h: Path = GRABBER_COMMON_H, ros_node: Path = GRABBER_ROS_NODE) -> Set[str]:
    """Every flag ``parse_arguments`` in common.h compares an argument with, plus the flags the ROS node reads itself."""
    text = common_h.read_text(encoding="utf-8", errors="replace")
    flags = set(_FLAG_IN_PARSER.findall(text[text.index("parse_arguments("):]))
    if ros_node.is_file():
        flags |= set(_FLAG_IN_PARSER.findall(ros_node.read_text(encoding="utf-8", errors="replace")))
    return flags


def grabber_exposure_cap_us(common_h: Path = GRABBER_COMMON_H) -> int:
    """The exposure the node allows without --I_know_what_I_am_doing."""
    return int(_EXPOSURE_CAP.search(common_h.read_text(encoding="utf-8", errors="replace")).group(1))


def flags_in_source(source: str) -> Set[str]:
    """Every quoted command-line flag (long or short, hyphens and digits included) in Python source."""
    return set(_FLAG_IN_COT.findall(source))


def cot_grabber_flags() -> Set[str]:
    """Every flag COT's launch-args generator can write, read from its source."""
    return flags_in_source((COT_ROOT / "modules" / "grabber" / "generate_config.py").read_text(encoding="utf-8"))


def key_paths(value: Any, prefix: str = "") -> Set[str]:
    """Dotted paths of every key in a JSON document; a list of objects adds ``[]`` to the path."""
    found: Set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else key
            found.add(path)
            found |= key_paths(item, path)
    elif isinstance(value, list):
        for item in value:
            found |= key_paths(item, f"{prefix}[]")
    return found


def vision_preset(path: Path = VISION_PRESET) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def vision_preset_key_paths(preset: Dict[str, Any]) -> Set[str]:
    """Key paths a preset entry may use: the union over all entries of ``configurations``.

    ``measured`` holds numbers read from a threshold-curve file, so only the key itself counts.
    """
    paths: Set[str] = set()
    for entry in preset["configurations"]:
        paths |= key_paths({k: v for k, v in entry.items() if k != "measured"})
        if "measured" in entry:
            paths.add("measured")
    return paths
