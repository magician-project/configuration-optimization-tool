"""
Impedance Controller — compute.py

Resolves the startup configuration of the Impedance Controller of the IIT grinding runtime:
gains, limits and thresholds, with the spec defaults for anything not answered.
`control_rate_hz` is shared: it is owned by the Cartesian Controller and read from there.
The measured wrench is a required capability: its source and topic are answered here. A missing or
invalid source blocks deployment, which the runtime deploy step checks live (app/engine/runtime_deploy.py).

Usage (called by compute_runner.py as a subprocess):
    python -m modules.impedance_controller.compute <use_case_json_path> <output_dir>
"""

import json
import os
import sys
from datetime import datetime, timezone

from app.engine.module_config import control_rate_blockers, drop_invalid_control_rate, number_values
from app.engine.module_dependencies import GRABBER_WRENCH_TOPIC, default_wrench_source
from app.engine.schema import IMPEDANCE_CONTROLLER_CONFIG
from app.engine.shared_parameters import answers_with_shared

_STARTUP_NOTE = (
    "startup configuration: the grinding runtime must be restarted for changes to take effect; "
    "COT does not tune it live"
)
_RECIPE_NOTE = (
    "COT cannot verify the gains and force limits against the material and tool: "
    "use a validated material-tool recipe and do not infer gains from the material category"
)


def run(answers: dict) -> dict:
    """Flat str/int/float outputs: every answer, or its spec default when unanswered.

    An invalid control rate is left out (and blocks deployment) instead of being written.
    The measured wrench topic is written once the source is known: the Grabber falls back to its
    default topic, an external source has none until it is entered.
    """
    outputs: dict = drop_invalid_control_rate(number_values(IMPEDANCE_CONTROLLER_CONFIG, answers))
    # Unanswered means off until IIT confirms the default.
    outputs["force_sync_enabled"] = answers.get("force_sync_enabled", "no") == "yes"
    topic = str(answers.get("measured_wrench_topic") or "").strip()
    source = answers.get("measured_wrench_source") or default_wrench_source(
        answers.get("q_pipeline"), answers.get("q3_additional_sensors")
    )
    if source == "grabber":
        topic = topic or GRABBER_WRENCH_TOPIC
    if topic:
        outputs["measured_wrench_topic"] = topic
    return outputs


def deploy_blockers(answers: dict) -> list:
    """Human-readable reasons this configuration must not be deployed yet.

    Covers the module's own answers only. The required-capability blockers depend on the pipeline
    selection and the declared external sources, which change after compute, so the deploy step
    evaluates them live (UseCasePage._deploy_runtime).
    """
    return control_rate_blockers(IMPEDANCE_CONTROLLER_CONFIG, answers)


def notes(answers: dict) -> list:
    """Things to know before deploying that do not block it."""
    return [_STARTUP_NOTE, _RECIPE_NOTE]


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: python -m modules.impedance_controller.compute <use_case_json> <output_dir>", file=sys.stderr)
        sys.exit(1)

    use_case_path = sys.argv[1]
    output_dir = sys.argv[2]

    with open(use_case_path, encoding="utf-8") as f:
        use_case = json.load(f)

    answers = {
        **use_case.get("answers", {}),
        **answers_with_shared("impedance_controller", use_case.get("module_answers", {})),
    }

    print(f"[impedance_controller] Computing configuration for use case: {use_case.get('name', '?')}")
    outputs = run(answers)

    result = {
        "module_id": "impedance_controller",
        "success": True,
        "outputs": outputs,
        "error": None,
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "deploy_blockers": deploy_blockers(answers),
        "notes": notes(answers),
    }

    os.makedirs(output_dir, exist_ok=True)
    out_path = os.path.join(output_dir, "result.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2)

    print(f"[impedance_controller] Result written to {out_path}")
    for k, v in outputs.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
