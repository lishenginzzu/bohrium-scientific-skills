#!/usr/bin/env python3
"""
discover_env.py - Probe runtime environment, resources.yaml, fonts, and rendering backends.
Standard-library only; never fabricates unavailable tools or fonts.
"""

import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


CLI_PROBES = [
    "rsvg-convert",
    "inkscape",
    "resvg",
    "chromium",
    "chromium-browser",
    "google-chrome",
    "soffice",
    "libreoffice",
    "pdftoppm",
    "pdftotext",
    "pdfinfo",
    "gs",
    "xelatex",
    "pdflatex",
    "fc-list",
    "tesseract",
    "dot",
]

PY_PROBES = [
    "cairosvg",
    "fitz",
    "PIL",
    "playwright",
    "weasyprint",
    "pypdf",
    "pdfplumber",
    "matplotlib",
    "lxml",
    "svglib",
    "reportlab",
    "yaml",
]

PREFERRED_SANS_FONTS = [
    "Arial",
    "Helvetica",
    "Liberation Sans",
    "DejaVu Sans",
    "Nimbus Sans",
    "FreeSans",
    "Noto Sans",
]

PREFERRED_CJK_FONTS = [
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "Microsoft YaHei",
    "SimHei",
    "PingFang SC",
]


def probe_fonts():
    """Discover installed font families via fc-list when available."""
    fc_list = shutil.which("fc-list")
    if not fc_list:
        return {
            "fontconfig_available": False,
            "families_sample": [],
            "recommended_sans": "DejaVu Sans, Arial, Helvetica, sans-serif",
            "recommended_cjk": "Noto Sans CJK SC, Microsoft YaHei, DejaVu Sans, sans-serif",
            "matched_sans": [],
            "matched_cjk": [],
        }

    try:
        proc = subprocess.run(
            [fc_list, ":", "family"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        raw_lines = proc.stdout.splitlines() if proc.returncode == 0 else []
    except Exception:
        raw_lines = []

    families = sorted(
        {
            part.strip()
            for line in raw_lines
            for part in line.split(",")
            if part.strip()
        }
    )
    lower_map = {f.lower(): f for f in families}

    matched_sans = [lower_map[f.lower()] for f in PREFERRED_SANS_FONTS if f.lower() in lower_map]
    matched_cjk = [lower_map[f.lower()] for f in PREFERRED_CJK_FONTS if f.lower() in lower_map]

    sans_stack = ", ".join((matched_sans[:3] or ["DejaVu Sans", "Arial", "Helvetica"]) + ["sans-serif"])
    cjk_primary = matched_cjk[:2] or ["Noto Sans CJK SC", "WenQuanYi Zen Hei"]
    cjk_fallback = matched_sans[:2] or ["DejaVu Sans"]
    cjk_stack = ", ".join(cjk_primary + cjk_fallback + ["sans-serif"])

    return {
        "fontconfig_available": True,
        "total_families": len(families),
        "families_sample": families[:40],
        "matched_sans": matched_sans,
        "matched_cjk": matched_cjk,
        "recommended_sans": sans_stack,
        "recommended_cjk": cjk_stack,
    }


def read_resources_yaml(candidate_paths):
    """Locate and read environment/resources.yaml if present."""
    for p in candidate_paths:
        path = Path(p)
        if path.is_file():
            try:
                return {
                    "found": True,
                    "path": str(path),
                    "content": path.read_text(encoding="utf-8", errors="replace"),
                }
            except Exception as exc:
                return {"found": True, "path": str(path), "error": str(exc)}
    return {"found": False, "path": None, "content": None}


def pick_best_renderers(cli_found, py_found):
    """Rank available SVG -> PNG and SVG -> PDF backends."""
    png_order = []
    pdf_order = []

    if cli_found.get("rsvg-convert"):
        png_order.append("rsvg-convert")
        pdf_order.append("rsvg-convert")
    if py_found.get("cairosvg"):
        png_order.append("cairosvg")
        pdf_order.append("cairosvg")
    if cli_found.get("inkscape"):
        png_order.append("inkscape")
        pdf_order.append("inkscape")
    if cli_found.get("resvg"):
        png_order.append("resvg")
    if py_found.get("playwright"):
        png_order.append("playwright")
        pdf_order.append("playwright")
    if cli_found.get("soffice") or cli_found.get("libreoffice"):
        pdf_order.append("libreoffice")
        if cli_found.get("pdftoppm"):
            png_order.append("libreoffice+pdftoppm")
    if py_found.get("fitz"):
        png_order.append("pymupdf")
        pdf_order.append("pymupdf")

    return {"svg_to_png": png_order, "svg_to_pdf": pdf_order}


def main():
    parser = argparse.ArgumentParser(description="Probe runtime tools, fonts, and resources.yaml.")
    parser.add_argument("--resources-yaml", default="", help="Optional explicit path to resources.yaml")
    parser.add_argument("--out", default="", help="Optional path to write JSON report")
    args = parser.parse_args()

    cli_found = {cmd: shutil.which(cmd) for cmd in CLI_PROBES}
    py_found = {mod: (importlib.util.find_spec(mod) is not None) for mod in PY_PROBES}

    yaml_candidates = [
        args.resources_yaml,
        "environment/resources.yaml",
        "/app/environment/resources.yaml",
        "/input/environment/resources.yaml",
        "/input/resources.yaml",
        "/app/resources.yaml",
        "/environment/resources.yaml",
        str(Path(__file__).resolve().parent.parent / "environment" / "resources.yaml"),
    ]
    yaml_candidates = [c for c in yaml_candidates if c]

    report = {
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "cwd": os.getcwd(),
        "cli_tools": {k: v for k, v in cli_found.items() if v},
        "cli_missing": [k for k, v in cli_found.items() if not v],
        "python_packages": {k: v for k, v in py_found.items() if v},
        "python_missing": [k for k, v in py_found.items() if not v],
        "fonts": probe_fonts(),
        "recommended_renderers": pick_best_renderers(cli_found, py_found),
        "resources_yaml": read_resources_yaml(yaml_candidates),
    }

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
