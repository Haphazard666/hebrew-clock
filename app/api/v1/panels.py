"""Layout B panels: the image the device fetches, and the /config page + API."""
from __future__ import annotations

import secrets
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from app.core.config import settings
from app.panels import data as data_svc
from app.panels import store
from app.panels.models import MODULE_LABELS, PanelConfig, valid_panel_id
from app.panels.render import israel_now, render_panel
from app.services.clock import VALID_FONTS

router = APIRouter()
_basic = HTTPBasic(realm="hebclk config")
_TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent.parent.parent / "templates"))

_PNG_HEADERS = {"Cache-Control": "no-cache"}
_DOMAINS = {"sensor", "lock", "switch", "climate", "person"}


def require_admin(creds: HTTPBasicCredentials = Depends(_basic)) -> str:
    if not settings.admin_password:
        raise HTTPException(503, "ADMIN_PASSWORD is not set; /config is disabled")
    ok_user = secrets.compare_digest(creds.username.encode(), settings.admin_user.encode())
    ok_pass = secrets.compare_digest(creds.password.encode(), settings.admin_password.encode())
    if not (ok_user and ok_pass):
        raise HTTPException(401, "bad login", headers={"WWW-Authenticate": 'Basic realm="hebclk config"'})
    return creds.username


def _check_id(panel_id: str) -> str:
    if not valid_panel_id(panel_id):
        raise HTTPException(404, "unknown panel id")
    return panel_id


def full_refresh_due(cfg: PanelConfig, minute: int) -> bool:
    n = cfg.full_refresh_min
    return bool(n) and minute % n == 0


async def _render(request: Request, cfg: PanelConfig, scenario: str = "normal",
                  preview: bool = False) -> Response:
    data = await data_svc.get_panel_data(cfg, request.app.state.http_client, scenario)  # type: ignore[arg-type]
    if preview and scenario == "normal":
        data["force_view"] = "slots"   # the "tasks" button shows the other view
    png = await run_in_threadpool(render_panel, cfg, data)
    return Response(content=png, media_type="image/png", headers=_PNG_HEADERS)


# ── the device ────────────────────────────────────────

@router.get("/panel/{panel_id}.png", response_class=Response,
            responses={200: {"content": {"image/png": {}}}})
async def panel_png(request: Request, panel_id: str) -> Response:
    cfg = store.get_panel(_check_id(panel_id))
    resp = await _render(request, cfg)
    if full_refresh_due(cfg, israel_now().minute):
        resp.headers["X-Full-Refresh"] = "1"
    return resp


# ── config page + API (basic login) ───────────────────

@router.get("/config", response_class=HTMLResponse, include_in_schema=False)
async def config_page(request: Request, _: str = Depends(require_admin)) -> HTMLResponse:
    return _TEMPLATES.TemplateResponse(request, "config.html", {})


@router.get("/api/panels")
async def list_panels(_: str = Depends(require_admin)) -> dict:
    ids = store.list_panels()
    return {"panels": ids or ["office"]}


@router.get("/api/panels/{panel_id}")
async def get_panel(panel_id: str, _: str = Depends(require_admin)) -> dict:
    cfg = store.get_panel(_check_id(panel_id))
    return {
        "config": cfg.model_dump(),
        "modules": MODULE_LABELS,
        "fonts": sorted(VALID_FONTS),
    }


@router.put("/api/panels/{panel_id}")
async def put_panel(panel_id: str, cfg: PanelConfig, _: str = Depends(require_admin)) -> dict:
    store.save_panel(_check_id(panel_id), cfg)
    return {"saved": True}


@router.post("/api/panels/{panel_id}/preview", response_class=Response)
async def preview(
    request: Request,
    panel_id: str,
    cfg: PanelConfig,
    scenario: Literal["normal", "attention", "shabbat", "tasks"] = Query("normal"),
    _: str = Depends(require_admin),
) -> Response:
    _check_id(panel_id)
    return await _render(request, cfg, scenario, preview=True)


@router.get("/api/ha/entities")
async def ha_entities(request: Request, domain: str = Query(...), _: str = Depends(require_admin)) -> dict:
    if domain not in _DOMAINS:
        raise HTTPException(400, "unsupported domain")
    items, sample = await data_svc.list_entities(domain, request.app.state.http_client)
    return {"entities": items, "sample": sample}


@router.get("/api/google/tasklists")
async def google_tasklists(request: Request, _: str = Depends(require_admin)) -> dict:
    items, sample = await data_svc.list_tasklists(request.app.state.http_client)
    return {"lists": items, "sample": sample}
