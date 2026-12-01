# Agents tab
class AgentEditDialog(QDialog):
    """Add/edit a custom agent."""

    def __init__(self, parent=None, name="", cfg=None):
        super().__init__(parent)
        self.setWindowTitle("Agent")
        self.setMinimumWidth(460)
        cfg = cfg or {}

        form = QFormLayout(self)
        self.name_edit = QLineEdit(name)
        form.addRow("Name", self.name_edit)
        self.desc_edit = QLineEdit(cfg.get("description", ""))
        form.addRow("Description", self.desc_edit)
        self.model_edit = QLineEdit(cfg.get("model", "") or "")
        form.addRow("Model", self.model_edit)
        self.mode_combo = QComboBox()
        for m in ["", "primary", "subagent", "all"]:
            self.mode_combo.addItem(m or "(inherit)", m)
        idx = self.mode_combo.findData(cfg.get("mode", ""))
        self.mode_combo.setCurrentIndex(max(0, idx))
        form.addRow("Mode", self.mode_combo)
        self.prompt_edit = QPlainTextEdit(cfg.get("system", cfg.get("prompt", "")) or "")
        self.prompt_edit.setMaximumHeight(120)
        form.addRow("System prompt", self.prompt_edit)
        self.variant_edit = QLineEdit(cfg.get("variant", "") or "")
        form.addRow("Model variant (#)", self.variant_edit)
        self.steps = QSpinBox()
        # -1 == '(inherit)': the schema requires steps > 0, so a dialog that
        # was never touched must omit the key rather than write steps: 0.
        self.steps.setRange(0, 10**6)
        self.steps.setSpecialValueText("(inherit)")
        seed_steps = cfg.get("steps", cfg.get("maxSteps"))
        self.steps.setValue(int(seed_steps) if isinstance(seed_steps, int)
                            and not isinstance(seed_steps, bool) and seed_steps > 0 else 0)
        self._steps_set = isinstance(seed_steps, int) and not isinstance(seed_steps, bool) \
            and seed_steps > 0
        form.addRow("Steps", self.steps)
        self.hidden = QCheckBox("Hidden from @ menu")
        self.hidden.setChecked(bool(cfg.get("hidden", False)))
        form.addRow("Hidden", self.hidden)
        self.disable = QCheckBox("Disabled")
        self.disable.setChecked(bool(cfg.get("disabled", cfg.get("disable", False))))
        form.addRow("Disabled", self.disable)
        self.color_edit = QLineEdit(cfg.get("color", "") or "")
        self.color_edit.setPlaceholderText("#FF5733 or primary")
        form.addRow("Color", self.color_edit)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._try_accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _try_accept(self):
        """Refuse to close on an invalid color so the input is not lost."""
        err = self.color_error()
        if err:
            QMessageBox.warning(self, "Agent", err)
            return
        self.accept()

    def _double(self, sentinel):
        d = QDoubleSpinBox()
        d.setRange(-1000, 1000)
        d.setDecimals(3)
        d.setValue(sentinel)
        d.setSpecialValueText("(inherit)")
        return d

    def values(self) -> dict:
        model = self.model_edit.text().strip()
        variant = self.variant_edit.text().strip().lstrip("#")
        if model and variant and "#" not in model:
            model = f"{model}#{variant}"
        out = {
            "name": self.name_edit.text().strip(),
            "description": self.desc_edit.text(),
            "model": model,
            "mode": self.mode_combo.currentData() or "",
            "system": self.prompt_edit.toPlainText(),
            "hidden": self.hidden.isChecked(),
            "disabled": self.disable.isChecked(),
            "color": self.color_edit.text().strip(),
        }
        # 0 means "inherit": emit None so an existing steps value is removed.
        out["steps"] = self.steps.value() or None
        return out

    def color_error(self) -> str:
        """Return an error message for an invalid color, or "" when valid."""
        v = self.color_edit.text().strip()
        if not v:
            return ""
        if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            return ""
        if v in ("primary", "secondary", "accent", "success", "warning", "error", "info"):
            return ""
        return ("Color must be a hex code like #FF5733, or one of: primary, "
                "secondary, accent, success, warning, error, info")


class AgentsTab(QWidget):
    """Manage `agent` definitions (custom + overrides of built-ins)."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search agents...")
        self.search_edit.textChanged.connect(self._filter)
        top.addWidget(self.search_edit)
        for text, slot in [("+ Add", self._add), ("Edit", self._edit), ("Remove", self._remove)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            top.addWidget(b)
        lay.addLayout(top)
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Name", "Description", "Mode", "Model", "Actions"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        lay.addWidget(self.table)
        self.status = QLabel()
        lay.addWidget(self.status)

    def _agents(self):
        if not self.app.cfg:
            return {}
        data = self.app.cfg.data
        # V1 `agent` is read-only: edits migrate it into V2 `agents` on first write.
        current = data.get("agents")
        return current if isinstance(current, dict) else (
            data.get("agent", {}) if isinstance(data.get("agent"), dict) else {})

    def _v2_agents(self):
        """Ensure and return the native V2 `agents` map, migrating V1 `agent` first."""
        data = self.app.cfg.data
        current = data.get("agents")
        if not isinstance(current, dict):
            current = data["agents"] = {}
        if isinstance(data.get("agent"), dict):
            raw_v1 = data.pop("agent")
            if raw_v1:
                tmp = {"agent": raw_v1}
                _convert_agents(tmp, [])
                for name, cfg in tmp.get("agents", {}).items():
                    current.setdefault(name, cfg)
        return current

    def refresh(self):
        self._update_table(self._agents())

    def _filter(self, t):
        if not t:
            self.refresh()
            return
        t = t.lower()
        self._update_table({n: c for n, c in self._agents().items() if t in n.lower()})

    def _update_table(self, agents):
        self.table.setRowCount(len(agents))
        for row, (name, cfg) in enumerate(sorted(agents.items())):
            if not isinstance(cfg, dict):
                cfg = {}
            self.table.setItem(row, 0, QTableWidgetItem(name))
            self.table.setItem(row, 1, QTableWidgetItem(
                cfg.get("description", "") or cfg.get("system", cfg.get("prompt", ""))[:60]))
            self.table.setItem(row, 2, QTableWidgetItem(cfg.get("mode", "")))
            self.table.setItem(row, 3, QTableWidgetItem(cfg.get("model", "") or ""))
            w = QWidget()
            l = QHBoxLayout(w)
            l.setContentsMargins(0, 0, 0, 0)
            eb = QPushButton("Edit")
            eb.setFixedWidth(60)
            eb.clicked.connect(lambda _, n=name: self._edit(n))
            rb = QPushButton("Remove")
            rb.setFixedWidth(70)
            rb.clicked.connect(lambda _, n=name: self._remove(n))
            l.addWidget(eb)
            l.addWidget(rb)
            self.table.setCellWidget(row, 4, w)
        self.status.setText(f"{len(agents)} agents")

    def _selected_name(self):
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            QMessageBox.information(self, "Select", "Select an agent first.")
            return None
        return self.table.item(sel[0].row(), 0).text()

    def _add(self):
        dlg = AgentEditDialog(self)
        if not dlg.exec():
            return
        err = dlg.color_error()
        if err:
            QMessageBox.warning(self, "Agent", err)
            return
        v = dlg.values()
        name = v.pop("name")
        if not name:
            return
        if name in self._agents():
            QMessageBox.information(
                self, "Agent", f"An agent named '{name}' already exists.\n"
                "Use Edit to change it.")
            return
        self.app.snapshot_state()
        agents = self._v2_agents()
        agents[name] = {k: val for k, val in v.items() if val not in (None, "")}
        self.app.mark_dirty()
        self.refresh()

    def _edit(self, name=None):
        if name is None:
            name = self._selected_name()
            if not name:
                return
        cfg = dict(self._agents().get(name, {}))
        dlg = AgentEditDialog(self, name=name, cfg=cfg)
        if not dlg.exec():
            return
        err = dlg.color_error()
        if err:
            QMessageBox.warning(self, "Agent", err)
            return
        v = dlg.values()
        newname = v.pop("name") or name
        if newname != name and newname in self._agents():
            QMessageBox.information(
                self, "Agent", f"An agent named '{newname}' already exists.")
            return
        self.app.snapshot_state()
        agents = self._v2_agents()
        merged = dict(cfg)  # preserve unknown keys (permission, options, tools, ...)
        for k, val in v.items():
            if val in (None, ""):
                merged.pop(k, None)
            else:
                merged[k] = val
        if newname != name:
            agents.pop(name, None)
        agents[newname] = merged
        self.app.mark_dirty()
        self.refresh()

    def _remove(self, name=None):
        if name is None:
            name = self._selected_name()
            if not name:
                return
        self.app.snapshot_state()
        agents = self._v2_agents()
        agents.pop(name, None)
        if not agents:
            self.app.cfg.data.pop("agents", None)
        self.app.mark_dirty()
        self.refresh()

    def collect(self, data):
        pass  # mutations applied live to cfg.data


