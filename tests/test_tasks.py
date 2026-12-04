import datetime
import io
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import settings
from app.main import app
from app.panels import data as data_svc
from app.panels.data import SAMPLE_TASKS, sample_data, sort_tasks
from app.panels.models import PanelConfig, Tasks
from app.panels.render import due_label, render_panel, side_view

TZ = ZoneInfo("Asia/Jerusalem")
AUTH = ("admin", "pw-test")


def _at(h, m):
    return datetime.datetime(2026, 12, 4, h, m, tzinfo=TZ)


def test_tasks_default_off_and_old_config_loads():
    cfg = PanelConfig.model_validate({"name": "x"})
    assert cfg.tasks.enabled is False
    assert cfg.tasks.clock_min == 1 and cfg.tasks.tasks_min == 1


def test_side_view_alternates_every_minute():
    cfg = PanelConfig(tasks=Tasks(enabled=True))
    d = sample_data()
    assert side_view(cfg, d, _at(10, 0)) == "slots"
    assert side_view(cfg, d, _at(10, 1)) == "tasks"
    assert side_view(cfg, d, _at(10, 2)) == "slots"


def test_side_view_custom_split():
    cfg = PanelConfig(tasks=Tasks(enabled=True, clock_min=4, tasks_min=1))
    d = sample_data()
    views = [side_view(cfg, d, _at(10, m)) for m in range(5)]
    assert views == ["slots"] * 4 + ["tasks"]


def test_side_view_off_or_empty_stays_slots():
    d = sample_data()
    assert side_view(PanelConfig(), d, _at(10, 1)) == "slots"
    d["tasks"] = []
    assert side_view(PanelConfig(tasks=Tasks(enabled=True)), d, _at(10, 1)) == "slots"


def test_due_label():
    today = datetime.date(2026, 12, 4)
    assert due_label(None, today) == (None, False)
    assert due_label("2026-12-03", today)[1] is True
    assert due_label("2026-12-04", today) == ("הַיּוֹם", False)
    assert due_label("2026-12-05", today) == ("מָחָר", False)
    assert due_label("2026-12-18", today) == ("18/12", False)


def test_sort_tasks():
    items = [
        {"title": "undated", "position": "2"},
        {"title": "later", "due": "2026-12-20T00:00:00.000Z"},
        {"title": "done", "status": "completed", "due": "2026-12-01T00:00:00.000Z"},
        {"title": "sub", "parent": "x"},
        {"title": "sooner", "due": "2026-12-05T00:00:00.000Z"},
        {"title": "  "},
    ]
    assert [t["title"] for t in sort_tasks(items)] == ["sooner", "later", "undated"]
    assert sort_tasks(items)[0]["due"] == "2026-12-05"


@pytest.mark.parametrize("minute", [0, 1])
def test_render_both_views(minute):
    cfg = PanelConfig(tasks=Tasks(enabled=True))
    img = Image.open(io.BytesIO(render_panel(cfg, sample_data(), _at(10, minute))))
    assert img.size == (800, 480) and img.mode == "1"


def test_views_differ_and_main_area_same():
    cfg = PanelConfig(tasks=Tasks(enabled=True))
    d = sample_data()
    a = Image.open(io.BytesIO(render_panel(cfg, d, _at(10, 0))))
    d2 = dict(d, force_view="tasks")
    b = Image.open(io.BytesIO(render_panel(cfg, d2, _at(10, 0))))
    assert a.crop((0, 0, 260, 480)).tobytes() != b.crop((0, 0, 260, 480)).tobytes()
    assert a.crop((260, 0, 800, 480)).tobytes() == b.crop((260, 0, 800, 480)).tobytes()


def test_shabbat_beats_tasks():
    cfg = PanelConfig(tasks=Tasks(enabled=True))
    d = sample_data("shabbat")
    a = render_panel(cfg, d, _at(10, 1))
    b = render_panel(cfg, dict(d, tasks=[]), _at(10, 1))
    assert a == b


# ── Google source with a fake transport ──

def _fake_google(req: httpx.Request) -> httpx.Response:
    if req.url.host == "oauth2.googleapis.com":
        return httpx.Response(200, json={"access_token": "at", "expires_in": 3599})
    assert req.headers["authorization"] == "Bearer at"
    if req.url.path.endswith("/users/@me/lists"):
        return httpx.Response(200, json={"items": [{"id": "L1", "title": "שלי"}]})
    if req.url.path.endswith("/lists/L1/tasks"):
        return httpx.Response(200, json={"items": [
            {"title": "b", "due": "2026-12-09T00:00:00.000Z"},
            {"title": "a", "due": "2026-12-05T00:00:00.000Z"},
        ]})
    return httpx.Response(404)


@pytest.fixture()
def google(monkeypatch):
    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "sec")
    monkeypatch.setattr(settings, "google_refresh_token", "rt")
    data_svc._cache.clear()
    yield
    data_svc._cache.clear()


@pytest.mark.asyncio
async def test_google_tasks_fetch(google):
    async with httpx.AsyncClient(transport=httpx.MockTransport(_fake_google)) as c:
        cfg = PanelConfig(tasks=Tasks(enabled=True))
        tasks = await data_svc._google_tasks(cfg, c)
        lists, sample = await data_svc.list_tasklists(c)
    assert [t["title"] for t in tasks] == ["a", "b"]
    assert lists == [{"id": "L1", "title": "שלי"}] and sample is False


@pytest.mark.asyncio
async def test_google_not_configured_gives_none():
    data_svc._cache.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as c:
        assert await data_svc._google_tasks(PanelConfig(), c) is None
        lists, sample = await data_svc.list_tasklists(c)
    assert sample is True and lists


# ── API ──

@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "config_dir", tmp_path)
    monkeypatch.setattr(settings, "admin_password", "pw-test")
    with TestClient(app) as c:
        app.state.http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(503)))
        yield c


def test_tasklists_endpoint(client):
    assert client.get("/api/google/tasklists").status_code == 401
    j = client.get("/api/google/tasklists", auth=AUTH).json()
    assert j["sample"] is True


def test_preview_tasks_scenario(client):
    cfg = PanelConfig().model_dump()
    r = client.post("/api/panels/office/preview?scenario=tasks", json=cfg, auth=AUTH)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_sample_tasks_have_titles():
    assert all(t["title"] for t in SAMPLE_TASKS)


def test_task_titles_wrap_not_shrink():
    cfg = PanelConfig(tasks=Tasks(enabled=True))
    d = dict(sample_data(), force_view="tasks",
             tasks=[{"title": "order new gas balloons for the kitchen and the grill", "due": None}])
    img = Image.open(io.BytesIO(render_panel(cfg, d, _at(10, 0))))
    assert img.size == (800, 480)


def test_full_refresh_header(client, monkeypatch):
    from app.api.v1 import panels as api
    monkeypatch.setattr(api, "israel_now", lambda: _at(10, 20))
    assert client.get("/panel/office.png").headers.get("x-full-refresh") == "1"
    monkeypatch.setattr(api, "israel_now", lambda: _at(10, 21))
    assert "x-full-refresh" not in client.get("/panel/office.png").headers
    assert api.full_refresh_due(PanelConfig(full_refresh_min=0), 0) is False
