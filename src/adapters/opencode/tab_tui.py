# Terminal-client settings editor (OpenCode V2 cli.json).
#
# V1 tui.json keys are no longer written: V2 reads the legacy file once as a
# migration source and ignores it afterwards.  Conversion happens in
# core.format_v2 / MainWindow._make_cli_config.
class TuiPluginEditor(QWidget):
    """Manage V2 `plugins` directives in cli.json.

    Entries are strings (``"pkg"`` or ``"-pkg"`` to disable) or objects
    ``{"package": ..., "options": {...}}``.  No editor-side state cache is
    needed: disablement is expressed in the file itself.
    """

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._entry_map = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search plugins...")
        self.search_edit.textChanged.connect(self._filter)
        top.addWidget(self.search_edit)
        for text, slot in [("+ Add", self._add), ("Remove", self._remove)]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            top.addWidget(b)
        lay.addLayout(top)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Enabled", "Plugin", "Options"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        lay.addWidget(self.table)

        self.status = QLabel("Disabled plugins use V2 '-name' directives in cli.json.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: gray;")
        lay.addWidget(self.status)

    @staticmethod
    def _name_of(entry):
        if isinstance(entry, str):
            return entry[1:] if entry.startswith("-") else entry
        if isinstance(entry, dict) and isinstance(entry.get("package"), str):
            return entry["package"]
        return ""

    @staticmethod
    def _opts_of(entry):
        if isinstance(entry, dict) and isinstance(entry.get("options"), dict):
            return entry["options"]
        return None

    @property
    def _data(self):
        return self.app.cfg_tui.data if self.app.cfg_tui else {}

    def _entries(self):
        value = self._data.get("plugins", [])
        return value if isinstance(value, list) else []

    def _is_enabled(self, name):
        return any(not (isinstance(e, str) and e.startswith("-"))
                   and self._name_of(e) == name for e in self._entries())

    def _migrate_file_flag(self):
        """Compatibility no-op: plugin_enabled is a V1-only key."""
        return

    def _display_entries(self):
        entries = []
        seen = set()
        for entry in self._entries():
            name = self._name_of(entry)
            if name and name in seen:
                continue
            if name:
                seen.add(name)
            entries.append(entry)
        return entries

    def refresh(self):
        self._migrate_file_flag()
        self._update_table(self._display_entries())

    def _filter(self, text):
        if not text:
            self.refresh()
            return
        text = text.lower()
        self._update_table([e for e in self._display_entries()
                            if text in self._name_of(e).lower()])

    def _update_table(self, entries):
        self.table.blockSignals(True)
        self.table.setRowCount(len(entries))
        self._entry_map = {}
        for row, entry in enumerate(entries):
            name = self._name_of(entry)
            self._entry_map[name] = entry
            cb = QCheckBox()
            cb.setChecked(self._is_enabled(name))
            cb.stateChanged.connect(lambda _, n=name: self._toggle(n))
            cell = QWidget()
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setAlignment(Qt.AlignCenter)
            cl.addWidget(cb)
            self.table.setCellWidget(row, 0, cell)
            self.table.setItem(row, 1, QTableWidgetItem(name))
            self.table.setItem(row, 2, QTableWidgetItem(
                "(options)" if self._opts_of(entry) is not None else ""))
        self.table.blockSignals(False)
        self._update_status()

    def _update_status(self):
        n = self.table.rowCount()
        en = sum(1 for name in self._entry_map if self._is_enabled(name))
        self.status.setText(f"{n} plugins ({en} enabled)")

    def _write(self, entries):
        self.app.snapshot_state("tui")
        if entries:
            self._data["plugins"] = entries
        else:
            self._data.pop("plugins", None)
        self.app.mark_dirty("tui")
        self.refresh()

    def _toggle(self, name):
        entries = self._entries()
        if self._is_enabled(name):
            entries = [e for e in entries if self._name_of(e) != name]
            entries.append("-" + name)
        else:
            entries = [e for e in entries if not (
                isinstance(e, str) and e.lstrip("-") == name)]
            entries.append(self._entry_map.get(name, name))
        self._write(entries)

    def _add(self):
        name, ok = QInputDialog.getText(self, "Add CLI plugin", "Plugin package:",
                                        QLineEdit.Normal, "opencode-example-plugin")
        if not ok or not name.strip():
            return
        name = name.strip()
        if any(self._name_of(e) == name for e in self._entries()):
            QMessageBox.warning(self, "Error", f"Plugin '{name}' already exists")
            return
        self._write(self._entries() + [name])

    def _remove(self):
        rows = sorted({i.row() for i in self.table.selectedItems()}, reverse=True)
        if not rows:
            QMessageBox.information(self, "Remove", "Select plugins to remove first.")
            return
        if not _confirm(self, "Remove Plugins", f"Remove {len(rows)} selected plugins?"):
            return
        names = {self.table.item(r, 1).text() if self.table.item(r, 1) else "" for r in rows}
        self._write([e for e in self._entries() if self._name_of(e) not in names])

    def collect(self, data):
        """Plugin edits are applied directly to cfg_tui.data by _write()."""
        return


class CliTab(BaseTab):
    """Editor for the native V2 cli.json schema (terminal client only)."""

    def __init__(self, app):
        super().__init__(app)
        form = QFormLayout(self)

        def combo(label, options, group, parent=form):
            w = QComboBox()
            for text, value in options:
                w.addItem(text, value)
            w.currentIndexChanged.connect(self._t(group))
            parent.addRow(label, w)
            return w

        def check(label, group, parent=form):
            w = QCheckBox(label)
            w.stateChanged.connect(self._t(group))
            parent.addRow("", w)
            return w

        def spin(label, minimum, maximum, group, parent=form, special=None):
            w = QSpinBox()
            w.setRange(minimum, maximum)
            if special is not None:
                w.setSpecialValueText(special)
            w.valueChanged.connect(self._t(group))
            parent.addRow(label, w)
            return w

        def dspin(label, minimum, maximum, decimals, group, parent=form):
            w = QDoubleSpinBox()
            w.setRange(minimum, maximum)
            w.setDecimals(decimals)
            w.valueChanged.connect(self._t(group))
            parent.addRow(label, w)
            return w

        def text(label, group, parent=form):
            w = MaskedLineEdit("", field_name=label)
            w.edit.editingFinished.connect(self._t(group))
            parent.addRow(label, w)
            return w

        def group_box(title):
            box = QGroupBox(title)
            lay = QFormLayout(box)
            form.addRow(box)
            return lay

        # --- root ---
        self.schema_edit = text("$schema", "schema")
        self.animations = check("Animations", "animations")
        self.highlights = check("Show release highlights", "highlights")
        self.mouse = check("Enable mouse capture", "mouse")

        # --- appearance ---
        ap = group_box("Appearance")
        self.theme_name = text("Theme name", "theme", ap)
        self.theme_mode = combo("Theme mode", [("(default)", ""), ("system", "system"),
                                                ("dark", "dark"), ("light", "light")], "theme", ap)
        self.cursor_style = combo("Cursor style", [("(inherit)", ""), ("block", "block"),
                                                    ("underline", "underline"), ("line", "line"),
                                                    ("default", "default")], "cursor", ap)
        self.cursor_blink = QCheckBox("Blinking cursor")
        self.cursor_blink.stateChanged.connect(self._t("cursor"))
        ap.addRow("Cursor blinking", self.cursor_blink)

        # --- input ---
        inp = group_box("Input / scrolling / prompt")
        self.scroll_speed = dspin("Scroll speed", 0.001, 1000, 3, "scroll", inp)
        self.scroll_acc = QCheckBox("Scroll acceleration")
        self.scroll_acc.stateChanged.connect(self._t("scroll"))
        inp.addRow("Scroll acceleration", self.scroll_acc)
        self.prompt_editor = QCheckBox("Include active editor file")
        self.prompt_editor.stateChanged.connect(self._t("prompt"))
        inp.addRow("Prompt editor context", self.prompt_editor)
        self.prompt_paste = combo("Large paste display", [("(default)", ""),
                                                          ("compact", "compact"), ("full", "full")],
                                  "prompt", inp)
        self.prompt_preview = QCheckBox("Image attachment preview")
        self.prompt_preview.stateChanged.connect(self._t("prompt"))
        inp.addRow("Prompt image preview", self.prompt_preview)

        # --- session ---
        sess = group_box("Session")
        self.sess_sidebar = combo("Sidebar", [("(default)", ""), ("auto", "auto"),
                                              ("hide", "hide")], "session", sess)
        self.sess_scrollbar = QCheckBox("Transcript scrollbar")
        self.sess_scrollbar.stateChanged.connect(self._t("session"))
        sess.addRow("Scrollbar", self.sess_scrollbar)
        self.sess_submit = combo("Submit scroll", [("(default)", ""), ("bottom", "bottom"),
                                                   ("keep", "keep")], "session", sess)
        self.sess_thinking = combo("Reasoning", [("(default)", ""), ("show", "show"),
                                                 ("hide", "hide")], "session", sess)
        self.sess_grouping = combo("Grouping", [("(default)", ""), ("auto", "auto"),
                                                ("none", "none")], "session", sess)
        self.sess_image = QCheckBox("Transcript images")
        self.sess_image.stateChanged.connect(self._t("session"))
        sess.addRow("Image preview", self.sess_image)
        self.sess_tps = QCheckBox("Show tokens/second")
        self.sess_tps.stateChanged.connect(self._t("session"))
        sess.addRow("TPS footer", self.sess_tps)
        self.sess_markdown = combo("Markdown", [("(default)", ""), ("source", "source"),
                                                ("rendered", "rendered")], "session", sess)
        self.sess_location = combo("New session location", [("(default)", ""),
                                                            ("launch", "launch"),
                                                            ("inherit", "inherit")], "session", sess)
        self.sess_perms = combo("Permissions", [("(default)", ""), ("prompt", "prompt"),
                                                ("autoaccept", "autoaccept")], "session", sess)

        # --- tabs ---
        tabs = group_box("Session tabs")
        self.tabs_mode = combo("Mode", [("(default)", ""), ("auto", "auto"),
                                        ("on", "on"), ("off", "off")], "tabs", tabs)
        self.tabs_scope = combo("Scope", [("(default)", ""), ("cwd", "cwd"),
                                          ("global", "global")], "tabs", tabs)
        self.tabs_layout = combo("Layout", [("(default)", ""),
                                            ("horizontal", "horizontal"),
                                            ("vertical", "vertical")], "tabs", tabs)
        self.tabs_indicators = combo("Indicators", [("(default)", ""),
                                                    ("status", "status"),
                                                    ("numbers", "numbers")], "tabs", tabs)

        # --- diffs ---
        diffs = group_box("Diffs")
        self.diffs_source = combo("Initial scope", [("(default)", ""),
                                                    ("branch", "branch"),
                                                    ("committed", "committed"),
                                                    ("working", "working"),
                                                    ("turn", "turn")], "diffs", diffs)
        self.diffs_wrap = combo("Wrap", [("(default)", ""), ("word", "word"),
                                         ("none", "none")], "diffs", diffs)
        self.diffs_tree = QCheckBox("Show file tree")
        self.diffs_tree.stateChanged.connect(self._t("diffs"))
        diffs.addRow("File tree", self.diffs_tree)
        self.diffs_single = QCheckBox("Only selected patch")
        self.diffs_single.stateChanged.connect(self._t("diffs"))
        diffs.addRow("Single patch", self.diffs_single)
        self.diffs_view = combo("View", [("(default)", ""), ("auto", "auto"),
                                         ("split", "split"), ("unified", "unified")],
                                "diffs", diffs)

        # --- attention ---
        att = group_box("Alerts")
        self.att_notif = QCheckBox("System notifications")
        self.att_notif.stateChanged.connect(self._t("attention"))
        att.addRow("Notifications", self.att_notif)
        self.att_sound = QCheckBox("Attention sounds")
        self.att_sound.stateChanged.connect(self._t("attention"))
        att.addRow("Sound", self.att_sound)
        self.att_volume = dspin("Volume", 0, 1, 2, "attention", att)
        self.att_pack = text("Sound pack", "attention", att)

        # --- terminal / mini ---
        term = group_box("Terminal")
        self.term_title = QCheckBox("Update terminal title")
        self.term_title.stateChanged.connect(self._t("terminal"))
        term.addRow("Title", self.term_title)
        self.term_copy = combo("Copy on selection", [("(default)", ""),
                                                     ("manual", "manual"),
                                                     ("select", "select")], "terminal", term)

        mini = group_box("Mini interface")
        for key, label in (("thinking", "Reasoning"), ("tools", "Tool calls"),
                           ("shell_output", "Shell output"), ("turn_summary", "Turn summary"),
                           ("footer", "Footer"), ("splash", "Splash")):
            w = combo(label, [("(default)", ""), ("show", "show"), ("hide", "hide")],
                      "mini", mini)
            setattr(self, "mini_" + key, w)
        self.mini_spinner = text("Work spinner", "mini", mini)
        self.mini_mono = QCheckBox("Monochrome output")
        self.mini_mono.stateChanged.connect(self._t("mini"))
        mini.addRow("Monochrome", self.mini_mono)
        self.mini_replay = QCheckBox("Replay history")
        self.mini_replay.stateChanged.connect(self._t("mini"))
        mini.addRow("Replay", self.mini_replay)
        self.mini_limit = spin("Replay limit", 0, 10**6, "mini", mini, "(unset)")

        # --- keybinds / plugins / debug ---
        kb = group_box("Keybindings")
        self.leader_key = text("Leader key", "keybinds", kb)
        self.leader_timeout = spin("Leader timeout (ms)", 0, 10**6, "leader", kb, "(unset)")
        kb.addRow(QLabel("Other command bindings: edit 'keybinds' in Raw JSON."))

        pl = group_box("CLI plugins")
        self.plugins = TuiPluginEditor(app)
        pl.addRow(self.plugins)

        dbg = group_box("Debug / experiments")
        self.debug_devtools = QCheckBox("DevTools bar")
        self.debug_devtools.stateChanged.connect(self._t("debug"))
        dbg.addRow("DevTools", self.debug_devtools)
        self.debug_timing = QCheckBox("First-draw timing")
        self.debug_timing.stateChanged.connect(self._t("debug"))
        dbg.addRow("Timing", self.debug_timing)
        self.debug_tokens = combo("Turn tokens", [("(unset)", ""), ("off", False),
                                                  ("on", True), ("verbose", "verbose")],
                                  "debug", dbg)
        dbg.addRow(QLabel("experimental / keybinds / attention.sounds: Raw JSON."))

    def _t(self, group):
        def _h(*_):
            self._touched.add(group)
            self.app.mark_dirty("tui")
        return _h

    @staticmethod
    def _node(data, key):
        node = data.get(key)
        return dict(node) if isinstance(node, dict) else {}

    def _toggle_group(self, name):
        return name in self._touched

    def _put_node(self, data, key, node):
        self._put(data, key, node or None, None)

    def _collect_shows(self, node, prefix="mini_"):
        for key in ("thinking", "tools", "shell_output", "turn_summary", "footer", "splash"):
            self._put(node, key, getattr(self, prefix + key).currentData() or "", "")

    def refresh(self):
        data = self.app.cfg_tui.data if self.app.cfg_tui else {}
        self.schema_edit.set_value(data.get("$schema", ""))
        self._set_checked(self.animations, data.get("animations", False))
        self._set_checked(self.highlights, data.get("highlights", True))
        self._set_checked(self.mouse, data.get("mouse", True))

        theme = data.get("theme") if isinstance(data.get("theme"), dict) else {}
        self._set_text(self.theme_name.edit, theme.get("name", ""))
        self._set_combo(self.theme_mode, theme.get("mode", ""), 0)
        cursor = data.get("cursor") if isinstance(data.get("cursor"), dict) else {}
        self._set_combo(self.cursor_style, cursor.get("style", ""), 0)
        self._set_checked(self.cursor_blink, cursor.get("blinking", False))

        scroll = data.get("scroll") if isinstance(data.get("scroll"), dict) else {}
        self._set_double(self.scroll_speed, scroll.get("speed", 1.0))
        self._set_checked(self.scroll_acc, scroll.get("acceleration", False))
        prompt = data.get("prompt") if isinstance(data.get("prompt"), dict) else {}
        self._set_checked(self.prompt_editor, prompt.get("editor", False))
        self._set_combo(self.prompt_paste, prompt.get("paste", ""), 0)
        self._set_checked(self.prompt_preview, prompt.get("image_preview", True))

        for key, widget in (
            ("sidebar", self.sess_sidebar), ("submit_scroll", self.sess_submit),
            ("thinking", self.sess_thinking), ("grouping", self.sess_grouping),
            ("markdown", self.sess_markdown), ("new_location", self.sess_location),
            ("permissions", self.sess_perms)):
            self._set_combo(widget, (data.get("session") or {}).get(key, ""), 0)
        session = data.get("session") if isinstance(data.get("session"), dict) else {}
        for key, widget in (("scrollbar", self.sess_scrollbar),
                            ("image_preview", self.sess_image), ("tps", self.sess_tps)):
            self._set_checked(widget, session.get(key, False))

        tabs = data.get("tabs") if isinstance(data.get("tabs"), dict) else {}
        for key, widget in (("mode", self.tabs_mode), ("scope", self.tabs_scope),
                            ("layout", self.tabs_layout), ("indicators", self.tabs_indicators)):
            self._set_combo(widget, tabs.get(key, ""), 0)

        diffs = data.get("diffs") if isinstance(data.get("diffs"), dict) else {}
        for key, widget in (("source", self.diffs_source), ("wrap", self.diffs_wrap),
                            ("view", self.diffs_view)):
            self._set_combo(widget, diffs.get(key, ""), 0)
        self._set_checked(self.diffs_tree, diffs.get("tree", True))
        self._set_checked(self.diffs_single, diffs.get("single", False))

        att = data.get("attention") if isinstance(data.get("attention"), dict) else {}
        self._set_checked(self.att_notif, att.get("notifications", False))
        self._set_checked(self.att_sound, att.get("sound", False))
        self._set_double(self.att_volume, att.get("volume", 0.4))
        self._set_text(self.att_pack.edit, att.get("sound_pack", ""))

        term = data.get("terminal") if isinstance(data.get("terminal"), dict) else {}
        self._set_checked(self.term_title, term.get("title", True))
        self._set_combo(self.term_copy, term.get("copy", ""), 0)

        mini = data.get("mini") if isinstance(data.get("mini"), dict) else {}
        for key in ("thinking", "tools", "shell_output", "turn_summary", "footer", "splash"):
            self._set_combo(getattr(self, "mini_" + key), mini.get(key, ""), 0)
        self._set_text(self.mini_spinner.edit, mini.get("work_spinner", ""))
        self._set_checked(self.mini_mono, mini.get("mono", False))
        self._set_checked(self.mini_replay, mini.get("replay", True))
        self._set_spin(self.mini_limit, mini.get("replay_limit"))

        keybinds = data.get("keybinds") if isinstance(data.get("keybinds"), dict) else {}
        self._set_text(self.leader_key.edit, keybinds.get("leader", ""))
        self._set_spin(self.leader_timeout, (data.get("leader") or {}).get("timeout"))

        debug = data.get("debug") if isinstance(data.get("debug"), dict) else {}
        self._set_checked(self.debug_devtools, debug.get("devtools", False))
        self._set_checked(self.debug_timing, debug.get("timing", False))
        self._set_combo(self.debug_tokens, debug.get("turn_tokens", ""), 0)
        self.plugins.refresh()

    def collect(self, data):
        if "schema" in self._touched:
            self._put(data, "$schema", self.schema_edit.value(), "")
        for key, widget in (("animations", self.animations),
                            ("highlights", self.highlights), ("mouse", self.mouse)):
            if key in self._touched:
                data[key] = widget.isChecked()

        if "theme" in self._touched:
            node = self._node(data, "theme")
            self._put(node, "name", self.theme_name.value(), "")
            self._put(node, "mode", self.theme_mode.currentData() or "", "")
            self._put_node(data, "theme", node)
        if "cursor" in self._touched:
            node = self._node(data, "cursor")
            self._put(node, "style", self.cursor_style.currentData() or "", "")
            node["blinking"] = self.cursor_blink.isChecked()
            self._put_node(data, "cursor", node)
        if "scroll" in self._touched:
            node = self._node(data, "scroll")
            node["speed"] = self.scroll_speed.value()
            node["acceleration"] = self.scroll_acc.isChecked()
            self._put_node(data, "scroll", node)
        if "prompt" in self._touched:
            node = self._node(data, "prompt")
            node["editor"] = self.prompt_editor.isChecked()
            self._put(node, "paste", self.prompt_paste.currentData() or "", "")
            node["image_preview"] = self.prompt_preview.isChecked()
            self._put_node(data, "prompt", node)
        if "session" in self._touched:
            node = self._node(data, "session")
            for key, widget in (("sidebar", self.sess_sidebar),
                                ("submit_scroll", self.sess_submit),
                                ("thinking", self.sess_thinking),
                                ("grouping", self.sess_grouping),
                                ("markdown", self.sess_markdown),
                                ("new_location", self.sess_location),
                                ("permissions", self.sess_perms)):
                self._put(node, key, widget.currentData() or "", "")
            for key, widget in (("scrollbar", self.sess_scrollbar),
                                ("image_preview", self.sess_image), ("tps", self.sess_tps)):
                node[key] = widget.isChecked()
            self._put_node(data, "session", node)
        if "tabs" in self._touched:
            node = self._node(data, "tabs")
            for key, widget in (("mode", self.tabs_mode), ("scope", self.tabs_scope),
                                ("layout", self.tabs_layout),
                                ("indicators", self.tabs_indicators)):
                self._put(node, key, widget.currentData() or "", "")
            node.pop("enabled", None)  # V1 boolean alias is not written
            self._put_node(data, "tabs", node)
        if "diffs" in self._touched:
            node = self._node(data, "diffs")
            for key, widget in (("source", self.diffs_source), ("wrap", self.diffs_wrap),
                                ("view", self.diffs_view)):
                self._put(node, key, widget.currentData() or "", "")
            node["tree"] = self.diffs_tree.isChecked()
            node["single"] = self.diffs_single.isChecked()
            self._put_node(data, "diffs", node)
        if "attention" in self._touched:
            node = self._node(data, "attention")
            node["notifications"] = self.att_notif.isChecked()
            node["sound"] = self.att_sound.isChecked()
            node["volume"] = self.att_volume.value()
            self._put(node, "sound_pack", self.att_pack.value(), "")
            self._put_node(data, "attention", node)
        if "terminal" in self._touched:
            node = self._node(data, "terminal")
            node["title"] = self.term_title.isChecked()
            self._put(node, "copy", self.term_copy.currentData() or "", "")
            self._put_node(data, "terminal", node)
        if "mini" in self._touched:
            node = self._node(data, "mini")
            self._collect_shows(node)
            self._put(node, "work_spinner", self.mini_spinner.value(), "")
            node["mono"] = self.mini_mono.isChecked()
            node["replay"] = self.mini_replay.isChecked()
            self._put(node, "replay_limit", self.mini_limit.value() or None, None)
            self._put_node(data, "mini", node)
        if "keybinds" in self._touched:
            node = self._node(data, "keybinds")
            self._put(node, "leader", self.leader_key.value(), "")
            self._put_node(data, "keybinds", node)
        if "leader" in self._touched:
            node = self._node(data, "leader")
            self._put(node, "timeout", self.leader_timeout.value() or None, None)
            self._put_node(data, "leader", node)
        if "debug" in self._touched:
            node = self._node(data, "debug")
            node["devtools"] = self.debug_devtools.isChecked()
            node["timing"] = self.debug_timing.isChecked()
            self._put(node, "turn_tokens", self.debug_tokens.currentData(), "")
            self._put_node(data, "debug", node)
        self._touched.clear()


# Backwards-compatible alias used by older callers/tests.
TuiTab = CliTab
