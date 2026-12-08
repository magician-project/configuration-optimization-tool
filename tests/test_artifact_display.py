"""
Showing the generated configuration files in the GUI (ticket 17): the listing logic without Qt and
the Artifacts tab of the module detail dialog.
"""

from datetime import datetime, timezone

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton, QTabWidget, QToolButton

from app.engine.artifact_listing import RUNTIME_ARTIFACT_NAME, list_artifacts, read_artifact
from app.engine.questionnaire_engine import apply_impacts_to_modules, compute_impacts
from app.engine.result_freshness import answers_fingerprint
from app.engine.runtime_deploy import ARTIFACT_FILENAME, RUNTIME_MODULES
from app.models.questionnaire import QuestionnaireAnswers
from app.models.use_case import ComputeResult, UseCase
from app.storage import json_store
from gui.components.module_detail import ModuleDetail
from test_runtime_deploy import _use_case as runtime_use_case


def _use_case() -> UseCase:
    now = datetime.now(timezone.utc).isoformat()
    uc = UseCase(
        id="artifacts", name="Artifacts", created_at=now, updated_at=now,
        answers=QuestionnaireAnswers(q_pipeline="both", q3_additional_sensors=["tactile"]),
    )
    apply_impacts_to_modules(uc, compute_impacts(uc.answers, module_answers={}))
    return uc


def _compute(uc: UseCase, module_id: str, artifacts=None, outputs=None) -> None:
    ms = uc.modules[module_id]
    ms.compute_result = ComputeResult(
        module_id=module_id, success=True, outputs=outputs or {}, artifacts=artifacts or {},
    )
    ms.computed_answers_fingerprint = answers_fingerprint(uc, module_id)
    ms.status = "computed"


def _grabber_files(tmp_path, uc: UseCase) -> dict:
    params = tmp_path / "params.yaml"
    params.write_text("grabber:\n  fps: 30  # frames\n", encoding="utf-8")
    args = tmp_path / "launch_args.txt"
    args.write_text("--fps 30 --exposure 1200\n", encoding="utf-8")
    artifacts = {"params_yaml": str(params), "launch_args": str(args)}
    _compute(uc, "grabber", artifacts)
    return artifacts


# --- Listing logic ----------------------------------------------------------------------------

def test_a_module_without_compute_result_has_no_listing():
    assert list_artifacts(_use_case(), "grabber") is None


def test_the_listing_gives_name_path_type_and_whether_the_file_exists(tmp_path):
    uc = _use_case()
    files = _grabber_files(tmp_path, uc)
    (tmp_path / "live_config.json").write_text("{}", encoding="utf-8")
    uc.modules["grabber"].compute_result.artifacts["live_config"] = str(tmp_path / "live_config.json")
    uc.modules["grabber"].compute_result.artifacts["gone"] = str(tmp_path / "gone.yaml")

    entries = {e.name: e for e in list_artifacts(uc, "grabber").entries}

    assert entries["params_yaml"].path == files["params_yaml"]
    assert [(e.kind, e.exists) for e in entries.values()] == [
        ("yaml", True), ("text", True), ("json", True), ("yaml", False),
    ]
    assert not any(e.out_of_date for e in entries.values())


def test_results_are_flagged_when_the_answers_changed_after_compute(tmp_path):
    uc = _use_case()
    _grabber_files(tmp_path, uc)
    uc.answers = QuestionnaireAnswers(q_pipeline="inspection")

    assert all(e.out_of_date for e in list_artifacts(uc, "grabber").entries)


def test_retrain_notice_is_listed_without_any_artifacts():
    uc = _use_case()
    _compute(uc, "tactile_sensor", outputs={"retrain_required": 1})

    listing = list_artifacts(uc, "tactile_sensor")

    assert listing.entries == []
    assert listing.retrain_required and listing.retrain_hint


def test_no_retrain_notice_when_retraining_is_not_required():
    uc = _use_case()
    _compute(uc, "tactile_sensor", outputs={"retrain_required": 0})

    assert not list_artifacts(uc, "tactile_sensor").retrain_required


@pytest.mark.parametrize("module_id", RUNTIME_MODULES)
def test_the_shared_runtime_params_is_listed_for_each_grinding_tile_once_deployed(tmp_path, module_id):
    uc = runtime_use_case()
    runtime_file = tmp_path / ARTIFACT_FILENAME
    runtime_file.write_text("runtime: {}\n", encoding="utf-8")
    uc.modules[module_id].deployed_at = "2026-01-01T00:00:00+00:00"

    listing = list_artifacts(uc, module_id, str(tmp_path))

    [entry] = listing.entries
    assert (entry.name, entry.path, entry.exists, entry.shared_runtime) == (
        RUNTIME_ARTIFACT_NAME, str(runtime_file), True, True,
    )
    assert "whole IIT grinding runtime" in listing.runtime_note


def test_the_shared_runtime_params_is_listed_when_the_file_exists_without_a_deploy_date(tmp_path):
    uc = runtime_use_case()
    assert list_artifacts(uc, "dmp", str(tmp_path)).entries == []

    (tmp_path / ARTIFACT_FILENAME).write_text("runtime: {}\n", encoding="utf-8")

    assert [e.name for e in list_artifacts(uc, "dmp", str(tmp_path)).entries] == [RUNTIME_ARTIFACT_NAME]


def test_saving_the_questionnaire_keeps_when_a_module_was_deployed():
    uc = runtime_use_case()
    uc.modules["dmp"].deployed_at = "2026-01-01T00:00:00+00:00"

    apply_impacts_to_modules(uc, compute_impacts(uc.answers, uc.module_answers))

    assert uc.modules["dmp"].deployed_at == "2026-01-01T00:00:00+00:00"
    assert uc.modules["cartesian_controller"].deployed_at is None


def test_the_shared_runtime_params_is_stale_after_a_compute_that_followed_the_deploy(tmp_path):
    uc = runtime_use_case()
    (tmp_path / ARTIFACT_FILENAME).write_text("runtime: {}\n", encoding="utf-8")
    for m in RUNTIME_MODULES:
        uc.modules[m].computed_at = "2026-01-01T10:00:00+00:00"
        uc.modules[m].deployed_at = "2026-01-01T11:00:00+00:00"
    assert not list_artifacts(uc, "dmp", str(tmp_path)).entries[0].out_of_date

    # A new compute of the Cartesian Controller matches its answers again, but the file holds the old result.
    uc.modules["cartesian_controller"].computed_at = "2026-01-01T12:00:00+00:00"

    assert list_artifacts(uc, "dmp", str(tmp_path)).entries[0].out_of_date

    for m in RUNTIME_MODULES:
        uc.modules[m].deployed_at = "2026-01-01T13:00:00+00:00"   # redeployed

    assert not list_artifacts(uc, "dmp", str(tmp_path)).entries[0].out_of_date


def test_the_shared_runtime_params_is_not_found_or_out_of_date_without_an_error(tmp_path):
    uc = runtime_use_case()
    uc.modules["dmp"].deployed_at = "2026-01-01T00:00:00+00:00"
    uc.module_answers["cartesian_controller"]["reach_duration_s"] = 99.0

    [entry] = list_artifacts(uc, "dmp", str(tmp_path)).entries

    assert not entry.exists and entry.out_of_date


def test_reading_a_missing_file_gives_none(tmp_path):
    uc = _use_case()
    _compute(uc, "grabber", {"params_yaml": str(tmp_path / "gone.yaml")})

    assert read_artifact(list_artifacts(uc, "grabber").entries[0]) is None


# --- Artifacts tab ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _dialog(uc: UseCase, module_id: str, runtime_dir=None) -> ModuleDetail:
    return ModuleDetail(uc.modules[module_id], artifacts=list_artifacts(uc, module_id, runtime_dir))


def _tab_titles(dlg: ModuleDetail) -> list:
    tabs = dlg.findChild(QTabWidget)
    return [tabs.tabText(i) for i in range(tabs.count())]


def _toggle(dlg: ModuleDetail, name: str) -> QToolButton:
    return dlg.findChild(QToolButton, f"toggle_{name}")


def _viewer(dlg: ModuleDetail, name: str) -> QPlainTextEdit:
    return dlg.findChild(QPlainTextEdit, f"viewer_{name}")


def _press(dlg: ModuleDetail, action: str, name: str) -> None:
    dlg.findChild(QPushButton, f"{action}_{name}").click()


def test_the_artifacts_tab_appears_once_the_module_is_computed(qapp, tmp_path):
    uc = _use_case()
    assert "Artifacts" not in _tab_titles(ModuleDetail(uc.modules["grabber"]))

    _grabber_files(tmp_path, uc)

    assert _tab_titles(_dialog(uc, "grabber"))[-2:] == ["Artifacts", "Documentation"]


def test_a_block_unfolds_to_show_the_file_read_only_with_yaml_highlighting(qapp, tmp_path):
    uc = _use_case()
    _grabber_files(tmp_path, uc)
    dlg = _dialog(uc, "grabber")
    viewer = _viewer(dlg, "params_yaml")
    assert viewer.isHidden()

    _toggle(dlg, "params_yaml").click()

    assert not viewer.isHidden()
    assert viewer.isReadOnly()
    assert "fps: 30" in viewer.toPlainText()
    assert viewer.document().firstBlock().layout().formats()

    _toggle(dlg, "params_yaml").click()

    assert viewer.isHidden()


def test_launch_args_starts_unfolded_as_plain_monospace_text(qapp, tmp_path):
    uc = _use_case()
    _grabber_files(tmp_path, uc)
    dlg = _dialog(uc, "grabber")

    viewer = _viewer(dlg, "launch_args")

    assert not viewer.isHidden()
    assert viewer.toPlainText() == "--fps 30 --exposure 1200"
    assert not viewer.document().firstBlock().layout().formats()
    assert viewer.font().family() == QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    assert _viewer(dlg, "params_yaml").isHidden()


def test_copy_puts_the_file_on_the_clipboard(qapp, tmp_path):
    uc = _use_case()
    files = _grabber_files(tmp_path, uc)
    dlg = _dialog(uc, "grabber")

    _press(dlg, "copy", "params_yaml")

    assert QApplication.clipboard().text() == open(files["params_yaml"], encoding="utf-8").read()


def test_save_as_writes_a_copy_of_the_file(qapp, tmp_path, monkeypatch):
    from gui.components import artifacts_tab

    uc = _use_case()
    files = _grabber_files(tmp_path, uc)
    target = tmp_path / "saved.yaml"
    monkeypatch.setattr(artifacts_tab.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    dlg = _dialog(uc, "grabber")

    _press(dlg, "save", "params_yaml")

    assert target.read_text(encoding="utf-8") == open(files["params_yaml"], encoding="utf-8").read()


def test_cancelling_save_as_writes_nothing(qapp, tmp_path, monkeypatch):
    from gui.components import artifacts_tab

    uc = _use_case()
    _grabber_files(tmp_path, uc)
    monkeypatch.setattr(artifacts_tab.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    dlg = _dialog(uc, "grabber")

    _press(dlg, "save", "params_yaml")

    assert sorted(p.name for p in tmp_path.iterdir()) == ["launch_args.txt", "params.yaml"]


def test_a_file_that_vanished_after_the_listing_is_shown_as_not_found_when_copied(qapp, tmp_path):
    uc = _use_case()
    _grabber_files(tmp_path, uc)
    dlg = _dialog(uc, "grabber")
    (tmp_path / "params.yaml").unlink()
    assert "Not found" not in [lbl.text() for lbl in dlg.findChildren(QLabel)]

    _press(dlg, "copy", "params_yaml")   # not an error either

    assert not _viewer(dlg, "params_yaml").isHidden()
    assert "not found" in _viewer(dlg, "params_yaml").toPlainText().lower()


def test_a_missing_file_is_tagged_not_found_and_cannot_be_unfolded_or_copied(qapp, tmp_path):
    uc = _use_case()
    files = _grabber_files(tmp_path, uc)
    (tmp_path / "params.yaml").unlink()
    _compute(uc, "grabber", files)

    dlg = _dialog(uc, "grabber")

    assert "Not found" in [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert not _toggle(dlg, "params_yaml").isEnabled()
    assert not dlg.findChild(QPushButton, "copy_params_yaml").isEnabled()
    assert not dlg.findChild(QPushButton, "save_params_yaml").isEnabled()
    assert _toggle(dlg, "launch_args").isEnabled()


def test_out_of_date_results_are_flagged(qapp, tmp_path):
    uc = _use_case()
    _grabber_files(tmp_path, uc)
    uc.modules["grabber"].computed_answers_fingerprint = None

    labels = [lbl.text() for lbl in _dialog(uc, "grabber").findChildren(QLabel)]

    assert "Out of date: compute again" in labels


def test_the_retrain_banner_is_shown_for_a_module_without_files(qapp):
    uc = _use_case()
    _compute(uc, "tactile_sensor", outputs={"retrain_required": 1})
    dlg = _dialog(uc, "tactile_sensor")

    banner = dlg.findChild(QLabel, "retrain_banner")

    assert banner is not None and "Retraining required" in banner.text()
    assert "did not generate configuration files" in " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))


@pytest.mark.parametrize("module_id", RUNTIME_MODULES)
def test_the_grinding_tiles_show_the_shared_params_with_a_note_after_deploy(qapp, tmp_path, module_id):
    uc = runtime_use_case()
    (tmp_path / ARTIFACT_FILENAME).write_text("iit_runtime:\n  ros__parameters: {}\n", encoding="utf-8")
    uc.modules[module_id].deployed_at = "2026-01-01T00:00:00+00:00"
    dlg = _dialog(uc, module_id, str(tmp_path))

    _toggle(dlg, RUNTIME_ARTIFACT_NAME).click()

    assert "iit_runtime" in _viewer(dlg, RUNTIME_ARTIFACT_NAME).toPlainText()
    assert "whole IIT grinding runtime" in " ".join(lbl.text() for lbl in dlg.findChildren(QLabel))


def test_the_shared_runtime_params_says_to_compute_and_deploy_again_when_out_of_date(qapp, tmp_path):
    uc = runtime_use_case()
    (tmp_path / ARTIFACT_FILENAME).write_text("runtime: {}\n", encoding="utf-8")
    uc.modules["dmp"].deployed_at = "2026-01-01T00:00:00+00:00"
    uc.module_answers["cartesian_controller"]["reach_duration_s"] = 99.0

    labels = [lbl.text() for lbl in _dialog(uc, "dmp", str(tmp_path)).findChildren(QLabel)]

    assert "Out of date: compute and deploy again" in labels
    assert "Out of date: compute again" not in labels


def test_the_shared_runtime_params_says_to_deploy_again_when_it_vanished(qapp, tmp_path):
    uc = runtime_use_case()
    runtime_file = tmp_path / ARTIFACT_FILENAME
    runtime_file.write_text("runtime: {}\n", encoding="utf-8")
    dlg = _dialog(uc, "dmp", str(tmp_path))
    runtime_file.unlink()

    _press(dlg, "copy", RUNTIME_ARTIFACT_NAME)

    assert "Deploy the runtime again" in _viewer(dlg, RUNTIME_ARTIFACT_NAME).toPlainText()


def test_refresh_adds_the_tab_after_a_compute_run(qapp, tmp_path):
    uc = _use_case()
    dlg = ModuleDetail(uc.modules["grabber"])
    _grabber_files(tmp_path, uc)

    dlg.refresh(uc.modules["grabber"], artifacts=list_artifacts(uc, "grabber"))
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)   # drop the replaced tabs

    assert "Artifacts" in _tab_titles(dlg)


# --- UseCasePage wiring -----------------------------------------------------------------------

def test_the_page_refreshes_the_open_dialog_with_the_artifacts_of_a_new_compute_run(qapp, tmp_path, monkeypatch):
    from gui.pages.use_case_page import UseCasePage

    monkeypatch.setattr(json_store, "_DATA_DIR", str(tmp_path / "data"))
    uc = _use_case()
    json_store.save(uc)
    page = UseCasePage("artifacts")
    dlg = ModuleDetail(page._use_case.modules["grabber"])
    page._active_detail_dlg = dlg
    assert "Artifacts" not in _tab_titles(dlg)

    _grabber_files(tmp_path, page._use_case)
    page._refresh_open_dialog("grabber")
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert "Artifacts" in _tab_titles(dlg)
