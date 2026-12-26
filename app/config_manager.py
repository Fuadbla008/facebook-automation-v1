"""
config_manager.py
-----------------
JSON config load / save / update. Single source of truth.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config.json")

DEFAULT_CONFIG = {
    "target_url": "https://example.com",
    "chromium_directory": "",
    "user_data_dir": "./user_data",
    "session_mode": "fresh",
    "close_mode": "auto",
    "max_concurrent": 3,
    "headless": False,
    "timeout_ms": 30000,
    "selectors": {
        "target_id": "#_r_2_",
        "target_input": "input[aria-invalid=\"false\"]",
        "submit_button": "div[role=\"button\"]",
        "submit_button_text": "Continue",
    },
    "delays": {
        "after_goto": 2000,
        "after_fill": 500,
        "after_click": 1500,
        "wait_after_submit": 30000,
    },
    "scarface_api": {
        "api_key": "",
        "base_url": "https://nexaotpservice.com/api/v1",
        "range_mode": "auto",
        "manual_range": "",
        "target_service": "Facebook",
        "console_refresh_sec": 15,
        "otp_poll_sec": 4,
        "otp_timeout_sec": 300,
    },
}


class ConfigManager:
    def __init__(self, path: str = CONFIG_PATH):
        self.path = path
        self.config = self.load()

    def load(self) -> dict:
        if not os.path.exists(self.path):
            self.save(dict(DEFAULT_CONFIG))
            return dict(DEFAULT_CONFIG)
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return dict(DEFAULT_CONFIG)
        merged = {**DEFAULT_CONFIG, **data}
        for key in ("selectors", "delays"):
            merged[key] = {**DEFAULT_CONFIG[key], **data.get(key, {})}
        return merged

    def save(self, config: dict | None = None):
        if config is not None:
            self.config = config
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.config, f, indent=2, ensure_ascii=False)

    def update(self, **kwargs):
        self.config.update(kwargs)
        self.save()

    def get(self) -> dict:
        return self.config