# Permissions & policies tabs (OpenCode V2).
#
# V2 uses an ordered `permissions` array of {action, resource, effect} rules;
# the V1 `permission` object is displayed read-only as a migration hint.
class PermissionTab(QWidget):
    """V2 permission-rule editor with search."""

    V1_ACTIONS = {
        "bash": "shell", "task": "subagent", "write": "edit", "patch": "edit",
    }

    def __init__(self, app):
        super().__init__()
        self.app = app

        layout = QVBoxLayout(self)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search permissions...")
        self.search_edit.textChanged.connect(self._filter_permissions)
        layout.addWidget(self.search_edit)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Action", "Resource", "Effect"])
        self.tree.setColumnCount(3)
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        layout.addWidget(self.tree)

        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: gray;")
        layout.addWidget(self.hint)

        buttons = QHBoxLayout()
        add_btn = QPushButton("+ Add Rule")
        add_btn.clicked.connect(self._add_rule)
        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(self._remove_selected)
        buttons.addWidget(add_btn)
        buttons.addWidget(remove_btn)
        layout.addLayout(buttons)
        self.refresh()

    @property
    def _cfg(self):
        return self.app.cfg if self.app.cfg else None

    def _rules(self):
        cfg = self._cfg
        value = cfg.data.get("permissions") if cfg else None
        return value if isinstance(value, list) else []

    def _legacy(self):
        cfg = self._cfg
        return (cfg.data.get("permission") if cfg else None)

    def _filter_permissions(self, text):
        text = text.lower()
        self._update_tree([r for r in self._rules()
                           if any(text in str(r.get(k, "")).lower()
                                  for k in ("action", "resource", "effect"))])

    def _update_tree(self, rules=None):
        self.tree.clear()
        if rules is None:
            rules = self._rules()
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            item = QTreeWidgetItem(self.tree)
            item.setText(0, str(rule.get("action", "")))
            item.setText(1, str(rule.get("resource", "")))
            item.setText(2, str(rule.get("effect", "")))
            item.setData(0, Qt.UserRole, dict(rule))

        legacy = self._legacy()
        if legacy is not None:
            self.hint.setText(
                "V1 'permission' block is read-only. Use Tools → Universal Config "
                "Converter (OpenCode V1 → V2) to migrate it to this ordered list.")
            if not rules and isinstance(legacy, dict):
                for action, value in legacy.items():
                    if isinstance(value, dict):
                        for path, effect in value.items():
                            item = QTreeWidgetItem(self.tree)
                            item.setText(0, self.V1_ACTIONS.get(action, action))
                            item.setText(1, str(path))
                            item.setText(2, str(effect))
                    else:
                        item = QTreeWidgetItem(self.tree)
                        item.setText(0, self.V1_ACTIONS.get(action, action))
                        item.setText(1, "*")
                        item.setText(2, str(value))
        else:
            self.hint.setText("Rules are evaluated in order; later rules can override earlier ones.")
        self.tree.resizeColumnToContents(0)

    def refresh(self):
        self._update_tree()

    def _add_rule(self):
        cfg = self._cfg
        if cfg is None:
            return
        action, ok = QInputDialog.getText(
            self, "Add Permission Rule", "Action:", QLineEdit.Normal, "shell")
        if not ok or not action.strip():
            return
        resource, ok = QInputDialog.getText(
            self, "Add Permission Rule", "Resource:", QLineEdit.Normal, "*")
        if not ok or not resource.strip():
            return
        effect, ok = QInputDialog.getItem(
            self, "Add Permission Rule", "Effect:", ["ask", "allow", "deny"], 0, False)
        if not ok:
            return
        self.app.snapshot_state("opencode")
        rules = cfg.data.setdefault("permissions", [])
        if not isinstance(rules, list):
            rules = cfg.data["permissions"] = []
        rules.append({
            "action": self.V1_ACTIONS.get(action.strip(), action.strip()),
            "resource": resource.strip(), "effect": effect,
        })
        cfg.data.pop("permission", None)
        self.app.mark_dirty("opencode")
        self.refresh()

    def _remove_selected(self):
        cfg = self._cfg
        if cfg is None:
            return
        rows = sorted({item.treeWidget().indexOfTopLevelItem(item)
                       for item in self.tree.selectedItems() if item.parent() is None},
                      reverse=True)
        if not rows:
            QMessageBox.information(self, "Remove", "Select permission rules to remove")
            return
        self.app.snapshot_state("opencode")
        rules = self._rules()
        for row in rows:
            if 0 <= row < len(rules):
                rules.pop(row)
        if not rules:
            cfg.data.pop("permissions", None)
        self.app.mark_dirty("opencode")
        self.refresh()

    def collect(self, data: dict):
        """Rules are written directly to cfg.data by the add/remove actions."""
        return


class PoliciesTab(QWidget):
    """Editor for the ordered V2 `policies` array."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search policies...")
        self.search_edit.textChanged.connect(
            lambda text: self._update_tree([p for p in self._policies()
                                            if text.lower() in str(p).lower()]))
        lay.addWidget(self.search_edit)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Action", "Resource", "Effect"])
        self.tree.setSelectionMode(QTreeWidget.ExtendedSelection)
        lay.addWidget(self.tree)
        lay.addWidget(QLabel(
            "Policies enforce provider/tool/MCP restrictions. Ordered statements "
            "from broader config can be overridden by narrower config."))
        buttons = QHBoxLayout()
        add = QPushButton("+ Add Policy")
        add.clicked.connect(self._add)
        remove = QPushButton("Remove Selected")
        remove.clicked.connect(self._remove)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        lay.addLayout(buttons)
        self.refresh()

    def _policies(self):
        cfg = self.app.cfg
        value = cfg.data.get("policies") if cfg else None
        return value if isinstance(value, list) else []

    def _update_tree(self, policies=None):
        self.tree.clear()
        for policy in self._policies() if policies is None else policies:
            if not isinstance(policy, dict):
                continue
            item = QTreeWidgetItem(self.tree)
            item.setText(0, str(policy.get("action", "")))
            item.setText(1, str(policy.get("resource", "")))
            item.setText(2, str(policy.get("effect", "")))
            item.setData(0, Qt.UserRole, dict(policy))
        self.tree.resizeColumnToContents(0)

    def refresh(self):
        self._update_tree()

    def _add(self):
        cfg = self.app.cfg
        if cfg is None:
            return
        action, ok = QInputDialog.getText(self, "Add Policy", "Action:",
                                          QLineEdit.Normal, "provider.use")
        if not ok or not action.strip():
            return
        resource, ok = QInputDialog.getText(self, "Add Policy", "Resource:",
                                            QLineEdit.Normal, "*")
        if not ok or not resource.strip():
            return
        effect, ok = QInputDialog.getItem(self, "Add Policy", "Effect:",
                                          ["allow", "deny"], 0, False)
        if not ok:
            return
        self.app.snapshot_state("opencode")
        rules = cfg.data.setdefault("policies", [])
        if not isinstance(rules, list):
            rules = cfg.data["policies"] = []
        rules.append({"action": action.strip(), "resource": resource.strip(),
                      "effect": effect})
        self.app.mark_dirty("opencode")
        self.refresh()

    def _remove(self):
        cfg = self.app.cfg
        if cfg is None:
            return
        rows = sorted({item.treeWidget().indexOfTopLevelItem(item)
                       for item in self.tree.selectedItems() if item.parent() is None},
                      reverse=True)
        if not rows:
            return
        self.app.snapshot_state("opencode")
        rules = self._policies()
        for row in rows:
            if 0 <= row < len(rules):
                rules.pop(row)
        if not rules:
            cfg.data.pop("policies", None)
        self.app.mark_dirty("opencode")
        self.refresh()

    def collect(self, data: dict):
        return
