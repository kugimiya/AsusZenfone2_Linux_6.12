# KugisKiosk

Fullscreen Cage kiosk for ASUS Zenfone 2 Laser (`z00e`).

Everything lives in one file — `~/.kugikiosk.yaml`: the layout and both live
data sources (Strata metrics feed + named HTTP status checks). There is no
shell script anymore; the app itself fetches all data in background threads.

## Config (`~/.kugikiosk.yaml`)

### Appearance / behavior keys

```yaml
orientation: portrait   # portrait | portrait-flipped | landscape | landscape-flipped
anchor: center          # center | top-left | top-right | bottom-left | bottom-right
font_size: 28
background: "#0f172a"
foreground: "#f8fafc"
border_color: "#38bdf8"
border_radius: 12
padding: 16             # текст внутри рамки panel (отступ от бордера)
edge_padding: 16        # inset from screen edges
gap: 12
column_gap: 12          # зазор между колонками (cols)
metrics_url: "http://192.168.1.241:8080/metrics"   # Strata JSON feed (пусто = off)
metrics_interval_seconds: 10   # how often to re-fetch metrics (min 1)
metrics_timeout_seconds: 4     # per-request timeout (min 0.5)
checks: {}                        # {name: url} HTTP-проверки
checks_interval_seconds: 10       # период опроса checks (min 1)
checks_timeout_seconds: 4         # таймаут одного запроса (min 0.5)
layout: [...]                     # см. ниже
ui_mode: native                   # native | web  (какой UI стартовать)
web_theme: original               # original | modern | mono  (тема EVA-UI)
web_readouts: []                  # плитки метрик для web-режима (пусто = дефолт)
web_graphs: []                    # графики для web-режима (пусто = дефолт)
```

The app watches `~/.kugikiosk.yaml`; edit it and the UI updates (recompile
layout, restyle). A missing file is created with defaults. Keys `R` / `F5`
reload, `Esc` / `Q` quit, `W` переключает native ↔ EVA-UI.

## EVA-UI WebView mode

KugisKiosk can render its dashboard two ways and switch between them live:

- **native** — the original Cairo-drawn layout (always available).
- **web** — an [EVA-UI](https://www.ff.bio/ui/evangelion)-styled page rendered
  by an embedded WebKitGTK (GTK4 API). Requires the `webkit2gtk-6.0` package;
  without it the web mode is unavailable and the switch button is hidden.

A **SWITCH** button (also key `W`) toggles between the native layout and the
EVA-UI page. The button label shows the mode you would switch *to*
(`EVA-UI` while native, `NATIVE` while web).

`orientation` rotates **both** modes: the native Cairo layout and the EVA-UI
page (the page rotates its root to match, dimensions swap for landscape).
The SWITCH button marks the content's bottom-right corner, so it follows the
rotation too — its physical corner is BR / TL / BL / TR for
portrait / portrait-flipped / landscape / landscape-flipped. Changing
`orientation` in the config hot-reloads and moves the button accordingly.

The web page (`web/index.html` + `web/css/*`, extracted from the EVA-UI
shadcn registry, MIT) shows:

- a header plate (NOMINAL / ALERT / STANDBY / FEED DOWN),
- stat tiles for the metrics you list in `web_readouts`,
- one card per HTTP check with its response code and a status plate,
- canvas line charts for the series in `web_graphs`,
- emergency alert banners for failing checks / a dead feed.

Data is pushed from the app into the page on every metrics/check fetch via
`WebKitWebView.evaluate_javascript` — the page never fetches anything itself.

```yaml
ui_mode: web            # start in EVA-UI mode
web_theme: original     # original | modern | mono
web_readouts:           # stat tiles (label shown; value from `path`)
  - {path: live.state, label: STATE}
  - {path: live.phase, label: PHASE}
  - {path: live.elapsed_s, label: ELAPSED, unit: s}
web_graphs:             # line charts
  - {path: history.gpu_util, label: GPU UTIL, min: 0, max: 100, unit: "%"}
  - {path: history.cpu, label: CPU, min: 0, max: 100, unit: "%"}
```

### Web layout (`web_layout`)

By default the page shows a fixed dashboard: readouts (3 col) → checks
(3 col) → graphs (2 col) → alerts. `web_layout` lets you control the
**order, column counts and contents** of those sections from YAML. Each list
entry is one section:

```yaml
web_layout:
  - readouts:                    # row of stat tiles
      columns: 3
      items:
        - {path: live.state, label: STATE}
        - {path: live.phase, label: PHASE, tone: warn}
        - {path: live.elapsed_s, label: ELAPSED, unit: s}
  - graphs:                      # line charts
      columns: 2
      items:
        - {path: history.gpu_util, label: GPU UTIL, min: 0, max: 100, unit: "%"}
        # two curves on ONE chart (shared y-axis):
        - label: GPU / CPU
          min: 0
          max: 100
          series:
            - {path: history.gpu_util, label: GPU, unit: "%"}
            - {path: history.cpu, label: CPU, color: "#5ee39b", unit: "%"}
  - checks:                      # HTTP check cards (built from the `checks:` map)
      columns: 3
  - alerts: true                 # show / hide the alert banner
```

- The **order** of list entries is the on-screen section order (graphs first,
  readouts last, whatever you like).
- `columns` (1–12) sets that section's grid width; omitted → the default
  (readouts 3, graphs 2, checks 3, components 2).
- `readouts` / `graphs` items take the same keys as `web_readouts` /
  `web_graphs` (`path`, `label`, `unit`, `min`, `max`, plus `tone` / `caption`
  for readouts).
- A `graphs` item is either **single-source** (`path: …` → one curve) or
  **multi-source** (`series: [{path, label, color, unit}, …]` → several curves
  drawn on one chart over a shared y-axis). On a multi-source item `min`/`max`
  set the shared axis bounds (omit → autoscale across all curves); each curve
  takes `path`, `label`, `unit` and an optional `color` — a CSS color or a
  `var(--eu-…)` theme variable, defaulting to a cycled palette (amber → mint →
  red → ink). Multi-source charts get a colour-keyed legend (label + latest
  value) in the card header. Best for metrics on the same scale (GPU% + CPU%);
  for different scales keep them as separate single-source charts.
- `checks` cards are generated from the `checks:` map automatically; `columns`
  only sets the grid width.
- `alerts: false` (or leaving the section out) hides the alert banner.
- `components` renders EVA-UI widgets (gauges now, charts/tiles in later
  phases) from a catalog — see the **EVA-UI components** section below.
- With `web_layout` empty or absent the page falls back to the default
  dashboard built from `web_readouts` / `web_graphs`, so those keys keep
  working on their own.

> Note: web charts autoscale (the series is stretched to the width). The
> native `step:` ribbon mode is Cairo-only and does not apply to the web.

### EVA-UI components (`components`)

The `components` section renders generic EVA-UI widgets from a catalog. Each
item is `{component, props, span}`:

```yaml
web_layout:
  - graphs: { … }
  - components:
      columns: 2                # grid columns (1–12, default 2)
      items:
        # linear gauge, amber fill, bound to the newest GPU sample
        - {component: progress, props: {label: GPU LOAD, bind: history.gpu_util, min: 0, max: 100, tone: amber, showValue: true}}
        # same path, but the tone flips to red only above 90
        - {component: progress, props: {label: GPU ALERT, bind: history.gpu_util, min: 0, max: 100, showValue: true, size: sm, tone_if: {path: history.gpu_util, op: ">", value: 90, tone: red}}}
        # segmented meter: mint inside 30..80, amber outside
        - {component: meter, props: {label: CPU LOAD, bind: history.cpu, min: 0, max: 100, low: 30, high: 80, segments: 10, showValue: true}}
        # multi-column level bars: columns below the threshold light up red
        - {component: level-bars, props: {label: SYSTEM LEVELS, threshold: 30, thresholdLabel: MIN 30%, segments: 10, columns: [{label: GPU, bind: history.gpu_util}, {label: CPU, bind: history.cpu, max: 100}]}}
        # stacked area chart: two history series share one Y axis
        - {component: area-chart, props: {title: LOAD, series: [{path: history.gpu_util, label: GPU, tone: amber}, {path: history.cpu, label: CPU, tone: blue}], stacked: true, axes: true, height: 130}}
        # bar chart: last 12 tok/s samples, warn/alert bands, live status readout
        - {component: bar-chart, props: {title: TOK/S, series: [{path: history.tok_s, label: TOK/S}], points: 12, highlight: [11], warn: 30, alert: 38, height: 130, status: [{label: NOW, bind: hardware.tok_s}]}}
        # line chart with a red limit line and an alarm box
        - {component: line-chart, props: {title: GPU TRACE, titleJp: スコープ, series: [{path: history.gpu_util, label: GPU}], limit: 90, alarm: [OVERLOAD], height: 130, legend: true}}
        # sync scope: feed traces over the static reference, alarm plate over the limit
        - {component: scope, props: {series: [{path: history.gpu_util}, {path: hardware.tok_s}], limit: 50, caption: GPU TRACE, alarm: OVER LIMIT, height: 200}}
        # phase convergence: one fan row per channel over a signed ±range scale
        - {component: phase-plot, props: {series: [{path: history.cpu}, {path: history.tok_s}], threshold: 30, range: 180, caption: CHANNEL FAN, height: 220}}
        # offset history: one strip per channel over the limit band, stepped state tags
        - {component: offset-strips, props: {series: [{path: history.cpu, label: CPU}, {path: history.tok_s, label: TOK}], threshold: 30, history: 60, caption: OFFSET HISTORY, height: 220}}
        # seven-segment countdown digits (M:SS.cc), lit red
        - {component: countdown, props: {bind: live.elapsed_s, height: 140}}
        # A.T. field: hexagonal status surface, intensity driven by the feed
        - {component: hex-field, props: {mode: operation, bind: hardware.gpu_util, nameplate: "Z00E // A.T. FIELD", title: OPERATION, tags: [{code: TOK, label: "tok/s"}], alarm: {word: STABLE}, height: 420}}
        # nerve-connector wall: a static seated/severed status surface
        - {component: connectors, props: {level: critical}}
        # stat tile: label + big value + unit, tone driven by the feed
        - {component: stat-tile, props: {label: GPU UTIL, labelJp: ユーティリティ, bind: hardware.gpu_util, unit: "%", tone_if: {path: hardware.gpu_util, op: ">", value: 90, tone: alert}}}
        # status plate: compact badge — default word per tone, or an explicit label
        - {component: status-plate, props: {tone: ok, labelJp: 同期}}
```

| Item key | Meaning |
| --- | --- |
| `component` | catalog slug; unknown slugs are dropped |
| `props` | component props — validated; invalid values are dropped |
| `span` | optional 1–12 column span for this item (default 1) |

**Data binding** is resolved inside the page on every data tick — the app only
validates the structure, it never evaluates `bind`/`tone_if`:

- `bind: <dotted.path>` — take the value from the metrics feed. A **history
  array** (`history.gpu_util` — the same path a graph series uses) collapses to
  its **last finite sample** (the newest value); a plain scalar passes through;
  numeric strings are coerced. Use a static `value:` for a fixed number.
- `unit: <s>` — KugisKiosk extension: show the raw value plus the unit
  (`64 °C`). Without `unit` the readout is a percentage of `min`..`max` (`78%`).
- `tone_if: {path, op, value, tone}` — override `tone` when `op`
  (`>` `>=` `<` `<=` `==` `!=`) holds against `path`; wins over a static
  `tone` when it fires.

#### Catalog

Ships so far: `progress` + `meter` (Phase 0), `level-bars`, the chart family
`area-chart` / `bar-chart` / `line-chart`, `waveform`, `scope`, `phase-plot`,
`offset-strips`, `countdown`, `hex-field`, `connectors`, `stat-tile` and
`status-plate` (Phase 1). The input and overlay groups are out of scope — the
kiosk is passive (informational components only).

**`progress`** — a linear gauge (`EvaProgress`):

| Prop | Values |
| --- | --- |
| `value` \| `bind` | number \| feed path |
| `min`, `max` | number (default 0..100) |
| `label` | text |
| `showValue` | bool |
| `tone` | `mint` \| `amber` \| `red` \| `grey` (default `mint`) |
| `size` | `sm` \| `md` \| `lg` |
| `indeterminate`, `box` | bool |
| `unit`, `tone_if` | see above |

**`meter`** — a ranged / segmented gauge (`EvaMeter`):

| Prop | Values |
| --- | --- |
| `value` \| `bind` | number \| feed path |
| `min`, `max` | number (default 0..100) |
| `low`, `high`, `optimum` | number (band markers / optimum point) |
| `label` | text |
| `showValue`, `box` | bool |
| `segments` | int > 0 — discrete cells (omit → continuous fill) |
| `ticks` | `true` \| int ≥ 1 |
| `marks` | bool — show `low`/`high` markers (default: on when `low`/`high` set) |
| `tone` | `mint` \| `amber` \| `red` \| `grey` (overrides the auto tone) |
| `size` | `sm` \| `md` \| `lg` |
| `unit`, `tone_if` | see above |

A meter's tone follows its **level** (the HTML `<meter>` region algorithm):
inside the `low`..`high` band → *optimum* (`mint`), outside → *suboptimal*
(`amber`). Placing `optimum` outside the band unlocks the *critical* (`red`)
zone. An explicit `tone` always wins; with no `low`/`high` set everything reads
`mint`.

**`level-bars`** — several segmented columns fed from the feed (`EvaLevelBars`):

| Prop | Values |
| --- | --- |
| `columns` | **required** list; each column `{key?, label?, bind? \| value, max?, tone?}` — a column needs `bind` or `value`, sourceless columns are dropped |
| `label` | text — panel name (head + accessible name) |
| `thresholdLabel` | text — red caption beside the label (`threshold_label`/`thresholdlabel` also accepted) |
| `threshold` | number — threshold line; columns below it light up **red** |
| `max` | number (default 100); a per-column `max` overrides it |
| `segments` | int ≥ 1 (default 8) — cells per column |
| `thresholdLine`, `labels`, `box` | bool (default true / true / false) |

Per-column `bind` is a KugisKiosk extension (the official `EvaLevelBars` takes
static values only): the same rules as progress/meter — a `history.*` array
collapses to its newest sample. Column `tone`: `amber`/`grey` tint that column,
`red` forces the bad (red) look, omitted → mint, or red when below `threshold`.

**Charts** — `area-chart`, `bar-chart`, `line-chart` (`EvaAreaChart` /
`EvaBarChart` / `EvaLineChart`, ported from the registry TSX to vanilla JS).
All three take a KugisKiosk `series:` list instead of the official static
`data:` arrays — each series names a feed path and the page builds the official
datum rows on every tick:

| Series key | Meaning |
| --- | --- |
| `path` | **required** — dotted feed path; a `history.*` array feeds the chart sample by sample, a scalar becomes a single point |
| `key` | optional datum key (default: last path segment) |
| `label` | legend / tooltip text (default: derived from `key`) |
| `tone` | per-component tone name (see each chart below); omitted → the component's default palette order |

Shared chart props: `title`, `titleJp` (`title_jp`/`titlejp` also accepted),
`description`, `legend` (bool), `height` (40–1200 px, default 110–130 per
component), `series` (1–8 entries). The kiosk is passive: the official
hover cursor, tooltip and range buttons are **not** reproduced — only the
static geometry and passive states.

**`area-chart`** — stacked/filled area chart:

| Prop | Values |
| --- | --- |
| `series` | see above; `tone`: `amber` \| `red` \| `blue` \| `mint` \| `grey` (default order amber→red→blue→mint→grey) |
| `curve` | `natural` \| `linear` \| `step` (default `natural`) |
| `stacked` | bool — stack series on one baseline (default false → overlay) |
| `axes` | bool — draw the grid/axes card frame (default false) |
| `expanded` | bool — percent-tick mode (official `expanded` rendering) |

**`bar-chart`** — shadcn-style bars over the original energy plate:

| Prop | Values |
| --- | --- |
| `series` | see above; `tone`: `mint` \| `blue` \| `amber` \| `red` (default order) |
| `points` | int — show only the last N history samples (default: all) |
| `highlight` | list of column indexes to capsule-mark (≤ 64) |
| `warn`, `alert` | number — bars at/above `warn` turn amber, at/above `alert` red |
| `status` | list (≤ 8) of `{label, value? \| bind?, tone?}` side readouts; `bind` re-resolves from the feed each tick; `tone`: `amber` \| `red` \| `mint` |
| `tags` | list (≤ 12) of caption tags |
| `spike`, `spikeScale` | accepted for spec completeness; the slam animation is **not** reproduced (static resting scale) |

**`line-chart`** — scope-style trace with a limit line:

| Prop | Values |
| --- | --- |
| `series` | see above; `tone`: `amber` \| `mint` \| `blue` \| `red` (default order) |
| `curve` | `natural` \| `step` \| `linear` (default `natural`) |
| `limit` | number — dashed red limit line |
| `alarm` | list (≤ 6) of captions; a red alarm box appears while any sample ≥ `limit` |
| `ticks` | int ≥ 1 — Y ticks (default 6) |
| `max` | number — force the Y maximum (default: auto `niceMax`) |
| `dots` | bool — point dots on samples |

**`waveform`** — an animated dual-phase tube ribbon (`EvaWaveform`, canvas +
one shared rAF loop; the first non-SVG component of Phase 1):

| Prop | Values |
| --- | --- |
| `phase` | number ±50 (default 12) — drifts the offset tube; beyond `tolerance` the ribbon goes into the alert look (`data-alert`) |
| `tolerance` | number (default 22); the absolute value is used |
| `reference` | bool — reference mode: swaps the signal/offset tubes for the reference pair |
| `amplitude` | 0..0.5 (default 0.36) — ribbon height fraction |
| `speed` | number ≥ 0 (default 1) — animation speed; `0` freezes the ribbon |
| `cycles` | number > 0 (default 1.25) — sine cycles across the width |
| `paused` | bool — freeze without removing the instance |
| `axis`, `grid`, `rails`, `header` | bool (all default true) |
| `ticks` | `{min=-5, max=5, step=1, format?}` — bottom scale; `format` is a `{v}` template |
| `title`, `subtitle` | text — card header (with `readout`/`legend` the card gets the chrome frame) |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `readout` | `true` \| `{label?, value? \| bind?, unit?}` — `bind` re-resolves from the feed each tick (KugisKiosk extension); default value is the signed phase |
| `legend` | `true` \| list (≤ 8) of `{label, tone?, color?}`; `tone`: `signal` \| `offset` \| `carrier` \| `reference`; `color` wins |
| `colors` | `{background, grid, carrier, rail, scale, signal[3], offset[2], reference[2]}` — overrides the CSS tokens (`--wf-*`) |
| `height` | 40–1200 px (default: fill) |

The official theme skin module (`theme.ts`) is not part of the registry, so the
fallback palettes are reconstructed from the component CSS tokens (plan rev.5):
original = amber ribbon on near-black, modern/mono variants follow the theme
palettes. `colors` prop values are folded into the CSS variables before paint.
Animation respects `prefers-reduced-motion` and stops for detached cards.

**`scope`** — an EVA sync-block part (`EvaScope`): feed traces drawn over the
static 4-cycle reference sine, with the official grid, phase scale and alarm
plate (SVG, `viewBox 480×266`):

| Prop | Values |
| --- | --- |
| `series` | **required** list (1–8) of `{path, key?, label?, tone?}` — same series model as the charts; each trace is normalized to [-1, 1] against its own min/max (shape comparison, not absolute values), `null` samples hold the previous value |
| `limit` | number — a trace whose newest sample ≥ `limit` turns red (`data-state="out"`) and raises the alarm plate |
| `caption`, `captionJp` | text (defaults `REFERENCE SCOPE` / `基準波形`); `false` hides |
| `unit` | text (default `REF PHASE °`); `false` hides |
| `alarm`, `alarmJp` | text (defaults `OUT OF PHASE` / `位相逸脱`); `false` hides |
| `showReference`, `showGrid`, `showScale` | bool (all default true; snake/lower-case spellings accepted) |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `height` | 40–1200 px |

The official component reads a sync-phase model (`SyncSourceProps`) that is not
part of the registry, so the kiosk feeds the traces from `series[].path` and
drives the alarm with `limit` — states reduce to *lock* / *out* (there is no
drift state without a phase model). The alarm plate blinks per the official CSS
animation; `prefers-reduced-motion` is respected by the kit's own stylesheet.
Styling comes from the already-linked `evangelion-sync.css` — no new CSS file.

**`phase-plot`** — phase convergence (`EvaPhasePlot`, SVG `viewBox 470×266`):
one fan row per channel — a flat lead that bends down to the channel's offset
on a signed scale, over the official limit band, axis and tick scale:

| Prop | Values |
| --- | --- |
| `series` | **required** list (1–8) of `{path, key?, label?, tone?}` — each row is fed from its `path`: the newest sample is the signed offset (degrees), clamped to ±`range`; `null` samples hold, no data → centered (in phase) |
| `range` | number > 0 (default 180) — the signed scale ±range; tick step follows the official 10/15/30 rule |
| `threshold` | number > 0 (default 30) — the limit band edges; a row reads **out** (red fan + end square + red label) when `|offset| ≥ threshold` |
| `caption`, `captionJp` | text (defaults `PHASE CONVERGENCE` / `位相収束`); `false` hides |
| `unit` | text (default `OFFSET Δφ °`); `false` hides |
| `showLabels`, `showScale`, `showLimit` | bool (all default true; snake/lower-case spellings accepted); hiding labels moves the fan lead to the frame edge |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `height` | 40–1200 px |

Like the scope, the official component reads the sync-phase model that is not
part of the registry, so states reduce to *lock* / *out* (no drift without a
phase model); the row count, range and labels rebuild live on hot-reload.
Styling comes from the already-linked `evangelion-sync.css`.

**`offset-strips`** — offset history (`EvaOffsetStrips`, SVG `viewBox 1000×…`):
one history strip per channel over the limit band — in-band and out-of-band
ink split by clip paths, the current value, and a stepped state tag that turns
red over the limit. Like the other sync parts, the official component reads
the sync model that is not part of the registry, so the kiosk feeds each strip
from `series[].path`:

| Prop | Values |
| --- | --- |
| `series` | **required** list (1–8) of `{path, key?, label?, tone?}` — each strip is fed from its `path`; the newest sample is the current offset (degrees) |
| `range` | number > 0 (default 180) — the signed scale the strip is clamped to |
| `threshold` | number > 0 (default 30) — the limit band; a row reads **out** when `|offset| ≥ threshold` (red history + red tag + red value) |
| `history` | number > 0 (default 60) — the seconds window the strip represents; drives the time axis and the default unit text |
| `caption`, `captionJp` | text (defaults `OFFSET HISTORY` / `位相偏差履歴`); `false` hides |
| `unit` | text (default `±{range}° · LAST {history} s`); `false` hides |
| `showLabels`, `showValues`, `showTags`, `showTimeAxis` | bool (all default true; snake/lower-case accepted) |
| `tags` | per-state wording map `{lock?, drift?, out?}` → `{label, jp?}`; defaults `LOCK 同期` / `DRIFT 偏差` / `OUT OF PHASE 位相逸脱` |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `height` | 40–1200 px |

The official compact (<560 px) re-layout is a phone adaptation and is not
reproduced — the kiosk always draws the 1000-unit scale. Rows, clips and the
time axis rebuild live on hot-reload. Styling comes from the already-linked
`evangelion-sync.css`.

**`countdown`** — seven-segment countdown digits (`EvaCountdownDigits`, SVG
`viewBox 338×104`): the EVA-style *active time remaining* numerals (M:SS.cc)
drawn with beveled 7-segment polygons, lit red (`#ff2218`). The registry ships
the digit renderer only — the full countdown chrome (beam / lamps / power-box)
and its timer model are not part of the registry, so the kiosk drives the
digits from `bind` / `value` / explicit strings:

| Prop | Values |
| --- | --- |
| `bind` | feed path → number, decomposed to M:SS.cc (KugisKiosk extension) |
| `value` | number (seconds) → M:SS.cc (KugisKiosk extension) |
| `mins`, `secs`, `centis` | explicit digit strings (official props); they take precedence over `bind`/`value` |
| `color` | text — overrides the lit-segment color (`--cd-col`, default `#ff2218`) |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `height` | 40–1200 px |

No prop is required — an empty component renders `00:00.00` (as the official
does). The official indexes `mins[0]`, `secs[0/1]`, `centis[0/1]` (single-digit
minutes), reproduced faithfully. Lit segments use `.eu-7seg-on`, unlit
`.eu-7seg-off` (from the already-linked `evangelion.css`).

**`hex-field`** — A.T. field hexagonal status surface (`EvaHexField`, canvas):
a phosphor hex-lattice monitor with three modes — `operation` (a focused orange
core), `breach` (swaying red masses) and `spread` (a noisy front that consumes
the field). Drawn on a `<canvas>` from the per-theme `FIELD_SKIN` (official
`theme.tsx`; all three themes live in `web/registry/eva-ui.json`), and the
canvas paints its own additive bloom in canvas 2D. The interactive pointer-glow
/ click-ripple effects and the WebGPU bloom post-layer are **not** reproduced
(the kiosk is passive, Adreno 306 has no Vulkan):

| Prop | Values |
| --- | --- |
| `mode` | `operation` \| `breach` \| `spread` (default `operation`) |
| `intensity` | 0–100 — field strength (default 74) |
| `bind` | feed path → overrides `intensity` (clamped 0–100) (KugisKiosk extension) |
| `label` | bool — `false` removes all overlays (default true) |
| `eyebrow`, `title`, `subtitle`, `nameplate` | text — plate / band labels |
| `bands` | `true` \| `false` \| `top` \| `bottom` — caution bands (default both) |
| `frame` | bool — outer frame (default true) |
| `tags` | list of `{code, label}` — callout tags on the left |
| `alarm` | `{line?, word}` — alarm plate on the right |
| `spreadDuration`, `spreadCurve`, `spreadLoop`, `spreadProgress` | spread-mode controls (static) |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |
| `height` | 40–1200 px |

`spreadProgress` (0–1) pins the spread front; otherwise the front animates over
`spreadDuration` seconds along `spreadCurve` (`linear`/`exponential`/`logistic`/
`ease-out`), optionally looping with a 1.6 s hold. Under `prefers-reduced-motion`
the field renders statically (no rAF loop). The stylesheet is
`evangelion-hex-field.css`.

**`connectors`** — nerve-connector wall (`EvaConnectors`, DOM + SVG wiring):
a dense wall of chevron columns where every bar is a skewY slab — seated
(mint `#55f0b1`) or severed (red `#c8150c`) — with amber wiring traces, nodes
and codes routed between the columns. The wall is a **static** status surface:
`level` (or an explicit `value` list of connector ids) selects which connectors
are seated. The sweep replay, autoplay and click-to-toggle are **not**
reproduced (the kiosk is passive); the bars render as disabled buttons:

| Prop | Values |
| --- | --- |
| `level` | `standby` \| `contact` \| `critical` \| `berserk` — seated preset (default `critical`) |
| `value` | list of connector ids — overrides `level` |
| `variant` | `slab` \| `coupling` — bar rendering (default `slab`) |
| `traces` | bool — amber wiring behind the wall (default true) |
| `borderLine` | bool — the BORDER-LINE plate across column c (default true) |
| `absoluteLines` | bool — red ABSOLUTE-LINE leads + captions (default true) |
| `labels` | `all` \| `codes` \| `none` — which text to print (default `all`) |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |

The wall is 1060 wall units wide in a 1000-unit viewport (1 unit = 0.1cqw), so
it scales as one drawing and scrolls sideways inside its wrapper. `level` maps
to the official `connectorsPreset` (standby seats all 95 connectors, berserk the
fewest); `value` takes an explicit id list. The stylesheet is
`evangelion-connectors.css`.

**`stat-tile`** — single readout tile (`EvaStatTile`, DOM): a key label with an
optional Japanese gloss, a big tabular value with a unit, and a muted caption
line. The value resolves from `bind` (a feed path) or a static `value`; `tone`
colours the value (`ok` mint, `warn` orange, `alert` red). Styled by the
already-linked `evangelion-sync.css` — no extra stylesheet:

| Prop | Values |
| --- | --- |
| `label` | text — key line (`.eu-sync-ro-k`) |
| `labelJp` | text — Japanese gloss (any of `labelJp`/`label_jp`/`labeljp`) |
| `value` | number or string — static value (overridden when `bind` is set) |
| `unit` | text — small suffix next to the value |
| `caption` | text — muted sub-line (`""` keeps its height with no text) |
| `tone` | `default` \| `ok` \| `warn` \| `alert` (default `default`) |
| `bind` | feed path — resolves the value (overrides `value`) |
| `fallback` | number or string — printed when the resolved value is `null` (e.g. engine idle); without it the value stays empty |
| `tone_if` | `{path, op, value, tone?}` — tone from the feed |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |

**`status-plate`** — compact status badge (`EvaStatusPlate`, DOM): an outlined
(filled when `alert`) plate with a status word. With no `label` it prints the
default word for the tone (`STANDBY` / `NOMINAL` / `WARNING` / `ALERT`);
`label: null` hides the text; an explicit `label` overrides. `tone` uses the
`EvaStatusTone` set (`neutral`/`ok`/`warn`/`alert` — note `default` is *not*
valid here, unlike `stat-tile`). The badge is kept content-sized
(`justify-self: start`) so the grid does not stretch it into a full-width bar.
Also styled by `evangelion-sync.css`:

| Prop | Values |
| --- | --- |
| `tone` | `neutral` \| `ok` \| `warn` \| `alert` (default `neutral`) |
| `label` | text/number, or `null` to hide — overrides the default word |
| `labelJp` | text — Japanese gloss (any of `labelJp`/`label_jp`/`labeljp`) |
| `live` | bool — `role="status"` + `aria-live="polite"` (default true) |
| `tone_if` | `{path, op, value, tone?}` — tone from the feed |
| `ariaLabel` | text (any of `ariaLabel`/`aria_label`/`arialabel`) |

If the stacked content exceeds the viewport, flexible sections (the `graphs`
canvas) shrink first — chart cards keep their configured height, so balance the
config to the screen.

Install the web engine (one-time):

```sh
sudo apk add webkit2gtk-6.0 font-barlow font-share-tech-mono-nerd
```

`web/css/` holds the EVA-UI stylesheets pulled from the registry: the linked
core (`evangelion.css`, `evangelion-themes.css`, `evangelion-meter.css`,
`evangelion-sync.css`) plus the chart, waveform, hex-field and connectors
extracts now linked as well (`evangelion-charts.css`, `evangelion-area-chart.css`,
`evangelion-waveform.css`, `evangelion-hex-field.css`, `evangelion-connectors.css`). `web/registry/eva-ui.json`
is the upstream lib registry (official `theme.tsx` skins). Re-extract them if
the kit is updated.

### Layout blocks

Each element of the `layout:` list is one block:

| Block | Meaning |
| --- | --- |
| `panel: <name>` | bordered block header (rounded box); `<name>` may itself contain `{metric:}`/`{check:}` tokens |
| `rows: ["..."]` | plain rows drawn after the panel header; each row is a template (see below) |
| `blank: <n>` | n empty spacer rows |
| `graph: {path, min, max, unit, height, step}` | single line chart of the array at `<path>` |
| `graph-dual: [{...}, {...}]` | charts side by side, half width each (works with 1 spec too) |
| `cols: <n>` | following panel blocks group into n columns side by side (like the old `COLS:` line) |

Graph spec keys: `path` (required, dotted, lists by index), `min`/`max`
(y-axis bounds; omitted → autoscale; swapped values are used the other way
round), `unit` (appended to the value label), `height` (px, min 24; omitted
→ auto), `step` (px per sample; omitted → autoscale, see Ribbon mode below).

### Row templates

Inside `rows:` (and `panel:` names) placeholders are substituted at draw
time:

| Token | Resolves to |
| --- | --- |
| `{metric:dotted.path}` | value at `<path>` in the Strata metrics JSON (`(missing)` if absent, `(no data: …)` if the feed failed) |
| `{check:name}` | last HTTP response code of `checks:<name>` (`000` when there was no response) |

Surrounding text is kept verbatim, e.g.
`"local: {check:ha-local}; outer: {check:ha-outer}"` → `local: 200; outer: 000`.

### Full example (current production layout)

```yaml
#--- HTTP-проверки (код ответа подставляется в layout как {check:имя}) ---
checks:
  umechan-local: "http://192.168.1.218:9001/feed"
  umechan-outer: "https://chan.kugi.club/feed"
  epds-local: "http://192.168.1.218:9000/api/v2/feed"
  epds-outer: "https://epds.kugi.club/api/v2/feed"
  ha-local: "http://192.168.1.218:8123"
  ha-outer: "https://ha.kugi.club/"
checks_interval_seconds: 5
checks_timeout_seconds: 4

#--- Лейаут ---
layout:
  - panel: strata
    rows:
      - "state: {metric:live.state} | {metric:live.phase} | {metric:live.elapsed_s} sec"
      - "prompt: {metric:live.prompt_read} of {metric:live.prompt_tokens} | generated: {metric:live.generated}"
  - blank: 3
  - graph-dual:
      - {path: history.gpu_util, min: 0, max: 100, step: 5}
      - {path: history.cpu, min: 0, max: 100, step: 5}
  - graph-dual:
      - {path: history.tok_s, min: 0, max: 50, step: 5}
      - {path: history.prefill_tok_s_mean, min: 0, max: 250, step: 5}
  - blank: 3
  - cols: 3
  - panel: umechan
    rows:
      - "local: {check:umechan-local}; outer: {check:umechan-outer}"
  - panel: epds
    rows:
      - "local: {check:epds-local}; outer: {check:epds-outer}"
  - panel: homeassistant
    rows:
      - "local: {check:ha-local}; outer: {check:ha-outer}"
```

### Ribbon mode (`step`)

By default a chart stretches the whole series across its width, so the x
scale depends on how many samples the feed happens to carry. `step` pins the
scale instead: each sample occupies a fixed number of pixels, the **newest
sample sits at the right edge**, and the chart shows the last
`floor(width / step)` samples as a scrolling ribbon:

```yaml
- graph-dual:
    - {path: history.gpu_util, min: 0, max: 100, step: 1}   # 1 px per sample
    - {path: history.cpu, min: 0, max: 100, step: 2}        # 2 px per sample
```

Mechanics (all handled by the app, nothing to configure):

- The Strata feed keeps only a **60-sample sliding window** per `history.*`
  path. A 660-px-wide chart at `step: 1` wants 660 samples, so KugiKiosk
  **accumulates its own history** in a per-graph buffer (`path` + `step` are
  the buffer key, so the same path can feed charts with different steps).
- On every metrics fetch the feed window is merged into the buffer with
  overlap dedup (largest `k` where buffer tail == feed head; only the
  feed's fresh tail is appended). Constant signals can't be disambiguated —
  the merge is conservative and never duplicates. A feed restart (fresh
  window, no overlap) appends everything; those samples are genuinely new.
- Merges run at draw time at most once per fetch revision; while the feed is
  down the last ribbon stays on screen (continuity across a feed restart).
- Resizes recompute the capacity each draw; the buffer keeps the largest
  capacity ever seen, so growing the window doesn't throw history away.
- `null` samples are kept and break the line, same as autoscale mode.

**Honest limitation:** with `metrics_interval_seconds: 10` and a 60-sample
feed window, samples that slide out of the server's window *between* two of
our fetches are lost at the source — the ribbon can contain gaps. To get a
continuous ribbon, lower `metrics_interval_seconds` (the feed slides faster
than we sample) or increase the server-side window.

### Columns (`cols`)

A `cols: <n>` block switches the following panel blocks + their rows into
`n` columns side by side — panels stop consuming one row of vertical space
each. Columns are sized to their content, separated by `column_gap` px; a
row flushes when `n` blocks are collected or at the end of the layout.
Blank spacers vanish while in columns. Graphs always span the full width
and break the grouping.

## HTTP checks

Every `checks_interval_seconds` the app fetches each `checks:` URL in
parallel (thread pool, up to 8 workers). A response — including 4xx/5xx —
yields its status code; a connection error/timeout yields `000`. Redirects
are followed (urllib default), so `http://` → `https://` endpoints report
the final code. Results are cached in memory and refreshed on every fetch;
`{check:name}` in the layout always shows the latest value.

## Install

```sh
# on phone
mkdir -p ~/apps/KugisKiosk
# copy files, then as root:
# update /etc/cage-ui/ to CAGE_UI_COMMAND=/home/user/apps/KugisKiosk/run.sh
sudo apk add py3-yaml py3-gobject3 gtk4.0 py3-cairo font-dejavu
```
