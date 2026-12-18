"""
The expected structure of every configuration artifact COT generates, as data.

This is docs/COT_artifact_structure.md in executable form: keep the two in step. It describes what
COT writes, not what the module reads; the upstream checks are separate tests.

``problems(value, spec)`` returns what is wrong with a loaded document, as readable lines; empty when
it matches. Unknown keys are a problem too, so a key added to a generator but not to this file is
noticed.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class Obj:
    required: Dict[str, Any]
    optional: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ListOf:
    item: Any
    length: int | None = None


@dataclass(frozen=True)
class Choice:
    values: Tuple[Any, ...]


def problems(value: Any, spec: Any, path: str = "") -> List[str]:
    where = path or "<root>"
    if isinstance(spec, Obj):
        if not isinstance(value, dict):
            return [f"{where}: expected an object, got {type(value).__name__}"]
        prefix = f"{path}." if path else ""
        found = [f"{prefix}{k}: missing" for k in spec.required if k not in value]
        known = {**spec.required, **spec.optional}
        for key, item in value.items():
            child = f"{path}.{key}" if path else key
            if key not in known:
                found.append(f"{child}: not in the expected structure")
            else:
                found += problems(item, known[key], child)
        return found
    if isinstance(spec, ListOf):
        if not isinstance(value, list):
            return [f"{where}: expected a list, got {type(value).__name__}"]
        if spec.length is not None and len(value) != spec.length:
            return [f"{where}: expected {spec.length} items, got {len(value)}"]
        return [p for i, item in enumerate(value) for p in problems(item, spec.item, f"{where}[{i}]")]
    if isinstance(spec, Choice):
        # 1 == True == 1.0 in Python, so the type has to match as well as the value
        matches = any(type(value) is type(choice) and value == choice for choice in spec.values)
        return [] if matches else [f"{where}: {value!r} is not one of {list(spec.values)}"]
    if spec is bool:
        ok = isinstance(value, bool)
    elif spec is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif spec is float:
        ok = isinstance(value, float)
    else:
        ok = isinstance(value, spec)
    return [] if ok else [f"{where}: expected {spec.__name__}, got {type(value).__name__} ({value!r})"]


def _ros(root: str, required: Dict[str, Any], optional: Dict[str, Any] | None = None) -> Obj:
    return Obj({root: Obj({"ros__parameters": Obj(required, optional or {})})})


# ── result.json ──────────────────────────────────────────────────────────────

ENVELOPE = Obj(
    required={
        "module_id": str,
        "success": bool,
        "outputs": dict,
        "error": (type(None)),
        "computed_at": str,
    },
    optional={
        "artifacts": dict,
        "deploy_blockers": ListOf(str),
        "notes": ListOf(str),
    },
)

# outputs hold scalars only (modules/README.md); this one list is the known exception.
OUTPUTS_LIST_EXCEPTIONS = {"vision_classifier": {"selected_classes"}}

# ── Grabber ──────────────────────────────────────────────────────────────────
# The Grabber reads command-line flags only, so its one artifact is the launch arguments.

_LAUNCH_BOOLEAN = {
    "--camera", "--distance", "--accelerometer", "--force", "--stream", "--forever",
    "--rlight", "--dlight", "--tlight", "--trigger", "--ethernet", "--exposure-locked",
}
_LAUNCH_VALUES = {
    "--size": (int, int), "--fps": (float,), "--exposure": (int,), "--gain": (float,),
    "--blacklevel": (float,), "--atiip": (str,), "--atiport": (int,), "--arduino": (str,),
    "--teensy": (str,), "--camerastream": (str,), "--tactilestream": (str,), "--duration": (int,),
    "--controller-ip": (str,), "--skip": (str,),
}
_LIGHTING = ("--rlight", "--dlight", "--tlight", "--trigger")
MAX_EXPOSURE_US = 750


def launch_args_problems(text: str) -> List[str]:
    """Check the one-line launch_args.txt against the structure in docs/COT_artifact_structure.md."""
    if not text.endswith("\n") or text.count("\n") != 1:
        return ["expected exactly one line, ending in a newline"]
    try:
        tokens = shlex.split(text)
    except ValueError as error:
        return [f"not a valid shell line: {error}"]
    if not tokens or tokens[0] != "magician_grabber":
        return ["the line must start with magician_grabber"]
    found: List[str] = []
    flags: List[str] = []
    values: dict = {}
    i = 1
    while i < len(tokens):
        flag = tokens[i]
        i += 1
        if flag in _LAUNCH_BOOLEAN:
            flags.append(flag)
        elif flag in _LAUNCH_VALUES:
            flags.append(flag)
            for kind in _LAUNCH_VALUES[flag]:
                if i >= len(tokens) or tokens[i].startswith("--"):
                    found.append(f"{flag}: value missing")
                    break
                raw = tokens[i]
                i += 1
                values[flag] = raw
                try:
                    number = kind(raw)
                except ValueError:
                    found.append(f"{flag}: {raw!r} is not a {kind.__name__}")
                    continue
                if flag == "--exposure" and number > MAX_EXPOSURE_US:
                    found.append(f"--exposure: {number} is above {MAX_EXPOSURE_US}")
        else:
            found.append(f"{flag}: not an expected flag")
    if len([f for f in flags if f in _LIGHTING]) > 1:
        found.append("more than one lighting flag")
    if "--forever" in flags and "--duration" in flags:
        found.append("--forever and --duration together")
    if "--ethernet" in flags and "--controller-ip" in flags:
        found.append("--ethernet and --controller-ip together")
    if "--exposure-locked" in flags and not {"--ethernet", "--controller-ip"} & set(flags):
        found.append("--exposure-locked without --ethernet or --controller-ip")
    if "--skip" in values and not re.fullmatch(r"[1-6](,[1-6])*", values["--skip"]):
        found.append(f"--skip: {values['--skip']!r} is not a comma-separated list of lights 1 to 6")
    elif "--skip" in values and len(set(values["--skip"].split(","))) == 6:
        found.append("--skip: all six lights are skipped")
    if len(flags) != len(set(flags)):
        found.append("a flag occurs more than once")
    return found


# ── Vision Classifier ────────────────────────────────────────────────────────

VISION_TRAINING = Obj(
    required={
        "name": str, "model": str, "loss": str, "accelerator": str, "dataset": str,
        "hparams": Obj({
            "tile_size": int, "batch_size": int, "training_epochs": int, "seed": int,
            "base_channels": int, "final_dense_layer": int, "dropout_rate": float,
            "gradient_clip_value": float, "AoLP": bool, "DoLP": bool, "unpolarized": bool,
        }),
        "optimizer": Obj({"type": Choice(("AdamW",)), "learning_rate": float}),
        "dataloader": Obj({
            "validation_split": float, "num_workers": int, "balanced_sampling": bool,
            "cacheAllDataToRAM": bool,
        }),
        "penalize_false_clean": float, "class_weight": bool, "devices": int,
        "selected_classes": list,
        "wandb": Obj({"use_wandb": bool, "project": str, "name": str}),
    },
    optional={"validation_dataset": str},
)

VISION_LIVE = Obj({
    "target_fps": float, "threshold": float, "laser_idw_power": float, "step_size": int,
    "majority_voting": bool, "two_stage_enabled": bool, "use_lasers": bool,
    "model_path": str, "stream_name": str,
    "laser_topics": ListOf(str, 3),
    "laser_xy_pixels": ListOf(ListOf(float, 2), 3),
})

# ── Localiser ────────────────────────────────────────────────────────────────

LOCALISER_PARAMS = _ros(
    "localisation",
    {
        "setup": str, "database_file": str, "mesh_path": str, "robot_base_link": str,
        "robot_ee_link": str, "mesh_link": str, "mode": Choice(("static", "dynamic")),
    },
    {"slider_topic": str, "slider_bias": float, "publish_rate_hz": float},
)
LOCALISER_DYNAMIC_KEYS = {"slider_topic", "slider_bias", "publish_rate_hz"}

# ── Motion Planner ───────────────────────────────────────────────────────────

MOTION_PLANNER_PARAMS = _ros(
    "motion_planner",
    {
        "base_link": str, "ee_link": str, "ft_link": str, "mini58_topic": str, "nano17_topic": str,
        "integration_dt": float, "proportional_gain": float, "integral_gain": float,
        "integral_bound": float, "integral_velocity_bound": float,
        "impedance_sensor": Choice(("force_estimate", "mini58", "nano17")),
        "debug_prints": bool, "debug_lib": bool,
    },
)

# ── Ergodic Control ──────────────────────────────────────────────────────────

ERGODIC_TRAJECTORY = Obj({
    "mesh_path": str, "mesh_available": str,
    "trajectory_density": Choice(("sparse", "normal", "dense")), "stream_name": str,
    "sensor_offset_m": float, "time_budget_seconds": float, "camera_framerate_hz": float,
    "estimated_trajectory_points": int, "pdf_grid_resolution": int,
    "use_historical_data": bool, "use_welding_priors": bool,
})

ERGODIC_KALMAN = Obj({
    "process_noise_sigma_sq": float, "measurement_noise_sigma_sq": float,
    "initial_state_variance": float, "update_frequency_hz": float, "filter_type": str,
    "state_dimension": int, "measurement_dimension": int,
})

# ── IIT grinding runtime (written by Deploy) ─────────────────────────────────

_PRIMITIVE_CLASSES = ("positive_dent", "negative_dent")

RUNTIME_PARAMS = _ros(
    "iit_grinding_runtime_placeholder",
    {
        "primitive_classes": str, "orientation_mode": str, "rbf_basis_count": int, "phase_samples": int,
        **{k: float for k in (
            "reach_duration_s", "touch_dwell_s", "touch_approach_distance_m", "unload_tail_window_s",
            "unload_extra_duration_s", "unload_retract_rate_m_s", "go_away_distance_m",
            "go_away_duration_s", "control_rate_hz",
            "force_reference_scale", "admittance_gain", "force_rate_ff_scale",
            "max_reference_force_rate", "force_deadband_n", "contact_threshold_n",
            "max_normal_displacement_m", "max_normal_velocity_m_s", "contact_entry_velocity_m_s",
            "max_contact_force_n", "touch_force_n", "force_sync_timeout_s", "force_sync_tolerance_n",
            "unload_threshold_n",
        )},
        "unload_mode": str, "force_sync_enabled": bool,
    },
    {
        **{f"primitive_{c}_{f}": str for c in _PRIMITIVE_CLASSES for f in ("pose_path", "wrench_path")},
        **{f"primitive_{c}_duration_s": float for c in _PRIMITIVE_CLASSES},
        **{f"tool_defect_offset_{a}_m": float for a in "xyz"},
        "measured_wrench_topic": str,
    },
)

# ── Modules without a file: the outputs in result.json ───────────────────────

ORIENTEERING_OUTPUTS = Obj({
    "op_variant": Choice(("OP", "OPVP", "OPTW", "TSP", "TOP", "OPTW_TOP")),
    "num_agents": int, "time_budget_seconds": float,
    "custom_profit_enabled": Choice((0, 1)), "material_list": str, "defect_types": str,
})

TACTILE_OUTPUTS = Obj({
    "materials": str, "defect_types": str, "object_size": str,
    "retrain_required": Choice((0, 1)), "model_path": str,
})
