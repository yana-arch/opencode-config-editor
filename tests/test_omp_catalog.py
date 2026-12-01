"""Unit tests for OMP model catalog indexing, lossless :thinking splitting,
read-only models.db loading, and automatic backups before writes.
"""
import json
import sqlite3

from tests.conftest import app


def test_split_and_join_role_model_preserves_colons_in_model_ids():
    assert app.split_role_model("nous-portal/stealth/space-bunny-alpha:auto") == (
        "nous-portal/stealth/space-bunny-alpha", "auto",
    )
    assert app.split_role_model("ollama/qwen3:8b") == ("ollama/qwen3:8b", "")
    assert app.split_role_model("ollama/qwen3:8b:high") == ("ollama/qwen3:8b", "high")
    assert app.split_role_model("nous-portal/tencent/hy4-flash:free") == (
        "nous-portal/tencent/hy4-flash", "free",
    )

    assert app.join_role_model("ollama/qwen3:8b", "medium") == "ollama/qwen3:8b:medium"
    assert app.join_role_model("pix4k/opus:low", "high") == "pix4k/opus:high"
    assert app.join_role_model("pix4k/opus:low", "") == "pix4k/opus"
    assert app.join_role_model("", "high") == ""


def test_models_db_readonly_and_index_precedence_and_filtering(tmp_path):
    db_path = tmp_path / "models.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE model_cache (provider_id TEXT, models TEXT)")
    conn.execute(
        "INSERT INTO model_cache VALUES (?, ?)",
        (
            "github-copilot:models-v1:abc",
            json.dumps([
                {
                    "id": "gpt-4o",
                    "name": "GPT-4o Copilot",
                    "provider": "github-copilot",
                    "reasoning": False,
                    "input": ["text", "image"],
                    "contextWindow": 128000,
                    "cost": {"input": 0, "output": 0},
                },
                {
                    "id": "claude-opus-4",
                    "name": "Claude Opus 4",
                    "provider": "anthropic",
                    "reasoning": True,
                    "input": ["text"],
                    "contextWindow": 200000,
                    "cost": {"input": 15.0, "output": 75.0},
                },
            ]),
        ),
    )
    conn.commit()
    conn.close()

    models_yml = {
        "providers": {
            "anthropic": {
                "models": [
                    {
                        "id": "claude-opus-4",
                        "name": "My Custom Opus",
                        "reasoning": True,
                        "input": ["text", "image"],
                        "contextWindow": 300000,
                    }
                ]
            }
        }
    }

    idx = app.OmpModelIndex()
    idx.rebuild(models_data=models_yml, db_path=db_path, extra_web_ids=["web/custom-search"])

    # Custom models.yml wins over models.db for (anthropic, claude-opus-4)
    opus = [e for e in idx.entries if e.full_id == "anthropic/claude-opus-4"]
    assert len(opus) == 1
    assert opus[0].source == "custom"
    assert opus[0].context_window == 300000

    # Filtering by capability, query, source, and role_hint
    assert [e.full_id for e in idx.filter(vision_only=True)] == [
        "anthropic/claude-opus-4",
        "github-copilot/gpt-4o",
    ]
    assert [e.full_id for e in idx.filter(free_only=True)] == ["github-copilot/gpt-4o"]
    assert [e.full_id for e in idx.filter(query="copilot 4o")] == ["github-copilot/gpt-4o"]
    assert any(e.full_id == "web/custom-search" for e in idx.filter(role_hint="web"))

    # Corrupt/missing DB never crashes
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database")
    assert app.load_models_db_entries(bad_db) == []
    assert app.load_models_db_entries(tmp_path / "missing.db") == []


def test_omp_save_creates_backup_before_overwrite(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "USER_CONFIG_DIR", tmp_path / "appdata")
    agent_dir = tmp_path / "agent"
    agent_dir.mkdir()
    cfg_file = agent_dir / "config.yml"
    cfg_file.write_text("setupVersion: 3\ndefaultThinkingLevel: low\n", encoding="utf-8")

    layered = app.OmpLayeredConfig(tmp_path / "proj", agent_dir=agent_dir, use_cli=False)
    layered.load()
    ok, _ = layered.save_scope("user", {"setupVersion": 3, "defaultThinkingLevel": "high"})
    assert ok

    backups = list((tmp_path / "appdata" / "backups").glob("config.yml.bak-*"))
    assert len(backups) == 1
    assert "defaultThinkingLevel: low" in backups[0].read_text(encoding="utf-8")
