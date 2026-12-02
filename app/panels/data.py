"""Data the panel shows. Phase 1: sample data only.

Phase 2 replaces `get_panel_data` and `list_entities` with real sources
(Home Assistant, Uptime Kuma, hebcal). The shape of the returned dict is the
contract the renderer relies on; every key may be None ("unavailable").
"""
from __future__ import annotations

from typing import Literal

Scenario = Literal["normal", "attention", "shabbat"]


def sample_data(scenario: Scenario = "normal") -> dict:
    data: dict = {
        "temp_out": 18,
        "temp_in": 22,
        "weather_icon": "sun",
        "zmanim": {"sunset": "16:37", "sunrise": "06:21"},
        "door": "locked",
        "boiler": "off",
        "ac": [
            {"name": "סלון", "mode": "cool", "target": 24},
            {"name": "חדר שינה", "mode": "off", "target": None},
        ],
        "lab": {"ok": True, "down": []},
        "presence": "home",
        "jewish_date": "א׳ בכסלו",
        "shabbat_active": False,
        "shabbat": {"candles": "16:18", "havdalah": "17:33"},
    }
    if scenario == "attention":
        data["door"] = "unlocked"
        data["lab"] = {"ok": False, "down": [{"name": "Dell", "minutes": 12}]}
    if scenario == "shabbat":
        data["shabbat_active"] = True
    return data


async def get_panel_data(cfg, client, scenario: Scenario = "normal") -> dict:  # noqa: ARG001
    return sample_data(scenario)


# Sample entity lists for the /config dropdowns until HA is wired (phase 2).
_SAMPLE_ENTITIES = {
    "sensor": [
        ("sensor.outdoor_temperature", "טמפרטורה בחוץ"),
        ("sensor.living_room_temperature", "טמפרטורה בסלון"),
    ],
    "lock": [("lock.front_door", "דלת כניסה")],
    "switch": [("switch.boiler", "דוד")],
    "climate": [
        ("climate.living_room", "מזגן סלון"),
        ("climate.bedroom", "מזגן חדר שינה"),
    ],
    "person": [("person.yuval", "יובל")],
}


async def list_entities(domain: str, client) -> tuple[list[dict], bool]:  # noqa: ARG001
    """Returns (entities, is_sample)."""
    items = _SAMPLE_ENTITIES.get(domain, [])
    return [{"entity_id": e, "name": n} for e, n in items], True
