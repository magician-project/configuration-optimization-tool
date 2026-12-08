"""
ModuleDetail — modal dialog showing a single module's impacts, flags,
and action buttons (Acknowledge, Validate, Compute, Deploy).

Lifecycle buttons shown based on module status:
  ok              → (Ready to validate) Acknowledge flags → Mark Validated
  needs_action    → Acknowledge flags → Mark Validated
  validated       → Compute
  computed        → Deploy
  computing       → (progress, no buttons)
  compute_failed  → Retry Compute
  deployed        → Re-deploy
  deploy_failed   → Re-deploy
  out_of_scope    → (module not in the use case's default module set — no buttons)
  not_assessed    → (pipeline selection unanswered — no buttons)
"""

from __future__ import annotations

import copy
from typing import List, Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QWidget, QFrame, QTabWidget, QTextBrowser,
)
from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices

from app.engine.artifact_listing import ArtifactListing
from app.engine.module_dependencies import ExternalInputRequirement
from app.engine.module_registry import heading_anchor, load_module_readme, resolve_readme_link
from app.engine.runtime_deploy import is_runtime_module
from app.engine.shared_parameters import without_shared
from app.models.use_case import ModuleState
from gui.components.artifacts_tab import ArtifactsTab
from gui.components.external_inputs import ExternalInputForm

_ACTION_COLOURS = {
    "retrain":     ("#7c3aed", "#ede9fe"),   # purple
    "reconfigure": ("#ea580c", "#ffedd5"),   # orange
    "review":      ("#6b7280", "#f3f4f6"),   # gray
}

_FLAG_STYLES = {
    "error":          ("#fca5a5", "#991b1b"),
    "warning":        ("#fcd34d", "#92400e"),
    "human_oversight": ("#99f6e4", "#0f766e"),
}

_STATUS_STYLE = {
    "ok":            ("Ready to validate", "#dbeafe", "#1e40af"),
    "not_assessed":  ("Not assessed — choose a pipeline selection first", "#f3f4f6", "#4b5563"),
    "needs_action":  ("Action required", "#fef3c7", "#92400e"),
    "validated":     ("Validated — ready to compute", "#d1fae5", "#065f46"),
    "computing":     ("Computing…", "#dbeafe", "#1e40af"),
    "computed":      ("Computed — ready to deploy", "#d1fae5", "#065f46"),
    "compute_failed": ("Compute failed", "#fee2e2", "#991b1b"),
    "deploying":     ("Deploying…", "#dbeafe", "#1e40af"),
    "deployed":      ("Deployed", "#d1fae5", "#065f46"),
    "deploy_failed": ("Deploy failed", "#fee2e2", "#991b1b"),
    "out_of_scope":  ("Out of scope for this pipeline selection", "#e5e7eb", "#4b5563"),
}


class ModuleDetail(QDialog):
    # Emitted when user requests an action; parent handles async work
    action_requested = Signal(str, str)   # (module_id, action)
    # action: "acknowledge" | "validate" | "compute" | "deploy"
    # Emitted when module-specific config fields are changed and saved
    module_config_changed = Signal(str, dict)  # (module_id, config_dict)
    # Emitted when the partner saves the external source for an input requirement
    external_source_changed = Signal(str, dict)  # (dependency_id, ExternalSource fields)

    def __init__(
        self, module: ModuleState, module_config: dict = None,
        external_inputs: Optional[List[ExternalInputRequirement]] = None, parent=None,
        general_answers: Optional[dict] = None, shared_answers: Optional[dict] = None,
        artifacts: Optional[ArtifactListing] = None,
    ) -> None:
        super().__init__(parent)
        self._module = module
        self._artifacts = artifacts
        self._module_config: dict = without_shared(module.module_id, module_config or {})
        # Values of parameters another module owns: shown read-only, never stored for this module.
        self._shared_answers: dict = dict(shared_answers or {})
        self._external_inputs: List[ExternalInputRequirement] = list(external_inputs or [])
        self._general_answers: dict = dict(general_answers or {})
        # The flags must be looked at before they can be acknowledged
        self._flags_seen = False
        self._ack_btn: Optional[QPushButton] = None
        self.setWindowTitle(module.module_name)
        self.setMinimumSize(640, 560)
        self.setModal(True)
        self._build_ui()

    def _build_tabbed_ui(self, root: QVBoxLayout) -> None:
        """Tabs: Module Configuration (only with a config schema) | Impacts & Flags | Artifacts (once computed) | Documentation."""
        from app.engine.schema import (
            CARTESIAN_CONTROLLER_CONFIG, DMP_CONFIG, ERGODIC_CONTROL_CONFIG, GRABBER_CONFIG,
            IMPEDANCE_CONTROLLER_CONFIG, LOCALISER_CONFIG, MOTION_PLANNER_CONFIG, VISION_CLASSIFIER_CONFIG,
        )
        from gui.components.questionnaire_form import QuestionnaireForm

        _MODULE_CONFIGS = {
            "vision_classifier": VISION_CLASSIFIER_CONFIG,
            "ergodic_control":   ERGODIC_CONTROL_CONFIG,
            "grabber":           GRABBER_CONFIG,
            "localiser":         LOCALISER_CONFIG,
            "motion_planning":   MOTION_PLANNER_CONFIG,
            "dmp":               DMP_CONFIG,
            "cartesian_controller": CARTESIAN_CONTROLLER_CONFIG,
            "impedance_controller": IMPEDANCE_CONTROLLER_CONFIG,
        }
        config_questions = _MODULE_CONFIGS.get(self._module.module_id, [])

        tabs = QTabWidget()

        # Impacts & Flags (existing dynamic content); added after the configuration tab
        impacts_tab = QWidget()
        impacts_layout = QVBoxLayout(impacts_tab)
        impacts_layout.setContentsMargins(0, 4, 0, 0)
        self._insert_dynamic_widgets(impacts_layout)

        # Tab 1: Module Configuration
        if config_questions:
            config_tab = QWidget()
            config_layout = QVBoxLayout(config_tab)
            config_layout.setContentsMargins(0, 4, 0, 4)
            config_layout.setSpacing(8)

            info = QLabel(
                "Configure this module below. "
                "Changes are saved immediately and re-evaluated on the next questionnaire save."
            )
            info.setWordWrap(True)
            info.setStyleSheet("color: #6b7280; font-size: 11px; padding: 4px 0;")
            config_layout.addWidget(info)

            self._config_form = QuestionnaireForm(questions=config_questions, general_answers=self._general_answers)
            self._config_form.load_answers({**self._module_config, **self._shared_answers})
            self._config_form.answers_changed.connect(self._on_config_changed)
            self._config_form.help_link_requested.connect(self._on_help_link_requested)
            config_layout.addWidget(self._config_form, stretch=1)

            # Save button
            save_bar = QHBoxLayout()
            save_bar.addStretch()
            save_btn = QPushButton("Save Configuration")
            save_btn.setStyleSheet(
                "background: #162759; color: white; padding: 5px 16px; "
                "border-radius: 4px; font-weight: bold; border: none;"
            )
            save_btn.clicked.connect(self._save_config)
            save_bar.addWidget(save_btn)
            config_layout.addLayout(save_bar)

            tabs.addTab(config_tab, "Module Configuration")

        unacked = self._unacknowledged_flags()
        flags_index = tabs.addTab(impacts_tab, f"Impacts && Flags ({unacked})" if unacked else "Impacts && Flags")
        if unacked:
            tabs.tabBar().setTabTextColor(flags_index, QColor("#b45309"))
        self._flags_tab = impacts_tab

        # Artifacts: the generated files, once the module has a compute result
        if self._artifacts is not None:
            tabs.addTab(ArtifactsTab(self._artifacts), "Artifacts")

        # Documentation (module README, also for out-of-scope modules)
        docs = QTextBrowser()
        docs.setOpenLinks(False)
        docs.setMarkdown(load_module_readme(self._module.module_id))
        docs.anchorClicked.connect(lambda url, d=docs: self._open_doc_link(d, url))
        tabs.addTab(docs, "Documentation")
        self._tabs = tabs
        self._docs = docs
        root.addWidget(tabs, stretch=1)

        root.addWidget(self._build_footer())

        self._flags_seen = self._flags_seen or tabs.currentWidget() is impacts_tab
        tabs.currentChanged.connect(self._on_tab_changed)
        self._update_acknowledge_button()

    def _unacknowledged_flags(self) -> int:
        return sum(1 for f in self._module.flags if not f.acknowledged)

    def _on_tab_changed(self, _index: int) -> None:
        if self._tabs.currentWidget() is self._flags_tab:
            self._flags_seen = True
        self._update_acknowledge_button()

    def _update_acknowledge_button(self) -> None:
        if self._ack_btn is None:
            return
        n = self._unacknowledged_flags()
        verb = "Acknowledge" if self._flags_seen else "Review"
        self._ack_btn.setText(f"{verb} {n} flag(s)")

    def _on_acknowledge_clicked(self) -> None:
        if not self._flags_seen:
            self._tabs.setCurrentWidget(self._flags_tab)
            return
        self.action_requested.emit(self._module.module_id, "acknowledge")

    def show_documentation(self, anchor: Optional[str] = None) -> None:
        """Switch to the Documentation tab, scrolled to the README section `anchor` if it exists."""
        self._tabs.setCurrentWidget(self._docs)
        if anchor:
            self._scroll_to_heading(self._docs, anchor)

    @staticmethod
    def _scroll_to_heading(docs: QTextBrowser, anchor: str) -> None:
        # Qt's markdown import creates no anchors for headings, so match them by GitHub-style slug.
        block = docs.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() and heading_anchor(block.text()) == anchor:
                cursor = docs.textCursor()
                cursor.setPosition(block.position())
                docs.setTextCursor(cursor)
                docs.ensureCursorVisible()
                bar = docs.verticalScrollBar()
                bar.setValue(bar.value() + docs.cursorRect().top())
                return
            block = block.next()
        docs.scrollToAnchor(anchor)

    def _open_doc_link(self, docs: QTextBrowser, url: QUrl) -> None:
        href = url.toString()
        if href.startswith("#"):
            self._scroll_to_heading(docs, href[1:])
            return
        if url.scheme().lower() in {"http", "https"}:
            QDesktopServices.openUrl(url)
            return
        target = resolve_readme_link(self._module.module_id, href)
        if target is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _on_help_link_requested(self, module_id: str, anchor: str) -> None:
        if module_id == self._module.module_id:
            self.show_documentation(anchor)

    def _on_config_changed(self, config: dict) -> None:
        self._module_config = without_shared(self._module.module_id, config)

    def _save_config(self) -> None:
        # Deep copy: the form keeps editing its own (nested) answers after this save.
        self.module_config_changed.emit(self._module.module_id, copy.deepcopy(self._module_config))
        # Brief visual feedback via window title flash
        orig = self.windowTitle()
        self.setWindowTitle(f"{orig}  ✓ saved")
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, lambda: self.setWindowTitle(orig))

    def refresh(
        self, module: ModuleState, external_inputs: Optional[List[ExternalInputRequirement]] = None,
        artifacts: Optional[ArtifactListing] = None,
    ) -> None:
        """Update the dialog in-place after an action has been taken."""
        self._module = module
        self._external_inputs = list(external_inputs or [])
        self._artifacts = artifacts
        root = self.layout()
        previous_tab = self._tabs.currentIndex()
        was_last = previous_tab == self._tabs.count() - 1

        # Items: 0=header(layout), 1=desc, 2=tabs, 3=footer. Remove tabs + footer, rebuild.
        for idx in (3, 2):
            item = root.takeAt(idx)
            if item and item.widget():
                item.widget().deleteLater()
        self._build_tabbed_ui(root)
        # The Artifacts tab appears after a compute run; Documentation stays the last tab.
        self._tabs.setCurrentIndex(self._tabs.count() - 1 if was_last else min(previous_tab, self._tabs.count() - 1))

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Header (static — never changes)
        header = QHBoxLayout()
        title = QLabel(self._module.module_name)
        title.setStyleSheet("font-size: 18px; font-weight: bold;")
        header.addWidget(title)
        sub = QLabel(f"<small style='color:#6b7280'>{self._module.module_id}</small>")
        sub.setTextFormat(Qt.TextFormat.RichText)
        header.addWidget(sub)
        header.addStretch()
        root.addLayout(header)

        desc = QLabel(self._module.description)
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #6b7280; font-size: 12px;")
        root.addWidget(desc)

        self._build_tabbed_ui(root)

    def _insert_dynamic_widgets(self, root) -> None:
        """Build (or rebuild) status banner + scroll area."""
        # Status banner
        status_text, bg, fg = _STATUS_STYLE.get(
            self._module.status, ("Unknown", "#f3f4f6", "#374151")
        )
        banner = QLabel(f"Status: {status_text}")
        banner.setStyleSheet(
            f"background: {bg}; color: {fg}; padding: 6px 10px; "
            "border-radius: 4px; font-weight: bold;"
        )
        root.addWidget(banner)

        # Scroll area for impacts + flags
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(8)

        for req in self._external_inputs:
            form = ExternalInputForm(req)
            form.source_changed.connect(self.external_source_changed)
            inner_layout.addWidget(form)

        if self._module.impacts:
            section_lbl = QLabel("Required actions")
            section_lbl.setStyleSheet("font-weight: bold; font-size: 13px; margin-top: 4px;")
            inner_layout.addWidget(section_lbl)
            for impact in self._module.impacts:
                inner_layout.addWidget(self._build_impact_card(impact))

        if self._module.flags:
            section_lbl2 = QLabel("Flags")
            section_lbl2.setStyleSheet("font-weight: bold; font-size: 13px; margin-top: 8px;")
            inner_layout.addWidget(section_lbl2)
            for flag in self._module.flags:
                inner_layout.addWidget(self._build_flag_card(flag))

        if not self._module.impacts and not self._module.flags:
            if self._module.status == "out_of_scope":
                no_action = QLabel(
                    "This module is not in scope for the selected pipeline, so it has no impacts, "
                    "flags, or compute/deploy actions. Change the pipeline selection in the "
                    "questionnaire to bring it into scope."
                )
            else:
                no_action = QLabel("No impacts or flags for this module with the current configuration.")
            no_action.setWordWrap(True)
            no_action.setStyleSheet("color: #6b7280; padding: 8px;")
            inner_layout.addWidget(no_action)

        inner_layout.addStretch()
        scroll.setWidget(inner)
        root.addWidget(scroll, stretch=1)

    def _build_impact_card(self, impact) -> QWidget:
        frame = QFrame()
        frame.setFrameShape(QFrame.Shape.StyledPanel)
        frame.setStyleSheet("border: 1px solid #e5e7eb; border-radius: 6px; padding: 8px;")
        vbox = QVBoxLayout(frame)
        vbox.setSpacing(4)

        top = QHBoxLayout()
        char_lbl = QLabel(impact.characteristic)
        char_lbl.setStyleSheet("font-weight: 600;")
        top.addWidget(char_lbl)
        top.addStretch()

        fg, bg = _ACTION_COLOURS.get(impact.action_type, ("#374151", "#f3f4f6"))
        badge = QLabel(impact.action_type.upper())
        badge.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 3px; "
            "padding: 1px 6px; font-size: 10px; font-weight: bold;"
        )
        top.addWidget(badge)
        vbox.addLayout(top)

        affects = QLabel(f"Affects: {impact.affects}")
        affects.setStyleSheet("color: #6b7280; font-size: 11px;")
        vbox.addWidget(affects)

        what = QLabel(impact.what_changes)
        what.setWordWrap(True)
        what.setStyleSheet("font-size: 12px;")
        vbox.addWidget(what)

        reason = QLabel(f"Triggered by: {impact.reason}")
        reason.setStyleSheet("color: #9ca3af; font-size: 11px;")
        vbox.addWidget(reason)

        return frame

    def _build_flag_card(self, flag) -> QWidget:
        bg, fg = _FLAG_STYLES.get(flag.type, ("#f3f4f6", "#374151"))
        frame = QFrame()
        frame.setStyleSheet(
            f"background: {bg}; border-radius: 6px; padding: 8px;"
        )
        hbox = QHBoxLayout(frame)
        msg = QLabel(flag.message)
        msg.setWordWrap(True)
        msg.setStyleSheet(f"color: {fg}; font-size: 12px;")
        hbox.addWidget(msg, stretch=1)
        if flag.acknowledged:
            ack = QLabel("Acknowledged")
            ack.setStyleSheet("color: #6b7280; font-size: 11px; font-style: italic;")
            hbox.addWidget(ack)
        return frame

    def _build_footer(self) -> QWidget:
        bar = QWidget()
        hbox = QHBoxLayout(bar)
        hbox.setContentsMargins(0, 4, 0, 0)
        hbox.addStretch()

        status = self._module.status
        unacked = self._unacknowledged_flags()
        self._ack_btn = None

        if status in ("ok", "needs_action"):
            if unacked > 0:
                btn = QPushButton()
                self._ack_btn = btn
                btn.setStyleSheet("background: #ef4444; color: white; padding: 6px 14px; border-radius: 4px;")
                btn.clicked.connect(self._on_acknowledge_clicked)
                hbox.addWidget(btn)
            else:
                btn = QPushButton("Mark as Validated")
                btn.setStyleSheet("background: #0d9488; color: white; padding: 6px 14px; border-radius: 4px;")
                btn.clicked.connect(lambda: self.action_requested.emit(self._module.module_id, "validate"))
                hbox.addWidget(btn)

        elif status in ("validated", "compute_failed"):
            label = "Retry Compute" if status == "compute_failed" else "Run Compute"
            btn = QPushButton(label)
            btn.setStyleSheet("background: #2563eb; color: white; padding: 6px 14px; border-radius: 4px;")
            btn.clicked.connect(lambda: self.action_requested.emit(self._module.module_id, "compute"))
            hbox.addWidget(btn)


        elif status in ("computed", "deploy_failed", "deployed"):
            redeploy = status == "deployed"
            if is_runtime_module(self._module.module_id):
                note = QLabel("Deploys the whole IIT grinding runtime (DMP, Cartesian Controller and "
                              "Impedance Controller), not only this module.")
                note.setStyleSheet("color: #4b5563;")
                hbox.addWidget(note)
                label = "Re-deploy IIT grinding runtime" if redeploy else "Deploy IIT grinding runtime"
            else:
                label = "Re-deploy to ROS 2" if redeploy else "Deploy to ROS 2"
            btn = QPushButton(label)
            btn.setStyleSheet("background: #16a34a; color: white; padding: 6px 14px; border-radius: 4px;")
            btn.clicked.connect(lambda: self.action_requested.emit(self._module.module_id, "deploy"))
            hbox.addWidget(btn)

        close_btn = QPushButton("Close")
        close_btn.setStyleSheet("padding: 6px 14px; border-radius: 4px;")
        close_btn.clicked.connect(self.accept)
        hbox.addWidget(close_btn)

        return bar
