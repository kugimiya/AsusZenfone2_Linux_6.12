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

        area = Gtk.DrawingArea()
        area.set_draw_func(self._on_draw)
        area.set_hexpand(True)
        area.set_vexpand(True)
        self.area = area
        win.set_child(area)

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
            return False

        key.connect("key-pressed", on_key)
        win.add_controller(key)

        win.present()
        win.fullscreen()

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
            f"checks_interval={self.cfg['checks_interval_seconds']}s",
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
        if self.area:
            self.area.queue_draw()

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
