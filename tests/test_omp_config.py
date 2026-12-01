"""Core unit tests for the oh-my-pi (omp) adapter: YAML I/O, schema parsing,
layered config loading/saving, and adapter registration.
"""
import json

import pytest

from tests.conftest import ROOT, app


def test_adapter_registered_with_omp_alias():
    spec = app.get_adapter("oh-my-pi")
    assert spec is not None
    assert spec is app.get_adapter("omp")
    assert "omp_config" in spec.kinds
    assert "omp_models" in spec.kinds
    assert "omp_mcp" in spec.kinds


def test_nested_key_helpers_set_get_and_prune():
    data = {"existing": True}
    app.set_nested(data, "retry.fallbackChains.web", ["a/1", "b/2"])
    assert app.get_nested(data, "retry.fallbackChains.web") == ["a/1", "b/2"]
    assert app.get_nested(data, "missing.path", "fallback") == "fallback"

    app.pop_nested(data, "retry.fallbackChains.web")
    assert "retry" not in data
    assert data == {"existing": True}


def test_yaml_roundtrip_preserves_order_and_rejects_non_mapping():
    raw = "setupVersion: 3\nmodelRoles:\n  default: openai/gpt-5\n  smol: google/flash\n"
    parsed = app.loads_yaml_doc(raw)
    assert parsed["setupVersion"] == 3
    assert parsed["modelRoles"]["smol"] == "google/flash"
    dumped = app.dumps_yaml_doc(parsed)
    assert app.loads_yaml_doc(dumped) == parsed

    with pytest.raises(ValueError):
        app.loads_yaml_doc("- item1\n- item2\n")


def test_parse_omp_human_enums_and_schema_fallback(tmp_path):
    human = (
        "  modelRoleStorage = global (global|project)\n"
        "  defaultThinkingLevel = auto (minimal|low|medium|high|xhigh|max|auto)\n"
        "  theme.dark = dark\n"
    )
    enums = app.parse_omp_human_enums(human)
    assert enums["modelRoleStorage"] == ["global", "project"]
    assert enums["defaultThinkingLevel"] == [
        "minimal", "low", "medium", "high", "xhigh", "max", "auto",
    ]
    assert "theme.dark" not in enums

    # Fallback works without CLI when cache is absent, and reads cache when present.
    cache = tmp_path / "omp-schema.json"
    builtin = app.load_omp_schema(use_cli=False, cache_path=cache)
    assert "defaultThinkingLevel" in builtin

    cache.write_text(json.dumps({"custom.flag": {"type": "boolean"}}), encoding="utf-8")
    from_cache = app.load_omp_schema(use_cli=False, cache_path=cache)
    assert "custom.flag" in from_cache


def test_omp_layered_config_loads_scopes_profiles_and_guards_corrupt(tmp_path):
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    profiles_dir = tmp_path / "profiles"
    prof_agent = profiles_dir / "work" / "agent"
    prof_agent.mkdir(parents=True)
    proj_dir = tmp_path / "project"
    (proj_dir / ".omp").mkdir(parents=True)

    (agent_dir / "config.yml").write_text(
        "defaultThinkingLevel: high\nmodelRoles:\n  default: p1/m1\n", encoding="utf-8"
    )
    (proj_dir / ".omp" / "config.yml").write_text(
        "modelRoles:\n  plan: p1/plan-m\n", encoding="utf-8"
    )
    (prof_agent / "config.yml").write_text(
        "hideThinkingBlock: true\n", encoding="utf-8"
    )
    (agent_dir / "models.yml").write_text("{corrupt: [yaml", encoding="utf-8")
    (agent_dir / "mcp.json").write_text(
        json.dumps({"mcpServers": {"s1": {"command": "npx"}}, "disabledServers": ["s1"]}),
        encoding="utf-8",
    )

    cfg = app.OmpLayeredConfig(proj_dir, agent_dir=agent_dir, profiles_dir=profiles_dir, use_cli=False)
    assert cfg.load()
    assert cfg.scope_names() == ["user", "project", "profile:work"]
    assert str(agent_dir / "models.yml") in cfg.parse_errors

    eff = cfg.effective_config("project")
    assert eff["defaultThinkingLevel"] == "high"
    assert eff["modelRoles"] == {"default": "p1/m1", "plan": "p1/plan-m"}

    ok, _ = cfg.save_models({"providers": {"p1": {"api": "openai-completions", "models": [{"id": "m1"}]}}})
    assert ok
    assert str(agent_dir / "models.yml") not in cfg.parse_errors
    assert cfg.model_choices() == ["p1/m1"]


def test_omp_standalone_bundle_defaults_to_oh_my_pi():
    bundle = ROOT / "omp-config-editor.py"
    assert bundle.exists()
    text = bundle.read_text(encoding="utf-8")
    assert '_BUILD_DEFAULT_ADAPTER = "oh-my-pi"' in text
