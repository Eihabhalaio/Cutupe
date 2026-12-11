"""Cutupe AI configuration: load/save a JSON config and expose data paths."""

import json
from pathlib import Path

APP_NAME = "Cutupe AI"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = DATA_DIR / "config.json"
TOKEN_PATH = DATA_DIR / "token.json"
CLIENT_SECRET_PATH = DATA_DIR / "client_secret.json"

DEFAULTS = {
    "obs": {
        "host": "localhost",
        "port": 4455,
        "password": "",
    },
    "youtube": {
        "client_secret": str(CLIENT_SECRET_PATH),
        "region_code": "US",
        "channel_id": "",
        "video_id": "",
    },
    "alerts": {
        "min_bitrate_kbps": 2500,
        "max_dropped_pct": 2.0,
        "min_viewers": 0,
        "max_viewers": 1000000,
        "max_congestion": 0.05,
        "cooldown_sec": 60,
        "sound": True,
    },
    "ai": {
        "enabled": False,
        "provider": "gemini",
        "api_key": "",
        "model": "gemini-3.8-flash",
        "base_url": "http://localhost:11434",
        "live_interval_sec": 180,
        "post_to_chat": True,
        "auto_report": True,
        "comment_prefix": "[AI] ",
    },
    "ten": {
        "enabled": False,
        "server_url": "http://localhost:8080",
        "graph_name": "va_openai_azure",
        "channel_name": "",
        "user_uid": 0,
        "bot_uid": 0,
        "timeout": -1,
        "agora_app_id": "",
        "agora_app_certificate": "",
        "token_expire_sec": 3600,
    },
}


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _deep_merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config() -> dict:
    ensure_dirs()
    stored = {}
    if CONFIG_PATH.exists():
        try:
            stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            stored = {}
    return _deep_merge(json.loads(json.dumps(DEFAULTS)), stored)


def save_config(cfg: dict) -> None:
    ensure_dirs()
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
