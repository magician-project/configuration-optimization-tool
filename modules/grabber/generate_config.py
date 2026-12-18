"""
Grabber — generate_config.py

Turns the flat outputs dict (produced by compute.py) into the one artifact the operator needs to
start the Grabber: the launch arguments, a single line of command-line flags (launch_args.txt).

The Grabber reads command-line flags only (parse_arguments in magician_grabber/src/common.h); it
declares no ROS parameters and reads no parameter file. A flag is written only for an answer the
use case gave. A flag left out follows the node's own default; COT never writes a flag that switches off
something the node starts with (--noarduino, --notrigger).
"""

import shlex

# The node caps --exposure here unless --I_know_what_I_am_doing is given, which COT never writes
# (MAXIMUM_ALLOWED_EXPOSURE_IN_MICROSECONDS in common.h; tests check the two stay equal).
MAX_EXPOSURE_US = 750

# Lighting mode → command-line flag (parse_arguments)
_LIGHTING_FLAG = {
    "rlight":  "--rlight",
    "dlight":  "--dlight",
    "tlight":  "--tlight",
    "trigger": "--trigger",
}


def _text(value) -> str:
    """A free-text answer as one shell word: the operator pastes the line into a shell."""
    return shlex.quote(str(value))


def generate_launch_args(outputs: dict) -> str:
    """Build the launch arguments: the command-line flags of parse_arguments() for these outputs."""
    parts = ["magician_grabber"]

    if outputs.get("use_camera"):
        parts.append("--camera")
    if outputs.get("use_arduino"):
        parts.append("--distance")
    if outputs.get("use_teensy"):
        parts.append("--accelerometer")
    if outputs.get("use_ati_force"):
        parts.append("--force")
    if outputs.get("stream_data"):
        parts.append("--stream")

    if outputs.get("width") and outputs.get("height"):
        parts += ["--size", str(int(outputs["width"])), str(int(outputs["height"]))]

    if outputs.get("frame_rate"):
        parts += ["--fps", str(float(outputs["frame_rate"]))]

    if outputs.get("exposure"):
        parts += ["--exposure", str(int(outputs["exposure"]))]

    if outputs.get("gain") is not None:
        parts += ["--gain", str(float(outputs["gain"]))]

    if outputs.get("black_level") is not None:
        parts += ["--blacklevel", str(float(outputs["black_level"]))]

    if outputs.get("ati_ip"):
        parts += ["--atiip", _text(outputs["ati_ip"])]
    if outputs.get("ati_port"):
        parts += ["--atiport", str(int(outputs["ati_port"]))]

    if outputs.get("arduino_path"):
        parts += ["--arduino", _text(outputs["arduino_path"])]
    if outputs.get("teensy_path"):
        parts += ["--teensy", _text(outputs["teensy_path"])]

    if outputs.get("camera_stream_name"):
        parts += ["--camerastream", _text(outputs["camera_stream_name"])]
    if outputs.get("tactile_stream_name"):
        parts += ["--tactilestream", _text(outputs["tactile_stream_name"])]

    # COT never switches off what the node starts with: not the Arduino (--noarduino: the rig always has
    # the controller and the vision classifier reads its distance topics) and not the manual light
    # trigger (--notrigger: the README documents --trigger as the default way the lights are stepped).
    lighting_flag = _LIGHTING_FLAG.get(str(outputs.get("lighting_mode", "none")))
    if lighting_flag:
        parts.append(lighting_flag)

    # The light controller over Ethernet. --controller-ip implies --ethernet's address and board, so
    # only one of the two is written. --exposure-locked comes after the lighting flags because the
    # node clears the manual trigger for it.
    if outputs.get("controller_connection") == "ethernet":
        if outputs.get("controller_address"):
            parts += ["--controller-ip", _text(outputs["controller_address"])]
        else:
            parts.append("--ethernet")
        if outputs.get("exposure_locked"):
            parts.append("--exposure-locked")

    if outputs.get("skip_lights"):
        parts += ["--skip", str(outputs["skip_lights"])]

    if outputs.get("run_forever", True):
        parts.append("--forever")
    elif outputs.get("max_time_seconds"):
        parts += ["--duration", str(int(outputs["max_time_seconds"]))]

    return " ".join(parts)
