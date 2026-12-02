import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.core.config import settings
from app.panels import data as d
from app.panels.models import PanelConfig, Slot

TZ = ZoneInfo("Asia/Jerusalem")

STATES = [
    {"entity_id": "sensor.out", "state": "17.6", "attributes": {"friendly_name": "חוץ", "device_class": "temperature"}},
    {"entity_id": "sensor.in", "state": "22.2", "attributes": {"friendly_name": "בית", "device_class": "temperature"}},
    {"entity_id": "sensor.hum", "state": "50", "attributes": {"device_class": "humidity"}},
    {"entity_id": "lock.front", "state": "unlocked", "attributes": {}},
    {"entity_id": "switch.boiler", "state": "on", "attributes": {}},
    {"entity_id": "climate.salon", "state": "cool", "attributes": {"friendly_name": "מזגן סלון", "temperature": 24}},
    {"entity_id": "climate.bed", "state": "off", "attributes": {"friendly_name": "מזגן שינה", "temperature": None}},
    {"entity_id": "person.y", "state": "not_home", "attributes": {}},
]


def _cfg():
    cfg = PanelConfig(slots=[
        Slot(module="temperature", settings={"outdoor": "sensor.out", "indoor": "sensor.in"}),
        Slot(module="door", settings={"entity": "lock.front"}),
        Slot(module="boiler", settings={"entity": "switch.boiler"}),
        Slot(module="ac", settings={"entities": ["climate.salon", "climate.bed"]}),
    ])
    cfg.attention.ac_away.presence_entity = "person.y"
    return cfg


def test_from_ha():
    out = d._from_ha(_cfg(), {s["entity_id"]: s for s in STATES})
    assert out["temp_out"] == 18 and out["temp_in"] == 22
    assert out["door"] == "unlocked" and out["boiler"] == "on"
    assert out["ac"][0] == {"name": "סלון", "mode": "cool", "target": 24}
    assert out["ac"][1]["mode"] == "off"
    assert out["presence"] == "away"


@pytest.mark.asyncio
async def test_list_entities_filters_temperature(monkeypatch):
    monkeypatch.setattr(settings, "ha_url", "http://ha")
    monkeypatch.setattr(settings, "ha_token", "t")
    d._cache.clear()
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        assert req.method == "GET"
        return httpx.Response(200, json=STATES)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        items, sample = await d.list_entities("sensor", c)
    assert not sample and seen["auth"] == "Bearer t"
    assert [i["entity_id"] for i in items] == ["sensor.in", "sensor.out"]  # humidity filtered out


@pytest.mark.asyncio
async def test_kuma_down_minutes(monkeypatch):
    monkeypatch.setattr(settings, "kuma_url", "http://kuma")
    monkeypatch.setattr(settings, "kuma_status_slug", "lab")
    d._cache.clear()
    now = datetime.datetime.now(datetime.timezone.utc)
    fmt = lambda m: (now - datetime.timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731

    def handler(req):
        if "heartbeat" in req.url.path:
            return httpx.Response(200, json={"heartbeatList": {
                "1": [{"status": 1, "time": fmt(30)}, {"status": 0, "time": fmt(12)}, {"status": 0, "time": fmt(1)}],
                "2": [{"status": 1, "time": fmt(1)}],
                "3": [{"status": 0, "time": fmt(20)}],
            }})
        return httpx.Response(200, json={"publicGroupList": [{"monitorList": [
            {"id": 1, "name": "Dell"}, {"id": 2, "name": "VPS"}, {"id": 3, "name": "Internal", "type": "group"}]}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        lab = await d._kuma(c)
    assert lab["ok"] is False
    assert [x["name"] for x in lab["down"]] == ["Dell"]  # group entry ignored
    assert 11 <= lab["down"][0]["minutes"] <= 12


def test_shabbat_window():
    sh = {"candles_iso": "2026-12-04T16:18:00+02:00", "havdalah_iso": "2026-12-05T17:33:00+02:00"}
    at = lambda *a: datetime.datetime(*a, tzinfo=TZ)  # noqa: E731
    assert not d.shabbat_window_active(sh, 60, at(2026, 12, 4, 15, 0))
    assert d.shabbat_window_active(sh, 60, at(2026, 12, 4, 15, 30))
    assert d.shabbat_window_active(sh, 60, at(2026, 12, 5, 12, 0))
    assert not d.shabbat_window_active(sh, 60, at(2026, 12, 5, 17, 40))
    assert not d.shabbat_window_active(None, 60, at(2026, 12, 5, 12, 0))


@pytest.mark.asyncio
async def test_all_sources_down_gives_dashes(monkeypatch):
    monkeypatch.setattr(settings, "ha_url", "http://ha")
    monkeypatch.setattr(settings, "ha_token", "t")
    d._cache.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as c:
        out = await d.get_panel_data(_cfg(), c)
    assert out["door"] is None and out["lab"] is None and out["shabbat_active"] is False
