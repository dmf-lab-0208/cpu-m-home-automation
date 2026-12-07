"""Load config.yaml (copy of config.example.yaml) with defaults."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Union

import yaml


def load_config(path: Union[str, Path]) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def site(cfg: Dict[str, Any]) -> Dict[str, float]:
    """Return {'lat': .., 'lon': ..}; fail loudly if the site is not configured."""
    s = cfg.get("site") or {}
    if "lat" not in s or "lon" not in s:
        raise KeyError("config: site.lat and site.lon are required")
    return {"lat": float(s["lat"]), "lon": float(s["lon"])}


def facades(cfg: Dict[str, Any]) -> Optional[Dict[str, float]]:
    f = cfg.get("facades")
    return {str(k).lower(): float(v) for k, v in f.items()} if f else None
