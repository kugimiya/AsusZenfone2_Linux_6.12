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
```

The app watches `~/.kugikiosk.yaml`; edit it and the UI updates (recompile
layout, restyle). A missing file is created with defaults. Keys `R` / `F5`
reload, `Esc` / `Q` quit.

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
