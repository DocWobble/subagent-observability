from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from subagent_observability.store import RetentionConfig

DEFAULT_DB_PATH = Path.home() / ".subagent_observability" / "events.db"
DB_PATH_ENV_VAR = "SUBAGENT_OBSERVABILITY_DB"
CONFIG_PATH_ENV_VAR = "SUBAGENT_OBSERVABILITY_CONFIG"


@dataclass
class Config:
    db_path: Path
    retention: RetentionConfig
    max_query_events: int = 1000


def resolve_db_path(explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        return Path(explicit)
    env_value = os.environ.get(DB_PATH_ENV_VAR)
    if env_value:
        return Path(env_value)
    return DEFAULT_DB_PATH


def load_config(path: str | Path | None = None) -> Config:
    if path is None:
        env_path = os.environ.get(CONFIG_PATH_ENV_VAR)
        path = Path(env_path) if env_path else None

    data: dict = {}
    if path is not None and Path(path).exists():
        data = json.loads(Path(path).read_text(encoding="utf-8"))

    retention_data = data.get("retention", {})
    defaults = RetentionConfig()
    retention = RetentionConfig(
        max_events=retention_data.get("max_events", defaults.max_events),
        max_bytes=retention_data.get("max_bytes", defaults.max_bytes),
        max_event_size=retention_data.get("max_event_size", defaults.max_event_size),
        session_ttl_seconds=retention_data.get("session_ttl_seconds", defaults.session_ttl_seconds),
    )

    db_path = resolve_db_path(data.get("db_path"))

    return Config(
        db_path=db_path,
        retention=retention,
        max_query_events=data.get("max_query_events", 1000),
    )
