"""
Grabber — compute.py

Entry point for the Grabber computation step. Reads the use case answers and
derives the command-line flags for the Grabber (the ROS 2 node magician_grabber).
The Grabber is configured by command-line flags only; see generate_config.py.

Writes two files to output_dir:
  • result.json       — COT standard result envelope
  • launch_args.txt   — the launch arguments: one line of command-line flags

Usage (called by compute_runner.py as a subprocess):
    python -m modules.grabber.compute <use_case_json_path> <output_dir>
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

from modules.grabber.generate_config import MAX_EXPOSURE_US, generate_launch_args

_START_NOTE = (
    "Start the Grabber with launch_args.txt: "
    "ros2 run rclcpp_magician_grabber magician_grabber followed by the flags in the file. "
    "COT does not start or restart the Grabber."
)
_NOT_VERIFIED_NOTE = (
    "Implemented, not Verified: the flags are taken from the Grabber source (parse_arguments) "
    "and have not been tried on a running node."
)
_LIGHTS_ON_CONTROLLER = 6  # LIGHTS_ON_CONTROLLER in common.h


def _controller_address(text) -> str:
    """Check "host" or "host:port" the way parse_arguments does: the node exits on a bad port."""
    address = str(text).strip()
    host, port = address.rsplit(":", 1) if ":" in address else (address, None)
    valid_port = port is None or (re.fullmatch(r"[0-9]{1,5}", port) and 0 < int(port) <= 65535)
    # A host name or IPv4 address only: the address ends up in a line the operator pastes into a shell.
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,63}", host) or not valid_port:
        raise ValueError(
            f"Lighting controller address {address!r} is not <ip> or <ip>:<port> (port 1 to 65535); "
            "the Grabber would stop at start-up."
        )
    return address


def _skipped_lights(ticked) -> list:
    """The lights 1..6 the use case switched off. The node exits when all of them are skipped."""
    lights = sorted({int(n) for n in (ticked or []) if str(n).isdigit() and 1 <= int(n) <= _LIGHTS_ON_CONTROLLER})
    if len(lights) == _LIGHTS_ON_CONTROLLER:
        raise ValueError("All six lights are switched off; the Grabber would stop at start-up. Leave at least one on.")
    return lights


def run(answers: dict) -> dict:
    """
    Derive Grabber configuration from questionnaire answers.
    Returns a flat dict of str/int/float/bool outputs. A value is only set for an answer the
    use case gave, so a command-line flag left out keeps the node's own default.
    """
    outputs: dict = {}

    # ── Camera ──────────────────────────────────────────────────────────────
    outputs["use_camera"] = answers.get("q2_camera_type") != "none"

    # Camera resolution
    cam_res = answers.get("q2_camera_resolution") or {}
    if cam_res.get("width"):
        outputs["width"] = int(cam_res["width"])
    if cam_res.get("height"):
        outputs["height"] = int(cam_res["height"])

    if answers.get("q2_camera_framerate"):
        outputs["frame_rate"] = float(answers["q2_camera_framerate"])

    if answers.get("q_grab_exposure"):
        outputs["exposure"] = min(int(answers["q_grab_exposure"]), MAX_EXPOSURE_US)

    if answers.get("q_grab_gain") is not None:
        outputs["gain"] = float(answers["q_grab_gain"])

    if answers.get("q_grab_blacklevel") is not None:
        outputs["black_level"] = float(answers["q_grab_blacklevel"])

    # Shared memory streaming
    outputs["stream_data"] = answers.get("q2_stream_shm") == "yes"
    if answers.get("q2_stream_shm_name"):
        outputs["camera_stream_name"] = str(answers["q2_stream_shm_name"])

    # ── Additional sensors ───────────────────────────────────────────────────
    sensors = answers.get("q3_additional_sensors") or []
    lighting = answers.get("q_grab_lighting_mode") or "none"
    outputs["use_ati_force"] = "tactile" in sensors
    outputs["use_teensy"] = "tactile" in sensors
    # The Arduino carries the distance sensors and the lighting controller.
    outputs["use_arduino"] = (
        "distance" in sensors or "tactile" in sensors or lighting != "none"
        or bool(answers.get("q_grab_arduino_path"))
    )

    # Serial paths — now in module_answers["grabber"]
    if answers.get("q_grab_arduino_path"):
        outputs["arduino_path"] = str(answers["q_grab_arduino_path"])
    if answers.get("q_grab_teensy_path"):
        outputs["teensy_path"] = str(answers["q_grab_teensy_path"])

    if answers.get("q_grab_tactile_stream"):
        outputs["tactile_stream_name"] = str(answers["q_grab_tactile_stream"])

    # ATI force sensor — now in module_answers["grabber"]
    if answers.get("q_grab_force_sensor_ip"):
        outputs["ati_ip"] = str(answers["q_grab_force_sensor_ip"])
    if answers.get("q_grab_force_sensor_port"):
        outputs["ati_port"] = int(answers["q_grab_force_sensor_port"])

    # ── Lighting ─────────────────────────────────────────────────────────────
    outputs["lighting_mode"] = lighting

    # The light controller. Over USB (the node default) no flag is written.
    connection = answers.get("q_grab_controller_connection")
    if connection:
        outputs["controller_connection"] = str(connection)
    ethernet = connection == "ethernet"
    if ethernet and answers.get("q_grab_controller_address"):
        outputs["controller_address"] = _controller_address(answers["q_grab_controller_address"])
    # The node only sets the controller up for exposure-locked stepping over Ethernet.
    if ethernet and answers.get("q_grab_exposure_locked"):
        outputs["exposure_locked"] = answers["q_grab_exposure_locked"] == "yes"

    skipped = _skipped_lights(answers.get("q_grab_skip_lights"))
    if skipped:
        outputs["skip_lights"] = ",".join(str(light) for light in skipped)

    # ── Run time ─────────────────────────────────────────────────────────────
    run_duration = answers.get("q_grab_run_duration") or 0
    if run_duration and int(run_duration) > 0:
        outputs["run_forever"] = False
        outputs["max_time_seconds"] = int(run_duration)
    else:
        outputs["run_forever"] = True

    return outputs


def notes(answers: dict) -> list:
    """Things to know before starting the Grabber that do not block it."""
    found = [_START_NOTE, _NOT_VERIFIED_NOTE]
    if answers.get("q2_stream_shm") == "no":
        found.append(
            "The ROS 2 node always streams to shared memory and has no flag to stop it, "
            "so the answer 'no streaming' cannot be applied."
        )
    exposure = answers.get("q_grab_exposure") or 0
    if int(exposure) > MAX_EXPOSURE_US:
        found.append(
            f"Exposure {int(exposure)} us is limited to {MAX_EXPOSURE_US} us: the node does not "
            "allow more without --I_know_what_I_am_doing, which COT never writes."
        )
    if answers.get("q_grab_lighting_mode") in ("dlight", "tlight"):
        found.append(
            "The ROS 2 node reads --dlight and --tlight but does not use them: it starts the light "
            "controller in round-robin mode whatever the flag says (ros_magician_grabber.cpp keeps its "
            "own start command)."
        )
    ethernet = answers.get("q_grab_controller_connection") == "ethernet"
    if ethernet:
        address = (answers.get("q_grab_controller_address") or "").strip() or "192.168.137.64:23 (the node default)"
        found.append(
            f"The light controller is reached over Ethernet at {address}. This is the Pico 2 board: the node "
            "waits for its firmware version at start-up and stops if the controller does not answer."
        )
        if answers.get("q_grab_arduino_path"):
            found.append("The Arduino serial port is not used for the light controller over Ethernet.")
    if answers.get("q_grab_exposure_locked") == "yes" and not ethernet:
        found.append(
            "'Controller steps the lights itself' is not written: the node only sets the controller up "
            "for it over Ethernet, and without that setup the lights would not be stepped at all."
        )
    if ethernet and answers.get("q_grab_exposure_locked") == "yes":
        found.append(
            "The controller steps the lights itself: this needs controller firmware 1.33 or newer. On older "
            "firmware the node does not set the controller up for it, and parse_arguments has already switched "
            "the per-frame stepping off, so the lights are not stepped at all."
        )
        if answers.get("q_grab_skip_lights"):
            found.append(
                "Skipped lights are applied to the controller's own schedule only with firmware 2.2 or newer."
            )
    return found


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: python -m modules.grabber.compute <use_case_json> <output_dir>", file=sys.stderr)
        sys.exit(1)

    use_case_path = sys.argv[1]
    output_dir = sys.argv[2]

    with open(use_case_path, encoding="utf-8") as f:
        use_case = json.load(f)

    answers = use_case.get("answers", {})
    # Merge grabber-specific module answers (q_grab_* fields) into the dict
    answers = {**answers, **use_case.get("module_answers", {}).get("grabber", {})}

    print(f"[grabber] Computing configuration for use case: {use_case.get('name', '?')}")
    try:
        outputs = run(answers)
    except ValueError as error:
        print(f"[grabber] {error}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)

    launch_str = generate_launch_args(outputs)
    args_path = os.path.join(output_dir, "launch_args.txt")
    with open(args_path, "w", encoding="utf-8") as f:
        f.write(launch_str + "\n")
    print(f"[grabber] Launch args written to {args_path}")

    result = {
        "module_id": "grabber",
        "success": True,
        "outputs": outputs,
        "error": None,
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "notes": notes(answers),
        "artifacts": {
            "launch_args": args_path,
        },
    }

    out_path = os.path.join(output_dir, "result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)

    print(f"[grabber] Result written to {out_path}")
    for k, v in outputs.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
