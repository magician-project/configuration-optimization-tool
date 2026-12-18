"""
Checks of what COT generates against the upstream module repositories next to it (tickets 6164, 6165).

A test skips when its repository is not checked out next to COT. The upstream commits these were
written against are in docs/COT_integration_map.md ("Upstream baseline").

A known difference is an expected failure that names the ticket that deals with it. It is strict: when
the difference is fixed the test fails, so the marker is removed instead of left behind.
"""

import pytest

import upstream as up
from app.models.use_case import ROS2Command
from modules.grabber.compute import run as grabber_run
from modules.grabber.generate_config import MAX_EXPOSURE_US, generate_launch_args
from modules.grabber.ros_interface import get_commands as grabber_commands
from modules.vision_classifier.generate_config import generate_live_config
from modules.vision_classifier.ros_interface import _NODE as vision_node_name
from modules.vision_classifier.ros_interface import get_commands as vision_commands
from test_artifact_smoke import GRABBER_FULL_ANSWERS

needs_grabber = pytest.mark.skipif(
    not up.GRABBER_COMMON_H.is_file(), reason="magician_grabber is not checked out next to COT"
)
needs_vision_preset = pytest.mark.skipif(
    not up.VISION_PRESET.is_file(), reason="magician_vision_classifier is not checked out next to COT"
)
needs_vision_node = pytest.mark.skipif(
    not up.VISION_NODE.is_file(), reason="magician_vision_classifier is not checked out next to COT"
)

# The 56 flags of the Grabber that read command-line flags (parse_arguments, plus --ethernet in the ROS
# node) are either written by COT, intentionally not configurable, or waiting for a follow-up ticket.
# This is a snapshot: when upstream gains or drops a flag, the test below names it.
# Decisions: docs/COT_integration_map.md, Grabber.
GRABBER_FLAGS_INTENTIONALLY_NOT_CONFIGURABLE = {
    "--help", "--I_know_what_I_am_doing",                   # the second lifts the exposure guard
    "--all", "--features",                                  # presets that switch several devices on
    "--view", "--viewer", "--kb", "--nokb", "--speak", "--rt",   # interactive or privileged
    "--simulate",                                           # development without hardware
    "--time",                                               # alias of --duration, which COT writes
    "--nocamera",                                           # the questionnaire has no answer without a camera
    "--noarduino",                                          # the rig always has the controller; the classifier reads its distance topics
    "--notrigger",                                          # the README documents --trigger as the default way the lights are stepped
    "--silent", "--unixtime", "--countdown",                # the ROS node ignores them
    "--compress", "--ram",                                  # only act on file output, which the ROS node has not
    "-o", "--output", "--nooutput",                         # file output is dataset recording, not a setting of the running node; --nooutput is its default
}
GRABBER_FLAGS_FOR_FOLLOW_UP = {
    # light controller and polarization
    "--controller-ip", "--arduino-ip", "--pico2", "--exposure-locked", "--polarization",
    "--polstride", "--poldwell", "--skip", "--skipadvance", "--maxrepeat",
    "--ethernet",                                           # read by the ROS node itself, not by parse_arguments
}


@needs_grabber
def test_the_grabber_flag_reader_finds_the_flags_cot_relies_on():
    flags = up.grabber_parser_flags()

    assert {"--camera", "--size", "--exposure", "--stream", "--forever", "--duration"} <= flags


@needs_grabber
def test_the_grabber_flag_reader_also_finds_flags_only_the_ros_node_reads():
    assert "--ethernet" in up.grabber_parser_flags()


def test_the_flag_reader_finds_short_hyphenated_and_numbered_flags_in_both_quote_styles():
    source = """parts.append("--arduino-ip"); parts += ['--pico2', "-o"]; x = "plain text"; y = "--"; z = 'a-b'"""

    assert up.flags_in_source(source) == {"--arduino-ip", "--pico2", "-o"}


@needs_grabber
def test_every_flag_the_launch_args_generator_can_write_exists_in_parse_arguments():
    unknown = up.cot_grabber_flags() - up.grabber_parser_flags()

    assert unknown == set()


@needs_grabber
def test_the_launch_args_of_a_full_configuration_only_use_flags_of_parse_arguments():
    line = generate_launch_args(grabber_run(GRABBER_FULL_ANSWERS))

    used = {token for token in line.split() if token.startswith("-")}

    assert used and used <= up.grabber_parser_flags()


@needs_grabber
def test_every_upstream_flag_is_written_by_cot_or_has_a_recorded_decision():
    not_covered = up.grabber_parser_flags() - up.cot_grabber_flags()

    assert not_covered == GRABBER_FLAGS_INTENTIONALLY_NOT_CONFIGURABLE | GRABBER_FLAGS_FOR_FOLLOW_UP


def test_no_grabber_flag_is_both_intentionally_not_configurable_and_waiting_for_a_follow_up():
    assert GRABBER_FLAGS_INTENTIONALLY_NOT_CONFIGURABLE & GRABBER_FLAGS_FOR_FOLLOW_UP == set()


def test_cot_writes_none_of_the_flags_it_lists_as_not_configurable_or_for_follow_up():
    decided = GRABBER_FLAGS_INTENTIONALLY_NOT_CONFIGURABLE | GRABBER_FLAGS_FOR_FOLLOW_UP

    assert up.cot_grabber_flags() & decided == set()


@needs_grabber
def test_cot_limits_exposure_to_what_the_node_allows():
    assert MAX_EXPOSURE_US == up.grabber_exposure_cap_us()


@needs_grabber
def test_the_grabber_result_sets_no_ros_parameter_and_calls_no_service():
    # The node declares no ROS parameters and creates no services; the only command is the note with the artifact.
    commands = grabber_commands({"artifacts": {"launch_args": "out/launch_args.txt"}, **grabber_run(GRABBER_FULL_ANSWERS)})

    assert up.declared_ros_parameters(up.GRABBER_COMMON_H.parent) == set()
    assert [(c.type, c.param_name) for c in commands] == [("note", "launch_args_path")]


# ── Vision Classifier ────────────────────────────────────────────────────────

def _vision_commands(kind: str):
    outputs = {"model_path": "/models/m.pth", "materials": "steel"}
    return [c for c in vision_commands(outputs) if c.type == kind]


_VISION_SERVICE_TYPES = {c.service: c.service_type for c in _vision_commands("service")}

# Known differences, one service each, so a new one in any other service fails instead of hiding behind them.
_SERVICES_MISSING_IN_NODE = {"magician_vision_classifier/reload_model"}
_SERVICES_OF_OTHER_TYPE_IN_NODE = {
    "magician_vision_classifier/set_fps",        # the node's own SetFloat64, not example_interfaces
    "magician_vision_classifier/set_step",       # SetInt64
    "magician_vision_classifier/set_threshold",  # SetFloat64
}


def _per_service(known: set, reason: str):
    return [
        pytest.param(
            service, id=service.rsplit("/", 1)[-1],
            marks=[pytest.mark.xfail(strict=True, reason=reason)] if service in known else [],
        )
        for service in sorted(_VISION_SERVICE_TYPES)
    ]


@needs_vision_node
@pytest.mark.parametrize(
    "service", _per_service(_SERVICES_MISSING_IN_NODE, "6148: the node has no reload_model service")
)
def test_a_service_the_vision_classifier_result_calls_exists_in_the_node(service):
    assert service in up.vision_services()


@needs_vision_node
@pytest.mark.parametrize(
    "service",
    _per_service(
        _SERVICES_OF_OTHER_TYPE_IN_NODE,
        "6148: COT uses example_interfaces service types; the node has its own SetFloat64 and SetInt64",
    ),
)
def test_the_service_type_the_vision_classifier_result_uses_matches_the_node(service):
    upstream = up.vision_services()
    if service not in upstream:
        pytest.skip("the node does not have this service; the existence test reports that")

    assert _VISION_SERVICE_TYPES[service] == upstream[service]


def test_the_known_service_differences_still_name_services_cot_calls():
    # A difference that no longer applies must leave the lists, not stay as a silent exception.
    known = _SERVICES_MISSING_IN_NODE | _SERVICES_OF_OTHER_TYPE_IN_NODE

    assert known <= set(_VISION_SERVICE_TYPES)


def _unsupported_parameters(commands, node: str, declared: set) -> set:
    """(node, name) of every parameter command for a node other than ``node``, or for a name it does not declare."""
    return {(c.node, c.param_name) for c in commands if c.node != node or c.param_name not in declared}


@needs_vision_node
@pytest.mark.xfail(
    strict=True,
    reason="6148: model_path, material_list and vision_model_name are not parameters of the node",
)
def test_every_parameter_the_vision_classifier_result_sets_is_declared_by_its_node():
    # Only the classifier node's own source is read, so a parameter set on another node cannot be confirmed.
    declared = up.declared_ros_parameters(up.VISION_NODE.parent, "*.py")

    assert _unsupported_parameters(_vision_commands("param"), vision_node_name, declared) == set()


def test_a_parameter_is_unsupported_only_when_its_node_does_not_declare_it():
    commands = [
        ROS2Command(type="param", node="/a", param_name="x", value=1),
        ROS2Command(type="param", node="/a", param_name="y", value=1),
        ROS2Command(type="param", node="/b", param_name="x", value=1),
    ]

    assert _unsupported_parameters(commands, "/a", {"x"}) == {("/a", "y"), ("/b", "x")}
    assert _unsupported_parameters(commands[:1], "/a", {"x"}) == set()


def test_declared_parameters_are_read_from_cpp_and_python_sources(tmp_path):
    (tmp_path / "node.cpp").write_text('this->declare_parameter<int>("width", 1);', encoding="utf-8")
    (tmp_path / "node.py").write_text("self.declare_parameter('model', 'm')", encoding="utf-8")

    assert up.declared_ros_parameters(tmp_path) == {"width"}
    assert up.declared_ros_parameters(tmp_path, "*.py") == {"model"}


@needs_vision_preset
def test_the_upstream_preset_has_the_structure_cot_documents():
    preset = up.vision_preset()

    assert {"version", "threshold_reference", "configurations"} <= set(preset)
    assert preset["configurations"]
    assert {"name", "model", "gate", "runtime"} <= set(preset["configurations"][0])


@needs_vision_preset
@pytest.mark.xfail(
    strict=True,
    reason="6148, 6179: COT writes live_config.json, which nothing reads; a preset block replaces it",
)
def test_the_generated_live_config_only_uses_keys_of_the_upstream_preset():
    allowed = up.vision_preset_key_paths(up.vision_preset())
    live_config = generate_live_config({})

    assert up.key_paths(live_config) - allowed == set()
