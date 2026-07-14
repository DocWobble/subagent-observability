from __future__ import annotations

import json
from pathlib import Path

from subagent_observability.config import DEFAULT_DB_PATH, Config, load_config, resolve_db_path


def test_load_config_defaults_when_no_file():
    config = load_config(path=None)
    assert config.retention.max_events == 2000
    assert config.retention.max_bytes == 2_000_000
    assert config.retention.max_event_size == 8192
    assert config.max_query_events == 1000
    assert config.db_path == DEFAULT_DB_PATH


def test_load_config_from_json_file(tmp_path):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "db_path": str(tmp_path / "custom.db"),
                "retention": {"max_events": 10, "max_bytes": 100, "max_event_size": 20, "session_ttl_seconds": 60},
                "max_query_events": 5,
            }
        )
    )
    config = load_config(path=cfg_file)
    assert config.db_path == tmp_path / "custom.db"
    assert config.retention.max_events == 10
    assert config.retention.max_bytes == 100
    assert config.retention.max_event_size == 20
    assert config.retention.session_ttl_seconds == 60
    assert config.max_query_events == 5


def test_load_config_partial_overrides_keep_other_defaults(tmp_path):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(json.dumps({"retention": {"max_events": 42}}))
    config = load_config(path=cfg_file)
    assert config.retention.max_events == 42
    assert config.retention.max_bytes == 2_000_000  # untouched default


def test_resolve_db_path_explicit_arg_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("SUBAGENT_OBSERVABILITY_DB", str(tmp_path / "from_env.db"))
    resolved = resolve_db_path(explicit=tmp_path / "explicit.db")
    assert resolved == tmp_path / "explicit.db"


def test_resolve_db_path_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SUBAGENT_OBSERVABILITY_DB", str(tmp_path / "from_env.db"))
    resolved = resolve_db_path(explicit=None)
    assert resolved == tmp_path / "from_env.db"


def test_resolve_db_path_falls_back_to_default(monkeypatch):
    monkeypatch.delenv("SUBAGENT_OBSERVABILITY_DB", raising=False)
    assert resolve_db_path(explicit=None) == DEFAULT_DB_PATH
