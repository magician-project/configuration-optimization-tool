"""
Smoke tests for the configuration artifacts every module's compute step generates.

Each scenario runs the module's real entry point (``python -m modules.<id>.compute``) on a minimal
use case, then checks the result envelope, that every listed artifact exists, parses as YAML, JSON or
plain text, and has the structure of docs/COT_artifact_structure.md (tests/artifact_spec.py).

That the *module* reads these files is not tested here (see the module review tickets).
"""

import json
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
import yaml

import artifact_spec as spec
from app.engine.result_freshness import answers_fingerprint
from app.engine.runtime_deploy import ARTIFACT_FILENAME, RUNTIME_MODULES, RUNTIME_NODE, deploy_runtime
from app.models.use_case import ComputeResult
from modules.grabber.compute import notes as grabber_notes
from modules.grabber.compute import run as grabber_run
from modules.grabber.generate_config import generate_launch_args
from test_runtime_deploy import _use_case as runtime_use_case

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Scenario:
    module: str
    name: str
    answers: dict


GRABBER_FULL_ANSWERS = {
    "q1_robot_arms": "multiple", "q1_num_arms": 2, "q2_camera_type": "standard",
    "q2_camera_resolution": {"width": 1280, "height": 720}, "q2_camera_framerate": 25,
    "q_grab_exposure": 700, "q_grab_gain": 1.5, "q_grab_blacklevel": 0,
    "q2_stream_shm": "yes", "q2_stream_shm_name": "cam1",
    "q3_additional_sensors": ["tactile", "distance"],
    "q_grab_arduino_path": "/dev/ttyACM0", "q_grab_teensy_path": "/dev/ttyACM1",
    "q_grab_force_sensor_ip": "192.168.1.1", "q_grab_force_sensor_port": 49152,
    "q_grab_lighting_mode": "rlight", "q_grab_run_duration": 30,
    "q_grab_controller_connection": "ethernet", "q_grab_controller_address": "192.168.137.65:23",
    "q_grab_exposure_locked": "yes", "q_grab_skip_lights": ["5"],
}

SCENARIOS = [
    Scenario("grabber", "defaults", {}),
    Scenario("grabber", "fully-configured", GRABBER_FULL_ANSWERS),
    Scenario("grabber", "exposure-above-limit", {"q_grab_exposure": 80000}),
    Scenario("grabber", "stream-off", {"q2_stream_shm": "no"}),
    Scenario("grabber", "quoted-values", {"q_grab_teensy_path": "/dev/tty port", "q2_stream_shm_name": "my stream;id"}),
    Scenario("vision_classifier", "defaults", {}),
    Scenario("vision_classifier", "retrain", {"q_clf_dataset_dir": "/data/set", "q5_materials": ["steel"]}),
    Scenario("localiser", "static", {}),
    Scenario("localiser", "dynamic", {"q_local_motion_mode": "dynamic", "q_local_setup": "cell1"}),
    Scenario("motion_planning", "defaults", {}),
    Scenario("ergodic_control", "defaults", {}),
    Scenario("ergodic_control", "defect-classes", {"q8_defects": ["positive_dent", "other"], "q8_other_defect": "scratch"}),
    Scenario("orienteering_solver", "defaults", {}),
    Scenario("orienteering_solver", "multi-arm-tight-time", {
        "q1_robot_arms": "multiple", "q1_num_arms": 3, "q9_time": "tight", "q9_time_value": 2,
        "q9_time_unit": "minutes", "q8_defects": ["positive_dent"], "q5_materials": ["steel"],
    }),
    Scenario("tactile_sensor", "defaults", {}),
    Scenario("tactile_sensor", "materials-and-defects", {"q5_materials": ["steel"], "q8_defects": ["positive_dent"]}),
    Scenario("dmp", "defaults", {}),
    Scenario("cartesian_controller", "defaults", {}),
    Scenario("impedance_controller", "defaults", {}),
]

# artifact key -> (file name, kind, structure)
ARTIFACTS = {
    "grabber": {
        "launch_args": ("launch_args.txt", "text", None),
    },
    "vision_classifier": {
        "training_config": ("training_config.json", "json", spec.VISION_TRAINING),
        "live_config": ("live_config.json", "json", spec.VISION_LIVE),
    },
    "localiser": {"params_yaml": ("localiser_params.yaml", "yaml", spec.LOCALISER_PARAMS)},
    "motion_planning": {"params_yaml": ("motion_planner_params.yaml", "yaml", spec.MOTION_PLANNER_PARAMS)},
    "ergodic_control": {
        "trajectory_config": ("trajectory_config.json", "json", spec.ERGODIC_TRAJECTORY),
        "kalman_config": ("kalman_config.json", "json", spec.ERGODIC_KALMAN),
    },
}

OUTPUTS_ONLY = {
    "orienteering_solver": spec.ORIENTEERING_OUTPUTS,
    "tactile_sensor": spec.TACTILE_OUTPUTS,
}


@dataclass(frozen=True)
class Run:
    scenario: Scenario
    out_dir: Path
    result: dict


def _run_compute(module: str, use_case: dict, work: Path):
    """Run ``python -m modules.<module>.compute`` on a use case file the way the GUI does.

    Returns (output dir, result.json). ``use_case`` is written as it is, so each entry point does its
    own loading of ``answers``, ``module_answers`` and shared answers.
    """
    use_case_path = work / "use_case.json"
    work.mkdir(parents=True, exist_ok=True)
    use_case_path.write_text(json.dumps(use_case), encoding="utf-8")
    out_dir = work / "out"
    proc = subprocess.run(
        [sys.executable, "-m", f"modules.{module}.compute", str(use_case_path), str(out_dir)],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return out_dir, json.loads((out_dir / "result.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module", params=SCENARIOS, ids=lambda s: f"{s.module}-{s.name}")
def run(request, tmp_path_factory) -> Run:
    scenario = request.param
    work = tmp_path_factory.mktemp(f"{scenario.module}_{scenario.name}")
    use_case = {"name": "smoke", "answers": scenario.answers, "module_answers": {}}
    out_dir, result = _run_compute(scenario.module, use_case, work)
    return Run(scenario, out_dir, result)


def _load(path: Path, kind: str):
    text = path.read_text(encoding="utf-8")
    if kind == "yaml":
        return yaml.safe_load(text)
    if kind == "json":
        return json.loads(text)
    return text


def test_the_result_envelope_has_the_expected_shape(run):
    result = run.result

    assert spec.problems(result, spec.ENVELOPE) == []
    assert result["module_id"] == run.scenario.module
    assert result["success"] is True
    datetime.fromisoformat(result["computed_at"])


def test_outputs_hold_scalar_values_only(run):
    allowed_lists = spec.OUTPUTS_LIST_EXCEPTIONS.get(run.scenario.module, set())

    nested = {
        k: v for k, v in run.result["outputs"].items()
        if isinstance(v, (dict, list)) and k not in allowed_lists
    }

    assert nested == {}


def test_every_artifact_exists_and_has_the_expected_structure(run):
    expected = ARTIFACTS.get(run.scenario.module)
    if expected is None:
        pytest.skip("this module writes no file")

    artifacts = run.result["artifacts"]
    assert set(artifacts) == set(expected)
    for key, (filename, kind, structure) in expected.items():
        path = Path(artifacts[key])
        assert path.name == filename
        assert path.parent == run.out_dir
        assert path.is_file()
        document = _load(path, kind)
        found = spec.launch_args_problems(document) if kind == "text" else spec.problems(document, structure)
        assert found == [], f"{filename}: {found}"


def test_a_module_without_a_file_has_the_expected_outputs(run):
    structure = OUTPUTS_ONLY.get(run.scenario.module)
    if structure is None:
        pytest.skip("this module writes a file or feeds the shared runtime params.yaml")

    assert not run.result.get("artifacts")
    assert spec.problems(run.result["outputs"], structure) == []


# ── Conditional keys ─────────────────────────────────────────────────────────

def _artifact(run: Run, key: str):
    filename, kind, _ = ARTIFACTS[run.scenario.module][key]
    return _load(run.out_dir / filename, kind)


def _params(run: Run, root: str, key: str = "params_yaml") -> dict:
    return _artifact(run, key)[root]["ros__parameters"]


def test_localiser_slider_keys_only_exist_in_dynamic_mode(run):
    if run.scenario.module != "localiser":
        pytest.skip("localiser only")

    params = _params(run, "localisation")
    expected = spec.LOCALISER_DYNAMIC_KEYS if params["mode"] == "dynamic" else set()

    assert params["mode"] == run.scenario.name
    assert spec.LOCALISER_DYNAMIC_KEYS & set(params) == expected


def _grabber_flags(run: Run) -> list:
    return shlex.split(_artifact(run, "launch_args"))


def test_grabber_runs_forever_or_for_a_duration_never_both(run):
    if run.scenario.module != "grabber":
        pytest.skip("grabber only")

    flags = _grabber_flags(run)

    if "--forever" in flags:
        assert "--duration" not in flags
    else:
        assert run.scenario.name == "fully-configured"
        assert flags[flags.index("--duration") + 1] == "30"


def test_grabber_exposure_is_limited_to_what_the_node_allows(run):
    if (run.scenario.module, run.scenario.name) != ("grabber", "exposure-above-limit"):
        pytest.skip("exposure limit scenario only")

    flags = _grabber_flags(run)

    assert flags[flags.index("--exposure") + 1] == str(spec.MAX_EXPOSURE_US)
    assert run.result["outputs"]["exposure"] == spec.MAX_EXPOSURE_US
    assert any("limited to 750 us" in note for note in run.result["notes"])
    assert "--I_know_what_I_am_doing" not in flags


def test_grabber_writes_only_the_launch_arguments_and_no_parameter_file(run):
    if run.scenario.module != "grabber":
        pytest.skip("grabber only")

    assert set(run.result["artifacts"]) == {"launch_args"}
    assert not (run.out_dir / "params.yaml").exists()
    assert {"multi_arm_mode", "num_arms", "camera_type", "extra_lighting"} & set(run.result["outputs"]) == set()


def test_grabber_distance_follows_the_arduino_answers(run):
    if run.scenario.module != "grabber":
        pytest.skip("grabber only")

    uses_arduino = run.scenario.name == "fully-configured"

    assert ("--distance" in _grabber_flags(run)) is uses_arduino


def _grabber_line(answers: dict) -> list:
    return shlex.split(generate_launch_args(grabber_run(answers)))


# Each answer alone makes COT write --distance: it carries the distance sensors and the lighting controller.
@pytest.mark.parametrize(
    "answers",
    [
        {"q3_additional_sensors": ["distance"]},
        {"q3_additional_sensors": ["tactile"]},
        {"q_grab_lighting_mode": "rlight"},
        {"q_grab_arduino_path": "/dev/ttyACM0"},
    ],
    ids=["distance-sensor", "tactile-sensor", "lighting-mode", "arduino-port"],
)
def test_grabber_writes_distance_for_each_answer_that_needs_the_arduino(answers):
    assert "--distance" in _grabber_line(answers)


# COT never switches off what the node starts with. The vision classifier reads the distance topics of the
# Arduino (laser fusion is on by default), and the README documents --trigger as the default way the lights are
# stepped, so an unanswered or different question must not switch either off.
@pytest.mark.parametrize(
    "answers",
    [
        {},
        {"q3_additional_sensors": ["vision"]},
        {"q_grab_lighting_mode": "none"},
        {"q_grab_lighting_mode": "rlight"},
        {"q_grab_lighting_mode": "dlight"},
        {"q3_additional_sensors": ["distance"]},
        GRABBER_FULL_ANSWERS,
    ],
    ids=["no-answers", "vision-sensor-only", "no-lighting-mode", "round-robin", "distance-based", "distance-sensor", "full"],
)
def test_grabber_never_switches_off_the_arduino_or_the_manual_light_trigger(answers):
    flags = _grabber_line(answers)

    assert "--noarduino" not in flags
    assert "--notrigger" not in flags


def test_grabber_writes_the_manual_light_trigger_for_the_trigger_lighting_mode():
    assert "--trigger" in _grabber_line({"q_grab_lighting_mode": "trigger"})


@pytest.mark.parametrize(
    "answers",
    [{}, {"q_grab_controller_connection": "usb"}, {"q_grab_controller_address": "10.0.0.5"}],
    ids=["no-answer", "usb", "address-without-ethernet"],
)
def test_grabber_keeps_the_usb_controller_unless_ethernet_is_chosen(answers):
    flags = _grabber_line(answers)

    assert "--ethernet" not in flags and "--controller-ip" not in flags


def test_grabber_writes_ethernet_for_the_default_controller_address():
    flags = _grabber_line({"q_grab_controller_connection": "ethernet"})

    assert "--ethernet" in flags and "--controller-ip" not in flags


@pytest.mark.parametrize("address", ["10.0.0.5", " 10.0.0.5:2323 "], ids=["host", "host-and-port"])
def test_grabber_writes_the_given_controller_address_instead_of_ethernet(address):
    flags = _grabber_line({"q_grab_controller_connection": "ethernet", "q_grab_controller_address": address})

    assert flags[flags.index("--controller-ip") + 1] == address.strip()
    assert "--ethernet" not in flags


@pytest.mark.parametrize(
    "address",
    ["10.0.0.5:", "10.0.0.5:0", "10.0.0.5:65536", "10.0.0.5:ab", ":23", "10 0.0.5",
     "10.0.0.5;id;#", "10.0.0.5:23;id", "$(id)", "`id`", "10.0.0.5|id", "a" * 64],
)
def test_grabber_refuses_a_controller_address_the_node_would_stop_at(address):
    with pytest.raises(ValueError, match="stop at start-up"):
        grabber_run({"q_grab_controller_connection": "ethernet", "q_grab_controller_address": address})


def test_grabber_writes_exposure_locked_only_over_ethernet_and_after_the_lighting_flag():
    ethernet = {"q_grab_controller_connection": "ethernet", "q_grab_lighting_mode": "trigger"}

    flags = _grabber_line({**ethernet, "q_grab_exposure_locked": "yes"})

    assert flags.index("--exposure-locked") > flags.index("--trigger")
    assert "--exposure-locked" not in _grabber_line({**ethernet, "q_grab_exposure_locked": "no"})
    assert "--exposure-locked" not in _grabber_line({"q_grab_exposure_locked": "yes"})
    assert "--exposure-locked" not in _grabber_line({"q_grab_controller_connection": "usb", "q_grab_exposure_locked": "yes"})


def test_grabber_sets_exposure_locked_and_the_address_only_for_an_ethernet_controller():
    answers = {"q_grab_exposure_locked": "yes", "q_grab_controller_address": "10.0.0.5"}

    assert {"exposure_locked", "controller_address"} & set(grabber_run(answers)) == set()
    assert {"exposure_locked", "controller_address"} <= set(
        grabber_run({**answers, "q_grab_controller_connection": "ethernet"})
    )


def test_grabber_says_exposure_locked_cannot_be_applied_without_ethernet():
    assert any("not written" in n for n in grabber_notes({"q_grab_exposure_locked": "yes"}))
    assert not any("not written" in n for n in grabber_notes({"q_grab_exposure_locked": "no"}))


def test_grabber_says_exposure_locked_needs_firmware_1_33_and_skipping_firmware_2_2():
    answers = {"q_grab_controller_connection": "ethernet", "q_grab_exposure_locked": "yes"}

    assert any("1.33" in n for n in grabber_notes(answers))
    assert not any("2.2" in n for n in grabber_notes(answers))
    assert any("2.2" in n for n in grabber_notes({**answers, "q_grab_skip_lights": ["5"]}))
    assert not any("1.33" in n for n in grabber_notes({"q_grab_controller_connection": "ethernet"}))


def test_grabber_writes_free_text_answers_as_single_shell_words():
    nasty = "/dev/tty;id #$(id) `id` 'x'"
    outputs = {"arduino_path": nasty, "teensy_path": nasty, "ati_ip": nasty, "run_forever": False,
               "camera_stream_name": nasty, "tactile_stream_name": nasty}

    words = shlex.split(generate_launch_args(outputs))

    assert words == ["magician_grabber"] + [
        w for flag in ("--atiip", "--arduino", "--teensy", "--camerastream", "--tactilestream") for w in (flag, nasty)
    ]


def test_grabber_writes_ordinary_free_text_answers_unquoted():
    line = generate_launch_args({"arduino_path": "/dev/ttyACM0", "ati_ip": "192.168.1.1", "camera_stream_name": "cam1",
                                 "run_forever": False})

    assert line == "magician_grabber --atiip 192.168.1.1 --arduino /dev/ttyACM0 --camerastream cam1"


def test_grabber_skips_the_ticked_lights_in_order_once():
    flags = _grabber_line({"q_grab_skip_lights": ["6", "5", "5"]})

    assert flags[flags.index("--skip") + 1] == "5,6"
    assert "--skip" not in _grabber_line({"q_grab_skip_lights": []})


def test_grabber_refuses_to_switch_all_six_lights_off():
    with pytest.raises(ValueError, match="at least one"):
        grabber_run({"q_grab_skip_lights": ["1", "2", "3", "4", "5", "6"]})


def test_grabber_launch_args_with_quoted_values_pass_the_artifact_check(run):
    if (run.scenario.module, run.scenario.name) != ("grabber", "quoted-values"):
        pytest.skip("quoted-values scenario only")

    flags = _grabber_flags(run)

    assert flags[flags.index("--teensy") + 1] == "/dev/tty port"
    assert flags[flags.index("--camerastream") + 1] == "my stream;id"
    assert spec.launch_args_problems(_artifact(run, "launch_args")) == []


def test_grabber_flags_come_only_from_answers(run):
    if (run.scenario.module, run.scenario.name) != ("grabber", "defaults"):
        pytest.skip("defaults scenario only")

    assert " ".join(_grabber_flags(run)) == "magician_grabber --camera --forever"


def test_grabber_says_streaming_cannot_be_switched_off(run):
    if (run.scenario.module, run.scenario.name) != ("grabber", "stream-off"):
        pytest.skip("stream-off scenario only")

    assert "--stream" not in _grabber_flags(run)
    assert any("always streams" in note for note in run.result["notes"])


def test_grabber_says_the_ros_node_ignores_the_distance_and_pattern_light_flags():
    ignored = [mode for mode in ("rlight", "dlight", "tlight", "trigger", "none")
               if any("does not use them" in note for note in grabber_notes({"q_grab_lighting_mode": mode}))]

    assert ignored == ["dlight", "tlight"]


def test_grabber_always_notes_how_to_start_it_and_what_is_not_verified(run):
    if run.scenario.module != "grabber":
        pytest.skip("grabber only")

    assert any("launch_args.txt" in note for note in run.result["notes"])
    assert any(note.startswith("Implemented, not Verified") for note in run.result["notes"])


# ── Shared runtime params.yaml (written by Deploy, not by a compute step) ─────

def test_the_shared_runtime_params_is_built_from_the_results_of_real_compute_runs(tmp_path):
    # The use case is prepared as the deploy tests do, but each result comes from the subprocess entry
    # point on the use case as the GUI snapshots it (answers and module_answers separate), so the
    # entry points' own answer loading, including the shared control rate, is part of the test.
    uc = runtime_use_case(compute=[])
    snapshot = uc.model_dump(mode="json")
    results = {}
    for module_id in RUNTIME_MODULES:
        _, result = _run_compute(module_id, snapshot, tmp_path / module_id)
        assert spec.problems(result, spec.ENVELOPE) == []
        results[module_id] = result
        module = uc.modules[module_id]
        module.compute_result = ComputeResult(**result)
        module.computed_answers_fingerprint = answers_fingerprint(uc, module_id)
        module.status = "computed"

    deployment = deploy_runtime(uc, str(tmp_path / "runtime"))
    document = yaml.safe_load(Path(deployment.artifact_path).read_text(encoding="utf-8"))
    params = document[RUNTIME_NODE]["ros__parameters"]

    assert Path(deployment.artifact_path).name == ARTIFACT_FILENAME
    assert spec.problems(document, spec.RUNTIME_PARAMS) == []
    # Answers given on the modules must survive into the artifact; the 500 Hz is the Cartesian
    # Controller's, which the Impedance Controller reads from there.
    assert params["control_rate_hz"] == 500.0
    assert results["impedance_controller"]["outputs"]["control_rate_hz"] == 500.0
    assert params["reach_duration_s"] == 12.0
    assert params["tool_defect_offset_x_m"] == 0.01
    assert params["primitive_positive_dent_pose_path"] == "/p/pos_pose.npy"


# ── The checks themselves must be able to fail ───────────────────────────────

def test_the_structure_check_reports_a_missing_key_an_unknown_key_and_a_wrong_type():
    structure = spec.Obj({"a": int, "b": float}, {"c": str})

    found = spec.problems({"a": True, "x": 1}, structure)

    assert found == ["b: missing", "a: expected int, got bool (True)", "x: not in the expected structure"]


@pytest.mark.parametrize("value", [True, False, 1.0, 0.0, "1"])
def test_a_choice_of_integers_does_not_accept_a_bool_float_or_string(value):
    assert spec.problems(value, spec.Choice((0, 1))) != []


@pytest.mark.parametrize("value", [0, 1])
def test_a_choice_of_integers_accepts_those_integers(value):
    assert spec.problems(value, spec.Choice((0, 1))) == []


@pytest.mark.parametrize(
    ("line", "fragment"),
    [
        ("magician_grabber --camera --bogus\n", "--bogus"),
        ("magician_grabber --forever --duration 5\n", "--forever and --duration"),
        ("magician_grabber --rlight --dlight\n", "lighting"),
        ("magician_grabber --exposure 90000\n", "--exposure"),
        ("magician_grabber --fps fast\n", "--fps"),
        ("magician_grabber --size 640\n", "--size"),
        ("magician_grabber --ethernet --controller-ip 10.0.0.5\n", "--ethernet and --controller-ip"),
        ("magician_grabber --exposure-locked\n", "--exposure-locked without"),
        ("magician_grabber --skip 5,x\n", "--skip"),
        ("magician_grabber --skip 1,2,3,4,5,6\n", "all six"),
        ("grabber --camera\n", "start with"),
        ("magician_grabber --camera", "one line"),
    ],
)
def test_the_launch_args_check_reports_what_is_wrong(line, fragment):
    assert any(fragment in problem for problem in spec.launch_args_problems(line))
