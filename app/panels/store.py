"""panels.json on disk: one PanelConfig per panel id."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from loguru import logger

from app.core.config import settings
from app.panels.models import PanelConfig

_lock = threading.Lock()


def _path() -> Path:
    return Path(settings.config_dir) / "panels.json"


def _read_all() -> dict[str, dict]:
    p = _path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("panels", {}) if isinstance(data, dict) else {}
    except Exception as exc:  # a broken file must never stop the clock
        logger.error("panels.json unreadable ({}), using defaults", exc)
        return {}


def list_panels() -> list[str]:
    with _lock:
        return sorted(_read_all().keys())


def get_panel(panel_id: str) -> PanelConfig:
    with _lock:
        raw = _read_all().get(panel_id)
    if raw is None:
        return PanelConfig()
    try:
        return PanelConfig.model_validate(raw)
    except Exception as exc:
        logger.error("panel {} config invalid ({}), using defaults", panel_id, exc)
        return PanelConfig()


def save_panel(panel_id: str, cfg: PanelConfig) -> None:
    with _lock:
        panels = _read_all()
        panels[panel_id] = cfg.model_dump()
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"panels": panels}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, p)  # atomic: a crash mid-write never leaves half a file
