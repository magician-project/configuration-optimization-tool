# Module: Grabber

**Node:** `magician_grabber` (package `rclcpp_magician_grabber`, the ROS 2 Grabber of the MAGICIAN rig)  
**Action type:** Startup configuration: the node is restarted with new launch arguments  
**Evidence: Code** — checked in ticket 6147 against `magician_grabber@7105ab87cc`. Not run on a live node, so nothing here is *Verified*.

## What this module does

The Grabber module turns the questionnaire answers about the camera, sensors and lighting into the
**launch arguments**: one line of command-line flags (`launch_args.txt`) for the Grabber.

The Grabber is configured by command-line flags only (`parse_arguments` in `magician_grabber/src/common.h`).
It declares **no ROS parameters**, creates **no services** and reads **no parameter file**
(`--ros-args --params-file` is ignored). COT therefore generates no `ros2 param set` or service
command and no `params.yaml`; it never starts or restarts the Grabber.

COT configures the ROS 2 node. The standalone `magician_grabber` of the same repository records datasets to
disk, has other defaults, and is outside COT.

Start the node with the flags in the file:

```bash
ros2 run rclcpp_magician_grabber magician_grabber <flags in launch_args.txt>
```

A flag is written only for an answer the use case gave; a flag left out keeps the node's own default. COT never
switches off what the node starts with: not the Arduino (`--noarduino`: the rig always has the light controller, and the
vision classifier reads the distance topics of its distance sensors) and not the manual light trigger (`--notrigger`:
the Grabber README documents `--trigger` as the default way the lights are stepped).

## File overview

| File | Purpose |
|---|---|
| `compute.py` | Reads questionnaire answers → derives the flag values → writes `result.json`, `launch_args.txt` and the notes |
| `generate_config.py` | Turns the outputs into the launch arguments |
| `ros_interface.py` | Returns one note with the path of `launch_args.txt` |
| `README.md` | This file |

## Inputs (from questionnaire)

These fields remain in the **global questionnaire** (`QuestionnaireAnswers`) because they
influence multiple modules:

| Question key | Flag | Description |
|---|---|---|
| `q2_camera_type` | `--camera` | `"standard"`, `"gige"` or `"other"`; the camera is always on |
| `q2_camera_resolution` | `--size` | `{"width": int, "height": int}` (node default 2448 × 2048) |
| `q2_camera_framerate` | `--fps` | Target frame rate in Hz (node default 20) |
| `q2_stream_shm` | `--stream` | `"yes"` / `"no"`. The node always streams to shared memory; `"no"` cannot be applied and is noted |
| `q2_stream_shm_name` | `--camerastream` | POSIX SHM stream name (node default `"stream1"`) |
| `q3_additional_sensors` | `--distance`, `--accelerometer`, `--force` | `"distance"` needs the Arduino, `"tactile"` the Teensy, the ATI sensor and the Arduino |

Other answers (number of robot arms, camera model, extra lighting) are not read by the Grabber: the
node has no setting for them.

## Module-specific hardware configuration (Grabber Config tab)

These fields live in `module_answers["grabber"]` (`q_grab_*`), rendered in the
**Module Configuration** tab of the Grabber detail panel. The `?` help in the GUI uses
plain language and links here for the technical details (command-line flag, defaults). The defaults are those
of the ROS 2 node; a flag is only written for a value the partner changed:

| Field | Command-line flag | Description |
|---|---|---|
| `q_grab_exposure` | `--exposure` | Camera exposure time in µs. Node default 650, the value the vision classifier is tuned for. COT limits it to 750: the node does not allow more without `--I_know_what_I_am_doing`, which COT never writes |
| `q_grab_gain` | `--gain` | Analogue gain (node default 0.0) |
| `q_grab_blacklevel` | `--blacklevel` | Black-level offset (node default 0.0) |
| `q_grab_arduino_path` | `--arduino` | Arduino serial port (node default `/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_A5069RR4-if00-port0`) |
| `q_grab_lighting_mode` | `--rlight/--dlight/--tlight/--trigger` | LED ring control mode. The node reads `--dlight` and `--tlight` but does not use them: it starts the controller in round-robin mode |
| `q_grab_controller_connection` | `--ethernet` | `"usb"` (node default, nothing written) or `"ethernet"`. Ethernet reaches the Pico 2 light controller at `192.168.137.64:23` with the firmware 2.2 start-up of the node. There is no "no controller" choice: COT does not write `--noarduino` |
| `q_grab_controller_address` | `--controller-ip` | Only for Ethernet: `<ip>` or `<ip>:<port>`. Written instead of `--ethernet` (it also selects Ethernet and the Pico 2). An address `parse_arguments` would stop at, or anything but a host name or IPv4 address (letters, digits, dot, hyphen; no blanks or shell characters), makes the compute step fail rather than write a line that stops the node or is unsafe to paste into a shell |
| `q_grab_exposure_locked` | `--exposure-locked` | Only for Ethernet: `"yes"` lets the controller step the lights once per exposure (firmware 1.33 or newer). The node sets the controller up for it only over Ethernet, so without Ethernet it is not written and a note says so. Written after the lighting flag |
| `q_grab_skip_lights` | `--skip` | Lights 1 to 6 that stay off (a broken COB), written as `--skip 5,6`. Honoured on every lighting path and firmware, except that with `--exposure-locked` the controller's own schedule needs firmware 2.2. All six off is refused: the node exits |
| `q_grab_teensy_path` | `--teensy` | Teensy serial port (node default `/dev/ttyACM0`) |
| `q_grab_force_sensor_ip` | `--atiip` | ATI NetFT IP address (node default `192.168.137.201`) |
| `q_grab_force_sensor_port` | `--atiport` | ATI NetFT UDP port (node default 49152) |
| `q_grab_tactile_stream` | `--tactilestream` | Tactile SHM stream name (node default `"stream_tactile"`) |
| `q_grab_run_duration` | `--duration` | Max capture seconds (0 = run forever, `--forever`) |

## Flags COT does not write

The full list, with the reason per flag, is in `docs/COT_integration_map.md` (Grabber), and the tests fail
when upstream adds or drops a flag. In short:

- **Intentionally not configurable:** interactive, privileged or development flags (`--help`, `--view`, `--kb`,
  `--speak`, `--rt`, `--all`, `--simulate`, ...), the exposure override `--I_know_what_I_am_doing`, the alias `--time`,
  the flags that switch off what the node starts with (`--noarduino`, `--notrigger`), and
  `--silent`, `--unixtime`, `--countdown`, `--compress` and `--ram`, which have no effect in the ROS 2 node because
  it has no file output.
- **Output location (`-o`, `--output`, `--nooutput`):** intentionally not configurable. The ROS 2 node starts without
  file output (`noOutputDirectory`, "ROS has no file output"). `--output <path>` does switch it on again: the camera
  thread then writes every frame as a `.pnm`/`.png` file plus `camera.csv`. That is dataset recording, which is out of
  scope for COT (the use cases read the live streams and topics), and it costs disk bandwidth on the rig.
  `--nooutput` is what the node already does.
- **Light controller and polarization:** `--arduino-ip` (alias of `--controller-ip`), `--pico2` (experimental USB
  Pico 2; the Ethernet flags already select the Pico 2), `--polarization`, `--polstride` and `--poldwell` (the
  ROS 2 node has no polarization policy: it exists in `multiModalGrabber.c` only, so in the node `--polarization`
  would do no more than `--exposure-locked`), `--skipadvance` (only keeps firmware-owned light patterns, which the
  node does not run) and `--maxrepeat` (firmware 2.2 over Ethernet only, and the firmware keeps its own thermal
  limit). The questions above cover `--ethernet`, `--controller-ip`, `--exposure-locked` and `--skip`.

## Outputs (written to `result.json`)

Flat `str` / `int` / `float` / `bool` values, present only for an answer the use case gave:

| Key | Type | Description |
|---|---|---|
| `use_camera` | `bool` | Camera thread on |
| `use_arduino` | `bool` | Arduino (distance sensors and lighting controller) used |
| `use_teensy`, `use_ati_force` | `bool` | Tactile sensing: accelerometer and force sensor |
| `stream_data` | `bool` | Answer to the shared memory streaming question |
| `width`, `height`, `frame_rate`, `exposure`, `gain`, `black_level` | `int` / `float` | Camera settings; `exposure` is already limited to 750 |
| `ati_ip`, `ati_port`, `arduino_path`, `teensy_path`, `camera_stream_name`, `tactile_stream_name` | `str` / `int` | Addresses, ports and stream names |
| `lighting_mode` | `str` | `none`, `rlight`, `dlight`, `tlight` or `trigger` |
| `controller_connection`, `controller_address` | `str` | `usb` or `ethernet`; the checked address, only for Ethernet |
| `exposure_locked` | `bool` | Only for Ethernet: the controller steps the lights itself |
| `skip_lights` | `str` | Lights switched off, e.g. `5,6` |
| `run_forever`, `max_time_seconds` | `bool` / `int` | Run time |

`result.json` also holds `notes`: how to start the Grabber, what is *Implemented, not Verified*, and every answer the
node cannot apply (streaming off, exposure limited, `--dlight`/`--tlight` not used, exposure-locked stepping without
Ethernet) and the firmware each light-controller answer needs (1.33 for exposure-locked, 2.2 for skipping with it).
Which controller and firmware a partner rig has is not known yet (ticket 5818); COT does not check it.

## Artifact

`launch_args.txt`: one line starting with `magician_grabber`. Free-text answers (ports, addresses, stream names) are
written as one shell word each (`shlex.quote`), because the operator pastes the line into a shell; ordinary values stay
unchanged. For example

```
magician_grabber --camera --distance --stream --fps 25.0 --exposure 650 --rlight --ethernet --skip 5 --forever
```

## Commands fired on deploy

None except one note with the path of `launch_args.txt`. The node has no ROS parameters and no services, so COT cannot
set anything on a running node and never starts or restarts it. Restart the node with the new flags.

## Evidence

| Statement | Evidence |
|---|---|
| The node is configured by command-line flags only; it declares no parameters and creates no services | **Code** (`parse_arguments`, `ros_magician_grabber.cpp`) |
| Defaults, the 750 µs exposure limit, the flags the node ignores | **Code** |
| The flags work as described when the node is started with them | Implemented, not **Verified** (ROADMAP Q2-E) |

## How to contribute

1. **Edit `compute.py`** — add or modify the logic in `run(answers)` that derives values from questionnaire answers. The function must return a flat `dict` of `str | int | float | bool` values, set only for an answer the use case gave.
2. **Edit `generate_config.py`** — add the command-line flag to `generate_launch_args(outputs)`. A flag must exist in `parse_arguments` of the Grabber; `tests/test_upstream_artifacts.py` checks this against the repository next to COT.
3. Test by running:
   ```
   python -m modules.grabber.compute <path/to/use_case.json> <output_dir>
   ```
4. Check the generated `result.json` and `launch_args.txt` in `<output_dir>`.
