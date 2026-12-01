"""OpenCode V2 support: native format conversion, cli.json migration and
schema/detection wiring. Pure helpers are tested without Qt where possible.
"""
import json

from tests.conftest import HAS_QT, app


def test_convert_v1_scalars_and_permissions():
    v2, notes = app.convert_opencode_v1_to_v2({
        "autoupdate": False,
        "snapshot": False,
        "attachment": {"image": {"auto_resize": True}},
        "logLevel": "DEBUG",
        "permission": {"bash": {"git push *": "ask"}, "edit": "allow"},
        "tools": {"websearch": False},
        "customKey": {"keep": True},
    })
    assert v2["update"] == "disable"
    assert v2["snapshots"] is False
    assert v2["media"]["image"]["auto_resize"] is True
    assert "logLevel" not in v2
    assert v2["permissions"] == [
        {"action": "shell", "resource": "git push *", "effect": "ask"},
        {"action": "edit", "resource": "*", "effect": "allow"},
        {"action": "websearch", "resource": "*", "effect": "deny"},
    ]
    assert v2["customKey"] == {"keep": True}
    assert any("logLevel" in note for note in notes)


def test_convert_v1_agents_commands_and_providers():
    v2, _ = app.convert_opencode_v1_to_v2({
        "agent": {"reviewer": {"prompt": "Review.", "disable": False,
                               "maxSteps": 5, "variant": "high",
                               "model": "anthropic/claude-sonnet-4"}},
        "mode": {"legacy": {"prompt": "Primary.", "disable": True}},
        "command": {"release": {"template": "Release.", "subtask": True,
                                "model": "openai/gpt-5", "variant": "low"}},
        "small_model": "anthropic/claude-haiku",
        "provider": {"azure-cognitive-services": {
            "npm": "@ai-sdk/azure", "api": "https://azure/v1",
            "options": {"apiKey": "KEY_FOR_TEST_ONLY", "setCacheKey": True},
            "models": {"gpt": {"id": "gpt-5", "status": "deprecated",
                               "cost": {"input": 1, "cache_read": 0.1},
                               "variants": {"high": {"reasoningEffort": "high"}}}},
        }},
    })
    assert v2["agents"]["reviewer"]["system"] == "Review."
    assert v2["agents"]["reviewer"]["model"] == "anthropic/claude-sonnet-4#high"
    assert v2["agents"]["reviewer"]["steps"] == 5
    assert v2["agents"]["legacy"]["mode"] == "primary"
    assert v2["agents"]["title"]["model"] == "anthropic/claude-haiku"
    assert v2["commands"]["release"]["subagent"] is True
    assert v2["commands"]["release"]["model"] == "openai/gpt-5#low"
    azure = v2["providers"]["azure"]
    assert azure["package"] == "aisdk:@ai-sdk/azure"
    assert azure["settings"]["baseURL"] == "https://azure/v1"
    assert azure["compatibility"]["supportsPromptCacheKey"] is True
    model = azure["models"]["gpt"]
    assert model["modelID"] == "gpt-5"
    assert model["disabled"] is True
    assert model["cost"]["cache"]["read"] == 0.1
    assert model["variants"] == [{"id": "high", "settings": {"reasoningEffort": "high"}}]
    assert "azure-cognitive-services" not in v2["providers"]


def test_convert_v1_mcp_compaction_skills_and_policies():
    v2, notes = app.convert_opencode_v1_to_v2({
        "mcp": {"playwright": {"type": "local", "command": ["bunx", "pw"],
                               "enabled": False, "timeout": 30000,
                               "clientId": "id"}},
        "compaction": {"preserve_recent_tokens": 8000, "reserved": 20000,
                       "tail_turns": 3, "prune": True},
        "skills": {"paths": ["./team"], "urls": ["https://example.com/skills"]},
        "reference": {"docs": "../docs"},
        "plugin": ["my-plugin"],
        "enabled_providers": ["openai"],
        "disabled_providers": ["anthropic"],
        "experimental": {"mcp_timeout": 5000},
    })
    server = v2["mcp"]["servers"]["playwright"]
    assert server["disabled"] is True
    assert server["timeout"] == {"catalog": 30000, "execution": 30000}
    assert server["client_id"] == "id"
    assert v2["compaction"]["keep"]["tokens"] == 8000
    assert v2["compaction"]["buffer"] == 20000
    assert "tail_turns" not in v2["compaction"]
    assert v2["skills"] == ["./team", "https://example.com/skills"]
    assert v2["references"] == {"docs": "../docs"}
    assert v2["plugins"] == ["my-plugin"]
    assert {"action": "provider.use", "resource": "anthropic",
            "effect": "deny"} in v2["policies"]
    assert any("tail_turns" in n for n in notes)


def test_convert_tui_to_cli():
    cli, notes = app.convert_tui_to_cli({
        "theme": "tokyonight",
        "plugin": ["a", ["b", {"x": 1}], "c"],
        "plugin_enabled": {"a": False, "builtin": False, "c": True},
        "scroll_speed": 2.0,
        "scroll_acceleration": {"enabled": True},
        "leader_timeout": 1500,
        "diff_style": "stacked",
        "prompt": {"max_height": 10},
        "attention": {"enabled": True, "sound": True},
        "keybinds": {"app.exit": ["ctrl+c"]},
    })
    assert cli["theme"] == {"name": "tokyonight"}
    assert cli["plugins"] == [
        "-a", {"package": "b", "options": {"x": 1}}, "c", "-builtin"]
    assert cli["scroll"] == {"speed": 2.0, "acceleration": True}
    assert cli["leader"] == {"timeout": 1500}
    assert "diff_style" not in cli
    assert "prompt" not in cli or "max_height" not in cli["prompt"]
    assert "enabled" not in cli["attention"]
    assert cli["keybinds"]["app.exit"] == ["ctrl+c"]
    assert notes


def test_format_detection_distinguishes_v1_v2_and_claude_settings():
    assert app.detect_config_format({"permissions": {"allow": ["git"]}}) == "openclaude_settings"
    assert app.detect_config_format({"provider": {"p": {}}}) == "opencode"
    assert app.detect_config_format({"agents": {"a": {}}}) == "opencode_v2"
    assert app.detect_config_format({"permissions": [{"action": "edit"}]}) == "opencode_v2"
    assert app.detect_config_format({"theme": {"name": "x"}}) == "cli_v2"
    assert app.detect_config_format({"plugin": ["x"], "plugin_enabled": {}}) == "opencode"
    assert app.is_native_cli({"$schema": "https://opencode.ai/v2/cli.json"}) is True


def test_validator_uses_v2_schemas():
    validator = app.Validator()
    assert validator._schema_source("cli")[0] == "https://opencode.ai/v2/cli.json"
    assert validator._schema_source("opencode")[0] == "https://opencode.ai/config.json"
    hard, errors, warnings = validator.validate({"permission": {"edit": "allow"}}, "opencode")
    assert hard is True
    assert errors == []
    assert any("V1 field 'permission'" in w for w in warnings)


def test_adapter_exposes_v2_targets_without_project_cli():
    targets = app._opencode_targets(app.Path("/tmp/project"))
    labels = [label for label, _, _ in targets]
    assert any("cli.json (V2)" in label for label in labels)
    assert not any("Project cli.json" in label for label in labels)
    assert ("opencode.json", "opencode") in app.OPENCODE_ADAPTER.raw_files
    assert ("cli.json", "tui") in app.OPENCODE_ADAPTER.raw_files


class TestLegacyCliLoad:
    """A V1 global tui.json is a migration source, never a write target."""

    def test_legacy_tui_migrates_in_memory(self, qapp, tmp_path, monkeypatch):
        if not HAS_QT:
            return
        monkeypatch.setattr(app, "SETTINGS_FILE", tmp_path / "settings.ini")
        config_dir = app.Path.home() / ".config" / "opencode"
        config_dir.mkdir(parents=True)
        (config_dir / "tui.json").write_text(json.dumps({
            "theme": "tokyonight", "plugin": ["a"],
            "plugin_enabled": {"a": False},
        }), encoding="utf-8")
        win = app.MainWindow(tmp_path)
        assert win.cfg_tui.path == app.Path.home() / ".config" / "opencode" / "cli.json"
        assert getattr(win.cfg_tui, "legacy_tui", False) is True
        assert win.cfg_tui.data["theme"] == {"name": "tokyonight"}
        assert "-a" in win.cfg_tui.data["plugins"]
        assert win.dirty_tui is True
        win._save()
        assert (config_dir / "cli.json").exists()
        assert json.loads((config_dir / "tui.json").read_text())["theme"] == "tokyonight"
        win.close()
