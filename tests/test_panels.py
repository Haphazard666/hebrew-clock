import io

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import settings
from app.main import app
from app.panels.models import PanelConfig

AUTH = ("admin", "pw-test")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "config_dir", tmp_path)
    monkeypatch.setattr(settings, "admin_password", "pw-test")
    with TestClient(app) as c:
        # no network in tests: every outside call fails fast, sources give None
        app.state.http_client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(503)))
        yield c


def _img(resp):
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    img = Image.open(io.BytesIO(resp.content))
    assert img.size == (800, 480)
    assert img.mode == "1"
    return img


def test_panel_png_default(client):
    _img(client.get("/panel/office.png"))


def test_panel_png_bad_id(client):
    assert client.get("/panel/Bad..Id.png").status_code == 404


def test_config_needs_password_set(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_password", None)
    assert client.get("/config", auth=AUTH).status_code == 503


def test_config_rejects_bad_login(client):
    assert client.get("/config", auth=("admin", "nope")).status_code == 401
    assert client.get("/api/panels/office").status_code == 401


def test_config_page_ok(client):
    r = client.get("/config", auth=AUTH)
    assert r.status_code == 200 and "הגדרות שעון" in r.text


def test_roundtrip_and_png_uses_saved(client):
    cfg = PanelConfig(name="סלון", slots=[{"module": "door"}, {"module": "boiler"}, {"module": "lab"}])
    assert client.put("/api/panels/salon", json=cfg.model_dump(), auth=AUTH).status_code == 200
    got = client.get("/api/panels/salon", auth=AUTH).json()["config"]
    assert got["name"] == "סלון" and len(got["slots"]) == 3
    assert "salon" in client.get("/api/panels", auth=AUTH).json()["panels"]
    _img(client.get("/panel/salon.png"))


def test_slot_limits(client):
    base = PanelConfig().model_dump()
    base["slots"] = [{"module": "door"}] * 2
    assert client.put("/api/panels/x", json=base, auth=AUTH).status_code == 422
    base["slots"] = [{"module": "door"}] * 7
    assert client.put("/api/panels/x", json=base, auth=AUTH).status_code == 422


@pytest.mark.parametrize("scenario", ["normal", "attention", "shabbat"])
def test_preview_scenarios(client, scenario):
    r = client.post(f"/api/panels/office/preview?scenario={scenario}",
                    json=PanelConfig().model_dump(), auth=AUTH)
    _img(r)


def test_entities_sample(client):
    j = client.get("/api/ha/entities?domain=climate", auth=AUTH).json()
    assert j["sample"] is True and j["entities"]
    assert client.get("/api/ha/entities?domain=light", auth=AUTH).status_code == 400
