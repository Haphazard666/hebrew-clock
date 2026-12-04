"""Data the panel shows.

Real sources (phase 2): Home Assistant REST (read only: GET /api/states),
Uptime Kuma status page, hebcal (zmanim, Shabbat times, Jewish date), wttr.in
as the temperature fallback. Any source that is not configured or fails gives
None for its keys, and the renderer shows a dash. The preview's "attention" and
"shabbat" scenarios still use sample data so they can be seen any time.

Contract (every value may be None):
  temp_out, temp_in: int; weather_icon: str
  zmanim: {"sunset": "HH:MM", "sunrise": "HH:MM"}
  door: "locked" | "unlocked"; boiler: "on" | "off"
  ac: [{"name", "mode", "target"}]; presence: "home" | "away"
  lab: {"ok": bool, "down": [{"name", "minutes"}]}
  jewish_date: str; shabbat: {"candles": "HH:MM", "havdalah": "HH:MM"}
  shabbat_active: bool
  tasks: [{"title", "due": "YYYY-MM-DD" | None}]  (open tasks, sorted by due)
  force_view: "slots" | "tasks"  (preview only)
"""
from __future__ import annotations

import datetime
import time
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from loguru import logger

from app.core.config import settings
from app.services import jewish_cal, weather

Scenario = Literal["normal", "attention", "shabbat", "tasks"]

_HEBCAL = "https://www.hebcal.com"
_G_TOKEN = "https://oauth2.googleapis.com/token"
_G_TASKS = "https://tasks.googleapis.com/tasks/v1"


# ── tiny TTL cache (per process) ──────────────────────

_cache: dict[str, tuple[float, object]] = {}


async def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < ttl:
        return hit[1]
    try:
        val = await fn()
    except Exception as exc:
        logger.warning("source {} failed: {}", key, exc)
        return hit[1] if hit else None   # keep the last good value
    _cache[key] = (now, val)
    return val


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def _hhmm(iso: str | None) -> str | None:
    if not iso:
        return None
    return datetime.datetime.fromisoformat(iso).astimezone(_tz()).strftime("%H:%M")


# ── Home Assistant ────────────────────────────────────

async def _ha_states(client: httpx.AsyncClient) -> dict[str, dict] | None:
    if not (settings.ha_url and settings.ha_token):
        return None

    async def fetch():
        r = await client.get(
            settings.ha_url.rstrip("/") + "/api/states",
            headers={"Authorization": f"Bearer {settings.ha_token}"},
        )
        r.raise_for_status()
        return {s["entity_id"]: s for s in r.json()}

    return await _cached("ha_states", 20, fetch)


def _num(state: dict | None) -> int | None:
    try:
        return round(float(state["state"])) if state else None
    except (KeyError, TypeError, ValueError):
        return None


def _name(state: dict) -> str:
    return state.get("attributes", {}).get("friendly_name") or state["entity_id"]


def _str_setting(v) -> str:
    return v if isinstance(v, str) else ""


def _from_ha(cfg, states: dict[str, dict]) -> dict:
    out: dict = {}
    for slot in cfg.slots:
        s = slot.settings
        if slot.module == "temperature":
            out["temp_out"] = _num(states.get(_str_setting(s.get("outdoor"))))
            out["temp_in"] = _num(states.get(_str_setting(s.get("indoor"))))
        elif slot.module == "door":
            st = states.get(_str_setting(s.get("entity")))
            if st and st["state"] in ("locked", "unlocked"):
                out["door"] = st["state"]
            elif st and st["state"] in ("unlocking", "open", "opening", "jammed"):
                out["door"] = "unlocked"
        elif slot.module == "boiler":
            st = states.get(_str_setting(s.get("entity")))
            if st and st["state"] in ("on", "off"):
                out["boiler"] = st["state"]
        elif slot.module == "ac":
            ents = s.get("entities") or []
            units = []
            for eid in ents if isinstance(ents, list) else []:
                st = states.get(eid)
                if not st or st["state"] in ("unavailable", "unknown"):
                    continue
                units.append({
                    "name": _name(st).replace("מזגן", "").strip() or _name(st),
                    "mode": st["state"],
                    "target": _num({"state": st.get("attributes", {}).get("temperature")}),
                })
            out["ac"] = units if ents else None
    pe = cfg.attention.ac_away.presence_entity
    if pe and pe in states:
        out["presence"] = "home" if states[pe]["state"] == "home" else "away"
    return out


async def list_entities(domain: str, client: httpx.AsyncClient) -> tuple[list[dict], bool]:
    """Entities for the /config dropdowns. Returns (entities, is_sample)."""
    states = await _ha_states(client)
    if states is None:
        items = _SAMPLE_ENTITIES.get(domain, [])
        return [{"entity_id": e, "name": n} for e, n in items], True
    items = [
        {"entity_id": eid, "name": _name(st)}
        for eid, st in states.items()
        if eid.startswith(domain + ".")
        and (domain != "sensor" or st.get("attributes", {}).get("device_class") == "temperature")
    ]
    return sorted(items, key=lambda x: x["name"]), False


# ── Uptime Kuma (public status page) ──────────────────

async def _kuma(client: httpx.AsyncClient) -> dict | None:
    if not (settings.kuma_url and settings.kuma_status_slug):
        return None
    base = settings.kuma_url.rstrip("/")
    slug = settings.kuma_status_slug

    async def fetch():
        page = (await client.get(f"{base}/api/status-page/{slug}")).raise_for_status().json()
        beats = (await client.get(f"{base}/api/status-page/heartbeat/{slug}")).raise_for_status().json()
        # Group monitors only say "something inside is down"; show the real services.
        names = {m["id"]: m["name"] for g in page.get("publicGroupList", [])
                 for m in g.get("monitorList", []) if m.get("type") != "group"}
        now = datetime.datetime.now(datetime.timezone.utc)
        down = []
        for mid, name in names.items():
            hist = beats.get("heartbeatList", {}).get(str(mid), [])
            if not hist or hist[-1].get("status") != 0:
                continue
            first_down = hist[-1]
            for hb in reversed(hist):          # walk back to the start of this outage
                if hb.get("status") != 0:
                    break
                first_down = hb
            t = datetime.datetime.fromisoformat(first_down["time"].replace(" ", "T"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=datetime.timezone.utc)
            down.append({"name": name, "minutes": int((now - t).total_seconds() // 60)})
        return {"ok": not down, "down": down}

    return await _cached("kuma", 30, fetch)


# ── hebcal ────────────────────────────────────────────

async def _zmanim(cfg, client, today: datetime.date) -> dict | None:
    loc = cfg.location

    async def fetch():
        r = await client.get(f"{_HEBCAL}/zmanim", params={
            "cfg": "json", "latitude": loc.lat, "longitude": loc.lon,
            "tzid": settings.timezone, "date": today.isoformat()})
        t = r.raise_for_status().json()["times"]
        return {"sunset": _hhmm(t.get("sunset")), "sunrise": _hhmm(t.get("sunrise"))}

    return await _cached(f"zmanim:{loc.lat},{loc.lon}:{today}", 6 * 3600, fetch)


async def _shabbat(cfg, client, today: datetime.date) -> dict | None:
    loc = cfg.location

    async def fetch():
        r = await client.get(f"{_HEBCAL}/shabbat", params={
            "cfg": "json", "latitude": loc.lat, "longitude": loc.lon,
            "tzid": settings.timezone, "M": "on", "gy": today.year,
            "gm": today.month, "gd": today.day})
        items = r.raise_for_status().json().get("items", [])
        candles = next((i["date"] for i in items if i.get("category") == "candles"), None)
        havdalah = next((i["date"] for i in items if i.get("category") == "havdalah"), None)
        return {"candles_iso": candles, "havdalah_iso": havdalah}

    return await _cached(f"shabbat:{loc.lat},{loc.lon}:{today}", 3 * 3600, fetch)


def shabbat_window_active(sh: dict | None, minutes_before: int, now: datetime.datetime) -> bool:
    if not sh or not sh.get("candles_iso") or not sh.get("havdalah_iso"):
        return False
    start = datetime.datetime.fromisoformat(sh["candles_iso"]) - datetime.timedelta(minutes=minutes_before)
    end = datetime.datetime.fromisoformat(sh["havdalah_iso"])
    return start <= now < end


# ── Google Tasks (read only) ──────────────────────────

def google_configured() -> bool:
    return bool(settings.google_client_id and settings.google_client_secret
                and settings.google_refresh_token)


async def _google_token(client: httpx.AsyncClient) -> str | None:
    async def fetch():
        r = await client.post(_G_TOKEN, data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": settings.google_refresh_token,
            "grant_type": "refresh_token",
        }, timeout=10)
        r.raise_for_status()
        return r.json()["access_token"]
    # access tokens live 60 min; renew after 50
    return await _cached("google_token", 50 * 60, fetch)


async def _google_get(client: httpx.AsyncClient, path: str, params: dict | None = None) -> dict:
    token = await _google_token(client)
    if not token:
        raise RuntimeError("no Google access token")
    r = await client.get(f"{_G_TASKS}{path}", params=params,
                         headers={"Authorization": f"Bearer {token}"}, timeout=10)
    if r.status_code == 401:
        _cache.pop("google_token", None)
    r.raise_for_status()
    return r.json()


async def _tasklists(client: httpx.AsyncClient) -> list[dict] | None:
    async def fetch():
        j = await _google_get(client, "/users/@me/lists", {"maxResults": 100})
        return [{"id": x["id"], "title": x.get("title", "")} for x in j.get("items", [])]
    return await _cached("google_lists", 300, fetch)


async def list_tasklists(client: httpx.AsyncClient) -> tuple[list[dict], bool]:
    """Task lists for the /config checkboxes. Returns (lists, is_sample)."""
    if google_configured():
        lists = await _tasklists(client)
        if lists is not None:
            return lists, False
    return [{"id": "sample-1", "title": "המשימות שלי"}, {"id": "sample-2", "title": "בית"}], True


def sort_tasks(items: list[dict]) -> list[dict]:
    """Open top-level tasks, dated first (oldest due first), then undated in
    Google's own order."""
    out = []
    for i, t in enumerate(items):
        if t.get("status") == "completed" or t.get("parent") or t.get("deleted") or t.get("hidden"):
            continue
        title = (t.get("title") or "").strip()
        if not title:
            continue
        due = (t.get("due") or "")[:10] or None
        out.append((due is None, due or "", t.get("position", ""), i, {"title": title, "due": due}))
    out.sort(key=lambda x: x[:4])
    return [x[4] for x in out]


async def _google_tasks(cfg, client: httpx.AsyncClient) -> list[dict] | None:
    if not google_configured():
        return None
    ids = list(cfg.tasks.lists)

    async def fetch():
        list_ids = ids or [x["id"] for x in (await _tasklists(client) or [])]
        items: list[dict] = []
        for lid in list_ids:
            j = await _google_get(client, f"/lists/{lid}/tasks", {
                "showCompleted": "false", "showHidden": "false", "maxResults": 100})
            items.extend(j.get("items", []))
        return sort_tasks(items)
    return await _cached("google_tasks:" + ",".join(sorted(ids)), 300, fetch)


# ── assemble ──────────────────────────────────────────

async def get_panel_data(cfg, client: httpx.AsyncClient, scenario: Scenario = "normal") -> dict:
    if scenario in ("attention", "shabbat"):
        return sample_data(scenario)

    now = datetime.datetime.now(_tz())
    today = now.date()
    data: dict = {k: None for k in (
        "temp_out", "temp_in", "weather_icon", "door", "boiler", "ac",
        "presence", "lab", "jewish_date")}

    states = await _ha_states(client)
    if states:
        data.update(_from_ha(cfg, states))

    wx = await weather.get_weather(f"{cfg.location.lat},{cfg.location.lon}", client)
    if wx:
        data["weather_icon"] = wx.get("icon_key")
        if data["temp_out"] is None:
            data["temp_out"] = wx.get("temp")

    data["zmanim"] = await _zmanim(cfg, client, today) or {}
    data["lab"] = await _kuma(client)

    if cfg.date_line != "gregorian":
        jd = await jewish_cal.get_jewish_date(today, client)
        data["jewish_date"] = jd.split("\n")[0] if jd else None

    sh = await _shabbat(cfg, client, today) if cfg.shabbat.enabled else None
    data["shabbat"] = {"candles": _hhmm((sh or {}).get("candles_iso")),
                       "havdalah": _hhmm((sh or {}).get("havdalah_iso"))}
    data["shabbat_active"] = shabbat_window_active(sh, cfg.shabbat.minutes_before, now)

    if cfg.tasks.enabled or scenario == "tasks":
        data["tasks"] = await _google_tasks(cfg, client)
    if scenario == "tasks":
        if not data.get("tasks"):
            data["tasks"] = SAMPLE_TASKS
        data["force_view"] = "tasks"
    return data


# ── sample data (preview scenarios, tests, no-HA dropdowns) ──

SAMPLE_TASKS = [
    {"title": "לחדש ביטוח רכב", "due": "2026-01-01"},
    {"title": "להתקשר לחשמלאי", "due": None},
    {"title": "לקנות פילטר למזגן", "due": None},
    {"title": "לשלוח טופס 106", "due": None},
    {"title": "להזמין טכנאי לדוד", "due": None},
]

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
        "tasks": SAMPLE_TASKS,
    }
    if scenario == "attention":
        data["door"] = "unlocked"
        data["lab"] = {"ok": False, "down": [{"name": "Dell", "minutes": 12}]}
    if scenario == "shabbat":
        data["shabbat_active"] = True
    return data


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
