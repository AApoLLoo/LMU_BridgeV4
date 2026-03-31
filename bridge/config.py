"""Configuration loading and saving for LMU Bridge V4"""

from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: dict = {
    "server_url": "https://api.racetelemetrybyfbt.com",
    "game_rest_api_host": "localhost",
    "game_rest_api_port": 6397,
    "update_rate_ms": 50,
    "rest_api_update_interval_ms": 200,
    "rest_api_timeout_s": 1.0,
    "rest_api_retry": 3,
    "enable_weather_forecast": True,
    "enable_analysis": False,
    "lineup_name": "",
    "driver_pseudo": "",
    "debug": False,
}


def load_config(path: str = "config.json") -> dict:
    """Load config from JSON file, merging with defaults. Creates file if missing."""
    config = dict(DEFAULT_CONFIG)

    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                user_config = json.load(f)
            config.update(user_config)
            logger.debug("Config loaded from %s", path)
        except Exception as e:
            logger.warning("Failed to read config %s: %s — using defaults", path, e)
    else:
        # Create default config file on first run
        save_config(path, config)
        logger.info("Created default config at %s", path)

    return config


def save_config(path: str, config: dict) -> None:
    """Persist config dict to JSON file."""
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
        logger.debug("Config saved to %s", path)
    except Exception as e:
        logger.warning("Failed to save config %s: %s", path, e)
