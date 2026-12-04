"""Per-panel configuration (layout B). Stored as JSON, edited on /config."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.services.clock import DEFAULT_FONT, VALID_FONTS

ModuleId = Literal["temperature", "zmanim", "door", "boiler", "ac", "lab", "empty"]

MODULE_LABELS: dict[str, str] = {
    "temperature": "טמפרטורה",
    "zmanim": "זמנים (שקיעה)",
    "door": "דלת",
    "boiler": "דוד",
    "ac": "מזגנים",
    "lab": "מצב המעבדה",
    "empty": "ריק",
}

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_PANEL_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def valid_panel_id(panel_id: str) -> bool:
    return bool(_PANEL_ID.match(panel_id))


def _hhmm(v: str) -> str:
    if not _HHMM.match(v):
        raise ValueError("time must be HH:MM")
    return v


class Slot(BaseModel):
    module: ModuleId = "empty"
    # Module settings, e.g. {"outdoor": "sensor.x", "indoor": "sensor.y"},
    # {"entities": ["climate.a", "climate.b"], "style": "summary"}
    settings: dict[str, str | list[str] | bool | int] = Field(default_factory=dict)


class Location(BaseModel):
    name: str = "הר חלוץ"
    # Approximate; set the exact point on /config.
    lat: float = 32.955
    lon: float = 35.322


class Shabbat(BaseModel):
    enabled: bool = True
    minutes_before: int = Field(default=60, ge=0, le=600)


class DoorNightRule(BaseModel):
    enabled: bool = True
    start: str = "22:00"
    end: str = "06:00"
    _v = field_validator("start", "end")(_hhmm)


class LabDownRule(BaseModel):
    enabled: bool = True
    minutes: int = Field(default=5, ge=1, le=240)


class AcAwayRule(BaseModel):
    enabled: bool = False
    presence_entity: str = ""


class Attention(BaseModel):
    door_night: DoorNightRule = Field(default_factory=DoorNightRule)
    lab_down: LabDownRule = Field(default_factory=LabDownRule)
    ac_away: AcAwayRule = Field(default_factory=AcAwayRule)


class Sleep(BaseModel):
    enabled: bool = False
    start: str = "23:00"
    end: str = "06:00"
    _v = field_validator("start", "end")(_hhmm)


class Tasks(BaseModel):
    """Google Tasks view: the side column alternates between the module slots
    and weather + open tasks. In each cycle of clock_min + tasks_min minutes,
    the last tasks_min minutes show the tasks view."""
    enabled: bool = False
    lists: list[str] = Field(default_factory=list)   # Google task list ids; empty = all lists
    clock_min: int = Field(default=1, ge=1, le=60)
    tasks_min: int = Field(default=1, ge=1, le=60)
    show_due: bool = True


def default_slots() -> list[Slot]:
    return [
        Slot(module="temperature"),
        Slot(module="zmanim", settings={"zman": "sunset"}),
        Slot(module="door"),
        Slot(module="ac", settings={"style": "summary"}),
        Slot(module="lab"),
    ]


class PanelConfig(BaseModel):
    name: str = "משרד"
    font: str = DEFAULT_FONT
    analog: bool = True
    date_line: Literal["gregorian", "jewish", "both"] = "gregorian"
    slots: list[Slot] = Field(default_factory=default_slots, min_length=3, max_length=6)
    location: Location = Field(default_factory=Location)
    shabbat: Shabbat = Field(default_factory=Shabbat)
    attention: Attention = Field(default_factory=Attention)
    sleep: Sleep = Field(default_factory=Sleep)
    tasks: Tasks = Field(default_factory=Tasks)
    # Ask the panel for a full (flashing) refresh every N minutes to clear
    # partial-refresh ghosting; 0 = never. Needs firmware v3 (X-Full-Refresh).
    full_refresh_min: int = Field(default=10, ge=0, le=60)

    @field_validator("font")
    @classmethod
    def _font(cls, v: str) -> str:
        if v not in VALID_FONTS:
            raise ValueError(f"unknown font {v}")
        return v
