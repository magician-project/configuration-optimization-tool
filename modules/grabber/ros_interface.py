"""
Grabber — ros_interface.py

The magician_grabber node is configured by command-line flags only (parse_arguments); it
declares no ROS parameters and creates no services. Nothing can be set on a running node.

COT therefore hands the configuration over as the launch_args.txt artifact and returns a single
"note" command that points to it. The operator starts the node with those flags:
    ros2 run rclcpp_magician_grabber magician_grabber <flags in launch_args.txt>
"""

from typing import List
from app.models.use_case import ROS2Command

# ROS 2 node name for the Grabber
_NODE = "/magician_grabber"


def get_commands(outputs: dict) -> List[ROS2Command]:
    """Returns the note that surfaces where launch_args.txt is; the Grabber has no live commands."""
    launch_args = outputs.get("artifacts", {}).get("launch_args", "")
    if not launch_args:
        return []
    return [ROS2Command(
        type="note",
        node=_NODE,
        param_name="launch_args_path",
        value=launch_args,
    )]
