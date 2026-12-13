#!/usr/bin/env python3
"""KugisKiosk — fullscreen Cage UI driven entirely by ~/.kugikiosk.yaml.

The YAML file holds both the layout (`layout:` block list) and the live data
sources: the Strata metrics JSON feed (`metrics_url`) and named HTTP status
checks (`checks:`). There is no shell script anymore.

Layout items (each element of the `layout:` list):

  - panel: <name>          — bordered block header; following `rows:` belong
                             to it visually (plain rows, no border)
  - rows: ["..."]          — rows drawn under the previous panel; each row is
                             a template where {metric:dotted.path} resolves to
                             the metrics JSON value and {check:name} resolves
                             to the last HTTP response code of a `checks:` URL
  - blank: <n>             — n empty spacer rows
  - graph: {path, min, max, unit, height, step} — single line chart
  - graph-dual: [{...}, {...}]                  — charts side by side (half width each)
    `step` (px per sample) switches the chart to ribbon mode: samples are
    laid out at a fixed pixel pitch anchored at the right edge, and the
    app accumulates its own history across fetches (the metrics feed only
    keeps a 60-sample sliding window).
  - cols: <n>              — following panel blocks are grouped into n columns

Config keys: orientation, anchor, font_size, background, foreground,
border_color, border_radius, padding, edge_padding, gap, column_gap,
metrics_url, metrics_interval_seconds, metrics_timeout_seconds,
checks (map name→url), checks_interval_seconds, checks_timeout_seconds,
layout.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from collections import deque
from pathlib import Path

import gi
import yaml

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gdk, GLib, Gio, Gtk  # noqa: E402

HOME = Path.home()
CONFIG_PATH = HOME / ".kugikiosk.yaml"
APP_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_DIR / "web"

# WebView (EVA-UI) mode. WebKitGTK 6.0 is the GTK4 API; if it is missing the
# app stays in native Cairo mode and the switch button is hidden.
try:
    import gi as _gi

    _gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit as _WebKit  # noqa: E402

    WEBKIT_AVAILABLE = True
except Exception:
    _WebKit = None
    WEBKIT_AVAILABLE = False

# Default readout tiles / graphs for the EVA-UI page (override via YAML keys
# `web_readouts` / `web_graphs`).
DEFAULT_WEB_READOUTS = [
    {"path": "live.state", "label": "STATE"},
    {"path": "live.phase", "label": "PHASE"},
    {"path": "live.elapsed_s", "label": "ELAPSED", "unit": "s"},
]
DEFAULT_WEB_GRAPHS = [
    {"path": "history.gpu_util", "label": "GPU UTIL", "min": 0, "max": 100, "unit": "%"},
    {"path": "history.cpu", "label": "CPU", "min": 0, "max": 100, "unit": "%"},
    {"path": "history.tok_s", "label": "TOK/S", "min": 0, "max": 50},
    {"path": "history.prefill_tok_s_mean", "label": "PREFILL", "min": 0, "max": 250},
]
WEB_THEMES = ("original", "modern", "mono")

DEFAULT_CONFIG = {
    "orientation": "portrait",  # portrait | portrait-flipped | landscape | landscape-flipped
    "anchor": "center",  # center | top-left | top-right | bottom-left | bottom-right
    "font_size": 28,
    "background": "#0f172a",
    "foreground": "#f8fafc",
    "border_color": "#38bdf8",
    "border_radius": 12,
    "padding": 16,  # inside bordered [...] boxes (text inset from border)
    "edge_padding": 16,  # inset from screen edges
    "gap": 12,
    "column_gap": 12,  # space between columns (cols)
    # Strata metrics feed (JSON): fetched in background; {metric:path} in the
    # layout resolves to the value at <path>
    "metrics_url": "http://192.168.1.241:8080/metrics",
    "metrics_interval_seconds": 10,
    "metrics_timeout_seconds": 4,
    # Named HTTP status checks: {name: url}; {check:name} in the layout shows
    # the last response code ("000" when there was no response)
    "checks": {},
    "checks_interval_seconds": 10,
    "checks_timeout_seconds": 4,
    # Layout: list of block dicts (panel / rows / blank / graph / graph-dual / cols)
    "layout": [],
    # EVA-UI WebView mode: which UI shows first ("native" | "web"), theme and
    # the readout tiles / graphs the web page renders.
    "ui_mode": "native",
    "web_theme": "original",
    "web_readouts": [],
    "web_graphs": [],
    # Optional: drive the EVA-UI page sections from YAML (order / columns /
    # items). Empty -> a default layout is built from web_readouts/web_graphs.
    "web_layout": [],
}

DEFAULT_CONFIG_TEXT = "\n".join(
    [
        "#Параметр\tТип\tДефолт\tЧто делает",
        "#orientation\tstring\tportrait\tportrait / portrait-flipped / landscape / landscape-flipped",
        "#anchor\tstring\tcenter\tcenter / top-left / top-right / bottom-left / bottom-right",
        "#font_size\tint\t28\tразмер шрифта",
        "#background\thex\t#0f172a\tфон",
        "#foreground\thex\t#f8fafc\tцвет текста",
        "#border_color\thex\t#38bdf8\tцвет рамки у строк в panel",
        "#border_radius\tint\t12\tскругление рамки",
        "#padding\tint\t16\tотступ текста внутри рамки panel",
        "#edge_padding\tint\t16\tотступ блока текста от краёв экрана",
        "#gap\tint\t12\tрасстояние между строками",
        "#column_gap\tint\t12\tзазор между колонками (cols)",
        "#metrics_url\tstring\thttp://192.168.1.241:8080/metrics\tURL JSON-метрик Strata (пусто = не опрашивать)",
        "#metrics_interval_seconds\tfloat\t10\tпериод опроса метрик (минимум 1)",
        "#metrics_timeout_seconds\tfloat\t4\tтаймаут запроса метрик в секундах",
        "#checks\tmap name→url\t{}\tHTTP-проверки; {check:имя} в layout = последний код ответа (000 = нет ответа)",
        "#checks_interval_seconds\tfloat\t10\tпериод опроса checks (минимум 1)",
        "#checks_timeout_seconds\tfloat\t4\tтаймаут одного checks-запроса в секундах",
        "#layout\tlist\t[]\tблоки: panel / rows / blank / graph / graph-dual / cols",
        "",
        "orientation: portrait",
        "anchor: center",
        "font_size: 28",
        "background: \"#0f172a\"",
        "foreground: \"#f8fafc\"",
        "border_color: \"#38bdf8\"",
        "border_radius: 12",
        "padding: 16",
        "edge_padding: 16",
        "gap: 12",
        "column_gap: 12",
        "metrics_url: \"http://192.168.1.241:8080/metrics\"",
        "metrics_interval_seconds: 10",
        "metrics_timeout_seconds: 4",
        "checks: {}",
        "checks_interval_seconds: 10",
        "checks_timeout_seconds: 4",
        "",
        "#--- Пример лейаута ---",
        "#layout:",
        "#  - panel: strata",
        "#    rows:",
        "#      - \"state: {metric:live.state} | {metric:live.phase} | {metric:live.elapsed_s} sec\"",
        "#  - blank: 3",
        "#  - graph-dual:",
        "#      - {path: history.gpu_util, min: 0, max: 100}",
        "#      - {path: history.cpu, min: 0, max: 100}",
        "#  - cols: 3",
        "#  - panel: umechan",
        "#    rows:",
        "#      - \"local: {check:umechan-local}; outer: {check:umechan-outer}\"",
        "",
        "#--- Web (EVA-UI) layout: порядок / колонки / состав секций страницы ---",
        "#web_layout:",
        "#  - readouts: {columns: 3, items: [{path: live.state, label: STATE}]}",
        "#  - graphs:   {columns: 2, items: [{path: history.gpu_util, min: 0, max: 100, unit: '%'}]}",
        "#  - checks:   {columns: 3}",
        "#  - alerts: true",
        "#  - components:                       # arbitrary EVA-UI components",
        "#      columns: 2",
        "#      items:",
        "#        - {component: progress, props: {label: 'GPU', bind: history.gpu_util, min: 0, max: 100, tone: amber, showValue: true}}",
        "#        - {component: meter, props: {bind: live.cpu_temp, min: 0, max: 100, low: 40, high: 80, label: 'CPU TEMP', unit: '°C'}}",
        "",
    ]
)

# Template placeholders inside layout rows: {metric:path} / {check:name}
# (case-insensitive, like the old STRATA: parser)
TOKEN_RE = re.compile(r"\{(metric|check):([^{}]+)\}", re.IGNORECASE)


def _parse_template(text: str):
    """Split a layout row into (kind, seg) parts around {metric:}/{check:} tokens.

    "local: {check:ha-local}" becomes
    [("local: ", "text"), ("ha-local", "check"), ("", "text")].
    Returns None when the row holds no placeholder (plain text row).
    """
    parts = []
    pos = 0
    for m in TOKEN_RE.finditer(text):
        if m.start() > pos:
            parts.append(("text", text[pos : m.start()]))
        parts.append((m.group(1).lower(), m.group(2).strip()))
        pos = m.end()
    if not parts:
        return None
    if pos < len(text):
        parts.append(("text", text[pos:]))
    if all(kind == "text" for kind, _ in parts):
        return None
    return parts


ORIENT = {
    "portrait": 0,
    "portrait-flipped": 180,
    "landscape": 90,
    "landscape-flipped": 270,
}

# Physical GTK corner for the switch button, per orientation. The button marks
# the content's bottom-right corner; rotating the content moves that corner to
# a different physical corner of the panel (matches the Cairo transforms in
# _on_draw: deg 0 -> BR, 180 -> TL, 90 -> BL, 270 -> TR).
BUTTON_ALIGN = {
    "portrait": (Gtk.Align.END, Gtk.Align.END),
    "portrait-flipped": (Gtk.Align.START, Gtk.Align.START),
    "landscape": (Gtk.Align.START, Gtk.Align.END),
    "landscape-flipped": (Gtk.Align.END, Gtk.Align.START),
}

ANCHORS = {
    "center",
    "top-left",
    "top-right",
    "bottom-left",
    "bottom-right",
}


def parse_color(value: str) -> tuple[float, float, float, float]:
    s = (value or "#000000").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 4:
        s = "".join(ch * 2 for ch in s)
    alpha = 1.0
    if len(s) == 8:
        try:
            alpha = int(s[6:8], 16) / 255.0
        except ValueError:
            return 0.0, 0.0, 0.0, 1.0
        s = s[:6]
    if len(s) != 6:
        return 0.0, 0.0, 0.0, 1.0
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
    except ValueError:
        return 0.0, 0.0, 0.0, 1.0
    return r, g, b, alpha


def format_metric_value(value) -> str:
    """Human-readable form of a JSON value from the Strata metrics feed."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, str):
        return value
    s = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(s) > 96:
        s = s[:93] + "..."
    return s


def _graph_spec_from_dict(d) -> dict | None:
    """Build a graph spec from a YAML dict {path, min, max, unit, height, step}."""
    if not isinstance(d, dict):
        return None
    path = str(d.get("path") or "").strip()
    if not path:
        return None
    spec = {"path": path, "min": None, "max": None, "unit": "", "height": None,
            "step": None}
    for key in ("min", "max"):
        v = d.get(key)
        if v is not None:
            try:
                spec[key] = float(v)
            except (TypeError, ValueError):
                pass
    if d.get("unit") is not None:
        spec["unit"] = str(d.get("unit"))
    h = d.get("height")
    if h is not None:
        try:
            spec["height"] = max(24, int(float(h)))
        except (TypeError, ValueError):
            pass
    s = d.get("step")
    if s is not None:
        try:
            step = float(s)
            # A sub-pixel pitch is meaningless; clamp instead of rejecting.
            spec["step"] = step if step >= 1.0 else 1.0
        except (TypeError, ValueError):
            spec["step"] = None  # non-numeric: fall back to autoscale mode
    return spec


def graph_height_px(spec: dict, font_size: int) -> int:
    h = spec.get("height")
    if h:
        return max(24, int(h))
    return max(56, int(font_size * 6))


def _walk_path(data, path: str):
    """Walk a dotted path (lists addressed by index). Returns (found, value)."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            if part not in cur:
                return False, None
            cur = cur[part]
        elif isinstance(cur, list):
            # Strict decimal index: no sign, whitespace, or leading zeros.
            if (
                not part.isascii()
                or not part.isdigit()
                or (len(part) > 1 and part[0] == "0")
            ):
                return False, None
            idx = int(part)
            if idx >= len(cur):
                return False, None
            cur = cur[idx]
        else:
            return False, None
    return True, cur


def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def fetch_http_code(url: str, timeout: float) -> tuple[str, str | None]:
    """(code, error). code: HTTP response code as string ('000' = no response);
    error: diagnostic for a failed fetch, None otherwise. 4xx/5xx carry a
    meaningful code and are not errors here."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KugisKiosk/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = resp.getcode()
        return (str(code) if code is not None else "000", None)
    except urllib.error.HTTPError as exc:
        return (str(exc.code) if exc.code is not None else "000", None)
    except Exception as exc:
        return ("000", f"{type(exc).__name__}: {exc}")


def fetch_metrics_json(url: str, timeout: float) -> tuple[dict | None, str | None]:
    """(data, error). data: metrics JSON object; error: diagnostic or None."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KugisKiosk/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2 * 1024 * 1024)
        data = json.loads(raw.decode("utf-8", "replace"))
        if not isinstance(data, dict):
            return None, "metrics payload is not a JSON object"
        return data, None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


class ConfigError(Exception):
    """Raised when ~/.kugikiosk.yaml cannot be parsed; callers keep the last
    good config instead of wiping the layout."""


def _row_to_text(row) -> str:
    """Render a layout row / panel value as text (dicts/lists become compact
    JSON instead of a Python repr)."""
    if isinstance(row, (dict, list)):
        return json.dumps(row, ensure_ascii=False, separators=(",", ":"))
    return str(row)


# --- web_layout normalization -------------------------------------------------
# The optional `web_layout:` config key lets YAML drive the EVA-UI page's
# sections (their order, column counts and items). Each list entry is one
# section:
#   - readouts: {columns: n, items: [{path, label, unit, tone, caption}, ...]}
#   - graphs:   {columns: n, items: [{path, label, min, max, unit}, ...]}
#   - checks:   {columns: n}        (cards come from the `checks:` map)
#   - alerts:   true|false          (show / hide the alert stack)
# A bare `- checks` / `- alerts` is accepted as a shorthand. When `web_layout:`
# is empty the page falls back to default_web_layout().

# Tone vocabulary for readout tiles. Matches the official eva-stat-tile
# EvaStatTone ("default" | "ok" | "warn" | "alert") and the CSS selectors
# .eu-sync-ro[data-tone="ok|warn|alert"] in evangelion-sync.css, so the tone
# actually colours the value. (An earlier generic vocabulary here — info/warning/
# critical/success — was silently dropped: the CSS has no such selectors.)
_WEB_TONES = ("default", "ok", "warn", "alert")
_STATUS_TONES = ("neutral", "ok", "warn", "alert")   # EvaStatusTone (status-plate)


def _clamp_cols(val, default):
    """Clamp a column count into the 1..12 range."""
    if isinstance(val, bool) or val is None:
        return default
    try:
        return max(1, min(12, int(val)))
    except (TypeError, ValueError):
        return default


def _norm_text(val):
    return val.strip() if isinstance(val, str) else ""


def _norm_readout_item(it):
    """Normalize one readout-tile spec; None if unusable."""
    if not isinstance(it, dict):
        return None
    path = _norm_text(it.get("path"))
    if not path:
        return None
    out = {"path": path}
    for key in ("label", "unit", "caption"):
        v = _norm_text(it.get(key))
        if v:
            out[key] = v
    # labelJp: secondary muted key text rendered as <i> inside .eu-sync-ro-k
    # (official EvaStatTile prop). Accept camelCase + snake/lower variants so
    # YAML readers can write any of them; normalized to "labelJp" for the page.
    for jkey in ("labelJp", "label_jp", "labeljp"):
        v = _norm_text(it.get(jkey))
        if v:
            out["labelJp"] = v
            break
    tone = _norm_text(it.get("tone"))
    if tone in _WEB_TONES:
        out["tone"] = tone
    return out


# Default line colors for multi-source graphs (cycled by series index). These
# are CSS variable references so they follow the active EVA-UI theme; the page
# resolves var(--…) at draw time and uses them directly for DOM legend swatches.
_WEB_SERIES_COLORS = (
    "var(--eu-accent)",
    "var(--eu-mint)",
    "var(--eu-alert)",
    "var(--eu-ink)",
)


def _norm_series_curve(it, idx):
    """Normalize one curve inside a graph's `series` list; None if unusable."""
    if not isinstance(it, dict):
        return None
    path = _norm_text(it.get("path"))
    if not path:
        return None
    out = {"path": path}
    out["label"] = _norm_text(it.get("label")) or path
    color = _norm_text(it.get("color"))
    out["color"] = color or _WEB_SERIES_COLORS[idx % len(_WEB_SERIES_COLORS)]
    unit = _norm_text(it.get("unit"))
    if unit:
        out["unit"] = unit
    return out


def _norm_graph_item(it):
    """Normalize one graph item into {label, min, max, series: [curve, ...]}.

    Accepts a single-source item ({path, label, min, max, unit}) or a
    multi-source item ({label, min, max, series: [{path, label, color, unit}, …]}).
    `min`/`max` are the shared y-axis bounds for all curves (omitted → autoscale
    across every curve). Returns None if unusable.
    """
    if not isinstance(it, dict):
        return None
    out = {}
    label = _norm_text(it.get("label"))
    if label:
        out["label"] = label
    for key in ("min", "max"):
        v = it.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[key] = float(v)

    series_raw = it.get("series")
    if isinstance(series_raw, list) and series_raw:
        curves = []
        for i, s in enumerate(series_raw):
            c = _norm_series_curve(s, i)
            if c is not None:
                curves.append(c)
        if curves:
            out["series"] = curves
            return out
        # unusable series list -> fall through to single-source handling

    path = _norm_text(it.get("path"))
    if not path:
        return None
    curve = {"path": path, "label": label or path, "color": _WEB_SERIES_COLORS[0]}
    unit = _norm_text(it.get("unit"))
    if unit:
        curve["unit"] = unit
    out["series"] = [curve]
    return out


# --- generic `component:` items (EVA-UI component catalog) -------------------
# A `components:` web_layout section hosts arbitrary EVA-UI components:
#   - components:
#       columns: 2
#       items:
#         - component: progress
#           props: {label: "GPU", bind: history.gpu_util, min: 0, max: 100,
#                   tone: amber, showValue: true}
#         - component: meter
#           span: 2
#           props: {bind: live.cpu_temp, low: 40, high: 80, label: "CPU TEMP",
#                   unit: "°C"}
# Each component has its own prop vocabulary (see web/registry/index.json,
# generated by tools/extract-reg.py); the per-slug validators below normalize
# `props`. Data binding (`bind`, `tone_if`) is resolved against the metrics
# feed inside the page (JS), so Python only validates structure here.

_GAUGE_TONES = ("mint", "amber", "red", "grey")   # EvaGaugeTone (progress/meter/…)
_GAUGE_SIZES = ("sm", "md", "lg")                 # EvaGaugeSize
_TONE_IF_OPS = (">", ">=", "<", "<=", "==", "!=")


def _norm_tone_if(val):
    """Normalize `tone_if: {path, op, value, tone?}`; None if malformed."""
    if not isinstance(val, dict):
        return None
    path = _norm_text(val.get("path"))
    op = _norm_text(val.get("op"))
    thr = val.get("value")
    if not path or op not in _TONE_IF_OPS or not is_number(thr):
        return None
    out = {"path": path, "op": op, "value": float(thr)}
    tone = _norm_text(val.get("tone"))
    if tone:
        out["tone"] = tone
    return out


def _norm_progress_props(p):
    """Validate EvaProgress props (subset); None if p is not a map."""
    if not isinstance(p, dict):
        return None
    out = {}
    label = _norm_text(p.get("label"))
    if label:
        out["label"] = label
    bind = _norm_text(p.get("bind"))
    if bind:
        out["bind"] = bind
    for k in ("min", "max", "value"):
        if is_number(p.get(k)):
            out[k] = float(p[k])
    for k in ("showValue", "indeterminate", "box"):
        if k in p:
            out[k] = bool(p[k])
    tone = _norm_text(p.get("tone"))
    if tone in _GAUGE_TONES:
        out["tone"] = tone
    size = _norm_text(p.get("size"))
    if size in _GAUGE_SIZES:
        out["size"] = size
    unit = _norm_text(p.get("unit"))  # KugisKiosk ext: "raw value + unit" readout
    if unit:
        out["unit"] = unit
    tif = _norm_tone_if(p.get("tone_if"))
    if tif:
        out["tone_if"] = tif
    return out


def _norm_meter_props(p):
    """Validate EvaMeter props (subset); None if p is not a map."""
    if not isinstance(p, dict):
        return None
    out = {}
    label = _norm_text(p.get("label"))
    if label:
        out["label"] = label
    bind = _norm_text(p.get("bind"))
    if bind:
        out["bind"] = bind
    for k in ("min", "max", "value", "low", "high", "optimum"):
        if is_number(p.get(k)):
            out[k] = float(p[k])
    for k in ("showValue", "box"):
        if k in p:
            out[k] = bool(p[k])
    tone = _norm_text(p.get("tone"))
    if tone in _GAUGE_TONES:
        out["tone"] = tone
    size = _norm_text(p.get("size"))
    if size in _GAUGE_SIZES:
        out["size"] = size
    unit = _norm_text(p.get("unit"))
    if unit:
        out["unit"] = unit
    seg = p.get("segments")
    if is_number(seg) and float(seg) > 0:
        out["segments"] = int(seg)
    tk = p.get("ticks")
    if isinstance(tk, bool):
        out["ticks"] = tk
    elif is_number(tk) and float(tk) >= 1:
        out["ticks"] = int(tk)
    marks = p.get("marks")
    if isinstance(marks, bool):
        out["marks"] = marks
    tif = _norm_tone_if(p.get("tone_if"))
    if tif:
        out["tone_if"] = tif
    return out


def _norm_level_bar_column(c):
    """One level-bars column: needs `bind` or `value`; None if unusable."""
    if not isinstance(c, dict):
        return None
    out = {}
    key = _norm_text(c.get("key"))
    if key:
        out["key"] = key
    label = _norm_text(c.get("label"))
    if label:
        out["label"] = label
    bind = _norm_text(c.get("bind"))
    if bind:
        out["bind"] = bind
    if is_number(c.get("value")):
        out["value"] = float(c["value"])
    if not out.get("bind") and "value" not in out:
        return None  # a column with no data source is dropped
    if is_number(c.get("max")):
        out["max"] = float(c["max"])
    tone = _norm_text(c.get("tone"))
    if tone in _GAUGE_TONES:
        out["tone"] = tone
    return out


def _norm_level_bars_props(p):
    """Validate EvaLevelBars props (subset); None if p is not a map.

    `columns` is the component's data and is required: a list of
    `{key?, label?, bind?|value, max?, tone?}`. `bind` per column follows the
    same rules as gauge `bind` (history arrays collapse to the newest sample,
    resolved in JS). KugisKiosk extension: per-column `bind` replaces the
    static `value` of the official prop.
    """
    if not isinstance(p, dict):
        return None
    raw_cols = p.get("columns")
    if not isinstance(raw_cols, list) or not raw_cols:
        return None
    cols = [c for c in (_norm_level_bar_column(c) for c in raw_cols[:12]) if c]
    if not cols:
        return None
    out = {"columns": cols}
    label = _norm_text(p.get("label"))
    if label:
        out["label"] = label
    tlabel = (_norm_text(p.get("thresholdLabel"))
              or _norm_text(p.get("threshold_label"))
              or _norm_text(p.get("thresholdlabel")))
    if tlabel:
        out["thresholdLabel"] = tlabel
    if is_number(p.get("max")):
        out["max"] = float(p["max"])
    if is_number(p.get("threshold")):
        out["threshold"] = float(p["threshold"])
    if is_number(p.get("segments")) and float(p["segments"]) >= 1:
        out["segments"] = int(p["segments"])
    for k in ("thresholdLine", "labels", "box"):
        if k in p:
            out[k] = bool(p[k])
    return out


# --- charts (area-chart / bar-chart / line-chart) -----------------------------

_CHART_TONES = ("amber", "red", "blue", "mint", "grey")   # AreaTone
_AREA_CURVES = ("natural", "linear", "step")               # AreaCurve


def _norm_chart_series(raw):
    """Normalize a chart `series:` list; each item needs a feed `path`.

    KugisKiosk extension over the official `AreaSeries {key, label, tone}`:
    `path` points at a history array (or scalar) in the metrics feed; JS
    shapes the rows. Items without a usable path are dropped.
    """
    if not isinstance(raw, list) or not raw:
        return None
    out = []
    for k, s in enumerate(raw[:8]):
        if not isinstance(s, dict):
            continue
        path = _norm_text(s.get("path"))
        if not path:
            continue
        item = {"path": path}
        key = _norm_text(s.get("key"))
        if key:
            item["key"] = key
        else:
            item["key"] = path.rsplit(".", 1)[-1] or f"s{k}"
        label = _norm_text(s.get("label"))
        if label:
            item["label"] = label
        tone = _norm_text(s.get("tone"))
        if tone in _CHART_TONES:
            item["tone"] = tone
        out.append(item)
    return out or None


def _norm_chart_base(p, out):
    """Shared chart props (title/description/series/points/height/axes/…).

    Returns None when the props are unusable — `series` is required for all
    three charts. `label` is accepted as an alias of the official `title`.
    """
    title = _norm_text(p.get("title")) or _norm_text(p.get("label"))
    if title:
        out["title"] = title
    title_jp = (_norm_text(p.get("titleJp"))
                or _norm_text(p.get("title_jp"))
                or _norm_text(p.get("titlejp")))
    if title_jp:
        out["titleJp"] = title_jp
    desc = _norm_text(p.get("description"))
    if desc:
        out["description"] = desc
    series = _norm_chart_series(p.get("series"))
    if series is None:
        return None
    out["series"] = series
    if is_number(p.get("points")) and float(p["points"]) >= 1:
        out["points"] = int(p["points"])
    if is_number(p.get("height")) and 40 <= float(p["height"]) <= 1200:
        out["height"] = int(p["height"])
    for k in ("axes", "legend"):
        if k in p:
            out[k] = bool(p[k])
    xl = p.get("xLabels")
    if isinstance(xl, list):
        labels = [_norm_text(v) for v in xl[:240]]
        labels = [v for v in labels if v]
        if labels:
            out["xLabels"] = labels
    return out


def _norm_area_chart_props(p):
    if not isinstance(p, dict):
        return None
    out = {}
    if _norm_chart_base(p, out) is None:
        return None
    curve = _norm_text(p.get("curve"))
    if curve in _AREA_CURVES:
        out["curve"] = curve
    for k in ("stacked", "expanded"):
        if k in p:
            out[k] = bool(p[k])
    return out


def _norm_bar_status_item(s):
    """Normalize one official `BarStatus {label, value?, tone?}` item.

    KugisKiosk extension: `bind` resolves the value from the feed instead of
    a static `value` (resolved in JS on every data tick).
    """
    if not isinstance(s, dict):
        return None
    label = _norm_text(s.get("label"))
    if not label:
        return None
    out = {"label": label}
    bind = _norm_text(s.get("bind"))
    v = s.get("value")
    if bind:
        out["bind"] = bind
    elif isinstance(v, str) and v.strip():
        out["value"] = v.strip()
    elif is_number(v):
        out["value"] = v
    else:
        return None
    tone = _norm_text(s.get("tone"))
    if tone in ("amber", "red", "mint"):
        out["tone"] = tone
    return out


def _norm_bar_chart_props(p):
    if not isinstance(p, dict):
        return None
    out = {}
    if _norm_chart_base(p, out) is None:
        return None
    hl = p.get("highlight")
    if isinstance(hl, list):
        idx = [int(v) for v in hl if is_number(v)]
        if idx:
            out["highlight"] = idx[:64]
    for k in ("warn", "alert"):
        if is_number(p.get(k)):
            out[k] = float(p[k])
    st = p.get("status")
    if isinstance(st, list):
        items = [s for s in (_norm_bar_status_item(x) for x in st[:8]) if s]
        if items:
            out["status"] = items
    tags = p.get("tags")
    if isinstance(tags, list):
        t = [_norm_text(v) for v in tags[:12]]
        t = [v for v in t if v]
        if t:
            out["tags"] = t
    # spike / spikeScale are accepted for schema completeness, but the kiosk
    # renders the calm resting scale; the slam animation is not reproduced.
    if "spike" in p:
        out["spike"] = bool(p["spike"])
    if is_number(p.get("spikeScale")):
        out["spikeScale"] = float(p["spikeScale"])
    return out


def _norm_line_chart_props(p):
    if not isinstance(p, dict):
        return None
    out = {}
    if _norm_chart_base(p, out) is None:
        return None
    if is_number(p.get("limit")):
        out["limit"] = float(p["limit"])
    al = p.get("alarm")
    if isinstance(al, list):
        a = [_norm_text(v) for v in al[:6]]
        a = [v for v in a if v]
        if a:
            out["alarm"] = a
    if is_number(p.get("ticks")) and float(p["ticks"]) >= 1:
        out["ticks"] = int(p["ticks"])
    if is_number(p.get("max")):
        out["max"] = float(p["max"])
    if "dots" in p:
        out["dots"] = bool(p["dots"])
    curve = _norm_text(p.get("curve"))
    if curve in _AREA_CURVES:
        out["curve"] = curve
    return out


_WF_TONES = ("signal", "offset", "carrier", "reference")
# colors: single-string tokens plus the multi-band tube lists
_WF_COLOR_TOKENS = ("background", "grid", "carrier", "rail", "scale")
_WF_COLOR_LISTS = {"signal": 3, "offset": 2, "reference": 2}


def _norm_waveform_readout(raw):
    """`true` | {label?, value?|bind?, unit?}; `bind` is a KugisKiosk
    extension (the value resolves from the feed on every tick)."""
    if raw is True:
        return True
    if not isinstance(raw, dict):
        return None
    out = {}
    label = _norm_text(raw.get("label"))
    if label:
        out["label"] = label
    if is_number(raw.get("value")):
        out["value"] = float(raw["value"])
    bind = _norm_text(raw.get("bind"))
    if bind:
        out["bind"] = bind
    unit = _norm_text(raw.get("unit"))
    if unit:
        out["unit"] = unit
    return out


def _norm_waveform_legend_item(raw):
    if not isinstance(raw, dict):
        return None
    label = _norm_text(raw.get("label"))
    if not label:
        return None
    out = {"label": label}
    tone = _norm_text(raw.get("tone"))
    if tone in _WF_TONES:
        out["tone"] = tone
    color = _norm_text(raw.get("color"))
    if color:
        out["color"] = color
    return out


def _norm_waveform_colors(raw):
    if not isinstance(raw, dict):
        return None
    out = {}
    for key in _WF_COLOR_TOKENS:
        v = _norm_text(raw.get(key))
        if v:
            out[key] = v
    for key, n in _WF_COLOR_LISTS.items():
        v = raw.get(key)
        if isinstance(v, str):
            t = _norm_text(v)
            if t:
                out[key] = [t] * n
        elif isinstance(v, list):
            items = [x for x in (_norm_text(q) for q in v[:n]) if x]
            if items:
                out[key] = (items * n)[:n]
    return out or None


def _norm_waveform_props(p):
    """EvaWaveform props. Nothing is required — an empty props dict yields
    the official defaults (bare plot). The wave itself takes no feed data;
    only the readout box can bind one (`readout.bind`)."""
    if not isinstance(p, dict):
        return None
    out = {}
    if is_number(p.get("phase")):
        out["phase"] = max(-50.0, min(50.0, float(p["phase"])))
    if is_number(p.get("tolerance")):
        out["tolerance"] = abs(float(p["tolerance"]))
    if "reference" in p:
        out["reference"] = bool(p["reference"])
    if is_number(p.get("amplitude")):
        out["amplitude"] = max(0.0, min(0.5, float(p["amplitude"])))
    if is_number(p.get("speed")):
        out["speed"] = max(0.0, float(p["speed"]))
    if is_number(p.get("cycles")) and float(p["cycles"]) > 0:
        out["cycles"] = float(p["cycles"])
    if "paused" in p:
        out["paused"] = bool(p["paused"])
    for key in ("axis", "grid", "rails", "header"):
        if key in p:
            out[key] = bool(p[key])
    tk = p.get("ticks")
    if isinstance(tk, dict):
        t = {}
        for key in ("min", "max"):
            if is_number(tk.get(key)):
                t[key] = float(tk[key])
        if is_number(tk.get("step")) and float(tk["step"]) > 0:
            t["step"] = float(tk["step"])
        fmt = _norm_text(tk.get("format"))
        if fmt:
            t["format"] = fmt
        if t:
            out["ticks"] = t
    for key in ("title", "subtitle"):
        v = _norm_text(p.get(key))
        if v:
            out[key] = v
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if "readout" in p:
        ro = _norm_waveform_readout(p["readout"])
        if ro is not None:
            out["readout"] = ro
    lg = p.get("legend")
    if lg is True:
        out["legend"] = True
    elif isinstance(lg, list):
        items = [x for x in (_norm_waveform_legend_item(v) for v in lg[:8]) if x]
        if items:
            out["legend"] = items
    if "colors" in p:
        c = _norm_waveform_colors(p["colors"])
        if c:
            out["colors"] = c
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_scope_props(p):
    """EvaScope props.

    The official scope draws sync-model channels (phase/offset/loss) against a
    reference; the sync model is not part of the registry, so the kiosk feeds
    the traces from `series[].path` (same extension as the charts) and drives
    the alarm plate with `limit` (latest sample at/above it → data-state="out").
    `series` is required. `caption`/`alarm`/`unit` accept `false` to hide the
    element (YAML cannot express the official null-vs-undefined distinction).
    """
    if not isinstance(p, dict):
        return None
    out = {}
    series = _norm_chart_series(p.get("series"))
    if series is None:
        return None
    out["series"] = series
    for key in ("caption", "alarm", "unit"):
        if key in p:
            if p[key] is False:
                out[key] = False
            else:
                v = _norm_text(p[key])
                if v:
                    out[key] = v
    for key in ("captionJp", "caption_jp", "captionjp"):
        v = _norm_text(p.get(key))
        if v:
            out["captionJp"] = v
            break
    for key in ("alarmJp", "alarm_jp", "alarmjp"):
        v = _norm_text(p.get(key))
        if v:
            out["alarmJp"] = v
            break
    for key in ("showReference", "show_reference", "showreference"):
        if key in p:
            out["showReference"] = bool(p[key])
            break
    for key in ("showGrid", "show_grid", "showgrid"):
        if key in p:
            out["showGrid"] = bool(p[key])
            break
    for key in ("showScale", "show_scale", "showscale"):
        if key in p:
            out["showScale"] = bool(p[key])
            break
    if is_number(p.get("limit")):
        out["limit"] = float(p["limit"])
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_phase_plot_props(p):
    """EvaPhasePlot props.

    The official phase plot fans one row per sync channel over a signed scale
    (the sync model is not part of the registry), so the kiosk feeds each row
    from `series[].path`: the newest sample is the signed offset in degrees,
    clamped to ±`range` (default 180). A row reads *out* when |offset| >=
    `threshold` (default 30) — the limit band edges; states reduce to
    lock/out (no drift without a phase model). `series` is required.
    `caption`/`unit` accept `false` to hide the element.
    """
    if not isinstance(p, dict):
        return None
    out = {}
    series = _norm_chart_series(p.get("series"))
    if series is None:
        return None
    out["series"] = series
    for key in ("caption", "unit"):
        if key in p:
            if p[key] is False:
                out[key] = False
            else:
                v = _norm_text(p[key])
                if v:
                    out[key] = v
    for key in ("captionJp", "caption_jp", "captionjp"):
        v = _norm_text(p.get(key))
        if v:
            out["captionJp"] = v
            break
    for key in ("showLabels", "show_labels", "showlabels"):
        if key in p:
            out["showLabels"] = bool(p[key])
            break
    for key in ("showScale", "show_scale", "showscale"):
        if key in p:
            out["showScale"] = bool(p[key])
            break
    for key in ("showLimit", "show_limit", "showlimit"):
        if key in p:
            out["showLimit"] = bool(p[key])
            break
    for key in ("range",):
        if is_number(p.get(key)) and float(p[key]) > 0:
            out[key] = float(p[key])
    if is_number(p.get("threshold")) and float(p["threshold"]) > 0:
        out["threshold"] = float(p["threshold"])
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_offset_strips_props(p):
    """EvaOffsetStrips props.

    The official offset strips draw one history strip per sync channel over
    the limit band (the sync model is not part of the registry), so the kiosk
    feeds each strip from `series[].path`: the newest sample is the current
    offset in degrees. A row reads *out* when the offset passes `threshold`
    (default 30); states reduce to lock/out (no drift without a phase model).
    `history` is the seconds window the strips represent (default 60, drives
    the time axis and the default unit text). `series` is required.
    `caption`/`unit` accept `false` to hide; `tags` overrides the per-state
    wording ({lock, drift, out} → {label, jp?}).
    """
    if not isinstance(p, dict):
        return None
    out = {}
    series = _norm_chart_series(p.get("series"))
    if series is None:
        return None
    out["series"] = series
    for key in ("caption", "unit"):
        if key in p:
            if p[key] is False:
                out[key] = False
            else:
                v = _norm_text(p[key])
                if v:
                    out[key] = v
    for key in ("captionJp", "caption_jp", "captionjp"):
        v = _norm_text(p.get(key))
        if v:
            out["captionJp"] = v
            break
    for key in ("showLabels", "show_labels", "showlabels"):
        if key in p:
            out["showLabels"] = bool(p[key])
            break
    for key in ("showValues", "show_values", "showvalues"):
        if key in p:
            out["showValues"] = bool(p[key])
            break
    for key in ("showTags", "show_tags", "showtags"):
        if key in p:
            out["showTags"] = bool(p[key])
            break
    for key in ("showTimeAxis", "show_time_axis", "showtimeaxis"):
        if key in p:
            out["showTimeAxis"] = bool(p[key])
            break
    tags = p.get("tags")
    if isinstance(tags, dict):
        norm = {}
        for st in ("lock", "drift", "out"):
            v = tags.get(st)
            if isinstance(v, dict):
                label = _norm_text(v.get("label"))
                if label:
                    e = {"label": label}
                    jp = _norm_text(v.get("jp"))
                    if jp:
                        e["jp"] = jp
                    norm[st] = e
        if norm:
            out["tags"] = norm
    if is_number(p.get("range")) and float(p["range"]) > 0:
        out["range"] = float(p["range"])
    if is_number(p.get("threshold")) and float(p["threshold"]) > 0:
        out["threshold"] = float(p["threshold"])
    if is_number(p.get("history")) and float(p["history"]) > 0:
        out["history"] = max(1, min(3600, int(float(p["history"]))))
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_countdown_props(p):
    """EvaCountdownDigits props.

    The registry ships the seven-segment digit renderer only — the full
    countdown chrome (beam/lamps/power-box) and its timer model are not part
    of the registry. Digits show M:SS.cc. Data comes from `bind` (feed path →
    number, decomposed to minutes/seconds/centiseconds), `value` (number), or
    explicit `mins`/`secs`/`centis` strings (the official props). `color`
    overrides the lit-segment color (`--cd-col`, default `#ff2218`). No prop
    is required (an empty component renders 00:00.00, as the official does).
    """
    if not isinstance(p, dict):
        return None
    out = {}
    bind = _norm_text(p.get("bind"))
    if bind:
        out["bind"] = bind
    if is_number(p.get("value")):
        out["value"] = float(p["value"])
    for key in ("mins", "secs", "centis"):
        v = _norm_text(p.get(key))
        if v:
            out[key] = v
    color = _norm_text(p.get("color"))
    if color:
        out["color"] = color
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_hex_field_props(p):
    """EvaHexField props.

    A.T. field: a hexagonal status surface in three modes (operation / breach /
    spread). `intensity` (0-100) drives how strong the field reads; `bind`
    (KugisKiosk extension) overrides it from the feed (clamped 0-100). Labels
    (eyebrow/title/subtitle/nameplate), tags, alarm, bands and frame are
    optional chrome. The interactive pointer/click effects are not reproduced
    (the kiosk is passive); the spread clock props are static. FIELD_SKIN comes
    from the registry dependency theme.tsx (eva-ui.json), all three themes.
    """
    if not isinstance(p, dict):
        return None
    out = {}
    mode = _norm_text(p.get("mode"))
    if mode in ("operation", "breach", "spread"):
        out["mode"] = mode
    if is_number(p.get("intensity")):
        out["intensity"] = max(0.0, min(100.0, float(p["intensity"])))
    bind = _norm_text(p.get("bind"))
    if bind:
        out["bind"] = bind
    if "label" in p:                      # false removes all overlays
        out["label"] = bool(p["label"])
    for key in ("eyebrow", "title", "subtitle", "nameplate"):
        v = _norm_text(p.get(key))
        if v:
            out[key] = v
    bands = p.get("bands")                # true | false | "top" | "bottom"
    if isinstance(bands, bool):
        out["bands"] = bands
    elif _norm_text(bands) in ("top", "bottom"):
        out["bands"] = _norm_text(bands)
    if "frame" in p:
        out["frame"] = bool(p["frame"])
    tags = p.get("tags")                  # list of {code, label}
    if isinstance(tags, list):
        norm = []
        for t in tags[:12]:
            if not isinstance(t, dict):
                continue
            code = _norm_text(t.get("code"))
            label = _norm_text(t.get("label"))
            if not code or not label:
                continue
            norm.append({"code": code, "label": label})
        if norm:
            out["tags"] = norm
    alarm = p.get("alarm")                # {line?, word}
    if isinstance(alarm, dict):
        word = _norm_text(alarm.get("word"))
        if word:
            a = {"word": word}
            line = _norm_text(alarm.get("line"))
            if line:
                a["line"] = line
            out["alarm"] = a
    if is_number(p.get("spreadDuration")):
        out["spreadDuration"] = max(0.1, min(600.0, float(p["spreadDuration"])))
    curve = _norm_text(p.get("spreadCurve"))
    if curve in ("linear", "exponential", "logistic", "ease-out"):
        out["spreadCurve"] = curve
    if "spreadLoop" in p:
        out["spreadLoop"] = bool(p["spreadLoop"])
    if is_number(p.get("spreadProgress")):
        out["spreadProgress"] = max(0.0, min(1.0, float(p["spreadProgress"])))
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    if is_number(p.get("height")):
        out["height"] = max(40.0, min(1200.0, float(p["height"])))
    return out


def _norm_connectors_props(p):
    """Validate EvaConnectors props (the nerve-connector wall).

    The wall is a static status surface: `level` (or an explicit `value` list
    of connector ids) selects which connectors are seated. The sweep replay,
    autoplay and click-to-toggle are not reproduced (the kiosk is passive);
    only the seated/severed geometry and the wiring chrome are drawn.
    """
    if not isinstance(p, dict):
        return None
    out = {}
    level = _norm_text(p.get("level"))
    if level in ("standby", "contact", "critical", "berserk"):
        out["level"] = level
    value = p.get("value")  # explicit list of seated connector ids
    if isinstance(value, list):
        ids = []
        for v in value:
            t = _norm_text(v)
            if t and t not in ids:
                ids.append(t)
        if ids:
            out["value"] = ids[:200]
    variant = _norm_text(p.get("variant"))
    if variant in ("slab", "coupling"):
        out["variant"] = variant
    # chrome toggles (camelCase official, snake_case accepted)
    for key, alt in (("traces", "traces"), ("borderLine", "border_line"), ("absoluteLines", "absolute_lines")):
        if key in p:
            out[key] = bool(p[key])
        elif alt in p:
            out[key] = bool(p[alt])
    labels = _norm_text(p.get("labels"))
    if labels in ("all", "codes", "none"):
        out["labels"] = labels
    aria = _norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label")) or _norm_text(p.get("arialabel"))
    if aria:
        out["ariaLabel"] = aria
    return out


def _norm_stat_tile_props(p):
    """Validate EvaStatTile props; None if p is not a map.

    `label`/`labelJp`/`unit`/`caption` are text, `value` a static number or
    string, `tone` an EvaStatTone. `bind` (feed → value), `tone_if` and
    `fallback` (shown when a bound value is null) are KugisKiosk extensions
    resolved inside the page.
    """
    if not isinstance(p, dict):
        return None
    out = {}
    label = _norm_text(p.get("label"))
    if label:
        out["label"] = label
    label_jp = (_norm_text(p.get("labelJp")) or _norm_text(p.get("label_jp"))
                or _norm_text(p.get("labeljp")))
    if label_jp:
        out["labelJp"] = label_jp
    v = p.get("value")
    if is_number(v):
        out["value"] = float(v)
    elif isinstance(v, str) and v.strip():
        out["value"] = v.strip()
    fb = p.get("fallback")
    if is_number(fb):
        out["fallback"] = float(fb)
    elif isinstance(fb, str) and fb.strip():
        out["fallback"] = fb.strip()
    unit = _norm_text(p.get("unit"))
    if unit:
        out["unit"] = unit
    if "caption" in p and isinstance(p["caption"], str):
        out["caption"] = p["caption"].strip()
    tone = _norm_text(p.get("tone"))
    if tone in _WEB_TONES:
        out["tone"] = tone
    bind = _norm_text(p.get("bind"))
    if bind:
        out["bind"] = bind
    tif = _norm_tone_if(p.get("tone_if"))
    if tif:
        out["tone_if"] = tif
    aria = (_norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label"))
            or _norm_text(p.get("arialabel")))
    if aria:
        out["ariaLabel"] = aria
    return out


def _norm_status_plate_props(p):
    """Validate EvaStatusPlate props; None if p is not a map.

    `tone` is an EvaStatusTone, `label` text (null hides it, absent uses the
    default word for the tone), `labelJp` accent text, `live` toggles
    role="status"/aria-live. `tone_if` is a KugisKiosk extension.
    """
    if not isinstance(p, dict):
        return None
    out = {}
    tone = _norm_text(p.get("tone"))
    if tone in _STATUS_TONES:
        out["tone"] = tone
    if "label" in p:
        lab = p["label"]
        if lab is None:
            out["label"] = None
        elif isinstance(lab, str):
            out["label"] = lab.strip()
        elif is_number(lab):
            out["label"] = lab
    label_jp = (_norm_text(p.get("labelJp")) or _norm_text(p.get("label_jp"))
                or _norm_text(p.get("labeljp")))
    if label_jp:
        out["labelJp"] = label_jp
    if "live" in p:
        out["live"] = bool(p["live"])
    tif = _norm_tone_if(p.get("tone_if"))
    if tif:
        out["tone_if"] = tif
    aria = (_norm_text(p.get("ariaLabel")) or _norm_text(p.get("aria_label"))
            or _norm_text(p.get("arialabel")))
    if aria:
        out["ariaLabel"] = aria
    return out


_COMPONENT_VALIDATORS = {
    "progress": _norm_progress_props,
    "meter": _norm_meter_props,
    "level-bars": _norm_level_bars_props,
    "area-chart": _norm_area_chart_props,
    "bar-chart": _norm_bar_chart_props,
    "line-chart": _norm_line_chart_props,
    "waveform": _norm_waveform_props,
    "scope": _norm_scope_props,
    "phase-plot": _norm_phase_plot_props,
    "offset-strips": _norm_offset_strips_props,
    "countdown": _norm_countdown_props,
    "hex-field": _norm_hex_field_props,
    "connectors": _norm_connectors_props,
    "stat-tile": _norm_stat_tile_props,
    "status-plate": _norm_status_plate_props,
    # Phase 1/2 add: badge, card, table, alert, … (one validator per slug; see
    # registry index).
}


def _norm_component_item(it):
    """Normalize one `{component, props, span}` item; None if unusable."""
    if not isinstance(it, dict):
        return None
    slug = _norm_text(it.get("component"))
    validator = _COMPONENT_VALIDATORS.get(slug)
    if not slug or validator is None:
        return None
    props_raw = it.get("props")
    if props_raw is None:
        props_raw = {}
    props = validator(props_raw)
    if props is None:
        return None
    out = {"component": slug, "props": props}
    span = it.get("span")
    if isinstance(span, int) and not isinstance(span, bool):
        out["span"] = max(1, min(12, span))
    return out


def normalize_web_layout(raw):
    """Validate/normalize the `web_layout:` list into section dicts.

    Returns a list where each entry is one of:
      {"readouts"|"graphs": {"columns": int, "items": [...]}}
      {"checks": {"columns": int}}
      {"alerts": bool}
    Unusable entries are dropped. An empty result means "use the default".
    """
    if not isinstance(raw, list):
        return []
    out = []
    for entry in raw:
        if isinstance(entry, str):  # shorthand: `- checks` -> {"checks": None}
            entry = {entry: None}
        if not isinstance(entry, dict) or len(entry) != 1:
            continue
        (key, val), = entry.items()
        if key in ("readouts", "graphs"):
            if not isinstance(val, dict):
                val = {}
            cols = _clamp_cols(val.get("columns"), 3 if key == "readouts" else 2)
            items = []
            raw_items = val.get("items")
            if isinstance(raw_items, list):
                norm = _norm_readout_item if key == "readouts" else _norm_graph_item
                for it in raw_items:
                    n = norm(it)
                    if n is not None:
                        items.append(n)
            out.append({key: {"columns": cols, "items": items}})
        elif key == "checks":
            if val is None:
                cols = 3
            elif isinstance(val, dict):
                cols = _clamp_cols(val.get("columns"), 3)
            else:
                cols = _clamp_cols(val, 3)
            out.append({"checks": {"columns": cols}})
        elif key == "alerts":
            out.append({"alerts": True if val is None else bool(val)})
        elif key == "components":
            if not isinstance(val, dict):
                val = {}
            cols = _clamp_cols(val.get("columns"), 2)
            items = []
            raw_items = val.get("items")
            if isinstance(raw_items, list):
                for it in raw_items:
                    n = _norm_component_item(it)
                    if n is not None:
                        items.append(n)
            out.append({"components": {"columns": cols, "items": items}})
    return out


def default_web_layout(cfg):
    """Fallback layout reproducing the original fixed dashboard (readouts 3 /
    checks 3 / graphs 2 / alerts) used when `web_layout:` is not configured."""
    readouts = cfg.get("web_readouts") or DEFAULT_WEB_READOUTS
    graphs = cfg.get("web_graphs") or DEFAULT_WEB_GRAPHS
    r_items = [n for n in (_norm_readout_item(r) for r in readouts) if n is not None]
    g_items = [n for n in (_norm_graph_item(g) for g in graphs) if n is not None]
    return [
        {"readouts": {"columns": 3, "items": r_items}},
        {"checks": {"columns": 3}},
        {"graphs": {"columns": 2, "items": g_items}},
        {"alerts": True},
    ]


def compile_layout(layout) -> list[dict]:
    """Turn the YAML `layout:` list into the internal line entries.

    Entry shapes consumed by _on_draw:
      {"cols": n, ...}                — switch column grouping
      {"graph": [spec, ...], ...}     — one or more charts side by side
      {"text", "bordered", "metric"}  — text row; metric is None (plain) or a
                                        list of (kind, seg) template parts
      {"text": "", ...}               — blank spacer row
    """
    lines: list[dict] = []
    if not isinstance(layout, list):
        layout = []
    for item in layout:
        if isinstance(item, str):
            tpl = _parse_template(item)
            lines.append(
                {
                    "text": "" if tpl is not None else item,
                    "bordered": False,
                    "metric": tpl,
                    "graph": None,
                }
            )
            continue
        if not isinstance(item, dict):
            continue
        if "cols" in item:
            v = item["cols"]
            if isinstance(v, bool):
                ncols = 1
            else:
                try:
                    ncols = max(1, min(12, int(v)))
                except (TypeError, ValueError):
                    ncols = 1
            lines.append(
                {"text": "", "bordered": False, "metric": None, "graph": None, "cols": ncols}
            )
            continue
        if "blank" in item:
            v = item["blank"]
            if isinstance(v, bool):
                n = 0
            else:
                try:
                    n = min(100, max(0, int(v)))
                except (TypeError, ValueError):
                    n = 0
            for _ in range(n):
                lines.append(
                    {"text": "", "bordered": False, "metric": None, "graph": None}
                )
            continue
        if "graph-dual" in item or "graph" in item:
            raw = item.get("graph-dual", item.get("graph"))
            specs = []
            if isinstance(raw, list):
                for d in raw:
                    spec = _graph_spec_from_dict(d)
                    if spec is not None:
                        specs.append(spec)
            else:
                spec = _graph_spec_from_dict(raw)
                if spec is not None:
                    specs.append(spec)
            if specs:
                lines.append(
                    {"text": "", "bordered": False, "metric": None, "graph": specs}
                )
            continue
        if "panel" in item:
            raw = item.get("panel")
            name = "" if raw is None else _row_to_text(raw)
            tpl = _parse_template(name)
            lines.append(
                {
                    "text": "" if tpl is not None else name,
                    "bordered": True,
                    "metric": tpl,
                    "graph": None,
                }
            )
        if "rows" in item:
            rows = item.get("rows")
            if not isinstance(rows, list):
                rows = [rows] if rows is not None else []
            for row in rows:
                text = _row_to_text(row)
                tpl = _parse_template(text)
                lines.append(
                    {
                        "text": "" if tpl is not None else text,
                        "bordered": False,
                        "metric": tpl,
                        "graph": None,
                    }
                )
            continue
    if not lines:
        lines.append(
            {"text": "(empty layout — add layout: blocks to ~/.kugikiosk.yaml)",
             "bordered": False, "metric": None, "graph": None}
        )
    return lines


def file_mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return -1.0


def ensure_files() -> None:
    """Create ~/.kugikiosk.yaml with defaults if missing."""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(DEFAULT_CONFIG_TEXT, encoding="utf-8")
        print(f"KugisKiosk: created default config {CONFIG_PATH}", file=sys.stderr)


def load_config() -> dict:
    ensure_files()
    cfg = dict(DEFAULT_CONFIG)
    data: dict = {}
    try:
        loaded = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        raise ConfigError(f"YAML parse: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ConfigError("config root is not a mapping")
    data = loaded
    cfg.update({k: v for k, v in data.items() if v is not None})

    orient = str(cfg.get("orientation", "portrait")).strip().lower().replace("_", "-")
    if orient not in ORIENT:
        orient = "portrait"
    cfg["orientation"] = orient

    anchor = str(cfg.get("anchor", "center")).strip().lower().replace("_", "-")
    if anchor not in ANCHORS:
        anchor = "center"
    cfg["anchor"] = anchor

    # Strata metrics feed
    cfg["metrics_url"] = str(cfg.get("metrics_url") or "").strip()
    for key, minv in (
        ("metrics_interval_seconds", 1.0),
        ("metrics_timeout_seconds", 0.5),
    ):
        try:
            cfg[key] = max(minv, float(cfg[key]))
        except Exception:
            cfg[key] = float(DEFAULT_CONFIG[key])

    # HTTP checks: {name: url}; drop entries without a usable URL
    checks = cfg.get("checks")
    norm_checks: dict[str, str] = {}
    if isinstance(checks, dict):
        for name, url in checks.items():
            u = str(url or "").strip()
            if name and u:
                norm_checks[str(name)] = u
    cfg["checks"] = norm_checks
    for key, minv in (
        ("checks_interval_seconds", 1.0),
        ("checks_timeout_seconds", 0.5),
    ):
        try:
            cfg[key] = max(minv, float(cfg[key]))
        except Exception:
            cfg[key] = float(DEFAULT_CONFIG[key])

    # Layout is kept raw; compile_layout validates its shape at draw time
    layout = cfg.get("layout")
    cfg["layout"] = layout if isinstance(layout, list) else []

    for key, cast in (
        ("font_size", int),
        ("border_radius", int),
        ("padding", int),
        ("edge_padding", int),
        ("gap", int),
        ("column_gap", int),
    ):
        try:
            cfg[key] = cast(cfg[key])
        except Exception:
            cfg[key] = DEFAULT_CONFIG[key]
    cfg["padding"] = max(0, int(cfg["padding"]))
    cfg["edge_padding"] = max(0, int(cfg["edge_padding"]))
    cfg["column_gap"] = max(0, int(cfg["column_gap"]))

    # EVA-UI WebView mode
    mode = str(cfg.get("ui_mode", "native")).strip().lower()
    cfg["ui_mode"] = mode if mode in ("native", "web") else "native"
    theme = str(cfg.get("web_theme", "original")).strip().lower()
    cfg["web_theme"] = theme if theme in WEB_THEMES else "original"
    for key in ("web_readouts", "web_graphs"):
        val = cfg.get(key)
        cfg[key] = val if isinstance(val, list) else []
    cfg["web_layout"] = normalize_web_layout(cfg.get("web_layout"))
    return cfg


def rounded_rect(cr, x, y, w, h, radius: float) -> None:
    r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def clip_to_width(cr, text: str, max_w: float) -> str:
    """Truncate text (with an ellipsis) so it fits max_w pixels."""
    if max_w <= 0:
        return ""
    if cr.text_extents(text)[2] <= max_w:
        return text
    # Binary search the longest prefix that fits, then add '…'.
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if cr.text_extents(text[:mid] + "…")[2] <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


class KugisKiosk(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id="eco.nura.KugisKiosk",
            # NON_UNIQUE: a second launch must not remote-activate the first
            # instance (two windows / duplicate threads inside one process).
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        try:
            self.cfg = load_config()
        except ConfigError as exc:
            print(
                f"KugisKiosk: bad config, using defaults: {exc}",
                file=sys.stderr,
            )
            self.cfg = dict(DEFAULT_CONFIG)
        self.lines = compile_layout(self.cfg["layout"])
        self.area = None
        self.webview = None
        self._mode = "web" if (WEBKIT_AVAILABLE and self.cfg["ui_mode"] == "web") else "native"
        self._switch_btn = None
        self._config_mtime = file_mtime(CONFIG_PATH)
        self._watch_id = 0
        # Strata metrics cache (updated by background thread)
        self.metrics_data: dict | None = None
        self.metrics_error: str | None = None
        self._metrics_thread: threading.Thread | None = None
        self._metrics_stop = threading.Event()
        self._metrics_poke = threading.Event()
        # HTTP checks cache: {name: "200"} etc.; "000" = no response
        self.check_results: dict[str, str] = {}
        self.check_error_state: dict[str, str] = {}
        # Ribbon mode (graph spec `step`): locally accumulated history per
        # (path, step) key, merged from the feed's sliding window with dedup.
        # _metrics_rev bumps on every successful fetch; merges run lazily at
        # draw time, at most once per revision, all on the main thread.
        self._graph_bufs: dict[tuple, deque] = {}
        self._graph_buf_rev: dict[tuple, int] = {}
        self._graph_buf_cap: dict[tuple, int] = {}
        self._metrics_rev = 0
        self._checks_thread: threading.Thread | None = None
        self._checks_stop = threading.Event()
        self._checks_poke = threading.Event()

    def do_activate(self):
        win = Gtk.ApplicationWindow(application=self, title="KugisKiosk")
        win.set_decorated(False)
        win.set_default_size(720, 1280)
        self.win = win

        # Root overlay: the Cairo area and the WebView stack on top of each
        # other; only one is visible at a time (see _apply_mode).
        overlay = Gtk.Overlay()
        self.overlay = overlay

        area = Gtk.DrawingArea()
        area.set_draw_func(self._on_draw)
        area.set_hexpand(True)
        area.set_vexpand(True)
        self.area = area
        overlay.set_child(area)

        if WEBKIT_AVAILABLE:
            self._build_webview()
            # Add the webview as an overlay sibling of the Cairo area; only
            # one is visible at a time (see _apply_mode).
            if self.webview is not None and self.overlay is not None:
                self.overlay.add_overlay(self.webview)

        key = Gtk.EventControllerKey()

        def on_key(_c, keyval, *_a):
            if keyval in (Gdk.KEY_Escape, Gdk.KEY_q, Gdk.KEY_Q):
                self.quit()
                return True
            if keyval in (Gdk.KEY_r, Gdk.KEY_R, Gdk.KEY_F5):
                self._reload_config()
                self._metrics_poke.set()
                self._checks_poke.set()
                return True
            if keyval in (Gdk.KEY_w, Gdk.KEY_W):
                self._toggle_mode()
                return True
            return False

        key.connect("key-pressed", on_key)
        win.add_controller(key)

        # Bottom-right switch button (native <-> EVA-UI WebView).
        if WEBKIT_AVAILABLE:
            btn = Gtk.Button(label="EVA-UI" if self._mode == "native" else "NATIVE")
            btn.add_css_class("kk-switch")
            btn.connect("clicked", lambda _b: self._toggle_mode())
            self._switch_btn = btn
            self._apply_button_align()
            overlay.add_overlay(btn)
            self._install_css()

        win.set_child(overlay)
        win.present()
        win.fullscreen()

        self._apply_mode()

        # Poll the config file; data sources run on their own intervals.
        self._watch_id = GLib.timeout_add(1000, self._on_watch)
        self._start_metrics_thread()
        self._start_checks_thread()
        print(
            f"KugisKiosk: config={CONFIG_PATH} "
            f"orient={self.cfg['orientation']} "
            f"layout={len(self.lines)} entries "
            f"metrics={self.cfg['metrics_url'] or '(off)'} "
            f"metrics_interval={self.cfg['metrics_interval_seconds']}s "
            f"checks={len(self.cfg['checks'])} "
            f"checks_interval={self.cfg['checks_interval_seconds']}s "
            f"mode={self._mode} webkit={'on' if WEBKIT_AVAILABLE else 'off'}",
            file=sys.stderr,
        )

    def _on_watch(self):
        ensure_files()
        cfg_m = file_mtime(CONFIG_PATH)
        if cfg_m != self._config_mtime:
            self._config_mtime = cfg_m
            print("KugisKiosk: config changed — reloading", file=sys.stderr)
            self._reload_config()
        return True

    # --- EVA-UI WebView mode -------------------------------------------------

    def _install_css(self):
        """Style the switch button (kiosk-wide CSS provider)."""
        # Dark, amber-accented button so it reads on both the native (dark
        # blue) and EVA-UI (near-black) themes. GTK4 themes paint buttons with
        # gradients/shadows, so we clear those explicitly.
        css = b"""
        .kk-switch {
            margin: 18px;
            padding: 10px 24px;
            min-width: 130px;
            min-height: 34px;
            font-family: 'Barlow Condensed', 'Share Tech Mono', monospace;
            font-weight: 700;
            font-size: 21px;
            letter-spacing: 0.10em;
            background-image: none;
            background-color: rgba(8, 6, 9, 0.88);
            color: #f08724;
            border: 2px solid #f08724;
            border-radius: 6px;
            box-shadow: none;
            text-shadow: none;
            outline: none;
        }
        .kk-switch:hover {
            background-color: rgba(240, 135, 36, 0.18);
        }
        .kk-switch:active {
            background-color: rgba(240, 135, 36, 0.32);
        }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        # GTK4: use a numeric priority (600 = application, above theme).
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, 600
        )

    def _build_webview(self):
        """Create the WebKitWebView and its JS bridge (once)."""
        if self.webview is not None:
            return
        ucm = _WebKit.UserContentManager()
        ucm.register_script_message_handler("kugi")
        ucm.connect("script-message-received::kugi", self._on_js_message)
        self.webview = _WebKit.WebView(user_content_manager=ucm)
        # Fill the whole overlay area.
        self.webview.set_hexpand(True)
        self.webview.set_vexpand(True)
        self.webview.set_halign(Gtk.Align.FILL)
        self.webview.set_valign(Gtk.Align.FILL)
        settings = self.webview.get_settings()
        try:
            settings.set_property("enable-javascript", True)
            settings.set_property("enable-webaudio", True)
            # A kiosk has no user gesture; allow audio cues without one.
            settings.set_property("media-playback-requires-user-gesture", False)
            settings.set_property("enable-developer-extras", True)
            # The page is loaded from file://; let it pull its sibling css/js.
            for prop in ("allow-file-access-from-file-urls",
                         "allow-universal-access-from-file-urls"):
                try:
                    settings.set_property(prop, True)
                except Exception:
                    pass
        except Exception as exc:
            print(f"KugisKiosk: webkit settings: {exc}", file=sys.stderr)
        index = WEB_DIR / "index.html"
        if index.exists():
            # Pass the orientation as a URL fragment so the page can rotate
            # before its first paint (see the head script in index.html).
            orient = str(self.cfg.get("orientation", "portrait")).strip().lower()
            self.webview.load_uri(f"{index.as_uri()}#{orient}")
        else:
            print(
                f"KugisKiosk: web page missing ({index}), web mode unavailable",
                file=sys.stderr,
            )
        # Redraw graphs when the page resizes (canvas needs re-rasterising).
        self.webview.connect("load-changed", self._on_webview_load)
        self.webview.connect("load-failed", self._on_webview_load_failed)

    def _on_webview_load_failed(self, _view, event, failing_uri, error):
        print(
            f"KugisKiosk: webview load FAILED ({failing_uri}): {error.message}",
            file=sys.stderr,
        )
        return False  # let the default handler run too

    def _on_webview_load(self, _view, event):
        if event == _WebKit.LoadEvent.FINISHED:
            self._push_web_state()

    def _on_js_message(self, _ucm, message):
        try:
            value = message.get_js_value()
            text = value.to_string()
            data = json.loads(text)
        except Exception:
            return
        if isinstance(data, dict) and data.get("type") == "ready":
            print("KugisKiosk: webview JS ready", file=sys.stderr)
            self._push_web_state()

    def _web_payload(self):
        """Build the JSON payload the web page consumes."""
        cfg = self.cfg
        web_layout = cfg.get("web_layout") or default_web_layout(cfg)
        return {
            "metrics": self.metrics_data,
            "checks": self.check_results,
            "check_urls": cfg.get("checks") or {},
            "meta": {
                "metrics_url": cfg.get("metrics_url") or "",
                "metrics_error": self.metrics_error,
            },
            "web_layout": web_layout,
            "theme": cfg.get("web_theme", "original"),
            "orient": cfg.get("orientation", "portrait"),
        }

    def _push_web_state(self):
        """Send the current data + config to the web page (web mode only)."""
        if self._mode != "web" or self.webview is None:
            return
        payload = json.dumps(self._web_payload(), ensure_ascii=False)
        try:
            # JSON is a valid JS expression, so inject it directly.
            self.webview.evaluate_javascript(
                f"window.__kugiUpdate({payload})", -1, None, None, None, None, None
            )
        except Exception as exc:
            print(f"KugisKiosk: web push failed: {exc}", file=sys.stderr)

    def _apply_mode(self):
        """Show the native Cairo area or the WebView; update the button label."""
        if self.area is None:
            return
        show_web = self._mode == "web" and self.webview is not None
        self.area.set_visible(not show_web)
        if self.webview is not None:
            self.webview.set_visible(show_web)
        if show_web:
            self._push_web_state()
        if self._switch_btn is not None:
            self._switch_btn.set_label("NATIVE" if show_web else "EVA-UI")
        print(f"KugisKiosk: mode={'web (EVA-UI)' if show_web else 'native'}", file=sys.stderr)

    def _toggle_mode(self):
        if not WEBKIT_AVAILABLE or self.webview is None:
            return
        self._mode = "native" if self._mode == "web" else "web"
        self._apply_mode()

    def _apply_button_align(self):
        """Keep the switch button in the logical bottom-right corner for the
        current orientation (the physical corner rotates with the content)."""
        if self._switch_btn is None:
            return
        halign, valign = BUTTON_ALIGN.get(
            str(self.cfg.get("orientation", "portrait")).strip().lower(),
            (Gtk.Align.END, Gtk.Align.END),
        )
        self._switch_btn.set_halign(halign)
        self._switch_btn.set_valign(valign)
        # The button is already allocated once the window is up; changing its
        # alignment alone does not re-position an Overlay child, so force a
        # relayout (this is why a config hot-reload moves the button).
        self._switch_btn.queue_resize()

    def do_shutdown(self):
        # Graceful stop: wake both worker threads so they exit promptly.
        self._metrics_stop.set()
        self._checks_stop.set()
        for t in (self._metrics_thread, self._checks_thread):
            if t is not None and t.is_alive():
                t.join(timeout=3)
        super().do_shutdown()

    def _reload_config(self) -> None:
        try:
            cfg = load_config()
        except ConfigError as exc:
            # Keep the last good config instead of wiping the layout.
            print(
                f"KugisKiosk: config error, keeping previous: {exc}",
                file=sys.stderr,
            )
            return
        self.cfg = cfg
        self._config_mtime = file_mtime(CONFIG_PATH)
        self.lines = compile_layout(self.cfg["layout"])
        # Follow the config's ui_mode when it changes (unless the user just
        # flipped the button this session — config wins on reload).
        if WEBKIT_AVAILABLE:
            self._mode = "web" if cfg.get("ui_mode") == "web" else "native"
        if self.area:
            self.area.queue_draw()
        self._apply_button_align()
        self._apply_mode()
        self._push_web_state()

    # --- Strata metrics ---------------------------------------------------

    def _start_metrics_thread(self):
        self._metrics_stop = threading.Event()
        self._metrics_poke = threading.Event()
        self._metrics_thread = threading.Thread(
            target=self._metrics_loop, name="strata-metrics", daemon=True
        )
        self._metrics_thread.start()

    def _metrics_loop(self):
        announced_url = None
        while not self._metrics_stop.is_set():
            cfg = self.cfg
            url = str(cfg.get("metrics_url") or "").strip()
            try:
                timeout = max(0.5, float(cfg.get("metrics_timeout_seconds", 4)))
            except Exception:
                timeout = 4.0
            try:
                interval = max(1.0, float(cfg.get("metrics_interval_seconds", 10)))
            except Exception:
                interval = 10.0

            if not url:
                self._set_metrics_error("metrics_url is empty")
            else:
                # Hard deadline on top of the per-socket timeout: a slow-drip
                # server can hold urlopen far longer than `timeout` alone.
                deadline = time.monotonic() + timeout + 2.0
                pool = ThreadPoolExecutor(max_workers=1)
                try:
                    fut = pool.submit(fetch_metrics_json, url, timeout)
                    remaining = max(0.1, deadline - time.monotonic())
                    try:
                        data, err = fut.result(timeout=remaining)
                    except FuturesTimeoutError:
                        data, err = None, "fetch timeout (slow response)"
                    except Exception as exc:
                        data, err = None, f"{type(exc).__name__}: {exc}"
                finally:
                    pool.shutdown(wait=False)
                if data is not None:
                    self.metrics_data = data
                    self._metrics_rev += 1
                    self._set_metrics_error(None)
                    if announced_url != url:
                        announced_url = url
                        print(
                            f"KugisKiosk: metrics loaded from {url} "
                            f"({len(data)} top-level keys)",
                            file=sys.stderr,
                        )
                else:
                    self._set_metrics_error(err or "unknown error")

            # Refresh the UI (text values + graphs) right after each fetch.
            GLib.idle_add(self._request_draw)

            # Sleep for the interval, waking early on stop/poke.
            deadline = time.monotonic() + interval
            while time.monotonic() < deadline:
                if self._metrics_stop.is_set():
                    return
                if self._metrics_poke.is_set():
                    self._metrics_poke.clear()
                    break
                self._metrics_stop.wait(0.25)

    def _set_metrics_error(self, msg):
        if msg != self.metrics_error:
            print(
                f"KugisKiosk: metrics: {'recovered' if msg is None else msg}",
                file=sys.stderr,
            )
        self.metrics_error = msg

    # --- HTTP checks ------------------------------------------------------

    def _start_checks_thread(self):
        self._checks_stop = threading.Event()
        self._checks_poke = threading.Event()
        self._checks_thread = threading.Thread(
            target=self._checks_loop, name="http-checks", daemon=True
        )
        self._checks_thread.start()

    def _checks_loop(self):
        announced_sig = None
        while not self._checks_stop.is_set():
            cfg = self.cfg
            checks = dict(cfg.get("checks") or {})
            try:
                timeout = max(0.5, float(cfg.get("checks_timeout_seconds", 4)))
            except Exception:
                timeout = 4.0
            try:
                interval = max(1.0, float(cfg.get("checks_interval_seconds", 10)))
            except Exception:
                interval = 10.0

            if checks:
                # Hard deadline on top of the per-socket timeout; one hung
                # check must not stall the whole round (and the UI redraw).
                deadline = time.monotonic() + timeout + 2.0
                results: dict[str, str] = {}
                pool = ThreadPoolExecutor(max_workers=min(8, len(checks)))
                try:
                    futs = {
                        name: pool.submit(fetch_http_code, url, timeout)
                        for name, url in checks.items()
                    }
                    for name, fut in futs.items():
                        remaining = max(0.1, deadline - time.monotonic())
                        try:
                            code, err = fut.result(timeout=remaining)
                        except FuturesTimeoutError:
                            code, err = "000", "check timeout (slow response)"
                        except Exception as exc:
                            code, err = "000", f"{type(exc).__name__}: {exc}"
                        results[name] = code
                        if err:
                            # Surface failures (e.g. missing CA certs) once per
                            # transition into the error state, not every round.
                            if self.check_error_state.get(name) != err:
                                self.check_error_state[name] = err
                                print(
                                    f"KugisKiosk: check {name}: {err}",
                                    file=sys.stderr,
                                )
                        else:
                            self.check_error_state.pop(name, None)
                finally:
                    pool.shutdown(wait=False)
                self.check_results = results
                sig = tuple(sorted(checks.items()))
                if sig != announced_sig:
                    announced_sig = sig
                    print(
                        f"KugisKiosk: {len(checks)} HTTP check(s) active",
                        file=sys.stderr,
                    )
            else:
                # Empty checks: drop stale codes so {check:x} shows 000/no-check
                self.check_results = {}

            GLib.idle_add(self._request_draw)

            deadline = time.monotonic() + interval
            while time.monotonic() < deadline:
                if self._checks_stop.is_set():
                    return
                if self._checks_poke.is_set():
                    self._checks_poke.clear()
                    break
                self._checks_stop.wait(0.25)

    def _request_draw(self) -> bool:
        if self.area:
            self.area.queue_draw()
        if self._mode == "web":
            self._push_web_state()
        return False

    def _resolve_metric(self, path: str, include_name: bool = True) -> str:
        """Dotted path (lists addressed by index) into the metrics JSON."""
        data = self.metrics_data
        if not isinstance(data, dict):
            err = self.metrics_error
            diag = f"(no data: {err})" if err else "(no data)"
            return f"{path}: {diag}" if include_name else diag
        found, cur = _walk_path(data, path)
        if not found:
            return f"{path}: (missing)" if include_name else "(missing)"
        val = format_metric_value(cur)
        return f"{path}: {val}" if include_name else val

    def _resolve_check(self, name: str) -> str:
        """Last HTTP response code for a named check.

        '000' = the check exists but had no response; '(no check:x)' = the
        name is missing from the `checks:` config (typo guard).
        """
        if name not in (self.cfg.get("checks") or {}):
            return f"(no check:{name})"
        return str(self.check_results.get(name) or "000")

    def _resolve_segment(self, kind: str, seg: str) -> str:
        if kind == "metric":
            return self._resolve_metric(seg, include_name=False)
        if kind == "check":
            return self._resolve_check(seg)
        return seg

    # --- Strata graphs ------------------------------------------------------

    def _graph_series(self, spec: dict):
        """Return (values, error). values: list (may contain None/non-numbers);
        error: diagnostic string when the series can't be drawn."""
        data = self.metrics_data
        if not isinstance(data, dict):
            err = self.metrics_error
            return None, f"(no data: {err})" if err else "(no data)"
        found, val = _walk_path(data, spec["path"])
        if not found:
            return None, "(missing)"
        if not isinstance(val, list):
            return None, "(not a list)"
        if not any(is_number(v) for v in val):
            return None, "(no numeric data)"
        return val, None

    def _merge_graph_buffer(self, key: tuple, feed: list, capacity: int) -> None:
        """Merge the feed's sliding window into the ribbon buffer for `key`.

        The feed keeps only the latest ~60 samples and slides its window
        left; our buffer accumulates history across fetches. Overlap dedup:
        find the largest k where the buffer tail equals the feed head
        (buf[-k:] == feed[:k]) and append only feed[k:]. On a constant
        signal k is ambiguous — taking the largest k is conservative and
        never duplicates. No overlap at all (e.g. the feed restarted with a
        fresh window) → append everything; those samples are genuinely new.
        The buffer is trimmed from the head to the largest capacity seen so
        far (resizes don't throw history away; the draw slices the tail).
        """
        buf = self._graph_bufs[key]
        prev_cap = self._graph_buf_cap.get(key, 0)
        cap = max(1, capacity, prev_cap)
        self._graph_buf_cap[key] = cap
        feed = list(feed)
        if not buf:
            buf.extend(feed[-cap:])
            return
        bl = list(buf)
        max_k = min(len(buf), len(feed))
        k = 0
        for cand in range(max_k, 0, -1):
            if bl[-cand:] == feed[:cand]:
                k = cand
                break
        buf.extend(feed[k:])
        # deque has no slice deletion — pop from the head instead.
        while len(buf) > cap:
            buf.popleft()

    def _ribbon_values(self, spec: dict, w: float):
        """Ribbon-mode series: locally accumulated history, right-aligned.

        Returns (values, error) where values is the buffer tail (at most
        floor(w / step) samples). Merges the feed into the buffer at most
        once per metrics revision; while the feed is down the last ribbon is
        kept (continuity across a feed restart).
        """
        step = spec["step"]
        capacity = max(1, int(w / step)) if step else 1
        values, err = self._graph_series(spec)
        if err is not None:
            # Feed missing/failed: keep showing the accumulated ribbon.
            buf = self._graph_bufs.get((spec["path"], step))
            if buf:
                tail = list(buf)[-capacity:]
                if any(is_number(v) for v in tail):
                    return tail, None
            return values, err
        key = (spec["path"], step)
        if self._graph_buf_rev.get(key) != self._metrics_rev:
            self._graph_bufs.setdefault(key, deque())
            self._merge_graph_buffer(key, values, capacity)
            self._graph_buf_rev[key] = self._metrics_rev
        buf = self._graph_bufs.get(key)
        if not buf:
            return None, "(no data yet)"
        tail = list(buf)[-capacity:]
        if not any(is_number(v) for v in tail):
            return None, "(no numeric data)"
        return tail, None

    def _draw_graph(self, cr, spec: dict, x: float, y: float, w: float, h: float,
                    fg, bd, font_size: int) -> None:
        """Line chart for one graph spec inside box (x, y, w, h).

        With `step` set (ribbon mode) samples sit at a fixed pixel pitch
        anchored at the right edge; without it the whole series is stretched
        across the width (downsampled past 600 points for weak GPUs).
        """
        step = spec.get("step")
        if step:
            values, err = self._ribbon_values(spec, w)
        else:
            values, err = self._graph_series(spec)
        unit = spec.get("unit") or ""
        # Downsample very long series: drawing 100k+ segments per frame would
        # stall the Adreno 306. Keep the stride simple and the last point.
        # Ribbon mode is already bounded by capacity — no downsampling there.
        if not step and values is not None and len(values) > 600:
            stride = math.ceil(len(values) / 600)
            sampled = values[::stride]
            if (len(values) - 1) % stride:
                sampled.append(values[-1])
            values = sampled

        # Label line on top of the plot.
        if err is not None:
            label = f"{spec['path']}: {err}"
        else:
            last = None
            for v in reversed(values):
                if is_number(v):
                    last = v
                    break
            label = f"{spec['path']}: {format_metric_value(last)}"
            if unit:
                label += f" {unit}"
        cr.set_source_rgba(*fg)
        cr.move_to(x, y + font_size * 0.8)
        cr.show_text(label)

        py = y + int(font_size * 1.5)
        ph = max(8.0, y + h - py)

        # Plot frame + subtle grid.
        cr.save()
        cr.rectangle(x, py, w, ph)
        cr.set_source_rgba(*bd[:3], 0.4)
        cr.set_line_width(1.5)
        cr.stroke()
        for frac in (0.25, 0.5, 0.75):
            gy = py + ph * frac
            cr.move_to(x, gy)
            cr.line_to(x + w, gy)
            cr.set_source_rgba(*fg[:3], 0.12)
            cr.set_line_width(1.0)
            cr.stroke()
        cr.restore()

        if err is not None or not values:
            return

        lo = spec["min"]
        hi = spec["max"]
        if lo is not None and hi is not None and lo > hi:
            lo, hi = hi, lo  # swapped bounds: use them the other way round
        nums = [v for v in values if is_number(v)]
        if lo is None:
            lo = float(min(nums)) if nums else 0.0
        if hi is None:
            hi = float(max(nums)) if nums else 1.0
        if hi <= lo:
            hi = lo + 1.0
        span = hi - lo

        n = len(values)

        if step:
            # Right-aligned fixed pitch: newest sample at the right edge.
            def px(i: int) -> float:
                return x + w - (n - 1 - i) * step
        else:
            def px(i: int) -> float:
                return x + (w * i / (n - 1)) if n > 1 else x + w / 2.0

        def pyv(v) -> float:
            clamped = min(max(float(v), lo), hi)
            return py + ph - ph * (clamped - lo) / span

        import cairo
        cr.set_source_rgba(*bd)
        cr.set_line_width(max(2.0, font_size / 10.0))
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        started = False
        for i, v in enumerate(values):
            if not is_number(v):
                # null / non-numeric: break the polyline
                if started:
                    cr.stroke()
                    started = False
                continue
            if not started:
                cr.new_path()
                cr.move_to(px(i), pyv(v))
                started = True
            else:
                cr.line_to(px(i), pyv(v))
        if started:
            cr.stroke()

    def _content_size(self, alloc_w: int, alloc_h: int) -> tuple[int, int]:
        deg = ORIENT[self.cfg["orientation"]]
        if deg in (90, 270):
            return alloc_h, alloc_w
        return alloc_w, alloc_h

    def _on_draw(self, _area, cr, width: int, height: int):
        import cairo

        cfg = self.cfg
        bg = parse_color(str(cfg["background"]))
        fg = parse_color(str(cfg["foreground"]))
        bd = parse_color(str(cfg["border_color"]))
        font_size = max(8, int(cfg["font_size"]))
        pad = max(0, int(cfg["padding"]))
        edge = max(0, int(cfg["edge_padding"]))
        gap = max(0, int(cfg["gap"]))
        radius = max(0, int(cfg["border_radius"]))
        deg = ORIENT[cfg["orientation"]]
        anchor = cfg.get("anchor", "center")

        cr.set_source_rgba(*bg)
        cr.paint()

        cr.save()
        if deg == 0:
            cr.translate(0, 0)
        elif deg == 180:
            cr.translate(width, height)
            cr.rotate(math.pi)
        elif deg == 90:
            cr.translate(width, 0)
            cr.rotate(math.pi / 2)
        elif deg == 270:
            cr.translate(0, height)
            cr.rotate(-math.pi / 2)

        cw, ch = self._content_size(width, height)
        area_x = edge
        area_y = edge
        area_w = max(0, cw - 2 * edge)
        area_h = max(0, ch - 2 * edge)

        cr.select_font_face(
            "DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL
        )
        cr.set_font_size(font_size)

        entries: list[dict] = []
        cols = 1
        row_blocks: list[dict] = []
        cur_block: dict | None = None
        col_sep = max(0, int(cfg["column_gap"]))

        def flush_row():
            nonlocal cur_block
            blocks = list(row_blocks)
            row_blocks.clear()
            cur_block = None
            if not blocks:
                return
            hs, ws = [], []
            for blk in blocks:
                stack = [blk["header"]] + blk["content"]
                hs.append(sum(en["h"] for en in stack) + gap * (len(stack) - 1))
                bw = max(en["box_w"] for en in stack)
                blk["w"] = bw
                ws.append(bw)
            entries.append(
                {
                    "kind": "row",
                    "blocks": blocks,
                    "h": max(hs),
                    "w": sum(ws) + col_sep * (len(blocks) - 1),
                }
            )

        for line in self.lines:
            if line.get("cols") is not None:
                flush_row()
                cols = int(line["cols"])
                continue
            if line.get("graph"):
                flush_row()
                specs = line["graph"]
                gh = max(graph_height_px(s, font_size) for s in specs)
                entries.append({"kind": "graph", "specs": specs, "h": gh})
                continue
            metric = line["metric"]
            if metric is None:
                text = line["text"]
            elif isinstance(metric, list):
                # Template row: substitute {metric:}/{check:} tokens, keep text.
                text = "".join(
                    self._resolve_segment(kind, seg) for kind, seg in metric
                )
            else:
                text = str(metric)
            bordered = line["bordered"]
            if area_w > 0:
                text = clip_to_width(cr, text, area_w)
            xb, yb, tw, th, _dx, _dy = cr.text_extents(text if text else " ")
            box_w = tw + (2 * pad if bordered else 0)
            box_h = th + (2 * pad if bordered else 0)
            ent = {
                "kind": "text",
                "text": text,
                "bordered": bordered,
                "xb": xb,
                "yb": yb,
                "tw": tw,
                "th": th,
                "box_w": box_w,
                "box_h": box_h,
                "h": box_h,
            }
            if cols > 1:
                if not text and not bordered:
                    continue  # spacer lines vanish while in columns
                if bordered:
                    if len(row_blocks) >= cols:
                        flush_row()
                    cur_block = {"header": ent, "content": []}
                    row_blocks.append(cur_block)
                elif cur_block is not None:
                    cur_block["content"].append(ent)
                else:
                    entries.append(ent)
                continue
            entries.append(ent)
        flush_row()

        total_h = sum(e["h"] for e in entries) + (
            gap * (len(entries) - 1) if entries else 0
        )

        if anchor.startswith("top"):
            y = area_y
        elif anchor.startswith("bottom"):
            y = area_y + max(0, area_h - total_h)
        else:
            y = area_y + max(0, (area_h - total_h) / 2)

        for e in entries:
            if e["kind"] == "graph":
                box_w = area_w
            elif e["kind"] == "row":
                box_w = e["w"]
            else:
                box_w = e["box_w"]
            if anchor.endswith("left"):
                x = area_x
            elif anchor.endswith("right"):
                x = area_x + max(0, area_w - box_w)
            else:
                x = area_x + max(0, (area_w - box_w) / 2)
            if e["kind"] == "graph":
                specs = e["specs"]
                n = len(specs)
                sep = 8 if n > 1 else 0
                each_w = max(10.0, (box_w - sep * (n - 1)) / n)
                for i, spec in enumerate(specs):
                    self._draw_graph(
                        cr,
                        spec,
                        x + i * (each_w + sep),
                        y,
                        each_w,
                        e["h"],
                        fg,
                        bd,
                        font_size,
                    )
            elif e["kind"] == "row":
                bx = x
                for blk in e["blocks"]:
                    by = y
                    self._draw_text_entry(
                        cr, bx, by, blk["header"], fg, bd, radius, pad, font_size
                    )
                    by += blk["header"]["h"] + gap
                    for en in blk["content"]:
                        self._draw_text_entry(
                            cr, bx, by, en, fg, bd, radius, pad, font_size
                        )
                        by += en["h"] + gap
                    bx += blk["w"] + col_sep
            else:
                self._draw_text_entry(
                    cr, x, y, e, fg, bd, radius, pad, font_size
                )
            y += e["h"] + gap

        cr.restore()

    def _draw_text_entry(self, cr, x, y, e, fg, bd, radius, pad, font_size):
        """Draw one text entry (plain line or rounded bordered box) at (x, y)."""
        if e["bordered"]:
            rounded_rect(cr, x, y, e["box_w"], e["box_h"], radius)
            cr.set_source_rgba(*bd)
            cr.set_line_width(max(2.0, font_size / 14.0))
            cr.stroke()
            tx = x + pad - e["xb"]
            ty = y + pad - e["yb"]
        else:
            tx = x - e["xb"]
            ty = y - e["yb"]
        cr.set_source_rgba(*fg)
        cr.move_to(tx, ty)
        cr.show_text(e["text"])


def main(argv):
    os.environ.setdefault("GDK_BACKEND", "wayland")
    os.environ.setdefault("GSK_RENDERER", "gl")
    ensure_files()
    app = KugisKiosk()
    return app.run(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv) or 0)
