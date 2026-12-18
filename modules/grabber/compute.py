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
import sys
from datetime import datetime

from modules.grabber.generate_config import MAX_EXPOSURE_US, generate_launch_args

_START_NOTE = (
    "Start the Grabber with launch_args.txt: "
    "ros2 run rclcpp_magician_grabber magician_grabber followed by the flags in the file. "
    "COT does not start or restart the Grabber."
)
_NOT_VERIFIED_NOTE = (
    "Implemented, not Verified: the flags are taken from the Grabber source (parse_arguments) "
    "and have not been tried on a running node. Whether --notrigger can be combined with "
    "--rlight, --dlight or --tlight is not shown by the source."
)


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
            "own start command). Check this with the Grabber owner."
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
    outputs = run(answers)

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
        "computed_at": datetime.utcnow().isoformat(),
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
