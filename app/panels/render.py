"""Layout B renderer: main area (words + analog face + date line) and a side
column of 3-6 module slots. Mode C (Shabbat) replaces the side column, mode D
(attention) adds a black banner across the top. Output: 800x480 1-bit PNG.
"""
from __future__ import annotations

import datetime
import math
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from app.core.config import settings
from app.panels.models import PanelConfig, Slot
from app.services import clock

W, H = 800, 480
X0, Y0, X1, Y1 = 16, 16, 784, 464          # inside the double frame
COL_W = 236                                  # side column width (visually left)
BANNER_H = 62

AC_MODES = {
    "cool": "קירור", "heat": "חימום", "fan_only": "מאוורר",
    "dry": "ייבוש", "auto": "אוטומטי", "heat_cool": "אוטומטי", "off": "כבוי",
}
ZMAN_LABELS = {"sunset": "שְׁקִיעָה", "sunrise": "זְרִיחָה"}


def israel_now() -> datetime.datetime:
    now = datetime.datetime.now(ZoneInfo(settings.timezone))
    return now + datetime.timedelta(seconds=settings.display_lag)


def _in_window(now: datetime.datetime, start: str, end: str) -> bool:
    t = now.strftime("%H:%M")
    return start <= t < end if start <= end else (t >= start or t < end)


# ── text helpers ──────────────────────────────────────

class _Ctx:
    def __init__(self, draw: ImageDraw.ImageDraw, font_name: str):
        self.d = draw
        self.fn = font_name

    def font(self, size: int) -> ImageFont.FreeTypeFont:
        return clock.get_font(size, self.fn)

    def fit(self, text: str, size: int, max_w: int, minimum: int = 12) -> ImageFont.FreeTypeFont:
        f = self.font(size)
        while size > minimum:
            left, _, right, _ = self.d.textbbox((0, 0), text, font=f)
            if right - left <= max_w:
                break
            size -= 2
            f = self.font(size)
        return f

    def text(self, xy, text, size, max_w=None, fill=0, anchor="rm"):
        f = self.fit(text, size, max_w) if max_w else self.font(size)
        self.d.text(xy, text, font=f, fill=fill, anchor=anchor)


# ── icons (stroke drawings, centred at cx, cy, size s) ──

def _icon(d: ImageDraw.ImageDraw, name: str, cx: int, cy: int, s: int, fill: int = 0) -> None:
    w = max(2, s // 12)
    h = s // 2
    if name == "lock" or name == "unlock":
        d.rectangle([cx - h * 0.6, cy - h * 0.05, cx + h * 0.6, cy + h * 0.85], outline=fill, width=w)
        top = cy - h * 0.05
        if name == "lock":
            d.arc([cx - h * 0.4, top - h * 0.8, cx + h * 0.4, top + h * 0.1], 180, 360, fill=fill, width=w)
            d.line([cx - h * 0.4, top - h * 0.35, cx - h * 0.4, top], fill=fill, width=w)
            d.line([cx + h * 0.4, top - h * 0.35, cx + h * 0.4, top], fill=fill, width=w)
        else:
            d.arc([cx - h * 0.9, top - h * 0.8, cx - h * 0.1, top + h * 0.1], 180, 360, fill=fill, width=w)
            d.line([cx - h * 0.9, top - h * 0.35, cx - h * 0.9, top], fill=fill, width=w)
    elif name == "flame":
        pts = []
        for a in range(0, 361, 10):
            t = math.radians(a)
            r = h * (0.55 + 0.45 * max(0, math.sin(t / 2)) ** 3)
            pts.append((cx + r * 0.75 * math.sin(t), cy + h * 0.3 - r * math.cos(t) * 0.9))
        d.polygon(pts, outline=fill, width=w)
    elif name == "snow":
        for a in (0, 60, 120):
            t = math.radians(a)
            d.line([cx - h * math.cos(t), cy - h * math.sin(t), cx + h * math.cos(t), cy + h * math.sin(t)], fill=fill, width=w)
        d.ellipse([cx - w, cy - w, cx + w, cy + w], fill=fill)
    elif name == "server":
        for oy in (-h * 0.75, h * 0.1):
            d.rectangle([cx - h, cy + oy, cx + h, cy + oy + h * 0.6], outline=fill, width=w)
            d.ellipse([cx - h * 0.7 - w, cy + oy + h * 0.3 - w, cx - h * 0.7 + w, cy + oy + h * 0.3 + w], fill=fill)
    elif name == "sunset":
        d.arc([cx - h * 0.7, cy - h * 0.6, cx + h * 0.7, cy + h * 0.8], 180, 360, fill=fill, width=w)
        d.line([cx - h, cy + h * 0.1, cx + h, cy + h * 0.1], fill=fill, width=w)
        for a in (-150, -120, -90, -60, -30):
            t = math.radians(a)
            d.line([cx + h * 0.85 * math.cos(t), cy + h * 0.1 + h * 0.85 * math.sin(t),
                    cx + h * 1.05 * math.cos(t), cy + h * 0.1 + h * 1.05 * math.sin(t)], fill=fill, width=w)
        d.line([cx - h * 0.3, cy + h * 0.6, cx, cy + h * 0.35, cx + h * 0.3, cy + h * 0.6], fill=fill, width=w)
    elif name == "candles":
        for ox in (-h * 0.45, h * 0.45):
            d.rectangle([cx + ox - h * 0.2, cy - h * 0.1, cx + ox + h * 0.2, cy + h * 0.9], outline=fill, width=w)
            d.ellipse([cx + ox - h * 0.15, cy - h * 0.7, cx + ox + h * 0.15, cy - h * 0.25], outline=fill, width=w)
    elif name == "star":
        pts = []
        for i in range(10):
            r = h if i % 2 == 0 else h * 0.45
            t = math.radians(-90 + i * 36)
            pts.append((cx + r * math.cos(t), cy + r * math.sin(t)))
        d.polygon(pts, outline=fill, width=w)
    elif name == "check":
        d.rectangle([cx - h * 0.85, cy - h * 0.85, cx + h * 0.85, cy + h * 0.85], outline=fill, width=w)
        d.line([cx - h * 0.5, cy, cx - h * 0.1, cy + h * 0.45, cx + h * 0.55, cy - h * 0.5],
               fill=fill, width=w + 1, joint="curve")
    elif name in ("sun", "sun_cloud", "cloud", "cloud_rain", "cloud_snow", "thunder"):
        clock._draw_weather_icon(d, cx, cy, name, size=int(s * 0.7))


# ── modules ───────────────────────────────────────────

def _row(c: _Ctx, box, icon: str, big: str, small: str | None, inverted: bool = False) -> None:
    x0, y0, x1, y1 = box
    h = y1 - y0
    fg = 0
    if inverted:
        c.d.rectangle([x0 + 1, y0 + 1, x1 - 1, y1 - 1], fill=0)
        fg = 255
    isz = max(22, min(40, int(h * 0.45)))
    pad = 14
    icx = x1 - pad - isz // 2
    cy = (y0 + y1) // 2
    _icon(c.d, icon, icx, cy, isz, fill=fg)
    tx = x1 - pad - isz - 12
    max_w = tx - x0 - 10
    if small:
        big_sz = max(20, min(38, int(h * 0.36)))
        small_sz = max(14, min(19, int(h * 0.2)))
        c.text((tx, cy - small_sz * 0.55), big, big_sz, max_w, fill=fg)
        c.text((tx, cy + big_sz * 0.55), small, small_sz, max_w, fill=fg)
    else:
        c.text((tx, cy), big, max(18, min(28, int(h * 0.3))), max_w, fill=fg)


def _mod_temperature(c, box, slot: Slot, data) -> None:
    out, inn = data.get("temp_out"), data.get("temp_in")
    big = f"{out}°" if out is not None else "—"
    small = "בַּחוּץ" + (f" · בבית {inn}°" if inn is not None else "")
    _row(c, box, data.get("weather_icon") or "sun", big, small)


def _mod_zmanim(c, box, slot: Slot, data) -> None:
    key = str(slot.settings.get("zman", "sunset"))
    t = (data.get("zmanim") or {}).get(key)
    _row(c, box, "sunset", t or "—", ZMAN_LABELS.get(key, key))


def _mod_door(c, box, slot: Slot, data) -> None:
    st = data.get("door")
    if st == "unlocked":
        _row(c, box, "unlock", "דלת לא נעולה", None, inverted=True)
    elif st == "locked":
        _row(c, box, "lock", "דלת נעולה", None)
    else:
        _row(c, box, "lock", "דלת: —", None)


def _mod_boiler(c, box, slot: Slot, data) -> None:
    st = data.get("boiler")
    label = {"on": "דוד דולק", "off": "דוד כבוי"}.get(st, "דוד: —")
    _row(c, box, "flame", label, None)


def _mod_ac(c, box, slot: Slot, data) -> None:
    units = data.get("ac")
    if units is None:
        _row(c, box, "snow", "מזגנים: —", None)
        return
    on = [u for u in units if u.get("mode") not in (None, "off")]
    style = slot.settings.get("style", "summary")
    if style == "per_unit":
        lines = [f"{u['name']} · {AC_MODES.get(u['mode'], u['mode'])}"
                 + (f" {u['target']}°" if u.get("target") and u["mode"] != "off" else "")
                 for u in units[:2]]
        _row(c, box, "snow", lines[0] if lines else "—", lines[1] if len(lines) > 1 else None)
        return
    if not on:
        _row(c, box, "snow", "מזגנים כבויים", None)
        return
    first = on[0]
    detail = f"{first['name']} {AC_MODES.get(first['mode'], first['mode'])}"
    if first.get("target"):
        detail += f" {first['target']}°"
    big = "מזגן דולק" if len(on) == 1 else f"{len(on)} מזגנים דולקים"
    icon = "sun" if first["mode"] == "heat" else "snow"
    _row(c, box, icon, big, detail)


def _mod_lab(c, box, slot: Slot, data) -> None:
    lab = data.get("lab")
    if lab is None:
        _row(c, box, "server", "מעבדה: —", None)
    elif lab.get("ok"):
        _row(c, box, "server", "מעבדה תקינה", None)
    else:
        down = lab.get("down", [])
        name = down[0]["name"] if down else "?"
        extra = f" +{len(down) - 1}" if len(down) > 1 else ""
        _row(c, box, "server", f"{name} לא מגיב{extra}", None, inverted=True)


MODULES = {
    "temperature": _mod_temperature, "zmanim": _mod_zmanim, "door": _mod_door,
    "boiler": _mod_boiler, "ac": _mod_ac, "lab": _mod_lab,
}


def due_label(due: str | None, today: datetime.date) -> tuple[str | None, bool]:
    """(label, overdue) for a task's due date."""
    if not due:
        return None, False
    try:
        d = datetime.date.fromisoformat(due)
    except ValueError:
        return None, False
    if d < today:
        return "בְּאִחוּר", True
    if d == today:
        return "הַיּוֹם", False
    if d == today + datetime.timedelta(days=1):
        return "מָחָר", False
    return f"{d.day}/{d.month}", False


def _wrap(c: _Ctx, text: str, size: int, max_w: int, max_lines: int) -> list[str]:
    """Word-wrap at a fixed size; the last line is cut with an ellipsis."""
    f = c.font(size)

    def width(t: str) -> int:
        left, _, right, _ = c.d.textbbox((0, 0), t, font=f)
        return right - left

    lines: list[str] = []
    cur = ""
    for word in text.split():
        cand = f"{cur} {word}".strip()
        if width(cand) <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] += "…"
    while lines and width(lines[-1]) > max_w and len(lines[-1]) > 2:
        lines[-1] = lines[-1][:-2] + "…"
    return lines


def _mod_task(c, box, task: dict, show_due: bool, today: datetime.date, more: int = 0) -> None:
    """Task row: title at a steady size (one line, or two wrapped lines a bit
    smaller) so Latin and Hebrew titles look alike, then the due line."""
    label, overdue = due_label(task.get("due"), today)
    small = label if show_due else None
    if more:
        extra = f"+{more} נוספות"
        small = f"{small} · {extra}" if small else extra

    x0, y0, x1, y1 = box
    h = y1 - y0
    fg = 0
    if overdue:
        c.d.rectangle([x0 + 1, y0 + 1, x1 - 1, y1 - 1], fill=0)
        fg = 255
    isz = max(22, min(40, int(h * 0.45)))
    pad = 14
    cy = (y0 + y1) // 2
    _icon(c.d, "check", x1 - pad - isz // 2, cy, isz, fill=fg)
    tx = x1 - pad - isz - 12
    max_w = tx - x0 - 10

    one = max(20, min(30, int(h * 0.32)))
    two = max(16, min(24, int(h * 0.25)))
    size = one
    lines = _wrap(c, task["title"], one, max_w, 1)
    if lines and lines[0].endswith("…"):
        size = two
        lines = _wrap(c, task["title"], two, max_w, 2)
    small_sz = max(14, min(19, int(h * 0.2)))
    line_h = int(size * 1.15)
    block = line_h * len(lines) + (int(small_sz * 1.3) if small else 0)
    y = cy - block / 2 + line_h / 2
    f = c.font(size)
    for ln in lines:
        c.d.text((tx, y), ln, font=f, fill=fg, anchor="rm")
        y += line_h
    if small:
        c.text((tx, y - line_h / 2 + small_sz * 0.9), small, small_sz, max_w, fill=fg)


# ── modes ─────────────────────────────────────────────

def attention_items(cfg: PanelConfig, data: dict, now: datetime.datetime) -> list[tuple[str, str]]:
    """(icon, text) items for the mode D banner."""
    items: list[tuple[str, str]] = []
    r = cfg.attention
    if r.door_night.enabled and data.get("door") == "unlocked" \
            and _in_window(now, r.door_night.start, r.door_night.end):
        items.append(("unlock", "הדלת לא נעולה"))
    if r.lab_down.enabled:
        for dn in (data.get("lab") or {}).get("down", []):
            if dn.get("minutes", 0) >= r.lab_down.minutes:
                items.append(("server", f"{dn['name']} לא מגיב"))
    if r.ac_away.enabled and data.get("presence") == "away":
        if any(u.get("mode") not in (None, "off") for u in data.get("ac") or []):
            items.append(("snow", "מזגן דולק ואין איש בבית"))
    return items


def _draw_banner(c: _Ctx, items: list[tuple[str, str]]) -> None:
    c.d.rectangle([X0, Y0, X1, Y0 + BANNER_H], fill=0)
    shown = items[:2]
    if len(items) > 2:
        shown[-1] = (shown[-1][0], shown[-1][1] + f" (+{len(items) - 2})")
    cell = (X1 - X0) / len(shown)
    cy = Y0 + BANNER_H // 2
    for i, (icon, text) in enumerate(shown):
        # RTL: first item on the right
        cx1 = X1 - i * cell
        cx0 = cx1 - cell
        mid = (cx0 + cx1) / 2
        f = c.fit(text, 28, int(cell - 70))
        tw = c.d.textbbox((0, 0), text, font=f)[2]
        total = tw + 40
        right = mid + total / 2
        _icon(c.d, icon, int(right - 14), cy, 28, fill=255)
        c.d.text((right - 40, cy), text, font=f, fill=255, anchor="rm")
        if i > 0:
            c.d.line([cx1, Y0 + 14, cx1, Y0 + BANNER_H - 14], fill=255, width=2)


def _draw_shabbat(c: _Ctx, box, data: dict) -> None:
    x0, y0, x1, y1 = box
    hdr = 54
    c.d.rectangle([x0 + 1, y0 + 1, x1 - 1, y0 + hdr], fill=0)
    c.text(((x0 + x1) // 2, y0 + hdr // 2 + 1), "שַׁבָּת שָׁלוֹם", 28, x1 - x0 - 20, fill=255, anchor="mm")
    sh = data.get("shabbat") or {}
    rows = [("candles", sh.get("candles") or "—", "הַדְלָקַת נֵרוֹת"),
            ("star", sh.get("havdalah") or "—", "צֵאת שַׁבָּת")]
    rh = (y1 - y0 - hdr) / len(rows)
    for i, (icon, t, label) in enumerate(rows):
        ry0 = int(y0 + hdr + i * rh)
        ry1 = int(ry0 + rh)
        if i:
            c.d.line([x0, ry0, x1, ry0], fill=0, width=2)
        _row(c, (x0, ry0, x1, ry1), icon, t, label)


def side_view(cfg: PanelConfig, data: dict, now: datetime.datetime) -> str:
    """"slots" (the module column) or "tasks" (weather + Google Tasks)."""
    forced = data.get("force_view")
    if forced in ("slots", "tasks"):
        return forced
    if not cfg.tasks.enabled or not data.get("tasks"):
        return "slots"
    cycle = cfg.tasks.clock_min + cfg.tasks.tasks_min
    return "tasks" if (now.hour * 60 + now.minute) % cycle >= cfg.tasks.clock_min else "slots"


def _draw_tasks_column(c: _Ctx, cfg: PanelConfig, col, data: dict, now: datetime.datetime) -> None:
    """Weather row on top (the panel's temperature slot settings if it has one),
    then one row per open task; the last row counts the rest."""
    x0, top, x1, y1 = col
    n = len(cfg.slots)
    temp_slot = next((s for s in cfg.slots if s.module == "temperature"), Slot(module="temperature"))
    tasks = data.get("tasks") or []
    shown = tasks[: n - 1]
    more = max(0, len(tasks) - len(shown))
    rh = (y1 - top) / n
    for i in range(n):
        ry0 = int(top + i * rh)
        ry1 = int(top + (i + 1) * rh)
        if i:
            c.d.line([x0, ry0, x1, ry0], fill=0, width=2)
        box = (x0, ry0, x1, ry1)
        if i == 0:
            _mod_temperature(c, box, temp_slot, data)
        elif i - 1 < len(shown):
            _mod_task(c, box, shown[i - 1], cfg.tasks.show_due, now.date(),
                      more if i - 1 == len(shown) - 1 else 0)


# ── main ──────────────────────────────────────────────

def _date_line(cfg: PanelConfig, data: dict, now: datetime.datetime) -> str:
    greg = f"{clock.DAYS_HE[now.weekday()]} · {now.day} {clock.MONTHS_HE[now.month - 1]}"
    jew = (data.get("jewish_date") or "").replace("\n", " ")
    if cfg.date_line == "jewish" and jew:
        return f"{clock.DAYS_HE[now.weekday()]} · {jew}"
    if cfg.date_line == "both" and jew:
        return f"{greg} · {jew}"
    return greg


def _draw_main(c: _Ctx, cfg: PanelConfig, data: dict, now: datetime.datetime, box) -> None:
    x0, y0, x1, y1 = box
    cx = (x0 + x1) // 2
    max_w = x1 - x0 - 40

    # date line pinned to the bottom
    date_y = y1 - 28
    c.d.line([x0 + 30, y1 - 56, x1 - 30, y1 - 56], fill=0, width=2)
    c.text((cx, date_y), _date_line(cfg, data, now), 24, max_w, anchor="mm")

    lines = clock._get_time_lines(now.hour, now.minute)
    words = [line for line in lines if line not in clock.PERIOD_WORDS]
    period = next((line for line in lines if line in clock.PERIOD_WORDS), "")

    fonts = [c.fit(w, 64, max_w, 30) for w in words]
    size = min(getattr(f, "size", 64) for f in fonts)
    word_font = c.font(size)
    line_h = int(size * 1.22)
    face_r = 44 if cfg.analog else 0
    block = (face_r * 2 + 14 if face_r else 0) + line_h * len(words) + (40 if period else 0)
    top = y0 + max(10, ((y1 - 60) - y0 - block) // 2)

    if face_r:
        clock._draw_analog_clock(c.d, cx, top + face_r, face_r, now.hour, now.minute, cfg.font)
        top += face_r * 2 + 14
    for i, w in enumerate(words):
        c.d.text((cx, top + line_h * i + line_h // 2), w, font=word_font, fill=0, anchor="mm")
    top += line_h * len(words)
    if period:
        c.text((cx, top + 18), period, 28, max_w, anchor="mm")


def render_panel(cfg: PanelConfig, data: dict, now: datetime.datetime | None = None) -> bytes:
    now = now or israel_now()
    if cfg.sleep.enabled and _in_window(now, cfg.sleep.start, cfg.sleep.end):
        return clock._generate_night_image(cfg.font)

    img = Image.new("L", (W, H), color=255)
    d = ImageDraw.Draw(img)
    c = _Ctx(d, cfg.font)
    d.rectangle([8, 8, W - 8, H - 8], outline=0, width=3)
    d.rectangle([X0, Y0, X1, Y1], outline=0, width=1)

    items = attention_items(cfg, data, now)
    top = Y0
    if items:
        _draw_banner(c, items)
        top = Y0 + BANNER_H

    col = (X0, top, X0 + COL_W, Y1)
    d.line([X0 + COL_W, top, X0 + COL_W, Y1], fill=0, width=2)
    _draw_main(c, cfg, data, now, (X0 + COL_W, top, X1, Y1))

    if cfg.shabbat.enabled and data.get("shabbat_active"):
        _draw_shabbat(c, col, data)
    elif side_view(cfg, data, now) == "tasks":
        _draw_tasks_column(c, cfg, col, data, now)
    else:
        n = len(cfg.slots)
        rh = (Y1 - top) / n
        for i, slot in enumerate(cfg.slots):
            ry0 = int(top + i * rh)
            ry1 = int(top + (i + 1) * rh)
            if i:
                d.line([X0, ry0, X0 + COL_W, ry0], fill=0, width=2)
            fn = MODULES.get(slot.module)
            if fn:
                fn(c, (X0, ry0, X0 + COL_W, ry1), slot, data)

    return clock._png_bytes(img)
