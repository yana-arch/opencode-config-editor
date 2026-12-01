"""GUI offscreen tests for the oh-my-pi (omp) editor tabs and save flow."""
import json

import pytest

from tests.conftest import HAS_QT, app

pytestmark = pytest.mark.skipif(not HAS_QT, reason="PySide6 not available - skipping OMP GUI tests")


@pytest.fixture
def omp_win(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "SETTINGS_FILE", tmp_path / "settings.ini")
    monkeypatch.setattr(app, "OMP_SCHEMA_CACHE", tmp_path / "omp-schema.json")
    agent_dir = tmp_path / "omp-agent"
    agent_dir.mkdir()
    proj_dir = tmp_path / "proj"
    (proj_dir / ".omp").mkdir(parents=True)

    (agent_dir / "config.yml").write_text(
        "setupVersion: 3\n"
        "defaultThinkingLevel: high\n"
        "modelRoles:\n"
        "  default: myp/m1\n"
        "  tiny: myp/m1:auto\n"
        "  vision: myp/m1:low\n"
        "  judge: ollama/qwen3:8b\n"
        "retry:\n"
        "  fallbackChains:\n"
        "    web:\n"
        "      - web/tinyfish\n"
        "      - web/exa\n"
        "customUntouched:\n"
        "  keep: true\n",
        encoding="utf-8",
    )
    (agent_dir / "models.yml").write_text(
        "providers:\n"
        "  myp:\n"
        "    baseUrl: https://api.example.com/v1\n"
        "    api: openai-completions\n"
        "    apiKey: sk-omp-test\n"
        "    models:\n"
        "      - id: m1\n"
        "        name: Model One\n"
        "        reasoning: true\n"
        "        thinkingLevelMap:\n"
        "          high: high\n",
        encoding="utf-8",
    )
    (agent_dir / "mcp.json").write_text(
        json.dumps({
            "$schema": "https://omp.sh/mcp.json",
            "mcpServers": {
                "ctx": {"type": "stdio", "command": "npx", "args": ["-y", "pkg"]},
            },
            "disabledServers": ["builtin-off"],
        }),
        encoding="utf-8",
    )

    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent_dir))
    monkeypatch.setattr(app, "load_omp_schema", lambda use_cli=True, cache_path=None: {
        "defaultThinkingLevel": {"type": "enum", "enum": list(app.OMP_THINKING_LEVELS), "description": ""},
        "hideThinkingBlock": {"type": "boolean", "value": False, "description": "Hide thoughts"},
        "theme.dark": {"type": "string", "value": "dark", "description": "Dark theme"},
    })

    win = app.MainWindow(proj_dir, adapter=app.get_adapter("oh-my-pi"))
    win.agent_dir_for_test = agent_dir
    yield win
    win.close()


def test_omp_window_constructs_all_5_tabs_and_preserves_unknown_keys(omp_win):
    win = omp_win
    assert win.tabs.count() == 5
    titles = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert titles == ["Model Roles", "Providers (models.yml)", "Settings (All)", "MCP (mcp.json)", "Raw (per file)"]

    roles_tab = win._omp_roles_tab
    roles_tab.advisor_chk.setChecked(True)
    # Row 1 is 'plan': set base model in COL_MODEL and leave untouched rows verbatim
    roles_tab.roles_table.setItem(1, roles_tab.COL_MODEL, app.QTableWidgetItem("myp/m1"))
    win._save()

    saved = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved["customUntouched"] == {"keep": True}
    assert saved["setupVersion"] == 3
    assert saved["advisor"]["enabled"] is True
    assert saved["modelRoles"]["plan"] == "myp/m1"
    assert saved["modelRoles"]["tiny"] == "myp/m1:auto"
    assert saved["modelRoles"]["vision"] == "myp/m1:low"
    assert saved["modelRoles"]["judge"] == "ollama/qwen3:8b"


def test_omp_batch_assign_multiple_roles_keep_and_set_thinking(omp_win):
    win = omp_win
    roles_tab = win._omp_roles_tab
    browser = roles_tab.browser

    # Select rows for 'tiny' (currently :auto), 'vision' (currently :low), and 'judge' (no suffix)
    target_roles = {"tiny", "vision", "judge"}
    for r in range(roles_tab.roles_table.rowCount()):
        if roles_tab.cell_text(roles_tab.roles_table, r, roles_tab.COL_ROLE) in target_roles:
            roles_tab.roles_table.item(r, roles_tab.COL_CHECK).setCheckState(app.Qt.Checked)
    assert len(roles_tab.checked_role_rows()) == 3
    assert "3 selected" in browser.assign_btn.text()

    # Filter browser to 'web/tinyfish' and assign keeping each role's :thinking
    browser.source_combo.setCurrentIndex(browser.source_combo.findData("web"))
    browser.search_edit.setText("tinyfish")
    assert browser.table.rowCount() == 1
    browser.table.selectRow(0)
    browser.thinking_mode_combo.setCurrentIndex(browser.thinking_mode_combo.findData("__keep__"))
    browser.assign_btn.click()
    win._save()

    saved = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved["modelRoles"]["tiny"] == "web/tinyfish:auto"
    assert saved["modelRoles"]["vision"] == "web/tinyfish:low"
    assert saved["modelRoles"]["judge"] == "web/tinyfish"
    assert saved["modelRoles"]["default"] == "myp/m1"

    # Now set :high across the same 3 checked roles
    browser.thinking_mode_combo.setCurrentIndex(browser.thinking_mode_combo.findData("high"))
    browser.assign_btn.click()
    win._save()
    saved2 = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved2["modelRoles"]["tiny"] == "web/tinyfish:high"
    assert saved2["modelRoles"]["vision"] == "web/tinyfish:high"
    assert saved2["modelRoles"]["judge"] == "web/tinyfish:high"


def test_omp_fallback_chain_ordering_and_browser_append(omp_win):
    win = omp_win
    roles_tab = win._omp_roles_tab
    browser = roles_tab.browser

    web_row = next(
        r for r in range(roles_tab.roles_table.rowCount())
        if roles_tab.cell_text(roles_tab.roles_table, r, roles_tab.COL_ROLE) == "web"
    )
    roles_tab.roles_table.setCurrentCell(web_row, roles_tab.COL_ROLE)
    assert [roles_tab.chains_list.item(i).text() for i in range(roles_tab.chains_list.count())] == [
        "web/tinyfish", "web/exa",
    ]

    # Move item 1 up, and append 'myp/m1' from browser
    roles_tab.chains_list.setCurrentRow(1)
    roles_tab._move_chain_item(-1)
    browser.search_edit.setText("myp/m1")
    browser.table.selectRow(0)
    browser.add_fb_btn.click()
    win._save()

    saved = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved["retry"]["fallbackChains"]["web"] == ["web/exa", "web/tinyfish", "myp/m1"]


def test_omp_providers_trash_restore_and_models_list_preservation(omp_win, monkeypatch):
    win = omp_win
    ptab = win._omp_providers_tab
    monkeypatch.setattr(app, "_confirm", lambda *a, **k: True)

    # Soft delete and restore via ProviderTrashStore
    ptab._remove_provider("myp")
    assert "myp" not in ptab._providers_cache
    assert "myp" in app.ProviderTrashStore().entries(win.omp_layered.models_file)

    ptab._restore_provider("myp")
    assert "myp" in ptab._providers_cache
    assert ptab._providers_cache["myp"]["models"][0]["thinkingLevelMap"] == {"high": "high"}

    win._save()
    saved_models = app.loads_yaml_doc((win.agent_dir_for_test / "models.yml").read_text(encoding="utf-8"))
    assert saved_models["providers"]["myp"]["models"][0]["thinkingLevelMap"] == {"high": "high"}
    assert app.ProviderTrashStore().entries(win.omp_layered.models_file) == {}


def test_omp_settings_tab_sets_and_unsets_across_filter(omp_win):
    win = omp_win
    stab = win._omp_settings_tab
    stab._set_key("hideThinkingBlock", True)
    stab.search_edit.setText("theme")  # filters hideThinkingBlock out of view
    stab._set_key("theme.dark", "tokyo-night")
    win._save()

    saved = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved["hideThinkingBlock"] is True
    assert saved["theme"]["dark"] == "tokyo-night"


def test_omp_mcp_tab_toggles_disabled_servers_and_keeps_builtins(omp_win):
    win = omp_win
    mtab = win._agent_mcp_tab
    chk = mtab.mcp_table.cellWidget(0, 0).findChild(app.QCheckBox)
    assert chk.isChecked() is True
    chk.setChecked(False)
    win._save()

    saved_mcp = json.loads((win.agent_dir_for_test / "mcp.json").read_text(encoding="utf-8"))
    assert saved_mcp["$schema"] == "https://omp.sh/mcp.json"
    assert "ctx" in saved_mcp["mcpServers"]
    assert saved_mcp["disabledServers"] == ["builtin-off", "ctx"]


def test_omp_raw_tab_saves_valid_yaml_and_blocks_invalid(omp_win):
    win = omp_win
    raw = win._agent_raw_tab
    win.tabs.setCurrentWidget(raw)

    raw.editor.setPlainText("{broken: [yaml")
    win._save()
    assert "invalid" in win.status_bar.currentMessage().lower()

    raw.editor.setPlainText("setupVersion: 4\ntheme:\n  dark: nord\n")
    win._save()
    saved = app.loads_yaml_doc((win.agent_dir_for_test / "config.yml").read_text(encoding="utf-8"))
    assert saved == {"setupVersion": 4, "theme": {"dark": "nord"}}
