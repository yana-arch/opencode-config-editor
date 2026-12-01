"""Provider Settings form dialog: URL/key inputs instead of a raw JSON blob."""
import json

import pytest

from tests.conftest import HAS_QT, app

pytestmark = pytest.mark.skipif(not HAS_QT, reason="PySide6 not available")

FAKE_KEY = "TEST_KEY_ABCDEFG"


def test_dialog_seeds_fields_and_masks_api_key(qapp):
    dlg = app.ProviderSettingsDialog(None, "openrouter", {
        "baseURL": "https://openrouter.ai/api/v1",
        "apiKey": FAKE_KEY,
        "timeout": 3000,
        "customOption": {"keep": True},
    })
    assert dlg.base_edit.value() == "https://openrouter.ai/api/v1"
    assert dlg.apikey_edit.is_secret is True
    assert dlg.apikey_edit.value() == FAKE_KEY
    assert FAKE_KEY not in dlg.apikey_edit.edit.text()
    assert dlg._timeouts["timeout"][0].value() == 3000
    assert json.loads(dlg.other_editor.toPlainText()) == {"customOption": {"keep": True}}


def test_dialog_values_round_trip(qapp, monkeypatch):
    monkeypatch.setattr(app.QMessageBox, "warning", lambda *a, **k: None)
    dlg = app.ProviderSettingsDialog(None, "p", {
        "baseURL": "https://old/v1", "apiKey": FAKE_KEY, "headerTimeout": 1000,
    })
    new_key = "TEST_KEY_NEW"
    dlg.base_edit.set_value("https://new/v1")
    dlg.apikey_edit.set_value(new_key)
    dlg._timeouts["timeout"][1].setChecked(True)   # "no timeout (false)"
    dlg._timeouts["headerTimeout"][0].setValue(0)  # unset
    dlg.other_editor.setPlainText(json.dumps({"custom": 1}))

    assert dlg.values() == {
        "baseURL": "https://new/v1",
        "apiKey": new_key,
        "timeout": False,
        "custom": 1,
    }


def test_dialog_rejects_duplicate_key_in_other_json(qapp, monkeypatch):
    warnings = []
    monkeypatch.setattr(app.QMessageBox, "warning",
                        lambda *a, **k: warnings.append(a[2]))
    dlg = app.ProviderSettingsDialog(None, "p", {})
    dlg.base_edit.set_value("https://x/v1")
    dlg.other_editor.setPlainText('{"baseURL": "https://y/v1"}')
    assert dlg.values() is None
    assert warnings


def test_provider_tab_saves_v2_settings_from_form(qapp, monkeypatch):
    fake = type("App", (), {
        "cfg": type("Cfg", (), {"data": {"providers": {"p": {}}}})(),
        "snapshot_state": lambda self, *a: None,
        "mark_dirty": lambda self, *a: None,
        "refresh": lambda self, *a: None,
    })()
    tab = app.ProvidersTab(fake)

    class StubDialog:
        def __init__(self, parent, name, settings):
            assert name == "p"

        def exec(self):
            return app.QDialog.Accepted

        def values(self):
            return {"baseURL": "https://x/v1", "apiKey": FAKE_KEY}

    monkeypatch.setattr(app, "ProviderSettingsDialog", StubDialog)
    tab._edit_options("p")
    assert fake.cfg.data["providers"]["p"]["settings"] == {
        "baseURL": "https://x/v1", "apiKey": FAKE_KEY}
