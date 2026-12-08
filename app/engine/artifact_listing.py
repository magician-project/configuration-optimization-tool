"""
artifact_listing.py

What the GUI shows of the configuration files a module generated, without any Qt: per module the
artifacts of its compute result (name, path, type, whether the file still exists, whether it is
out of date), the shared ``params.yaml`` of the IIT grinding runtime, and the retrain notice.

Compute writes the files and stores their paths in ``ComputeResult.artifacts``; a new compute run
overwrites them, and a stored path can point to a file that was moved or deleted. Neither is an
error here: the entry says so and the GUI shows it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional

from app.engine.result_freshness import is_out_of_date
from app.engine.runtime_deploy import ARTIFACT_FILENAME, RUNTIME_MODULES, is_runtime_module
from app.models.use_case import ModuleState, UseCase

RUNTIME_ARTIFACT_NAME = "runtime_params_yaml"
RUNTIME_NOTE = (
    "This file applies to the whole IIT grinding runtime (DMP, Cartesian Controller and "
    "Impedance Controller), not only to this module."
)

# Why a module asks for retraining and how to start it. COT does not run the training itself.
_RETRAIN_HINTS = {
    "vision_classifier": (
        "A dataset directory is configured and no existing model checkpoint was found. "
        "Train a new model with: python trainMagicianVisionClassifierTorch.py training_config.json"
    ),
    "tactile_sensor": (
        "The configured materials or defect types need a newly trained model. "
        "The training pipeline is not connected to COT yet (modules/tactile_sensor/train.py)."
    ),
}
_DEFAULT_RETRAIN_HINT = "This configuration needs a newly trained model."

_KINDS = {".yaml": "yaml", ".yml": "yaml", ".json": "json"}


@dataclass(frozen=True)
class ArtifactEntry:
    name: str
    path: str
    kind: str                       # "yaml" | "json" | "text"
    exists: bool
    out_of_date: bool = False
    shared_runtime: bool = False    # the params.yaml of the whole runtime, not of this module alone

    @property
    def filename(self) -> str:
        return os.path.basename(self.path)


@dataclass(frozen=True)
class ArtifactListing:
    entries: List[ArtifactEntry] = field(default_factory=list)
    retrain_required: bool = False
    retrain_hint: str = ""
    runtime_note: str = ""


def artifact_kind(path: str) -> str:
    return _KINDS.get(os.path.splitext(path)[1].lower(), "text")


def list_artifacts(use_case: UseCase, module_id: str, runtime_dir: Optional[str] = None) -> Optional[ArtifactListing]:
    """The artifacts to show for ``module_id``; None while it has no compute result.

    ``runtime_dir`` is where the runtime deploy writes its ``params.yaml``
    (``json_store.runtime_deploy_dir``).
    """
    module = use_case.modules.get(module_id)
    if module is None or module.compute_result is None:
        return None
    result = module.compute_result

    stale = is_out_of_date(use_case, module_id)
    entries = [
        ArtifactEntry(name, path, artifact_kind(path), os.path.isfile(path), out_of_date=stale)
        for name, path in result.artifacts.items()
    ]

    runtime_note = ""
    if is_runtime_module(module_id):
        runtime_note = RUNTIME_NOTE
        shared = _runtime_entry(use_case, module, runtime_dir)
        if shared is not None:
            entries.append(shared)

    retrain = result.outputs.get("retrain_required") == 1
    return ArtifactListing(
        entries=entries,
        retrain_required=retrain,
        retrain_hint=_RETRAIN_HINTS.get(module_id, _DEFAULT_RETRAIN_HINT) if retrain else "",
        runtime_note=runtime_note,
    )


def _runtime_entry(use_case: UseCase, module: ModuleState, runtime_dir: Optional[str]) -> Optional[ArtifactEntry]:
    if runtime_dir is None:
        return None
    path = os.path.join(runtime_dir, ARTIFACT_FILENAME)
    # The file only exists after a successful Deploy. A module never deployed and without the file has
    # nothing to show; the file itself counts too, as deployed_at is missing in data saved before it was kept.
    if not module.deployed_at and not os.path.isfile(path):
        return None
    # The file combines the results of all three runtime modules: it is stale when one of them changed
    # since, or was computed again after the last Deploy (a new result matches its answers, but the
    # file still holds the old one until the next Deploy).
    stale = any(is_out_of_date(use_case, m) for m in RUNTIME_MODULES) or any(
        module.deployed_at and (use_case.modules[m].computed_at or "") > module.deployed_at
        for m in RUNTIME_MODULES
    )
    return ArtifactEntry(
        RUNTIME_ARTIFACT_NAME, path, artifact_kind(path), os.path.isfile(path),
        out_of_date=stale, shared_runtime=True,
    )


def read_artifact(entry: ArtifactEntry) -> Optional[str]:
    """The text of the file, or None when it is missing or cannot be read."""
    try:
        with open(entry.path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None
