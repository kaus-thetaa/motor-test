from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List
import yaml

_CFG = Path(__file__).parent.parent / "config" / "config.yaml"

def load(path: Path = _CFG) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)

def channels(cfg: Dict) -> List[Dict]:
    return sorted(cfg.get("channels", []), key=lambda c: c.get("plot_priority", 99))
