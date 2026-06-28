"""
core/config_loader.py
─────────────────────
Loads channels.yaml and validates required fields.
All channel properties (name, unit, range, thresholds, color) live only here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


_CONFIG_PATH = Path(__file__).parent.parent / "config" / "channels.yaml"

_REQUIRED_CHANNEL_FIELDS = [
    "id", "label", "unit", "range_min", "range_max", "plot_color",
]


def load_config(path: Path = _CONFIG_PATH) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    _validate(cfg)
    return cfg


def get_channels(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    return sorted(cfg.get("channels", []), key=lambda c: c.get("plot_priority", 99))


def _validate(cfg: Dict[str, Any]) -> None:
    channels = cfg.get("channels", [])
    if not channels:
        raise ValueError("channels.yaml has no channels defined.")
    ids = set()
    for ch in channels:
        for field in _REQUIRED_CHANNEL_FIELDS:
            if field not in ch:
                raise ValueError(f"Channel missing required field '{field}': {ch}")
        if ch["id"] in ids:
            raise ValueError(f"Duplicate channel id: {ch['id']}")
        ids.add(ch["id"])
