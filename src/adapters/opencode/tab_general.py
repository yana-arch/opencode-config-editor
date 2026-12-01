# General tab — native V2 opencode.json scalars.
class GeneralTab(QWidget):
    """V2 general settings; V1-only fields are shown as migration hints."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        layout = QFormLayout(self)

        self.schema_edit = MaskedLineEdit("", field_name="schema")
        self.schema_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("$schema", self.schema_edit)

        # V2 `update`: false -> "disable", true -> "auto", "notify" -> "notify".
        self.update_combo = QComboBox()
        for label, val in [("(default)", "__absent__"), ("Disable (false)", "disable"),
                           ("Notify", "notify"), ("Auto (true)", "auto")]:
            self.update_combo.addItem(label, val)
        self.update_combo.currentIndexChanged.connect(self.app.mark_dirty)
        layout.addRow("Update checks", self.update_combo)

        self.model_edit = MaskedLineEdit("", field_name="model")
        self.model_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Default Model", self.model_edit)

        # V2 small model is agents.title.model.
        self.small_model_edit = MaskedLineEdit("", field_name="small_model")
        self.small_model_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Title Model (agents.title.model)", self.small_model_edit)

        self.default_agent_edit = MaskedLineEdit("", field_name="default_agent")
        self.default_agent_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Default Agent", self.default_agent_edit)

        self.depth = QSpinBox()
        self.depth.setRange(-1, 100)
        self.depth.setSpecialValueText("(default)")
        self.depth.valueChanged.connect(self._depth_changed)
        layout.addRow("Subagent Depth (experimental)", self.depth)
        self._depth_touched = False

        self.username_edit = MaskedLineEdit("", field_name="username")
        self.username_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Username", self.username_edit)

        self.timezone_edit = MaskedLineEdit("", field_name="timezone")
        self.timezone_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Timezone", self.timezone_edit)

        self.shell_edit = MaskedLineEdit("", field_name="shell")
        self.shell_edit.edit.editingFinished.connect(self.app.mark_dirty)
        layout.addRow("Shell", self.shell_edit)

        self.share_combo = QComboBox()
        for label, val in [("(default)", ""), ("manual", "manual"),
                           ("auto", "auto"), ("disabled", "disabled")]:
            self.share_combo.addItem(label, val)
        self.share_combo.currentIndexChanged.connect(self.app.mark_dirty)
        layout.addRow("Share", self.share_combo)

        self.snapshot_check = QCheckBox("Enable snapshots")
        self.snapshot_check.stateChanged.connect(self._snapshot_changed)
        layout.addRow("Snapshots", self.snapshot_check)
        self._snapshot_touched = False

        layout.addRow(QLabel(
            "logLevel, server, provider filters and top-level subagent_depth are "
            "V1-only. Use Tools → Universal Config Converter to migrate them."))
        layout.addRow(QLabel(
            "enterprise, automations and remaining options are editable in the Raw JSON tab."))

    def _depth_changed(self):
        self._depth_touched = True
        self.app.mark_dirty()

    def _snapshot_changed(self):
        self._snapshot_touched = True
        self.app.mark_dirty()

    def refresh(self):
        data = self.app.cfg.data if self.app.cfg else {}
        self.schema_edit.set_value(data.get("$schema", ""))

        update = data.get("update")
        if update is None and "autoupdate" in data:
            old = data["autoupdate"]
            update = {False: "disable", True: "auto", "notify": "notify"}.get(old)
        idx = self.update_combo.findData(update if update in ("disable", "notify", "auto")
                                         else "__absent__")
        self.update_combo.blockSignals(True)
        self.update_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.update_combo.blockSignals(False)

        self.model_edit.set_value(data.get("model", ""))
        title = data.get("agents")
        title_model = title.get("title", {}).get("model", "") if isinstance(title, dict) else ""
        self.small_model_edit.set_value(title_model or data.get("small_model", ""))
        self.default_agent_edit.set_value(data.get("default_agent", ""))

        self._depth_touched = False
        depth = data.get("experimental", {}).get("subagent_depth")
        if depth is None:
            depth = data.get("subagent_depth")
        self.depth.blockSignals(True)
        self.depth.setValue(int(depth) if isinstance(depth, int) and not isinstance(depth, bool)
                            and depth >= 0 else -1)
        self.depth.blockSignals(False)

        self.username_edit.set_value(data.get("username", ""))
        self.timezone_edit.set_value(data.get("timezone", ""))
        self.shell_edit.set_value(data.get("shell", ""))
        sh_idx = self.share_combo.findData(data.get("share") if isinstance(data.get("share"), str) else "")
        self.share_combo.blockSignals(True)
        self.share_combo.setCurrentIndex(sh_idx if sh_idx >= 0 else 0)
        self.share_combo.blockSignals(False)

        self._snapshot_touched = False
        self.snapshot_check.blockSignals(True)
        self.snapshot_check.setChecked(data.get("snapshots", data.get("snapshot", True)) is not False)
        self.snapshot_check.blockSignals(False)

    def collect(self, data: dict):
        if self.schema_edit.value():
            data["$schema"] = self.schema_edit.value()
        else:
            data.pop("$schema", None)

        choice = self.update_combo.currentData()
        if choice == "__absent__":
            data.pop("update", None)
        else:
            data["update"] = choice
        data.pop("autoupdate", None)

        for key, edit in (("model", self.model_edit),
                          ("default_agent", self.default_agent_edit),
                          ("username", self.username_edit),
                          ("timezone", self.timezone_edit),
                          ("shell", self.shell_edit)):
            value = edit.value()
            if value:
                data[key] = value
            else:
                data.pop(key, None)

        title_model = self.small_model_edit.value()
        agents = data.get("agents")
        if title_model and isinstance(agents, dict):
            title = agents.get("title")
            if not isinstance(title, dict):
                title = agents["title"] = {}
            title["model"] = title_model
        elif isinstance(agents, dict) and isinstance(agents.get("title"), dict):
            agents["title"].pop("model", None)
        data.pop("small_model", None)

        if self._depth_touched:
            exp = data.setdefault("experimental", {})
            if isinstance(exp, dict):
                if self.depth.value() >= 0:
                    exp["subagent_depth"] = self.depth.value()
                else:
                    exp.pop("subagent_depth", None)
            data.pop("subagent_depth", None)

        share = self.share_combo.currentData()
        if share:
            data["share"] = share
        else:
            data.pop("share", None)

        if self._snapshot_touched:
            data["snapshots"] = self.snapshot_check.isChecked()
            data.pop("snapshot", None)
