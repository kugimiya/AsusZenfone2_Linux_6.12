#!/usr/bin/env python3
"""Extract props + DOM-class hints from EVA-UI registry specs -> index.json.

Build-time tool (NOT runtime). Reads web/registry/eva-*.json, parses each
block's TSX for:
  * its `export interface Eva*Props { … }` (prop name / type / required / doc),
  * `export type Eva* = "a" | "b" …` enum aliases (tone/size vocabularies),
  * default values from the component's destructured params,
  * `eu-*` class tokens (DOM-structure hint).

Writes web/registry/index.json — the machine-readable summary used to design
the YAML prop matrix and the per-component validators (Phase 0 of
docs/EVA-UI-COMPONENTS-PLAN.md).

Usage: apps/KugisKiosk/tools/extract-reg.py
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = ROOT / "web" / "registry"

# slug -> category (from the inventory in docs/EVA-UI-COMPONENTS-PLAN.md §2)
CATEGORIES = {
    # Display (7)
    "accordion": "display", "alert": "display", "badge": "display",
    "card": "display", "collapsible": "display", "stat-tile": "display",
    "status-plate": "display",
    # Telemetry (17)
    "area-chart": "telemetry", "bar-chart": "telemetry", "line-chart": "telemetry",
    "hex-field": "telemetry", "connectors": "telemetry", "countdown": "telemetry",
    "flow": "telemetry", "waveform": "telemetry", "progress": "telemetry",
    "meter": "telemetry", "level-bars": "telemetry", "phase-plot": "telemetry",
    "scope": "telemetry", "offset-strips": "telemetry", "system-map": "telemetry",
    "table": "telemetry", "topo-map": "telemetry",
    # Overlay (8)
    "alert-dialog": "overlay", "alert-flash": "overlay", "dialog": "overlay",
    "emergency-hex": "overlay", "emergency": "overlay", "popover": "overlay",
    "toast": "overlay", "tooltip": "overlay",
    # Inputs (9)
    "button": "inputs", "checkbox": "inputs", "input": "inputs", "radio": "inputs",
    "segmented-control": "inputs", "select": "inputs", "slider": "inputs",
    "switch": "inputs", "toggle-group": "inputs",
    # Navigation (1)
    "tabs": "navigation",
}


def tsx_content(reg: dict) -> str:
    for f in reg.get("files", []):
        if str(f.get("path", "")).endswith(".tsx"):
            return f.get("content", "") or ""
    return ""


def parse_enums(tsx: str) -> dict:
    """export type EvaGaugeTone = "mint" | "amber" | … ;"""
    out = {}
    for m in re.finditer(r"export type (Eva\w+)\s*=\s*([^;]+);", tsx):
        name, body = m.group(1), m.group(2)
        vals = [v.strip().strip("\"'").strip() for v in body.split("|")]
        vals = [v for v in vals if v and not v.startswith("{")]
        if vals:
            out[name] = vals
    return out


def parse_props(tsx: str):
    """Return (props, defaults, interfaces) from Eva*Props interface(s) + fn params.

    Handles `export interface EvaXProps { … }` and the `extends Omit<…>` form
    (e.g. EvaStatTileProps extends Omit<HTMLAttributes<…>, …)). Multiple
    interfaces per file are merged (first occurrence of a name wins).
    """
    props = []
    seen = set()
    interfaces = []
    for m in re.finditer(
            r"export interface (Eva\w*Props)\s*(?:extends[^{]*)?\{(.*?)\n\}",
            tsx, re.S):
        interfaces.append(m.group(1))
        pending = []
        for raw in m.group(2).splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("/*") or line.startswith("*"):
                t = re.sub(r"^/\*\*", "", line)
                t = re.sub(r"^/\*", "", t)
                t = re.sub(r"^\*", "", t)
                t = re.sub(r"\*/$", "", t).strip()
                if t:
                    pending.append(t)
                continue
            pm = re.match(r'^(?:"([^"]+)"|([A-Za-z_]\w*))(\?)?\s*:\s*(.*)$', line)
            if pm:
                name = pm.group(1) or pm.group(2)
                if name in seen:
                    pending = []
                    continue
                seen.add(name)
                props.append({
                    "name": name,
                    "type": pm.group(4).rstrip(";").strip(),
                    "required": pm.group(3) != "?",
                    "doc": " ".join(pending).strip(),
                })
                pending = []
    # defaults from the destructured function params
    defaults = {}
    fm = re.search(r"export function Eva\w+\(\s*\{(.*?)\}\s*:\s*Eva\w+Props\s*\)",
                   tsx, re.S)
    if fm:
        for dm in re.finditer(r"([A-Za-z_]\w*)\s*=\s*([^,\n]+)", fm.group(1)):
            defaults[dm.group(1)] = dm.group(2).strip()
    return props, defaults, interfaces


def parse_classes(tsx: str) -> list:
    """All eu-* class tokens appearing anywhere in the TSX (DOM hint)."""
    seen, out = set(), []
    for tok in re.findall(r"eu-[a-z0-9]+(?:-[a-z0-9]+)*", tsx):
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def main() -> int:
    files = sorted(REG.glob("eva-*.json"))
    if not files:
        print(f"no eva-*.json in {REG}; run tools/fetch-evareg.sh first", file=__import__("sys").stderr)
        return 1
    components = {}
    for path in files:
        reg = json.loads(path.read_text())
        name = reg.get("name", path.stem)
        slug = name[len("eva-"):] if name.startswith("eva-") else path.stem
        tsx = tsx_content(reg)
        props, defaults, interfaces = parse_props(tsx)
        for p in props:
            if p["name"] in defaults:
                p["default"] = defaults[p["name"]]
        if not tsx:
            props_source = "@ui-sdk/react (npm pkg; thin manifest)"
        elif props:
            props_source = "inline TSX"
        else:
            props_source = "unrecognized (helper-only TSX, no Eva*Props)"
        components[slug] = {
            "name": name,
            "title": reg.get("title", ""),
            "type": reg.get("type", ""),
            "category": CATEGORIES.get(slug, "unknown"),
            "description": (reg.get("description", "") or "").strip(),
            "propsSource": props_source,
            "interfaces": interfaces,
            "props": props,
            "enums": parse_enums(tsx),
            "classes": parse_classes(tsx),
        }
    index = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://www.ff.bio/r/eva-<slug>.json",
        "count": len(components),
        "components": components,
    }
    out = REG / "index.json"
    out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {out} ({len(components)} components)")
    # quick console summary
    for slug in sorted(components):
        c = components[slug]
        enums = ", ".join(f"{k}={v}" for k, v in c["enums"].items())
        src = {"inline TSX": "RICH", "unrecognized (helper-only TSX, no Eva*Props)": "PART"}.get(c["propsSource"], "thin")
        print(f"  {slug:<20} {c['category']:<10} [{src}] props={len(c['props']):<2} {enums}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())