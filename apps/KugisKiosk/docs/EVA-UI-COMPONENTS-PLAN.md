# План: полная интеграция EVA-UI в KugisKiosk (WebView)

> Статус: **Phase 0–1 реализованы и проверены на устройстве** — 15 пассивных
> компонентов; фазы 2–3 исключены из объёма (rev.14); Phase 4 (полировка) — план.
> Дата: 2026-06-25 (сессия), rev.3 — 2026-12-13: Phase 0 закрыта (реестр 42/42,
> экстрактор, валидаторы + дескрипторы progress/meter, DSL bind/tone_if, тесты);
> зафиксирован и исправлен баг `bind` для history-массивов.
> rev.4 — 2026-12-13: **Level Bars** реализован и проверен на устройстве
> (per-column `bind`/`value`, threshold-линия + bad-колонки, segments/labels/box);
> подготовлены CSS-экстракты charts/area-chart/waveform + registry
> `eva-chart-styles.json` (заготовки для chart/waveform-компонентов).
> rev.5 — 2026-12-13: **Charts** реализованы и проверены на устройстве:
> `area-chart` (stacked/overlay, curve, axes/expanded), `bar-chart`
> (warn/alert-пороги, highlight, status[].bind, tags), `line-chart`
> (limit + alarm-box, ticks/max/dots). Ключевое расширение — `series[].path`
> (киоск передаёт путь в фид, JS строит официальные `AreaDatum[]`);
> интерактив official (hover/tooltip/ranges/spike-slam) не воспроизводится.
> CSS charts/area-chart подключены через `<link>`; 156 юнит-тестов PASSED.
> rev.6 — 2026-12-13: **Waveform** реализован и проверен на устройстве:
> canvas-дескриптор `EvaWaveform` (двухфазная лента carrier/signal/offset,
> reference-режим, кроссхэйр-сетка, рельсы, тики, chrome header/readout/legend,
> `colors` → CSS-var `--wf-*`), один общий rAF-цикл на все инстансы
> (`speed: 0` / `paused` / `prefers-reduced-motion` замораживают), DPR-сайзинг
> (cap 2). Официальный `theme.ts` в реестре отсутствует → дефолтные скины
> реконструированы из CSS-токенов (задокументировано в README). `readout.bind`
> — расширение KugisKiosk (ежетик-резолв из фида). CSS waveform подключён
> через `<link>`; 135 юнит-тестов PASSED (65 Py + 70 JS).
> rev.7 — 2026-12-13: **Scope** реализован и проверен на устройстве:
> SVG-дескриптор `EvaScope` (viewBox 480×266 — сетка 9×5, статическая
> референс-синусоида 4 цикла, фазовая шкала −360..360°, alarm-плита с blink,
> caption/unit/aria). Официальная sync-модель (`SyncSourceProps`/`model.ts`)
> в реестре отсутствует → трейсы кормятся из `series[].path` (каждая серия
> нормализуется в [−1,1] по своему min/max — сравнение формы; null —
> sample-and-hold), alarm управляется пропсом `limit` (последний сэмпл
> ≥ limit → `data-state="out"` + плита); состояния сведены к lock/out (нет
> drift без фазовой модели). CSS — уже подключённый `evangelion-sync.css`
> (нового файла нет); 119 юнит-тестов PASSED (38 Py + 81 JS).
> rev.8 — 2026-12-13: **Phase Plot** реализован и проверен на устройстве:
> SVG-дескриптор `EvaPhasePlot` (viewBox 470×266 — веер-ряды «прямая → наклон
> к оси», limit-полоса ±threshold с кромками, ось, тики по правилу шага
> 10/15/30, шкала −range..+range, caption/unit). Sync-модель вне реестра →
> каждый ряд кормится из `series[].path` (последний сэмпл = знаковый offset в
> градусах, клампится в ±`range`; нет данных → по центру), состояние ряда
> *out* при `|offset| ≥ threshold` (красный веер + концевой квадрат + подпись);
> состояния сведены к lock/out. Пересборка рядов/тиков/полосы live при
> hot-reload (число рядов, `range`, `showLabels`, `threshold`). CSS — уже
> подключённый `evangelion-sync.css`; 134 юнит-теста PASSED (40 Py + 94 JS).
> rev.9 — 2026-12-13: **Offset Strips** реализован и проверен на устройстве:
> SVG-дескриптор `EvaOffsetStrips` (viewBox 1000×… — по одной ленте истории на
> канал поверх limit-полосы; in-band/out-of-band чернила разделены clip-путями,
> текущее значение, ступенчатый state-тег, краснеющий поверх порога; часовая
> ось под последней лентой). Sync-модель вне реестра → каждая лента кормится
> из `series[].path` (последний сэмпл = текущий offset в градусах), состояние
> ряда *out* при `|offset| ≥ threshold` (красная кривая + тег + значение);
> состояния сведены к lock/out. Компакт-раскладка official (<560 px) —
> телефонная адаптация, не воспроизводится (киоск всегда рисует 1000-unit
> шкалу). Пропсы `tags` (словарь формулировок на состояние), `history` (окно в
> секундах → ось + дефолтный unit), `showLabels/showValues/showTags/
> showTimeAxis`. Ленты/клипы/ось пересобираются live при hot-reload. CSS —
> уже подключённый `evangelion-sync.css`; 154 юнит-теста PASSED (56 Py + 98 JS).
> rev.10 — 2026-12-13: **Countdown** реализован и проверен на устройстве:
> SVG-дескриптор `EvaCountdownDigits` (viewBox 338×104 — семисегментные цифры
> M:SS.cc с фаскованными полигонами, красные `#ff2218`, два двоеточия (второе
> меньше), skewX(-5)). В реестре только рендерер цифр — полный chrome
> countdown (beam/lamps/power-box) и его таймер-модель в реестр не входят →
> киоск ведёт цифры из `bind`/`value`/явных `mins`/`secs`/`centis`
> (официальная индексация `mins[0]`, `secs[0/1]`, `centis[0/1]` —
> однозначные минуты, воспроизведена честно); `color` → CSS-var `--cd-col`.
> Нет обязательных пропсов (пустой → `00:00.00`). CSS — уже подключённый
> `evangelion.css` (`.eu-7seg-on/off`); 78 юнит-тестов PASSED (28 Py + 50 JS).
> rev.11 — 2026-12-13: **Hex Field** реализован и проверен на устройстве:
> canvas-дескриптор `EvaHexField` — гексагональное поле A.T. с тремя режимами
> (`operation` — оранжевое ядро, `breach` — колышущиеся красные массы, `spread`
> — шумовой фронт, поглощающий поле). `FIELD_SKIN` взят из официального
> `theme.tsx` (реестр-зависимость `eva-ui.json` → `web/registry/eva-ui.json`,
> все три темы); value-noise фронта spread (hash2/vnoise/fbm + 4 кривые).
> Интерактивные pointer/click-эффекты и WebGPU bloom post-layer **не**
> воспроизводятся (киоск пассивен, Adreno 306 без Vulkan) — canvas рисует
> собственный additive bloom в canvas 2D. `intensity` (0–100) или `bind`
> (фид → intensity); лейлы/теги/alarm/bands/frame — опциональный chrome.
> CSS `evangelion-hex-field.css` (новый `<link>` + деплой); 160 юнит-тестов
> PASSED (67 Py + 93 JS).
> rev.12 — 2026-12-13: **Connectors** реализован и проверен на устройстве:
> DOM+SVG-дескриптор `EvaConnectors` — «нервная стена» из 11 колонок chevron-
> баров (95 коннекторов), каждый бар — skewY-плита в seated (mint `#55f0b1`)/
> severed (red `#c8150c`) состоянии; янтарная wiring-обвязка (traces/nodes/
> labels) между колонками. Геометрия port из официального `connectors.tsx`
> (COLUMNS/barsOf/buildWiring/connectorsPreset verbatim). Стена — **статичная**
> status-поверхность: `level` (standby/contact/critical/berserk) или явный
> `value`-список id выбирают seated-множество. Sweep-реплей, autoplay и
> click-to-toggle **не** воспроизводятся (киоск пассивен) — бары рендерятся как
> disabled-кнопки. Chrome-тумблы: `traces`/`borderLine`/`absoluteLines`/`labels`/
> `variant` (slab/coupling). CSS `evangelion-connectors.css` (новый `<link>` +
> деплой); 131 юнит-тест PASSED (44 Py + 87 JS).
> rev.13 — 2026-12-13: **Stat Tile** + **Status Plate** реализованы и проверены
> на устройстве (Display-группа, Phase 1). `EvaStatTile` — DOM-плитка показания:
> label + японская пометка (`labelJp`) + крупное табличное значение + unit +
> caption; значение резолвится из `bind` (путь фида) или статического `value`;
> `tone` красит значение (`ok` mint / `warn` orange / `alert` red). `EvaStatusPlate`
> — компактный badge: без `label` печатает дефолтное слово по тону (STANDBY /
> NOMINAL / WARNING / ALERT), `label: null` прячет текст, явный `label`
> переопределяет; тон — `EvaStatusTone` (neutral/ok/warn/alert, **без** `default`,
> в отличие от stat-tile). Badge удерживается компактным (`justify-self: start`) —
> иначе grid блочифицирует inline-block и растягивает в полноширинную полосу
> (поймано при живой верификации и починено). Оба — чистый DOM (без canvas/rAF),
> резолв через дефолтный `resolveComponentData`, CSS — уже подключённый
> `evangelion-sync.css` (новый `<link>` не нужен); 86 юнит-тестов PASSED
> (34 Py + 52 JS), живая верификация кадра (mint-значение, orange label,
> компактный red badge).
> rev.14 — 2026-12-13: **интерактивные компоненты исключены из объёма** (решение
> пользователя — оставить только информационные). Из плана выпилены все
> интерактивные/триггерные сущности: **Inputs (9)** (button, checkbox, input,
> radio, segmented-control, select, slider, switch, toggle-group),
> **интерактивный Display** (accordion, collapsible), **Navigation** (tabs) и
> **Overlay (8)** (alert-dialog, alert-flash, dialog, emergency-hex, emergency,
> popover, toast, tooltip) — всего −20. План покрывает только **информационные
> (пассивные)** сущности: Display (stat-tile ✅, status-plate ✅ + стабы
> alert/badge/card/table) и Telemetry (графики/шкалы/карты) = 22. Реализовано 15
> пассивных; остаток informational заблокирован (flow/system-map/topo-map —
> React Flow/Three.js/графовая модель) либо пустые стабы реестра (spec нет).
> Reverse-канал `kugi` (JS→Python) под inputs больше не нужен.
> Цель: подключить **информационные (пассивные) компоненты** библиотеки
> 弐拾六EVA-UI (<https://www.ff.bio/ui/evangelion>) в web-режим KugisKiosk
> с поддержкой **всех их пропсов**, настраиваемых из YAML (`web_layout:`).
> Приоритет: только **информационные (пассивные)** компоненты (интерактивные
> исключены — rev.14).
> вне объёма: интерактивные компоненты (inputs/accordion/collapsible/tabs/
> overlay), переключатель тем, звук, Sync Block, WebGPU-постобработка.

---

## 0. Резюме

Сейчас в web-режиме реализовано **15 из 22** информационных (пассивных)
сущностей EVA-UI (Phase 0–1: progress, meter, level-bars, area/bar/line-chart,
waveform, scope, phase-plot, offset-strips, countdown, hex-field, connectors,
stat-tile, status-plate). Официальный каталог содержит **43** сущности (5
категорий); **в объёме — 22 информационных** (Sync Block + 20 интерактивных
исключены, rev.14). Остальные 7 informational — пустые стабы реестра
(alert/badge/card/table — spec нет) либо заблокированы (flow/system-map/topo-map:
React Flow/Three.js/графовая модель).

Задача разбита на фазы: сначала **фундамент** (реестр как спецификация +
генерик-рендерер + валидация пропсов + DSL привязки данных), затем
**информативные telemetry/display** компоненты. Интерактивные компоненты
(inputs/accordion/collapsible/tabs/overlay) **исключены из объёма** (rev.14) —
план покрывает только пассивные.

Ключевое ограничение железа: **Adreno 306 без Vulkan → нет WebGPU**,
значит постобработка EVA-UI (шейдеры) невозможна — только CSS-фолбэки.
RAM ~1.2 ГБ свободно → **не тащим React-бандл**, рендерим ванильным JS.

---

## 1. Текущее состояние (базовая точка)

**Архитектура (не меняется, расширяется):**

```
Python (kugikiosk.py)
  ├─ метрики: HTTP-опрос metrics_url → кэш в памяти
  ├─ checks:  HTTP-проверки по расписанию
  └─ _web_payload() ──evaluate_javascript──▶ window.__kugiUpdate(payload)
                                                     │
index.html (ванильный JS, без фреймворка) ◀──────────┘
  ├─ state.webLayout → renderBody() (кэш по bodySig, DOM не пересоздаётся на тик)
  ├─ fill*(): рендер блоков через CSS-классы EVA-UI
  └─ canvas-графики (drawGraph) переиспользуются между тиками
```

**Что уже есть в репо:**
- `web/css/`: `evangelion.css`, `evangelion-themes.css`, `evangelion-meter.css`,
  `evangelion-sync.css` — вендорные CSS EVA-UI.
- `web/reg-*.json` — 10 предварительных registry-спеков базовой точки
  (замещены каталогом `web/registry/` в Phase 0, удалены).
- `kugikiosk.py`: нормализация `web_layout` (`_norm_readout_item`,
  `_norm_graph_item`, `_norm_series_curve`, `normalize_web_layout`,
  `default_web_layout`), payload, валидация в `load_config()`.

**Ограничения платформы (проверено):**
- WebKit **6.0** (WPE-сборка postmarketOS), `webkit2gtk-6.0 2.54.4`.
- Нет React runtime; EVA-UI — это React 19 + TSX + CSS (не готовый HTML-бандл).
- Adreno 306 (Freedreno GLES/EGL, renderer `FD307`), **Vulkan нет** → WebGPU нет.
- musl libc, Python 3.14, Pillow 13; экран 720×1280.
- Горячий reload YAML **не** перезагружает WebView — правки `index.html`/`kugikiosk.py`
  требуют `systemctl restart tinydm`.

---

## 2. Инвентарь EVA-UI (информационные, пассивные): 22 в объёме + 1 вне
(интерактивные исключены, rev.14)

Условные обозначения: все оставшиеся сущности — **пассивные/информационные (P)**
(интерактивные I и overlay O исключены, rev.14); **data-bind** — нужно ли
привязывать данные из фида метрик; **статус** — что уже покрыто.

### Display (5) — пассивные
| # | Компонент (ru / jp) | slug | Int. | data-bind | Статус |
|---|---|---|---|---|---|
| 02 | Alert / 警戒通達 | `alert` | P | да (условия) | частично (`alerts`) |
| 09 | Badge / 識別標章 | `badge` | P | да | — |
| 11 | Card / 表示盤 | `card` | P | да (обёртка) | — |
| 31 | Stat Tile / 数値 | `stat-tile` | P | **да** | ✅ rev.13 |
| 32 | Status Plate / 状態 | `status-plate` | P | да | ✅ rev.13 |

### Telemetry (17) — ядро ценности киоска
| # | Компонент (ru / jp) | slug | Int. | data-bind | Статус |
|---|---|---|---|---|---|
| 05 | Area Chart / 面積図 | `area-chart` | P | да (ряды) | ✅ rev.5 |
| 06 | Bar Chart / 棒図 | `bar-chart` | P | да | ✅ rev.5 |
| 07 | Line Chart / 線図 | `line-chart` | P | да (ряды) | ✅ rev.5 (ранее частично `graphs`) |
| 08 | Hex Field / 六角場 | `hex-field` | P | да (сетка) | ✅ rev.11 |
| 14 | Connectors / 神経接続 | `connectors` | P | да | ✅ rev.12 |
| 15 | Countdown / 活動限界 | `countdown` | P | да (время) | ✅ rev.10 |
| 19 | Logic Flow / 論理回路 | `flow` | P | да (узлы) | — |
| 20 | Waveform / 波形 | `waveform` | P | да | ✅ rev.6 |
| 22 | Progress / 進捗棒 | `progress` | P | да (0..1) | ✅ rev.3 (Phase 0) |
| 23 | Meter / 計器 | `meter` | P | да | ✅ rev.3 (Phase 0) |
| 24 | Level Bars / 水位柱 | `level-bars` | P | да | ✅ rev.4 |
| 33 | Phase Plot / 位相収束 | `phase-plot` | P | да (XY) | ✅ rev.8 |
| 34 | Scope / 基準波形 | `scope` | P | да | ✅ rev.7 |
| 35 | Offset Strips / 偏差履歴 | `offset-strips` | P | да | ✅ rev.9 |
| 36 | System Map / 系統図 | `system-map` | P | да (узлы) | — |
| 38 | Table / 戦術一覧 | `table` | P | да (строки) | — |
| 42 | Topographic Map / 地形図 | `topo-map` | P | да | — |

Итого в объёме (информационные, пассивные): **Display 5 + Telemetry 17 = 22
компонента.** Интерактивные сущности (Inputs 9 + Overlay 8 + accordion/collapsible
+ Navigation 1 = 20) исключены из объёма (rev.14).

**Вне объёма (решение пользователя):**
- ❌ **Sync Block (#43)** — не нужен (его стили уже вендорены в
  `evangelion-sync.css` и используются шапкой/status-plate, отдельной секцией
  не подключаем).
- ❌ **Переключатель тем** в рантайме — не нужен; тема фиксируется в конфиге
  (`web_theme:`), без UI для смены.
- ❌ **Звук / Motion-and-Sound cues** — не нужны; WebAudio не подключаем.
- ❌ **WebGPU-постобработка** —hardware-невозможна (Adreno 306), только
  CSS-фолбэки (см. 3.6).

---

## 3. Ключевые архитектурные решения

### 3.1 Способ рендеринга: ванильные «дескрипторы» (рекомендуется)

**Вариант A — собрать настоящий React-бандл.** Компилировать TSX EVA-UI
(esbuild/vite) + React 19 + radix-ui, деплоить бандл в WebView.
- ➕ пиксель-в-пиксель, все пропсы «бесплатно», анимации/radix-доступность из коробки.
- ➖ тяжёлый build-step (Node-тулчейн на хосте), бандл ~0.3–1 МБ+, radix-зависимости,
  риск OOM на 1.8 ГБ, сложнее патчить, дальше живёт отдельно от payload-пайплайна.

**Вариант B — ванильные JS-дескрипторы (выбор).** Таблица: каждый компонент →
функция-построитель DOM + карта `prop → атрибут/класс`, используя уже вендорные
CSS EVA-UI. Registry-TSX служит **спецификацией** DOM-структуры и пропсов.
- ➕ нет build-шага, крышечка по RAM, полный контроль, единый стиль с текущим
  `fill*()`-кодом, легко патчить, payload-пайплайн не меняется.
- ➖ DOM каждого компонента кодируется руками (но TSX из реестра это даёт);
  интерактивные radix-компоненты исключены из объёма (rev.14) — эмуляция не требуется.

**Решение:** вариант **B** для всего объёма. Пассивные (Display/Telemetry) —
ядро киоска (Phase 1). Интерактивные inputs/overlay исключены из объёма
(rev.14) — фазы 2–3 выпилены.

### 3.2 Реестр — единственный источник истины

- Endpoint-шаблон: `https://www.ff.bio/r/eva-<slug>.json`
  (подтверждено на `eva-stat-tile`, `eva-sync-styles`, `eva-ui`;
  slug'и проверить поштучно — напр. Logic Flow = `flow`, не `logic-flow`).
- Каждый registry-JSON содержит: `content` (TSX-исходник → DOM-структура + классы),
  интерфейс пропсов, `registryDependencies`, `files`.
- **Phase 0 tooling:** скачать все 42 → извлечь пропсы + DOM-структуру →
  сгенерировать/валидировать таблицу дескрипторов → зафиксировать в репо
  (`web/registry/*.json`), чтобы не зависеть от сети в рантайме.

### 3.3 маппинг пропсов → YAML + фреймворк валидации

Общее правило (детальная матрица — в Phase 0 из реестров):

| Тип пропса (TS) | В YAML | Пример |
|---|---|---|
| `string` / `number` / `boolean` | скаляр | `tone: ok`, `min: 0` |
| enum-union (`"ok"\|"warn"\|"alert"`) | валидируемый enum | `tone: alert` |
| `ReactNode` | строка (возможно с inline-разметкой) или вложенный блок | `label: "GPU"` |
| массив данных | список YAML | `series: [{path: …}]` |
| объект-конфиг | map YAML | `axis: {show: true}` |
| callback (`onChange`/`onClick`) | опустить (пассивные компоненты их не имеют; интерактивные исключены, rev.14) | — |
| `HTMLAttributes` (`className`/`style`/`data-*`) | точечный passthrough | `class: "kk-x"` |

- На каждый компонент — свой `_norm_<slug>_item()` по образцу `_norm_readout_item`.
- Центральная диспетчеризация: элемент `web_layout` вида
  `{component: <slug>, props: {…}, span: N}` → валидатор → дескриптор → DOM.
- **Обратная совместимость:** существующие `readouts/graphs/checks/alerts`
  продолжают работать (остаются как есть либо маппятся на дескрипторы — решить
  в Phase 0; рекомендуется оставить как alias, чтобы не ломать рабочий конфиг).

### 3.4 DSL привязки данных

- Пассивные data-пропсы цепляются к фиду: `bind: <dotted.path>` либо
  по-пропно `value: {path: live.tok_s}`.
- Ряды графиков: уже есть `series: [{path, label, color, unit}]`.
- Таблицы/сетки: `rows: {path: …}` или inline-список.
- **Автотон:** `tone_if: {path: live.gpu_util, op: ">", value: 90}` →
  вычисленный `tone` без ручного порога в Python (считается в JS при обновлении).

### 3.5 Расширение системы раскладки

- Сейчас: упорядоченные секции с `columns`. Для информационных компонентов добавить
  `component:`-элементы с `span` (ширина в колонках) и опциональным grid-DSL:
  `grid: {cols: N, items: [{component: meter, span: 2}, …]}`.
- Сохранить текущий `web_layout` как частный случай (секции → grid с `cols`).

### 3.6 Темы, motion, sound, постобработка

- **Темы:** expose `web_theme: original | modern | mono` (уже есть в
  `evangelion-themes.css`) — **фиксация в конфиге, без рантайм-переключателя**
  (решение пользователя). Гарантировать, что все компоненты берут цвета из
  CSS-переменных (`--eu-*`, `--fx-*`, `--sy-*`), захардкоженный hex — только
  явный пользовательский (как `#ffd400`/`#9c9c9c` для GPU/CPU).
- **Постобработка (WebGPU-шейдеры):** ❌ невозможна на Adreno 306 (нет Vulkan).
  CSS-фолбэки: scanlines (`repeating-linear-gradient`), свечение (`box-shadow`,
  `filter: drop-shadow`), зерно (`background` noise). Документировать как
  unsupported-hardware. Пользователь подтвердил: фолбэков достаточно.
- **Motion:** только спокойные CSS-переходы (fade/pulse); без звуковых cues.
- **Sound:** ❌ не подключаем (решение пользователя). WebAudio не трогаем.

---

## 4. Фазы работ

### Phase 0 — Фундамент (тулчейн + фреймворк) — ✅ ВЫПОЛНЕН (rev.3)
1. ✅ Скачаны все 42 registry-JSON → `web/registry/eva-<slug>.json` (42/42 OK,
   0 failed); slug'и проверены поштучно (Logic Flow = `flow`).
2. ✅ Экстрактор `tools/extract-reg.py` → `web/registry/index.json`
   (сводка: 21 RICH / 1 PART `countdown` / 20 thin; CATEGORIES: Display 7 /
   Telemetry 17 / Overlay 8 / Inputs 9 / Navigation 1). Загрузчик —
   `tools/fetch-evareg.sh`.
3. ✅ `index.html`: таблица дескрипторов `COMPONENTS{progress, meter}` +
   `fillComponents` (DOM 1:1 с official TSX: `eu-progress/eu-mtr`,
   `data-tone`/`data-level`, `aria-*`); `kugikiosk.py`: валидаторы
   `_norm_progress_props`/`_norm_meter_props` + диспетчер `component:`
   (`_norm_component_item`, `_COMPONENT_VALIDATORS`).
4. ✅ DSL `bind`/`tone_if` резолвится в JS (`resolveComponentData` +
   `metricScalar` + `meterLevel`/`gaugePct`); Python только валидирует
   структуру (`_norm_tone_if`), данных не вычисляет.
5. ✅ Секция `components:` в `normalize_web_layout` (`columns` clamp 1..12,
   default 2; `span` clamp 1..12 → `grid-column: span N`); существующие
   `readouts/graphs/checks/alerts` не тронуты (backward-compat).
6. ✅ Тесты: юнит-валидаторы (10 кейсов), JS-логика (30 ассертов), DOM-shim
   (4 кейса на реальных данных фида), `node --check` всех inline-блоков,
   `py_compile` — всё зелёное.
- **Пилоты:** `progress` + `meter` отрендерены и верифицированы на устройстве
  (пиксельный анализ `grim`-скриншота: fill/tone/level соответствуют данным
  фида; red-фолл tone_if появился только после фикса bind).
- **Найден + исправлен баг:** `bind: history.*` давал пустые шкалы — фид
  отдаёт `history.*` как **массив** (60 сэмплов), а `resolveComponentData`
  ждал число → `value=null` → фолл шириной 0, cells незажжённые. Фикс:
  хелпер `metricScalar(path)` сворачивает массив до последнего конечного
  сэмпла (скаляр проходит как есть, числовые строки кастуются, null/"" —
  пропускаются). `bind` и `tone_if.path` резолвятся через него. Обратимо
  (скалярные пути работают как раньше); валидаторы Python не тронуты.
- **Артефакт:** рабочий каркас, на котором каждый следующий компонент — это
  строка в таблице дескрипторов + валидатор, а не новый фреймворк.

### Phase 1 — Telemetry + пассивный Display (~19 новых сущностей)
- Display (пассивные): **Stat Tile ✅** + **Status Plate ✅** (rev.13 — DOM-плитки,
  `bind`/`value`/`tone`/`tone_if`, уже подключённый `evangelion-sync.css`; badge
  удерживается компактным через `justify-self: start`). Badge, Card, Table, Alert
  — пустые стабы в реестре (`files: {}`), официальной спеки нет → вне объёма до
  появления спеки. Интерактивный Display (Accordion, Collapsible) исключён из объёма (rev.14).
- Telemetry (все пассивные): **Area/Bar/Line Chart ✅** (rev.5 — новые
  JS-дескрипторы поверх CSS-экстрактов, `series[].path` → официальные ряды;
  `drawGraph` оставлен для секции `graphs`),
  **Hex Field ✅** (rev.11 — canvas-поле A.T., `FIELD_SKIN` из официального
  `theme.tsx`, режимы operation/breach/spread, `intensity`/`bind`),
  **Connectors ✅** (rev.12 — стена nerve-connector, DOM+SVG wiring,
  `level`/`value` → пресеты seated), Countdown, Logic Flow, **Waveform ✅** (rev.6 —
  canvas + rAF, скины из CSS-токенов, `readout.bind`), **Level Bars ✅**
  (per-column `bind`/`value`, `threshold` + safety-line, bad-колонки,
  `segments`/`labels`/`box`; проверен на устройстве), **Scope ✅** (rev.7 —
  feed-трейсы поверх референса, `limit` → alarm-плита), **Phase Plot ✅**
  (rev.8 — веер-ряды из фида, `threshold`/`range`, live-пересборка),
  **Offset Strips ✅** (rev.9 — ленты истории из фида, clip-разделение
  in/out, state-теги, часовая ось), **Countdown ✅** (rev.10 — семисегментные
  цифры M:SS.cc, `bind`/`value`/строки, `color`), System Map, Table,
  Topographic Map.
  (Progress и Meter ✅ уже реализованы в Phase 0 как пилоты фундамента.)
- Приоритет внутри фазы — по запросу пользователя (сначала самые информативные).

### Phase 2–3 — Интерактивные компоненты — ❌ ИСКЛЮЧЕНЫ (rev.14)
По решению пользователя интерактивные/триггерные сущности выпилены из объёма:
Inputs (9), интерактивный Display (accordion/collapsible), Navigation (tabs)
и Overlay (8). План покрывает только информационные (пассивные) компоненты:
Phase 0–1 закрыты, остаток informational заблокирован (flow/system-map/topo-map)
или пустые стабы реестра (alert/badge/card/table).

### Phase 4 — Полировка
- Финальная документация (README: каталог компонентов + матрица пропсов).
- Без: переключателя тем, звука, Sync Block (вне объёма).

---

## 5. Матрица пропсов по компонентам (шаблон)

Детальная спецификация каждого компонента строится в Phase 0 из реестров.
Формат записи (пример для Stat Tile, уже реализован):

```
stat-tile:
  props:
    label:   string   → YAML label        (key, верхний регистр)
    labelJp: string   → YAML labelJp|label_jp|labeljp  (→ <i> в ключе)
    value:   ReactNode→ YAML value | bind: <path>
    unit:    string   → YAML unit         (<small>)
    caption: string   → YAML caption      (.eu-sync-ro-sub)
    tone:    enum     → YAML tone: default|ok|warn|alert
  attrs: HTMLAttributes passthrough (class, data-*)
```

Аналогично расписывается каждый из 22 informational — это и будет «поддержка всех пропсов».

---

## 6. Риски и ограничения

| Риск | Влияние | Митигация |
|---|---|---|
| Adreno 306 без Vulkan | нет WebGPU-постобработки | CSS-фолбэки (scanlines/glow/зерно) |
| RAM 1.8 ГБ | OOM на тяжёлом бандле | ванильные дескрипторы, без React |
| WebKit 6.0 (WPE) | особенности CSS/JS | тестировать фичи на устройстве |
| musl / нет pip | нет тяжёлых зависимостей | только stdlib + GI |
| 22 компонента @ 1 Гц | CPU/перерисовка | инкрементальный апдейт (bodySig), canvas-reuse, rAF |
| экран 720×1280 | плотные компоненты | responsive-scale, span в grid |
| hot-reload не грузит WebView | правки index.html/py = рестарт | планировать рестарты пачками |

---

## 7. Стратегия тестирования

- **Юнит:** валидаторы пропсов (Python, извлечение блока как в текущих тестах);
  `node --check` для JS; при желании — headless-DOM эмуляция для строителей.
- **Устройство:** послойная проверка скриншотами (`grim` + PIL: цвет/позиция),
  **но** щадящий рабочий экран: временный конфиг → проверка → немедленный
  откат (пользователь просил не ломать текущий экран).
- **Регресс:** существующие `readouts/graphs/checks/alerts` обязаны продолжать
  рендериться после каждой фазы.

---

## 8. Открытые вопросы — ЗАКРЫТЫ (ответы пользователя, rev.2)

1. **Touch-интерактив: НЕ нужен** (rev.14 — интерактивные компоненты исключены
   из объёма). Reverse-канал `kugi` (JS→Python) под inputs не требуется;
   handler остаётся только под switch-кнопку режимов.
2. **Приоритет: только информационные (rev.14).** Порядок фаз: фундамент →
   пассивные display/telemetry. Интерактивные (inputs → overlay) выпилены.
3. **Переключатель тем: НЕ нужен.** Тема — только конфиг `web_theme:`,
   без рантайм-UI.
4. **Звук: НЕ нужен.** WebAudio не подключаем.
5. **CSS-фолбэков постобработки: достаточно.** WebGPU не реализуем и не нужен.
6. **Sync Block: НЕ нужен** как отдельная секция (стили уже используются
   шапкой).

---

## 9. Первые конкретные шаги — ✅ ВЫПОЛНЕНЫ (Phase 0, rev.3)

1. ✅ `web/registry/` + 42 JSON скачаны (`tools/fetch-evareg.sh`;
   Sync Block не качали — вне объёма).
2. ✅ Экстрактор пропсов/DOM (`tools/extract-reg.py`) → `web/registry/index.json`
   (сводная таблица RICH/PART/thin + категории).
3. ✅ Каркас дескрипторов + диспетчер `component:` в `index.html`/`kugikiosk.py`
   (handler `kugi` живёт под switch-кнопку режимов; под интерактивные inputs не требуется — rev.14).
4. ✅ Пилоты `progress` + `meter` обкатаны на устройстве (скриншот + пиксельный
   анализ); по пути найден и исправлен баг `bind` для history-массивов.
5. ✅ README: раздел «EVA-UI components» + матрицы пропсов progress/meter.

> Phase 0 закрыта; в Phase 1 закрыты **Level Bars** (rev.4), **Charts**
> (rev.5), **Waveform** (rev.6), **Scope** (rev.7), **Phase Plot** (rev.8),
> **Offset Strips** (rev.9), **Countdown** (rev.10), **Hex Field** (rev.11),
> **Connectors** (rev.12) и **Stat Tile + Status Plate** (rev.13).
> Оставшиеся Display-сущности (badge, card, table, alert) — пустые стабы
> реестра (`files: {}`), вне объёма до появления официальных спек.
> Следующие шаги — по образцу существующих компонентов
> (`_norm_<slug>_props` + пара `build`/`update` (+`resolve`) в `COMPONENTS`,
> CSS через `<link>`, юнит-тесты слайс+шим, деплой/верификация/коммит):
> Интерактивные фазы (inputs + accordion/collapsible/tabs/overlay) исключены
> (rev.14); план закрыт на пассивных компонентах. SPEK-TSX лежат в `/tmp/eva-specs/`
> (извлечены из `web/registry/*.json`, `files[].content`).