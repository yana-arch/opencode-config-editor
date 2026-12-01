# oh-my-pi (omp) editor tabs:
#   - OmpModelRolesTab  : modelRoles, defaultThinkingLevel, advisor, fallbackChains
#   - OmpProvidersTab   : models.yml providers + models[] list editor + trash
#   - OmpSettingsTab    : schema-driven editor for ~484 config.yml settings
#   - OmpMcpTab         : mcp.json / .mcp.json servers + disabledServers toggles
#   - OmpRawTab         : per-file YAML/JSON raw editor with live validation


class OmpTab(BaseTab):
    """Shared base for oh-my-pi scope-aware tabs."""

    def _layered(self):
        return getattr(self.app, "omp_layered", None)

    def _mark_edited(self):
        self.app.oc_form_dirty = True
        self.app.status_bar.showMessage("Unsaved changes\u2026")

    def _edited(self, *_):
        if getattr(self, "_loading", False):
            return
        self._mark_edited()

    def _current_scope(self) -> str:
        return getattr(self.app, "omp_scope", "user")

    def _scope_data(self):
        layered = self._layered()
        return layered, (layered.scope_data(self._current_scope()) if layered else {})

    def _populate_scope_combo(self, combo: QComboBox):
        layered = self._layered()
        scopes = layered.scope_names() if layered else ["user", "project"]
        cur = self._current_scope()
        combo.blockSignals(True)
        combo.clear()
        for sc in scopes:
            label = "Global (config.yml)" if sc == "user" else (
                "Project (.omp/config.yml)" if sc == "project" else f"Profile: {sc.split(':', 1)[1]}"
            )
            combo.addItem(label, sc)
        idx = combo.findData(cur)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)


class OmpModelBrowserPanel(QWidget):
    """Live searchable/filterable OMP model browser with batch-assign controls."""

    MAX_VISIBLE = 300
    assign_requested = Signal(str)
    add_fallback_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._index = OmpModelIndex()
        self._visible_entries: List[OmpModelEntry] = []
        self._role_hint = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 0, 0)

        hdr = QLabel("Model Browser (models.yml + models.db + web/*):")
        hdr.setStyleSheet("font-weight: bold;")
        layout.addWidget(hdr)

        # Row 1: search + provider + source
        f1 = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter models (e.g. 'nous flash', 'opus', 'tinyfish')...")
        self.search_edit.textChanged.connect(lambda _: self._rebuild_table())
        f1.addWidget(self.search_edit, 2)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("All providers", "")
        self.provider_combo.currentIndexChanged.connect(lambda _: self._rebuild_table())
        f1.addWidget(self.provider_combo, 1)

        self.source_combo = QComboBox()
        for label, key in (
            ("All sources", ""),
            ("Custom (models.yml)", "custom"),
            ("Cached (models.db)", "cached"),
            ("Web (web/*)", "web"),
        ):
            self.source_combo.addItem(label, key)
        self.source_combo.currentIndexChanged.connect(lambda _: self._rebuild_table())
        f1.addWidget(self.source_combo, 1)
        layout.addLayout(f1)

        # Row 2: capability toggles + role preset
        f2 = QHBoxLayout()
        self.reasoning_chk = QCheckBox("Reasoning")
        self.vision_chk = QCheckBox("Vision")
        self.free_chk = QCheckBox("Free ($0)")
        self.match_role_chk = QCheckBox("Match focused role")
        for chk in (self.reasoning_chk, self.vision_chk, self.free_chk, self.match_role_chk):
            chk.toggled.connect(lambda _: self._rebuild_table())
            f2.addWidget(chk)
        f2.addStretch()
        self.count_label = QLabel("")
        self.count_label.setStyleSheet("color: gray;")
        f2.addWidget(self.count_label)
        layout.addLayout(f2)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Model", "Source", "Caps", "Ctx", "$/1M (in/out)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _: self._emit_assign())
        self.table.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self.table, 1)

        # Bottom apply bar
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Thinking:"))
        self.thinking_mode_combo = QComboBox()
        self.thinking_mode_combo.addItem("Keep each role's :thinking", "__keep__")
        self.thinking_mode_combo.addItem("Clear :thinking", "__clear__")
        for lvl in OMP_ROLE_THINKING_SUFFIXES:
            self.thinking_mode_combo.addItem(f"Set :{lvl}", lvl)
        bar.addWidget(self.thinking_mode_combo)

        self.assign_btn = QPushButton("Assign to selected")
        self.assign_btn.clicked.connect(self._emit_assign)
        bar.addWidget(self.assign_btn, 1)

        self.add_fb_btn = QPushButton("+ Fallback")
        self.add_fb_btn.setToolTip("Append selected model to the focused role's retry.fallbackChains")
        self.add_fb_btn.clicked.connect(self._emit_add_fallback)
        bar.addWidget(self.add_fb_btn)
        layout.addLayout(bar)
        self._target_count = 0
        self._focused_role = ""
        self._update_buttons()

    def set_index(self, index: OmpModelIndex) -> None:
        prev_selected = self.selected_model_id()
        self._index = index or OmpModelIndex()
        cur_prov = self.provider_combo.currentData() or ""
        self.provider_combo.blockSignals(True)
        self.provider_combo.clear()
        self.provider_combo.addItem("All providers", "")
        for p in self._index.providers():
            self.provider_combo.addItem(p, p)
        idx = self.provider_combo.findData(cur_prov)
        self.provider_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.provider_combo.blockSignals(False)
        self._rebuild_table()
        if prev_selected:
            for r, e in enumerate(self._visible_entries):
                if e.full_id == prev_selected:
                    self.table.selectRow(r)
                    break

    def set_role_context(self, focused_role: str, checked_count: int) -> None:
        self._focused_role = focused_role or ""
        self._target_count = checked_count
        if self.match_role_chk.isChecked():
            self._rebuild_table()
        self._update_buttons()

    def selected_model_id(self) -> str:
        row = self.table.currentRow()
        if 0 <= row < len(self._visible_entries):
            return self._visible_entries[row].full_id
        return ""

    def thinking_mode(self) -> str:
        return str(self.thinking_mode_combo.currentData() or "__keep__")

    def _emit_assign(self):
        mid = self.selected_model_id()
        if mid:
            self.assign_requested.emit(mid)

    def _emit_add_fallback(self):
        mid = self.selected_model_id()
        if mid:
            self.add_fallback_requested.emit(mid)

    def _update_buttons(self):
        has_sel = bool(self.selected_model_id())
        if self._target_count > 0:
            self.assign_btn.setText(f"Assign to {self._target_count} selected role(s)")
            self.assign_btn.setEnabled(has_sel)
        elif self._focused_role:
            self.assign_btn.setText(f"Assign to role '{self._focused_role}'")
            self.assign_btn.setEnabled(has_sel)
        else:
            self.assign_btn.setText("Select a role first")
            self.assign_btn.setEnabled(False)
        self.add_fb_btn.setEnabled(has_sel and bool(self._focused_role))

    @staticmethod
    def _fmt_ctx(ctx: int) -> str:
        if ctx >= 1_000_000:
            return f"{ctx / 1_000_000:.1f}M"
        if ctx >= 1_000:
            return f"{ctx // 1_000}k"
        return str(ctx) if ctx else "-"

    @staticmethod
    def _fmt_cost(cin: Optional[float], cout: Optional[float], is_free: bool) -> str:
        if is_free:
            return "free"
        if cin is None and cout is None:
            return "-"
        ci = f"{cin:g}" if cin is not None else "-"
        co = f"{cout:g}" if cout is not None else "-"
        return f"{ci}/{co}"

    def _rebuild_table(self):
        hint = self._focused_role if self.match_role_chk.isChecked() else ""
        matched = self._index.filter(
            query=self.search_edit.text(),
            provider=self.provider_combo.currentData() or "",
            source=self.source_combo.currentData() or "",
            reasoning_only=self.reasoning_chk.isChecked(),
            vision_only=self.vision_chk.isChecked(),
            free_only=self.free_chk.isChecked(),
            role_hint=hint,
        )
        shown = matched[:self.MAX_VISIBLE]
        self._visible_entries = shown
        self.table.setRowCount(len(shown))
        for r, e in enumerate(shown):
            mitem = QTableWidgetItem(e.full_id)
            if e.name and e.name != e.model_id:
                mitem.setToolTip(f"{e.name} ({e.full_id})")
            self.table.setItem(r, 0, mitem)
            self.table.setItem(r, 1, QTableWidgetItem(e.source))
            caps = "".join(c for c, on in (("R", e.reasoning), ("V", e.vision)) if on) or "-"
            self.table.setItem(r, 2, QTableWidgetItem(caps))
            self.table.setItem(r, 3, QTableWidgetItem(self._fmt_ctx(e.context_window)))
            self.table.setItem(r, 4, QTableWidgetItem(self._fmt_cost(e.cost_input, e.cost_output, e.is_free)))
        total = len(self._index.entries)
        if len(matched) > len(shown):
            self.count_label.setText(f"{len(shown)}/{len(matched)} matches ({total} total)")
        else:
            self.count_label.setText(f"{len(matched)}/{total}")
        self._update_buttons()


class OmpModelRolesTab(OmpTab):
    """Split master-detail editor for modelRoles, thinking levels, and retry.fallbackChains."""

    COL_CHECK = 0
    COL_ROLE = 1
    COL_MODEL = 2
    COL_THINK = 3

    def __init__(self, app):
        super().__init__(app)
        self._dirty = False
        self._orig_roles = {}
        self._chains_cache: Dict[str, List[str]] = {}
        self._had_advisor = False
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Edit scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.currentIndexChanged.connect(lambda _: _omp_scope_change_guarded(self, self.scope_combo))
        top.addWidget(self.scope_combo)
        top.addStretch()
        layout.addLayout(top)

        splitter = QSplitter(Qt.Horizontal)

        # --- Left pane: quick scalars + roles table + fallback chain editor ---
        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 4, 0)

        form = QFormLayout()
        self.thinking_combo = QComboBox()
        self.thinking_combo.addItem("(inherit / unset)", "")
        for lvl in OMP_THINKING_LEVELS:
            self.thinking_combo.addItem(lvl, lvl)
        self.thinking_combo.currentIndexChanged.connect(self._on_edit)
        form.addRow("defaultThinkingLevel:", self.thinking_combo)

        self.role_storage_combo = QComboBox()
        self.role_storage_combo.addItem("(inherit / unset)", "")
        for st in ("global", "project"):
            self.role_storage_combo.addItem(st, st)
        self.role_storage_combo.currentIndexChanged.connect(self._on_edit)
        form.addRow("modelRoleStorage:", self.role_storage_combo)

        self.advisor_chk = QCheckBox("advisor.enabled (passive turn review)")
        self.advisor_chk.stateChanged.connect(self._on_edit)
        form.addRow("Advisor:", self.advisor_chk)

        self.memory_edit = QLineEdit()
        self.memory_edit.setPlaceholderText("e.g. mnemopi / builtin")
        self.memory_edit.textChanged.connect(self._on_edit)
        form.addRow("memory.backend:", self.memory_edit)
        llay.addLayout(form)

        llay.addWidget(QLabel("Model Roles (tick multiple rows to batch-assign from right panel):"))
        self.roles_table = QTableWidget(0, 4)
        self.roles_table.setHorizontalHeaderLabels(["", "Role", "Model (provider/model)", "Thinking"])
        self.roles_table.horizontalHeader().setSectionResizeMode(self.COL_CHECK, QHeaderView.ResizeToContents)
        self.roles_table.horizontalHeader().setSectionResizeMode(self.COL_ROLE, QHeaderView.ResizeToContents)
        self.roles_table.horizontalHeader().setSectionResizeMode(self.COL_MODEL, QHeaderView.Stretch)
        self.roles_table.horizontalHeader().setSectionResizeMode(self.COL_THINK, QHeaderView.ResizeToContents)
        self.roles_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.roles_table.itemChanged.connect(self._on_role_item_changed)
        self.roles_table.currentCellChanged.connect(lambda *_: self._on_focused_role_changed())
        llay.addWidget(self.roles_table, 3)

        rbtns = QHBoxLayout()
        for label, slot in (
            ("Select all", lambda: self._set_all_checks(True)),
            ("Clear selection", lambda: self._set_all_checks(False)),
            ("+ Add role", self._add_role_dialog),
            ("Remove role", self._remove_role_row),
        ):
            b = QPushButton(label)
            b.clicked.connect(slot)
            rbtns.addWidget(b)
        rbtns.addStretch()
        llay.addLayout(rbtns)

        self.chain_header = QLabel("Retry Fallback Chain (focused role):")
        llay.addWidget(self.chain_header)
        self.chains_list = QListWidget()
        self.chains_list.setMaximumHeight(130)
        llay.addWidget(self.chains_list, 1)

        cbtns = QHBoxLayout()
        for label, slot in (
            ("↑ Up", lambda: self._move_chain_item(-1)),
            ("↓ Down", lambda: self._move_chain_item(1)),
            ("Remove item", self._remove_chain_item),
        ):
            b = QPushButton(label)
            b.clicked.connect(slot)
            cbtns.addWidget(b)
        cbtns.addStretch()
        llay.addLayout(cbtns)
        splitter.addWidget(left)

        # --- Right pane: live model browser ---
        self.browser = OmpModelBrowserPanel(self)
        self.browser.assign_requested.connect(self._assign_model_from_browser)
        self.browser.add_fallback_requested.connect(self._append_fallback_from_browser)
        splitter.addWidget(self.browser)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 4)
        layout.addWidget(splitter, 1)

    def _on_edit(self, *_):
        if getattr(self, "_loading", False):
            return
        self._dirty = True
        self._mark_edited()

    def _on_role_item_changed(self, item):
        if getattr(self, "_loading", False):
            return
        if item.column() == self.COL_CHECK:
            self._sync_browser_context()
            return
        self._on_edit()
        if item.column() == self.COL_ROLE:
            self._on_focused_role_changed()

    def _make_thinking_combo(self, current: str) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItem("", "")
        for lvl in OMP_ROLE_THINKING_SUFFIXES:
            combo.addItem(lvl, lvl)
        if current and combo.findText(current) < 0:
            combo.addItem(current, current)
        combo.setCurrentText(current)
        combo.currentTextChanged.connect(self._on_edit)
        return combo

    def _add_role_row(self, role="", raw_value="", hint="", mark_dirty=True):
        r = self.roles_table.rowCount()
        self.roles_table.insertRow(r)

        chk_item = QTableWidgetItem()
        chk_item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        chk_item.setCheckState(Qt.Unchecked)
        self.roles_table.setItem(r, self.COL_CHECK, chk_item)

        base, think = split_role_model(str(raw_value or ""))
        role_item = QTableWidgetItem(str(role))
        # Preserve original raw string + split pair so untouched rows serialize verbatim.
        role_item.setData(Qt.UserRole, {
            "raw": str(raw_value or ""),
            "split": (base, think),
        })
        self.roles_table.setItem(r, self.COL_ROLE, role_item)

        model_item = QTableWidgetItem(base)
        if hint:
            model_item.setToolTip(f"Inherited: {hint}")
        self.roles_table.setItem(r, self.COL_MODEL, model_item)
        self.roles_table.setCellWidget(r, self.COL_THINK, self._make_thinking_combo(think))
        if mark_dirty:
            self._on_edit()

    def _add_role_dialog(self):
        role, ok = QInputDialog.getText(self, "Add Role", "Role name:")
        if not ok or not role.strip():
            return
        name = role.strip()
        for r in range(self.roles_table.rowCount()):
            if self.cell_text(self.roles_table, r, self.COL_ROLE) == name:
                self.roles_table.setCurrentCell(r, self.COL_MODEL)
                return
        self._add_role_row(name, "", mark_dirty=True)
        self.roles_table.setCurrentCell(self.roles_table.rowCount() - 1, self.COL_MODEL)

    def _remove_role_row(self):
        row = self.roles_table.currentRow()
        if row < 0:
            return
        role = self.cell_text(self.roles_table, row, self.COL_ROLE)
        if role and not _confirm(self, "Remove Role", f"Remove role '{role}' from this scope?"):
            return
        self.roles_table.removeRow(row)
        self._on_edit()
        self._on_focused_role_changed()

    def _set_all_checks(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        prev = self.roles_table.blockSignals(True)
        try:
            for r in range(self.roles_table.rowCount()):
                it = self.roles_table.item(r, self.COL_CHECK)
                if it is not None:
                    it.setCheckState(state)
        finally:
            self.roles_table.blockSignals(prev)
        self._sync_browser_context()

    def checked_role_rows(self) -> List[int]:
        rows = []
        for r in range(self.roles_table.rowCount()):
            it = self.roles_table.item(r, self.COL_CHECK)
            if it is not None and it.checkState() == Qt.Checked:
                rows.append(r)
        return rows

    def _focused_role_name(self) -> str:
        r = self.roles_table.currentRow()
        return self.cell_text(self.roles_table, r, self.COL_ROLE) if r >= 0 else ""

    def _sync_browser_context(self):
        checked = self.checked_role_rows()
        self.browser.set_role_context(self._focused_role_name(), len(checked))

    def _on_focused_role_changed(self):
        self._reload_chain_list()
        self._sync_browser_context()

    def _reload_chain_list(self):
        role = self._focused_role_name()
        self.chains_list.clear()
        if not role:
            self.chain_header.setText("Retry Fallback Chain (select a role):")
            return
        items = self._chains_cache.get(role, [])
        self.chain_header.setText(f"Retry Fallback Chain for '{role}' ({len(items)}):")
        for entry in items:
            self.chains_list.addItem(entry)

    def _assign_model_from_browser(self, full_id: str):
        targets = self.checked_role_rows()
        if not targets:
            cur = self.roles_table.currentRow()
            if cur >= 0:
                targets = [cur]
        if not targets:
            QMessageBox.information(self, "Assign Model", "Select or check at least one role first.")
            return

        mode = self.browser.thinking_mode()
        prev = self.roles_table.blockSignals(True)
        try:
            for r in targets:
                self.roles_table.setItem(r, self.COL_MODEL, QTableWidgetItem(full_id))
                combo = self.roles_table.cellWidget(r, self.COL_THINK)
                if combo is not None:
                    if mode == "__clear__":
                        combo.setCurrentText("")
                    elif mode != "__keep__":
                        combo.setCurrentText(mode)
        finally:
            self.roles_table.blockSignals(prev)
        self._on_edit()

    def _append_fallback_from_browser(self, full_id: str):
        role = self._focused_role_name()
        if not role:
            return
        chain = list(self._chains_cache.get(role, []))
        if full_id not in chain:
            chain.append(full_id)
            self._chains_cache[role] = chain
            self._reload_chain_list()
            self._on_edit()

    def _move_chain_item(self, delta: int):
        role = self._focused_role_name()
        idx = self.chains_list.currentRow()
        if not role or idx < 0:
            return
        chain = list(self._chains_cache.get(role, []))
        new_idx = idx + delta
        if not (0 <= new_idx < len(chain)):
            return
        chain[idx], chain[new_idx] = chain[new_idx], chain[idx]
        self._chains_cache[role] = chain
        self._reload_chain_list()
        self.chains_list.setCurrentRow(new_idx)
        self._on_edit()

    def _remove_chain_item(self):
        role = self._focused_role_name()
        idx = self.chains_list.currentRow()
        if not role or idx < 0:
            return
        chain = list(self._chains_cache.get(role, []))
        if 0 <= idx < len(chain):
            chain.pop(idx)
            if chain:
                self._chains_cache[role] = chain
            else:
                self._chains_cache.pop(role, None)
            self._reload_chain_list()
            self._on_edit()

    def refresh(self):
        layered, own = self._scope_data()
        eff = layered.effective_config(self._current_scope()) if layered else {}
        cur_scope = self._current_scope()
        prev_checked = (
            {self.cell_text(self.roles_table, r, self.COL_ROLE) for r in self.checked_role_rows()}
            if getattr(self, "_loaded_scope", None) == cur_scope else set()
        )
        prev_focused = self._focused_role_name() if getattr(self, "_loaded_scope", None) == cur_scope else ""
        self._loaded_scope = cur_scope
        self._loading = True
        try:
            self._populate_scope_combo(self.scope_combo)
            tl = str(own.get("defaultThinkingLevel") or "")
            if tl and self.thinking_combo.findData(tl) < 0:
                self.thinking_combo.addItem(tl, tl)
            self._set_combo(self.thinking_combo, tl, 0)

            rs = str(own.get("modelRoleStorage") or "")
            self._set_combo(self.role_storage_combo, rs, 0)

            adv = get_nested(own, "advisor.enabled")
            self._had_advisor = adv is not None
            self._set_checked(self.advisor_chk, bool(adv))

            mem = get_nested(own, "memory.backend", "")
            self._set_text(self.memory_edit, "" if mem is None else str(mem))
            inh_mem = get_nested(eff, "memory.backend", "")
            self.memory_edit.setPlaceholderText(f"inherited: {inh_mem}" if inh_mem else "(unset)")

            own_roles = own.get("modelRoles") if isinstance(own.get("modelRoles"), dict) else {}
            eff_roles = eff.get("modelRoles") if isinstance(eff.get("modelRoles"), dict) else {}
            self._orig_roles = dict(own_roles)
            self.roles_table.setRowCount(0)
            ordered_roles = list(dict.fromkeys(list(OMP_MODEL_ROLES) + list(own_roles.keys())))
            for role in ordered_roles:
                val = own_roles.get(role, "")
                inh = eff_roles.get(role, "")
                if val or role in own_roles or role in OMP_MODEL_ROLES[:10]:
                    self._add_role_row(role, "" if val is None else str(val), str(inh or ""), mark_dirty=False)
                    if role in prev_checked:
                        it = self.roles_table.item(self.roles_table.rowCount() - 1, self.COL_CHECK)
                        if it is not None:
                            it.setCheckState(Qt.Checked)

            own_chains = get_nested(own, "retry.fallbackChains")
            own_chains = own_chains if isinstance(own_chains, dict) else {}
            self._chains_cache = {
                str(role): ([str(x) for x in seq] if isinstance(seq, list) else [str(seq)])
                for role, seq in own_chains.items()
            }
            target_row = 0
            if prev_focused:
                for r in range(self.roles_table.rowCount()):
                    if self.cell_text(self.roles_table, r, self.COL_ROLE) == prev_focused:
                        target_row = r
                        break
            if self.roles_table.rowCount() > 0:
                self.roles_table.setCurrentCell(target_row, self.COL_ROLE)
            self._reload_chain_list()

            # Refresh model browser index from models.yml + models.db + config web/* entries
            extra_web = [
                v for v in list(own_roles.values()) + sum(self._chains_cache.values(), [])
                if isinstance(v, str) and v.startswith("web/")
            ]
            idx = getattr(self.app, "omp_model_index", None) or OmpModelIndex()
            idx.rebuild(
                models_data=(layered.models_data if layered else {}),
                db_path=(layered.models_db_file if layered else None),
                extra_web_ids=extra_web,
            )
            self.app.omp_model_index = idx
            self.browser.set_index(idx)
            self._sync_browser_context()
        finally:
            self._loading = False
            self._dirty = False

    def collect(self, data: dict):
        if not self._dirty:
            return
        self._put(data, "defaultThinkingLevel", self.thinking_combo.currentData() or "", "")
        self._put(data, "modelRoleStorage", self.role_storage_combo.currentData() or "", "")

        if self.advisor_chk.isChecked() or self._had_advisor or get_nested(data, "advisor.enabled") is not None:
            set_nested(data, "advisor.enabled", self.advisor_chk.isChecked())

        mem = self.memory_edit.text().strip()
        if mem:
            set_nested(data, "memory.backend", mem)
        else:
            pop_nested(data, "memory.backend")

        roles = {}
        for r in range(self.roles_table.rowCount()):
            role_item = self.roles_table.item(r, self.COL_ROLE)
            role = role_item.text().strip() if role_item else ""
            base = self.cell_text(self.roles_table, r, self.COL_MODEL)
            combo = self.roles_table.cellWidget(r, self.COL_THINK)
            think = combo.currentText().strip() if combo is not None else ""
            if not role or not base:
                continue
            meta = role_item.data(Qt.UserRole) if role_item else None
            if isinstance(meta, dict) and meta.get("raw") and (base, think) == meta.get("split"):
                roles[role] = meta["raw"]
            else:
                roles[role] = join_role_model(base, think)
        if roles:
            data["modelRoles"] = roles
        elif "modelRoles" in data:
            data.pop("modelRoles", None)

        chains = {k: list(v) for k, v in self._chains_cache.items() if k and v}
        if chains:
            set_nested(data, "retry.fallbackChains", chains)
        else:
            pop_nested(data, "retry.fallbackChains")


class OmpProviderModelsDialog(QDialog):
    """Edit the `models` list (list of dicts) for one OMP provider in models.yml."""

    def __init__(self, parent, provider_name: str, models_list: list, catalog=None):
        super().__init__(parent)
        self.setWindowTitle(f"OMP Models - {provider_name}")
        self.setMinimumSize(840, 520)
        self.catalog = catalog
        self._models = [copy.deepcopy(m) for m in models_list if isinstance(m, dict)]
        self._current_idx = -1

        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)

        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 0, 0)
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._on_select)
        llay.addWidget(self.list_widget)

        lbtns = QHBoxLayout()
        for label, slot in (("+ Add", self._add_model), ("From Catalog...", self._add_from_catalog), ("Remove", self._remove_model)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            lbtns.addWidget(b)
        llay.addLayout(lbtns)
        splitter.addWidget(left)

        right = QWidget()
        form = QFormLayout(right)
        self.id_edit = QLineEdit()
        self.name_edit = QLineEdit()
        self.api_combo = QComboBox()
        self.api_combo.setEditable(True)
        self.api_combo.addItem("")
        for a in OMP_MODEL_APIS:
            self.api_combo.addItem(a)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("text, image")
        self.reasoning_chk = QCheckBox("reasoning supported")
        self.ctx_spin = QSpinBox()
        self.ctx_spin.setRange(0, 100_000_000)
        self.ctx_spin.setSpecialValueText("(unset)")
        self.max_spin = QSpinBox()
        self.max_spin.setRange(0, 10_000_000)
        self.max_spin.setSpecialValueText("(unset)")

        self.cost_in = QDoubleSpinBox()
        self.cost_out = QDoubleSpinBox()
        self.cost_cr = QDoubleSpinBox()
        self.cost_cw = QDoubleSpinBox()
        for sp in (self.cost_in, self.cost_out, self.cost_cr, self.cost_cw):
            sp.setRange(0.0, 100000.0)
            sp.setDecimals(6)
            sp.setSpecialValueText("(unset)")

        self.extra_edit = QPlainTextEdit()
        self.extra_edit.setMaximumHeight(130)
        self.extra_edit.setPlaceholderText('{"thinkingLevelMap": {"high": "high"}}')

        form.addRow("Model ID*:", self.id_edit)
        form.addRow("Name:", self.name_edit)
        form.addRow("API override:", self.api_combo)
        form.addRow("Input modalities:", self.input_edit)
        form.addRow("", self.reasoning_chk)
        form.addRow("Context window:", self.ctx_spin)
        form.addRow("Max tokens:", self.max_spin)
        form.addRow("Cost input ($/1M):", self.cost_in)
        form.addRow("Cost output ($/1M):", self.cost_out)
        form.addRow("Cost cacheRead:", self.cost_cr)
        form.addRow("Cost cacheWrite:", self.cost_cw)
        form.addRow("Extra fields (JSON):", self.extra_edit)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

        self._rebuild_list(select=0 if self._models else -1)

    _FORM_MODEL_KEYS = {
        "id", "name", "api", "input", "reasoning", "contextWindow", "maxTokens", "cost",
    }

    def _rebuild_list(self, select: int = -1):
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for m in self._models:
            self.list_widget.addItem(str(m.get("id") or m.get("name") or "(unnamed)"))
        self.list_widget.blockSignals(False)
        if 0 <= select < len(self._models):
            self.list_widget.setCurrentRow(select)
            self._load_form(select)
        else:
            self._current_idx = -1

    def _save_form(self, idx: int) -> bool:
        if not (0 <= idx < len(self._models)):
            return True
        extra_txt = self.extra_edit.toPlainText().strip()
        extra = {}
        if extra_txt:
            try:
                extra = json.loads(extra_txt)
                if not isinstance(extra, dict):
                    raise ValueError("Extra fields must be a JSON object")
            except (json.JSONDecodeError, ValueError) as e:
                QMessageBox.warning(self, "Invalid JSON", str(e))
                return False
        m = {}
        mid = self.id_edit.text().strip()
        if mid:
            m["id"] = mid
        name = self.name_edit.text().strip()
        if name:
            m["name"] = name
        api = self.api_combo.currentText().strip()
        if api:
            m["api"] = api
        inp = [x.strip() for x in self.input_edit.text().split(",") if x.strip()]
        if inp:
            m["input"] = inp
        if self.reasoning_chk.isChecked() or "reasoning" in self._models[idx]:
            m["reasoning"] = self.reasoning_chk.isChecked()
        if self.ctx_spin.value() > 0:
            m["contextWindow"] = self.ctx_spin.value()
        if self.max_spin.value() > 0:
            m["maxTokens"] = self.max_spin.value()
        cost = {}
        for k, sp in (("input", self.cost_in), ("output", self.cost_out),
                      ("cacheRead", self.cost_cr), ("cacheWrite", self.cost_cw)):
            if sp.value() > 0:
                cost[k] = sp.value()
        if cost:
            m["cost"] = cost
        for k, v in extra.items():
            if k not in self._FORM_MODEL_KEYS:
                m[k] = v
        self._models[idx] = m
        item = self.list_widget.item(idx)
        if item is not None:
            item.setText(str(m.get("id") or m.get("name") or "(unnamed)"))
        return True

    def _load_form(self, idx: int):
        self._current_idx = idx
        m = self._models[idx]
        self.id_edit.setText(str(m.get("id", "")))
        self.name_edit.setText(str(m.get("name", "")))
        self.api_combo.setCurrentText(str(m.get("api", "")))
        inp = m.get("input")
        self.input_edit.setText(", ".join(str(x) for x in inp) if isinstance(inp, list) else "")
        self.reasoning_chk.setChecked(bool(m.get("reasoning", False)))
        self.ctx_spin.setValue(int(m.get("contextWindow") or 0))
        self.max_spin.setValue(int(m.get("maxTokens") or 0))
        cost = m.get("cost") if isinstance(m.get("cost"), dict) else {}
        for k, sp in (("input", self.cost_in), ("output", self.cost_out),
                      ("cacheRead", self.cost_cr), ("cacheWrite", self.cost_cw)):
            val = cost.get(k)
            sp.setValue(float(val) if isinstance(val, (int, float)) else 0.0)
        extra = {k: v for k, v in m.items() if k not in self._FORM_MODEL_KEYS}
        self.extra_edit.setPlainText(json.dumps(extra, indent=2, ensure_ascii=False) if extra else "")

    def _on_select(self, new_row: int):
        if self._current_idx == new_row:
            return
        if self._current_idx >= 0 and not self._save_form(self._current_idx):
            self.list_widget.blockSignals(True)
            self.list_widget.setCurrentRow(self._current_idx)
            self.list_widget.blockSignals(False)
            return
        if 0 <= new_row < len(self._models):
            self._load_form(new_row)

    def _add_model(self):
        if not self._save_form(self._current_idx):
            return
        mid, ok = QInputDialog.getText(self, "Add Model", "Model ID:")
        if not ok or not mid.strip():
            return
        self._models.append({"id": mid.strip(), "name": mid.strip()})
        self._rebuild_list(select=len(self._models) - 1)

    def _add_from_catalog(self):
        if not self.catalog or not try_load_bundled_catalog(self.catalog):
            QMessageBox.information(self, "Catalog", "Model catalog is not loaded.")
            return
        dlg = CatalogModelPickerDialog(self, self.catalog)
        if dlg.exec() == QDialog.Accepted and dlg.selected_format:
            fmt = dlg.selected_format
            entry = {"id": fmt.model_id}
            if fmt.name:
                entry["name"] = fmt.name
            if fmt.reasoning is not None:
                entry["reasoning"] = bool(fmt.reasoning)
            if fmt.context_limit:
                entry["contextWindow"] = int(fmt.context_limit)
            if fmt.output_limit:
                entry["maxTokens"] = int(fmt.output_limit)
            cost = {}
            if fmt.cost_input is not None:
                cost["input"] = fmt.cost_input
            if fmt.cost_output is not None:
                cost["output"] = fmt.cost_output
            if fmt.cost_cache_read is not None:
                cost["cacheRead"] = fmt.cost_cache_read
            if fmt.cost_cache_write is not None:
                cost["cacheWrite"] = fmt.cost_cache_write
            if cost:
                entry["cost"] = cost
            self._models.append(entry)
            self._rebuild_list(select=len(self._models) - 1)

    def _remove_model(self):
        r = self.list_widget.currentRow()
        if 0 <= r < len(self._models):
            self._models.pop(r)
            self._current_idx = -1
            self._rebuild_list(select=min(r, len(self._models) - 1))

    def _on_accept(self):
        if self._save_form(self._current_idx):
            self.accept()

    def result_models(self) -> list:
        return [copy.deepcopy(m) for m in self._models]


class OmpProvidersTab(OmpTab):
    """Editor for ~/.omp/agent/models.yml providers + soft-delete trash."""

    TRASH_ROLE = Qt.UserRole + 1

    def __init__(self, app):
        super().__init__(app)
        self._dirty = False
        self._extra_root = {}
        self._providers_cache = {}
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search providers...")
        self.search_edit.textChanged.connect(lambda _: self._rebuild_table())
        top.addWidget(self.search_edit)

        self.show_trash_chk = QCheckBox("Show deleted")
        self.show_trash_chk.setToolTip(f"Removed providers are kept in {PROVIDER_TRASH_FILE}")
        self.show_trash_chk.toggled.connect(lambda _: self._rebuild_table())
        top.addWidget(self.show_trash_chk)

        for label, slot in (
            ("+ Add", self._add_provider),
            ("Import", self._import_providers),
            ("⚡ Health Check", self._health_check),
        ):
            b = QPushButton(label)
            b.clicked.connect(slot)
            top.addWidget(b)
        layout.addLayout(top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Provider", "API", "Base URL", "API Key", "Models", "Actions"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    def _trash_path(self):
        layered = self._layered()
        return layered.models_file if layered else None

    def _trashed(self) -> dict:
        path = self._trash_path()
        if path is None:
            return {}
        return {k: v for k, v in ProviderTrashStore().entries(path).items()
                if k not in self._providers_cache}

    def _on_edit(self, *_):
        if getattr(self, "_loading", False):
            return
        self._dirty = True
        self._mark_edited()

    def _on_item_changed(self, item):
        if getattr(self, "_loading", False):
            return
        old = item.data(Qt.UserRole)
        if not old or item.column() != 0:
            return
        new = item.text().strip()
        if new == old:
            return
        if not new or new in self._providers_cache:
            self.table.blockSignals(True)
            item.setText(old)
            self.table.blockSignals(False)
            QMessageBox.warning(self, "Rename Provider",
                                "Provider key cannot be empty" if not new else f"Provider '{new}' already exists")
            return
        self._providers_cache[new] = self._providers_cache.pop(old)
        item.setData(Qt.UserRole, new)
        self._on_edit()
        self._rebuild_table()

    def _rebuild_table(self):
        text = self.search_edit.text().lower().strip()
        live = [(k, v) for k, v in sorted(self._providers_cache.items())
                if not text or text in k.lower() or (isinstance(v, dict) and text in str(v.get("baseUrl", "")).lower())]
        trashed = self._trashed()
        dead = ([(k, v) for k, v in sorted(trashed.items())
                 if not text or text in k.lower()]
                if self.show_trash_chk.isChecked() else [])

        prev = self.table.blockSignals(True)
        self._loading = True
        try:
            self.table.setRowCount(len(live) + len(dead))
            for r, (key, pcfg) in enumerate(live):
                self._fill_live_row(r, key, pcfg)
            for r, (key, entry) in enumerate(dead, start=len(live)):
                self._fill_trash_row(r, key, entry)
        finally:
            self._loading = False
            self.table.blockSignals(prev)
        msg = f"{len(self._providers_cache)} providers"
        if trashed:
            msg += f" · {len(trashed)} deleted"
        self.status_label.setText(msg)

    def _fill_live_row(self, row: int, key: str, pcfg):
        valid = isinstance(pcfg, dict)
        pcfg = pcfg if valid else {}
        key_item = QTableWidgetItem(key)
        key_item.setData(Qt.UserRole, key)
        self.table.setItem(row, 0, key_item)

        api_combo = QComboBox()
        api_combo.setEditable(True)
        api_combo.addItem("")
        for a in OMP_MODEL_APIS:
            api_combo.addItem(a)
        api_combo.setCurrentText(str(pcfg.get("api", "")))
        api_combo.setEnabled(valid)
        api_combo.currentTextChanged.connect(lambda val, k=key: self._set_field(k, "api", val))
        self.table.setCellWidget(row, 1, api_combo)

        base_edit = QLineEdit(str(pcfg.get("baseUrl", "")))
        base_edit.setEnabled(valid)
        base_edit.textChanged.connect(lambda val, k=key: self._set_field(k, "baseUrl", val))
        self.table.setCellWidget(row, 2, base_edit)

        key_edit = MaskedLineEdit(str(pcfg.get("apiKey", "")), field_name="apiKey", secret=True)
        key_edit.setEnabled(valid)
        key_edit.textChanged.connect(lambda val, k=key: self._set_field(k, "apiKey", val))
        self.table.setCellWidget(row, 3, key_edit)

        models = pcfg.get("models") if isinstance(pcfg.get("models"), list) else []
        mwrap = QWidget()
        mlay = QHBoxLayout(mwrap)
        mlay.setContentsMargins(2, 0, 2, 0)
        mlay.addWidget(QLabel(f"{len(models)} models"), 1)
        mbtn = QPushButton("Models...")
        mbtn.setEnabled(valid)
        mbtn.clicked.connect(lambda _, k=key: self._edit_models(k))
        mlay.addWidget(mbtn)
        self.table.setCellWidget(row, 4, mwrap)

        awrap = QWidget()
        alay = QHBoxLayout(awrap)
        alay.setContentsMargins(0, 0, 0, 0)
        ebtn = QPushButton("JSON...")
        ebtn.setEnabled(valid)
        ebtn.clicked.connect(lambda _, k=key: self._edit_extra(k))
        rbtn = QPushButton("Remove")
        rbtn.clicked.connect(lambda _, k=key: self._remove_provider(k))
        alay.addWidget(ebtn)
        alay.addWidget(rbtn)
        self.table.setCellWidget(row, 5, awrap)

    def _fill_trash_row(self, row: int, key: str, entry):
        pcfg = entry if isinstance(entry, dict) else {}
        models = pcfg.get("models") if isinstance(pcfg.get("models"), list) else []
        for col, text in enumerate((key, str(pcfg.get("api", "")), str(pcfg.get("baseUrl", "")), "***", f"{len(models)} models")):
            item = QTableWidgetItem(text)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            font = item.font()
            font.setItalic(True)
            item.setFont(font)
            item.setForeground(Qt.gray)
            self.table.setItem(row, col, item)
        self.table.item(row, 0).setData(self.TRASH_ROLE, key)
        awrap = QWidget()
        alay = QHBoxLayout(awrap)
        alay.setContentsMargins(0, 0, 0, 0)
        rb = QPushButton("Restore")
        rb.clicked.connect(lambda _, k=key: self._restore_provider(k))
        pb = QPushButton("Delete permanently")
        pb.clicked.connect(lambda _, k=key: self._purge_provider(k))
        alay.addWidget(rb)
        alay.addWidget(pb)
        self.table.setCellWidget(row, 5, awrap)

    def _set_field(self, key: str, field: str, value: str):
        if getattr(self, "_loading", False):
            return
        pcfg = self._providers_cache.get(key)
        if not isinstance(pcfg, dict):
            return
        v = value.strip()
        if v:
            pcfg[field] = v
        else:
            pcfg.pop(field, None)
        self._on_edit()

    def _add_provider(self):
        name, ok = QInputDialog.getText(self, "Add Provider", "Provider ID:", QLineEdit.Normal, "custom-provider")
        if not ok or not name.strip():
            return
        name = name.strip()
        if name in self._providers_cache:
            QMessageBox.warning(self, "Add Provider", f"Provider '{name}' already exists.")
            return
        self._providers_cache[name] = {
            "baseUrl": "https://api.example.com/v1",
            "api": "openai-completions",
            "apiKey": "",
            "models": [],
        }
        self._on_edit()
        self._rebuild_table()

    def _edit_models(self, key: str):
        pcfg = self._providers_cache.get(key)
        if not isinstance(pcfg, dict):
            return
        models = pcfg.get("models") if isinstance(pcfg.get("models"), list) else []
        dlg = OmpProviderModelsDialog(self, key, models, catalog=getattr(self.app, "model_catalog", None))
        if dlg.exec() == QDialog.Accepted:
            pcfg["models"] = dlg.result_models()
            self._on_edit()
            self._rebuild_table()

    def _edit_extra(self, key: str):
        pcfg = self._providers_cache.get(key)
        if not isinstance(pcfg, dict):
            return
        dlg = JsonImportDialog(self, f"Provider JSON - {key}", "Edit raw JSON for this provider entry:")
        dlg.editor.setPlainText(json.dumps(pcfg, indent=2, ensure_ascii=False))
        if dlg.exec() == QDialog.Accepted:
            try:
                parsed = json.loads(dlg.editor.toPlainText())
                if not isinstance(parsed, dict):
                    raise ValueError("Provider entry must be a JSON object")
                self._providers_cache[key] = parsed
                self._on_edit()
                self._rebuild_table()
            except (json.JSONDecodeError, ValueError) as e:
                QMessageBox.warning(self, "Error", str(e))

    def _remove_provider(self, key: str):
        if key not in self._providers_cache:
            return
        if not _confirm(self, "Remove Provider", f"Remove provider '{key}'?\n\nIt can be restored via \"Show deleted\"."):
            return
        path = self._trash_path()
        try:
            if path is None:
                raise OSError("no models.yml file loaded")
            ProviderTrashStore().put(path, key, copy.deepcopy(self._providers_cache[key]))
        except (OSError, TypeError, ValueError) as e:
            QMessageBox.critical(self, "Remove Provider", f"Could not save '{key}' to trash:\n{e}")
            return
        self._providers_cache.pop(key, None)
        self._on_edit()
        self._rebuild_table()

    def _restore_provider(self, key: str):
        path = self._trash_path()
        entry = ProviderTrashStore().entries(path).get(key) if path is not None else None
        if entry is None:
            QMessageBox.warning(self, "Restore Provider", f"'{key}' is no longer in trash.")
            self._rebuild_table()
            return
        if key in self._providers_cache:
            QMessageBox.warning(self, "Restore Provider", f"Provider '{key}' already exists.")
            return
        self._providers_cache[key] = entry
        self._on_edit()
        self._rebuild_table()

    def _purge_provider(self, key: str):
        path = self._trash_path()
        if path is None:
            return
        if not _confirm(self, "Delete Permanently", f"Permanently delete '{key}' from trash?"):
            return
        try:
            ProviderTrashStore().discard(path, key)
        except OSError as e:
            QMessageBox.critical(self, "Delete Permanently", str(e))
        self._rebuild_table()

    def _import_providers(self):
        dlg = JsonImportDialog(self, "Import OMP Providers", "Paste JSON ({providers: {...}} or {name: provider}):")
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            data = json.loads(dlg.editor.toPlainText())
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            incoming = data.get("providers") if isinstance(data.get("providers"), dict) else data
            for k, v in incoming.items():
                if not isinstance(v, dict):
                    continue
                if k in self._providers_cache and not _confirm(self, "Overwrite", f"Provider '{k}' exists. Overwrite?"):
                    continue
                self._providers_cache[k] = v
            self._on_edit()
            self._rebuild_table()
        except (json.JSONDecodeError, ValueError) as e:
            QMessageBox.warning(self, "Import Error", str(e))

    def health_check_providers(self) -> dict:
        """Adapt models.yml providers to ProviderHealthCheckDialog input format."""
        out = {}
        for k, v in self._providers_cache.items():
            if not isinstance(v, dict):
                continue
            models_dict = {}
            for m in (v.get("models") if isinstance(v.get("models"), list) else []):
                if isinstance(m, dict) and m.get("id"):
                    models_dict[str(m["id"])] = dict(m)
            out[k] = {
                "package": v.get("api", ""),
                "settings": {"baseURL": v.get("baseUrl", ""), "apiKey": v.get("apiKey", "")},
                "models": models_dict,
            }
        return out

    def _health_check(self):
        path = self._trash_path()
        dlg = ProviderHealthCheckDialog(self, providers=self.health_check_providers(),
                                        config_path=str(path) if path else None)
        dlg.exec()

    def refresh(self):
        layered = self._layered()
        raw = layered.models_data if layered and isinstance(layered.models_data, dict) else {}
        self._extra_root = {k: copy.deepcopy(v) for k, v in raw.items() if k != "providers"}
        provs = raw.get("providers") if isinstance(raw.get("providers"), dict) else {}
        self._providers_cache = copy.deepcopy(provs)
        self._dirty = False
        self._rebuild_table()

    def collect(self, models_data: dict):
        if not self._dirty:
            return
        models_data.clear()
        models_data.update(copy.deepcopy(self._extra_root))
        models_data["providers"] = copy.deepcopy(self._providers_cache)


class OmpSettingsTab(OmpTab):
    """Schema-driven settings editor across all ~484 OMP config.yml keys."""

    def __init__(self, app):
        super().__init__(app)
        self._dirty = False
        self._staged = {}       # dotted_key -> (is_set, value)
        self._own_snapshot = {}
        self._schema = {}
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.currentIndexChanged.connect(lambda _: _omp_scope_change_guarded(self, self.scope_combo))
        top.addWidget(self.scope_combo)

        top.addWidget(QLabel("Group:"))
        self.group_combo = QComboBox()
        self.group_combo.currentIndexChanged.connect(lambda _: self._rebuild_rows())
        top.addWidget(self.group_combo)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search 480+ OMP settings...")
        self.search_edit.textChanged.connect(lambda _: self._rebuild_rows())
        top.addWidget(self.search_edit, 1)

        self.modified_only_chk = QCheckBox("Set in scope only")
        self.modified_only_chk.toggled.connect(lambda _: self._rebuild_rows())
        top.addWidget(self.modified_only_chk)
        layout.addLayout(top)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Key", "Type", "Value", "Description", "Reset"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    def _ensure_schema(self) -> dict:
        if not self._schema:
            self._schema = getattr(self.app, "omp_schema", None) or load_omp_schema(use_cli=False)
        return self._schema

    def _populate_groups(self):
        schema = self._ensure_schema()
        prefixes = sorted({k.split(".", 1)[0] for k in schema})
        cur = self.group_combo.currentData() or ""
        self.group_combo.blockSignals(True)
        self.group_combo.clear()
        self.group_combo.addItem("All groups", "")
        for p in prefixes:
            self.group_combo.addItem(p, p)
        idx = self.group_combo.findData(cur)
        self.group_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.group_combo.blockSignals(False)

    def _effective_own_value(self, key: str):
        if key in self._staged:
            is_set, val = self._staged[key]
            return is_set, val
        sentinel = object()
        val = get_nested(self._own_snapshot, key, sentinel)
        if val is sentinel:
            return False, None
        return True, val

    def _set_key(self, key: str, value):
        if getattr(self, "_loading", False):
            return
        self._staged[key] = (True, value)
        self._dirty = True
        self._mark_edited()

    def _unset_key(self, key: str):
        if getattr(self, "_loading", False):
            return
        self._staged[key] = (False, None)
        self._dirty = True
        self._mark_edited()
        self._rebuild_rows()

    def _make_editor(self, key: str, meta: dict, is_set: bool, val):
        typ = meta.get("type", "string")
        redacted = bool(meta.get("redacted", False))
        eff_hint = meta.get("value")
        if typ == "boolean":
            chk = QCheckBox("true" if (val if is_set else eff_hint) else "false")
            chk.setChecked(bool(val if is_set else eff_hint))
            chk.stateChanged.connect(lambda st, k=key, w=chk: (
                w.setText("true" if st else "false"),
                self._set_key(k, bool(st)),
            ))
            return chk
        if typ == "enum":
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItem("", "")
            choices = list(meta.get("enum") or OMP_FALLBACK_ENUMS.get(key) or [])
            if is_set and val is not None and str(val) not in choices:
                choices.append(str(val))
            for c in choices:
                combo.addItem(str(c), str(c))
            if is_set and val is not None:
                combo.setCurrentText(str(val))
            else:
                combo.setCurrentText("")
                combo.setToolTip(f"Default/effective: {eff_hint}")
            combo.currentTextChanged.connect(lambda txt, k=key: (
                self._set_key(k, txt.strip()) if txt.strip() else None
            ))
            return combo
        if typ == "number":
            edit = QLineEdit("" if not is_set or val is None else str(val))
            edit.setPlaceholderText(f"default: {eff_hint}" if eff_hint is not None else "(unset)")
            edit.editingFinished.connect(lambda k=key, w=edit: self._commit_number(k, w.text()))
            return edit
        if typ in ("array", "record"):
            txt = ""
            if is_set:
                txt = json.dumps(val, ensure_ascii=False)
            edit = QLineEdit(txt)
            edit.setPlaceholderText(f"JSON ({typ}) · default: {json.dumps(eff_hint, ensure_ascii=False)}" if eff_hint is not None else f"JSON ({typ})")
            edit.editingFinished.connect(lambda k=key, w=edit, t=typ: self._commit_json(k, w.text(), t))
            return edit
        # string
        txt = "" if not is_set or val is None else str(val)
        if redacted:
            w = MaskedLineEdit(txt, field_name=key, secret=True,
                               placeholder="(redacted)" if not txt else "")
            w.textChanged.connect(lambda v, k=key: self._set_key(k, v))
            return w
        edit = QLineEdit(txt)
        edit.setPlaceholderText(f"default: {eff_hint}" if eff_hint not in (None, "") else "(unset)")
        edit.textChanged.connect(lambda v, k=key: self._set_key(k, v))
        return edit

    def _commit_number(self, key: str, raw: str):
        s = raw.strip()
        if not s:
            return
        try:
            num = int(s) if re.fullmatch(r"-?\d+", s) else float(s)
            self._set_key(key, num)
        except ValueError:
            QMessageBox.warning(self, "Invalid Number", f"'{s}' is not a valid number for {key}")

    def _commit_json(self, key: str, raw: str, typ: str):
        s = raw.strip()
        if not s:
            return
        try:
            val = json.loads(s)
            if typ == "array" and not isinstance(val, list):
                raise ValueError("Expected a JSON array [...]")
            if typ == "record" and not isinstance(val, dict):
                raise ValueError("Expected a JSON object {...}")
            self._set_key(key, val)
        except (json.JSONDecodeError, ValueError) as e:
            QMessageBox.warning(self, "Invalid JSON", f"{key}: {e}")

    def _rebuild_rows(self):
        schema = self._ensure_schema()
        group = self.group_combo.currentData() or ""
        query = self.search_edit.text().lower().strip()
        mod_only = self.modified_only_chk.isChecked()

        matched = []
        for key in sorted(schema):
            if group and key != group and not key.startswith(group + "."):
                continue
            meta = schema[key]
            desc = str(meta.get("description", ""))
            if query and query not in key.lower() and query not in desc.lower():
                continue
            is_set, val = self._effective_own_value(key)
            if mod_only and not is_set:
                continue
            matched.append((key, meta, is_set, val))

        self._loading = True
        try:
            self.table.setRowCount(len(matched))
            for r, (key, meta, is_set, val) in enumerate(matched):
                kitem = QTableWidgetItem(key)
                kitem.setFlags(kitem.flags() & ~Qt.ItemIsEditable)
                if is_set:
                    f = kitem.font()
                    f.setBold(True)
                    kitem.setFont(f)
                self.table.setItem(r, 0, kitem)

                titem = QTableWidgetItem(str(meta.get("type", "string")))
                titem.setFlags(titem.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, 1, titem)

                self.table.setCellWidget(r, 2, self._make_editor(key, meta, is_set, val))

                ditem = QTableWidgetItem(str(meta.get("description", "")))
                ditem.setFlags(ditem.flags() & ~Qt.ItemIsEditable)
                ditem.setToolTip(str(meta.get("description", "")))
                self.table.setItem(r, 3, ditem)

                rbtn = QPushButton("Unset")
                rbtn.setEnabled(is_set)
                rbtn.clicked.connect(lambda _, k=key: self._unset_key(k))
                self.table.setCellWidget(r, 4, rbtn)
        finally:
            self._loading = False
        self.status_label.setText(f"Showing {len(matched)} / {len(schema)} settings")

    def refresh(self):
        _, own = self._scope_data()
        self._own_snapshot = copy.deepcopy(own)
        self._staged = {}
        self._dirty = False
        self._populate_scope_combo(self.scope_combo)
        self._populate_groups()
        self._rebuild_rows()

    def collect(self, data: dict):
        if not self._dirty:
            return
        for key, (is_set, val) in self._staged.items():
            if is_set:
                set_nested(data, key, val)
            else:
                pop_nested(data, key)


class OmpMcpTab(OmpTab):
    """Editor for OMP mcp.json / .mcp.json (`mcpServers` + `disabledServers[]`)."""

    def __init__(self, app):
        super().__init__(app)
        self._dirty_scopes = set()
        self._shown_scope = "user"
        self._cache = {"user": {}, "project": {}}
        layout = QVBoxLayout(self)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Scope:"))
        self.scope_combo = QComboBox()
        self.scope_combo.addItem("Global (~/.omp/agent/mcp.json)", "user")
        self.scope_combo.addItem("Project (.mcp.json)", "project")
        self.scope_combo.currentIndexChanged.connect(self._on_scope_change)
        bar.addWidget(self.scope_combo)
        bar.addStretch()
        layout.addLayout(bar)

        self.mcp_table = QTableWidget(0, 7)
        self.mcp_table.setHorizontalHeaderLabels([
            "Enabled", "name", "type", "command / url",
            "args (comma-separated)", "env (K=V, ...)", "headers (K=V, ...)",
        ])
        self.mcp_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.mcp_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.mcp_table.itemChanged.connect(self._edited)
        layout.addWidget(self.mcp_table)

        btns = QHBoxLayout()
        for label, slot in (
            ("Add server", lambda: self._add_row()),
            ("🧩 Hub / Templates", self._open_mcp_hub),
            ("Remove selected", self._remove_row),
        ):
            b = QPushButton(label)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch()
        layout.addLayout(btns)

    def _edited(self, *_):
        if getattr(self, "_loading", False):
            return
        self._dirty_scopes.add(self._shown_scope)
        self._mark_edited()

    def _add_row(self, name="", server=None, enabled=True):
        server = server if isinstance(server, dict) else {}
        r = self.mcp_table.rowCount()
        self.mcp_table.insertRow(r)

        chk = QCheckBox()
        chk.setChecked(bool(enabled))
        chk.stateChanged.connect(self._edited)
        cwrap = QWidget()
        clay = QHBoxLayout(cwrap)
        clay.setContentsMargins(0, 0, 0, 0)
        clay.setAlignment(Qt.AlignCenter)
        clay.addWidget(chk)
        self.mcp_table.setCellWidget(r, 0, cwrap)

        nitem = QTableWidgetItem(name)
        self.preserve(nitem, server)
        self.mcp_table.setItem(r, 1, nitem)

        typ = str(server.get("type") or ("http" if server.get("url") else "stdio"))
        combo = QComboBox()
        combo.addItem("", "")
        choices = list(OMP_MCP_TYPES)
        if typ and typ not in choices:
            choices.append(typ)
        for t in choices:
            combo.addItem(t, t)
        combo.setCurrentIndex(max(0, combo.findData(typ)))
        combo.currentIndexChanged.connect(self._edited)
        self.mcp_table.setCellWidget(r, 2, combo)

        target = server.get("command") if isinstance(server.get("command"), str) else str(server.get("url", "") or "")
        self.mcp_table.setItem(r, 3, QTableWidgetItem(str(target)))
        args = server.get("args") if isinstance(server.get("args"), list) else []
        args_text = ", ".join(str(a) for a in args)
        self.mcp_table.setItem(r, 4, QTableWidgetItem(args_text))

        texts = {}
        for col, key in ((5, "env"), (6, "headers")):
            val = server.get(key) if isinstance(server.get(key), dict) else {}
            texts[key] = ", ".join(f"{k}={v}" for k, v in val.items())
            w = MaskedLineEdit(texts[key], field_name=key, placeholder="KEY=value, ...", secret=True)
            w.textChanged.connect(self._edited)
            self.mcp_table.setCellWidget(r, col, w)
        nitem.setData(Qt.UserRole + 1, {"args": args_text, "env": texts["env"], "headers": texts["headers"]})
        self._edited()

    def _remove_row(self):
        if self.remove_current(self.mcp_table):
            self._edited()

    def _open_mcp_hub(self):
        dlg = MCPTemplateHubDialog(self, target_mode="openclaude")
        if dlg.exec() == QDialog.Accepted and dlg.result_server_key and dlg.result_server_config:
            key = dlg.result_server_key
            cur = self._collect_scope_doc(self._shown_scope)
            if key in cur.get("mcpServers", {}) and not _confirm(self, "Overwrite Server", f"Server '{key}' already exists. Overwrite?"):
                return
            self._add_row(key, dlg.result_server_config, enabled=True)

    @staticmethod
    def _pairs(text: str) -> dict:
        out = {}
        for part in text.split(","):
            if "=" in part:
                k, _, v = part.partition("=")
                if k.strip():
                    out[k.strip()] = v.strip()
        return out

    def _collect_scope_doc(self, scope: str) -> dict:
        doc = copy.deepcopy(self._cache.get(scope, {}))
        existing_disabled = [x for x in (doc.get("disabledServers") or []) if isinstance(x, str)]
        servers = {}
        seen_names = set()
        disabled = []
        for r in range(self.mcp_table.rowCount()):
            nitem = self.mcp_table.item(r, 1)
            name = nitem.text().strip() if nitem else ""
            if not name:
                continue
            seen_names.add(name)
            cwrap = self.mcp_table.cellWidget(r, 0)
            chk = cwrap.findChild(QCheckBox) if cwrap else None
            if chk and not chk.isChecked():
                disabled.append(name)

            srv = dict(self.preserved(nitem))
            combo = self.mcp_table.cellWidget(r, 2)
            typ = (combo.currentData() or "") if combo else ""
            target = self.cell_text(self.mcp_table, r, 3)
            args_text = self.cell_text(self.mcp_table, r, 4)
            env_w = self.mcp_table.cellWidget(r, 5)
            hdr_w = self.mcp_table.cellWidget(r, 6)
            env_text = env_w.value().strip() if env_w else ""
            hdr_text = hdr_w.value().strip() if hdr_w else ""

            if typ:
                srv["type"] = typ
            else:
                srv.pop("type", None)
            if typ in ("http", "sse"):
                srv["url"] = target
                srv.pop("command", None)
            elif target:
                srv["command"] = target
                srv.pop("url", None)

            initial = nitem.data(Qt.UserRole + 1) or {}
            for key, cur in (("args", args_text), ("env", env_text), ("headers", hdr_text)):
                if cur != str(initial.get(key, "")).strip():
                    if key == "args" and cur:
                        srv["args"] = [a.strip() for a in cur.split(",") if a.strip()]
                    elif key != "args" and cur:
                        srv[key] = self._pairs(cur)
                    else:
                        srv.pop(key, None)
            servers[name] = srv

        # Keep disabled entries for servers not listed in mcpServers (e.g. built-ins).
        preserved_disabled = [d for d in existing_disabled if d not in seen_names]
        all_disabled = preserved_disabled + [d for d in disabled if d not in preserved_disabled]
        doc["mcpServers"] = servers
        if all_disabled or "disabledServers" in doc:
            doc["disabledServers"] = all_disabled
        return doc

    def _load_scope_table(self, doc: dict):
        self.mcp_table.setRowCount(0)
        disabled = set(doc.get("disabledServers") or []) if isinstance(doc.get("disabledServers"), list) else set()
        srvs = doc.get("mcpServers") if isinstance(doc.get("mcpServers"), dict) else {}
        for name, srv in srvs.items():
            if isinstance(srv, dict):
                self._add_row(name, srv, enabled=(name not in disabled))

    def _on_scope_change(self, *_):
        new_scope = self.scope_combo.currentData() or "user"
        if new_scope == self._shown_scope:
            return
        self._cache[self._shown_scope] = self._collect_scope_doc(self._shown_scope)
        self._shown_scope = new_scope
        self._loading = True
        try:
            self._load_scope_table(self._cache.get(new_scope, {}))
        finally:
            self._loading = False

    def commit_current(self):
        self._cache[self._shown_scope] = self._collect_scope_doc(self._shown_scope)

    def dirty_scopes(self) -> set:
        return set(self._dirty_scopes)

    def scope_doc(self, scope: str) -> dict:
        return self._cache.get(scope, {})

    def refresh(self):
        layered = self._layered()
        self._loading = True
        try:
            self._dirty_scopes = set()
            self._cache["user"] = copy.deepcopy(layered.user_mcp_data) if layered else {}
            self._cache["project"] = copy.deepcopy(layered.project_mcp_data) if layered else {}
            self._load_scope_table(self._cache.get(self._shown_scope, {}))
        finally:
            self._loading = False


class OmpRawTab(OmpTab):
    """Raw YAML/JSON editor for OMP config files."""

    def __init__(self, app):
        super().__init__(app)
        self._modified = False
        self._raw_target = "user"
        layout = QVBoxLayout(self)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("File:"))
        self.target_combo = QComboBox()
        self.target_combo.currentIndexChanged.connect(self._on_target_change)
        bar.addWidget(self.target_combo)
        bar.addStretch()
        layout.addLayout(bar)

        self.editor = QPlainTextEdit()
        font = QFont("Monospace")
        font.setStyleHint(QFont.Monospace)
        self.editor.setFont(font)
        self.editor.textChanged.connect(self._on_text)
        layout.addWidget(self.editor)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

    def _populate_targets(self):
        layered = self._layered()
        cur = self._raw_target
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.target_combo.addItem("Global config.yml", "user")
        self.target_combo.addItem("Project .omp/config.yml", "project")
        self.target_combo.addItem("Custom models.yml", "models")
        self.target_combo.addItem("Global mcp.json", "user-mcp")
        self.target_combo.addItem("Project .mcp.json", "project-mcp")
        if layered:
            for pname in sorted(layered.profiles):
                self.target_combo.addItem(f"Profile {pname} (config.yml)", f"profile:{pname}")
        idx = self.target_combo.findData(cur)
        self.target_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._raw_target = self.target_combo.currentData() or "user"
        self.target_combo.blockSignals(False)

    def _is_json_target(self, target: str) -> bool:
        return target in ("user-mcp", "project-mcp")

    def _target_kind(self, target: str) -> str:
        if target == "models":
            return "omp_models"
        if self._is_json_target(target):
            return "omp_mcp"
        return "omp_config"

    def _on_target_change(self, *_):
        new_t = self.target_combo.currentData() or "user"
        if new_t == self._raw_target:
            return
        if self._modified:
            act = _confirm_unsaved(self.app, f"leave Raw '{self._raw_target}' with unsaved edits")
            if act == "cancel":
                self._set_combo(self.target_combo, self._raw_target, 0)
                return
            if act == "save":
                self.app._save()
        self._raw_target = new_t
        self.refresh()

    def _on_text(self, *_):
        self._modified = True
        self.app.oc_form_dirty = True
        self.app.status_bar.showMessage("Unsaved changes\u2026")
        self._validate()

    def _validate(self):
        target, data = self.parsed()
        if data is None:
            fmt = "JSON" if self._is_json_target(target) else "YAML"
            self.status_label.setStyleSheet("color: #c0392b;")
            self.status_label.setText(f"Invalid {fmt} syntax (must be a mapping/object)")
            return
        errors, warnings = omp_yaml_findings(data, self._target_kind(target))
        if errors or warnings:
            msgs = [f"error: {e}" for e in errors] + [f"warning: {w}" for w in warnings]
            self.status_label.setStyleSheet("color: #c0392b;" if errors else "color: #b9770e;")
            self.status_label.setText("\n".join(msgs[:5]))
        else:
            fmt = "JSON" if self._is_json_target(target) else "YAML"
            self.status_label.setStyleSheet("color: gray;")
            self.status_label.setText(f"Valid {fmt}")

    def parsed(self):
        target = self._raw_target
        text = self.editor.toPlainText()
        try:
            if self._is_json_target(target):
                data = json.loads(text) if text.strip() else {}
                return target, data if isinstance(data, dict) else None
            return target, loads_yaml_doc(text)
        except Exception:
            return target, None

    def refresh(self):
        layered = self._layered()
        self._populate_targets()
        if layered is None:
            return
        t = self._raw_target
        if t == "models":
            data = layered.models_data
        elif t == "user-mcp":
            data = layered.user_mcp_data
        elif t == "project-mcp":
            data = layered.project_mcp_data
        else:
            data = layered.scope_data(t)
        text = json.dumps(data, indent=2, ensure_ascii=False) if self._is_json_target(t) else (
            dumps_yaml_doc(data) if HAS_YAML else json.dumps(data, indent=2, ensure_ascii=False)
        )
        self._set_text(self.editor, text)
        self._modified = False
        self._validate()
