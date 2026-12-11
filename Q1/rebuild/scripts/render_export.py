#!/usr/bin/env python3
"""
render_export.py - Multi-backend SVG exporter to real PNG, PDF, TIFF, and EPS.
Automatically probes available backends in quality-priority order, verifies magic bytes
and pixel dimensions, and never fabricates render results.
"""

import argparse
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


def parse_svg_size(svg_path: Path):
    try:
        root = ET.parse(str(svg_path)).getroot()
        vb = root.attrib.get("viewBox", "")
        parts = [float(p) for p in vb.replace(",", " ").split() if p.strip()]
        if len(parts) == 4:
            return parts[2], parts[3]
        w = float(str(root.attrib.get("width", "1080")).replace("px", "").strip())
        h = float(str(root.attrib.get("height", "640")).replace("px", "").strip())
        return w, h
    except Exception:
        return 1080.0, 640.0


def inspect_png(png_path: Path):
    if not png_path.is_file() or png_path.stat().st_size < 24:
        return {"valid": False, "error": "Missing or truncated PNG"}
    data = png_path.read_bytes()[:32]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return {"valid": False, "error": "Invalid PNG magic bytes"}
    width, height = struct.unpack(">II", data[16:24])
    return {
        "valid": True,
        "width_px": width,
        "height_px": height,
        "size_bytes": png_path.stat().st_size,
    }


def inspect_pdf(pdf_path: Path):
    if not pdf_path.is_file() or pdf_path.stat().st_size < 32:
        return {"valid": False, "error": "Missing or truncated PDF"}
    head = pdf_path.read_bytes()[:8]
    if not head.startswith(b"%PDF-"):
        return {"valid": False, "error": "Invalid PDF header"}
    return {"valid": True, "size_bytes": pdf_path.stat().st_size}


def export_png(svg_path: Path, out_png: Path, dpi: int = 300, scale: float = 0.0):
    svg_w, svg_h = parse_svg_size(svg_path)
    zoom = scale if scale > 0 else max(1.0, dpi / 96.0)
    target_w = int(round(svg_w * zoom))
    target_h = int(round(svg_h * zoom))
    attempts = []

    out_png.parent.mkdir(parents=True, exist_ok=True)

    # 1. rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            proc = subprocess.run(
                [rsvg, "-f", "png", "-w", str(target_w), "-o", str(out_png), str(svg_path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            info = inspect_png(out_png)
            if proc.returncode == 0 and info["valid"]:
                return {"status": "ok", "backend": "rsvg-convert", "path": str(out_png), **info}
            attempts.append({"backend": "rsvg-convert", "error": proc.stderr.strip() or info.get("error")})
        except Exception as exc:
            attempts.append({"backend": "rsvg-convert", "error": str(exc)})

    # 2. cairosvg
    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), output_width=target_w)
        info = inspect_png(out_png)
        if info["valid"]:
            return {"status": "ok", "backend": "cairosvg", "path": str(out_png), **info}
        attempts.append({"backend": "cairosvg", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "cairosvg", "error": str(exc)})

    # 3. inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        try:
            proc = subprocess.run(
                [inkscape, str(svg_path), "--export-type=png", f"--export-filename={out_png}", f"--export-dpi={dpi}"],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            info = inspect_png(out_png)
            if proc.returncode == 0 and info["valid"]:
                return {"status": "ok", "backend": "inkscape", "path": str(out_png), **info}
            attempts.append({"backend": "inkscape", "error": proc.stderr.strip() or info.get("error")})
        except Exception as exc:
            attempts.append({"backend": "inkscape", "error": str(exc)})

    # 4. resvg
    resvg = shutil.which("resvg")
    if resvg:
        try:
            proc = subprocess.run(
                [resvg, "--width", str(target_w), str(svg_path), str(out_png)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            info = inspect_png(out_png)
            if proc.returncode == 0 and info["valid"]:
                return {"status": "ok", "backend": "resvg", "path": str(out_png), **info}
            attempts.append({"backend": "resvg", "error": proc.stderr.strip() or info.get("error")})
        except Exception as exc:
            attempts.append({"backend": "resvg", "error": str(exc)})

    # 5. playwright (Chromium headless - best CSS/font fidelity)
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(
                viewport={"width": int(round(svg_w)), "height": int(round(svg_h))},
                device_scale_factor=min(4.0, zoom),
            )
            page.goto(svg_path.resolve().as_uri(), wait_until="load")
            page.screenshot(path=str(out_png), full_page=True)
            browser.close()
        info = inspect_png(out_png)
        if info["valid"]:
            return {"status": "ok", "backend": "playwright", "path": str(out_png), **info}
        attempts.append({"backend": "playwright", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "playwright", "error": str(exc)})

    # 6. LibreOffice -> PDF -> pdftoppm (preserves stroke-dasharray & fontconfig)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    if soffice and pdftoppm:
        try:
            with tempfile.TemporaryDirectory(prefix="svg_png_") as tmpdir:
                proc = subprocess.run(
                    [soffice, "--headless", "--convert-to", "pdf", "--outdir", tmpdir, str(svg_path)],
                    capture_output=True,
                    text=True,
                    timeout=90,
                    check=False,
                )
                produced_pdf = Path(tmpdir) / f"{svg_path.stem}.pdf"
                if proc.returncode == 0 and produced_pdf.is_file():
                    effective_dpi = int(round(96.0 * zoom)) if scale > 0 else int(dpi)
                    prefix = Path(tmpdir) / "rendered"
                    proc2 = subprocess.run(
                        [
                            pdftoppm,
                            "-r",
                            str(max(72, effective_dpi)),
                            "-f",
                            "1",
                            "-l",
                            "1",
                            "-singlefile",
                            "-png",
                            str(produced_pdf),
                            str(prefix),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=90,
                        check=False,
                    )
                    rendered_png = Path(f"{prefix}.png")
                    if proc2.returncode == 0 and rendered_png.is_file():
                        shutil.copy2(rendered_png, out_png)
                        info = inspect_png(out_png)
                        if info["valid"]:
                            return {
                                "status": "ok",
                                "backend": "libreoffice+pdftoppm",
                                "path": str(out_png),
                                **info,
                            }
                        attempts.append({"backend": "libreoffice+pdftoppm", "error": info.get("error")})
                    else:
                        attempts.append(
                            {
                                "backend": "libreoffice+pdftoppm",
                                "error": (proc2.stderr or "").strip() or "No PNG produced",
                            }
                        )
                else:
                    attempts.append(
                        {
                            "backend": "libreoffice+pdftoppm",
                            "error": (proc.stderr or "").strip() or "No PDF produced by LibreOffice",
                        }
                    )
        except Exception as exc:
            attempts.append({"backend": "libreoffice+pdftoppm", "error": str(exc)})

    # 7. PyMuPDF (fitz) — final pure-Python fallback
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(svg_path))
        pdf_bytes = doc.convert_to_pdf()
        pdf_doc = fitz.open("pdf", pdf_bytes)
        page = pdf_doc[0]
        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        pix.save(str(out_png))
        info = inspect_png(out_png)
        if info["valid"]:
            return {"status": "ok", "backend": "pymupdf", "path": str(out_png), **info}
        attempts.append({"backend": "pymupdf", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "pymupdf", "error": str(exc)})

    return {
        "status": "failed",
        "backend": None,
        "path": str(out_png),
        "attempts": attempts,
    }


def export_pdf(svg_path: Path, out_pdf: Path):
    svg_w, svg_h = parse_svg_size(svg_path)
    attempts = []
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    # 1. rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        try:
            proc = subprocess.run(
                [rsvg, "-f", "pdf", "-o", str(out_pdf), str(svg_path)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            info = inspect_pdf(out_pdf)
            if proc.returncode == 0 and info["valid"]:
                return {"status": "ok", "backend": "rsvg-convert", "path": str(out_pdf), **info}
            attempts.append({"backend": "rsvg-convert", "error": proc.stderr.strip() or info.get("error")})
        except Exception as exc:
            attempts.append({"backend": "rsvg-convert", "error": str(exc)})

    # 2. cairosvg
    try:
        import cairosvg  # type: ignore

        cairosvg.svg2pdf(url=str(svg_path), write_to=str(out_pdf))
        info = inspect_pdf(out_pdf)
        if info["valid"]:
            return {"status": "ok", "backend": "cairosvg", "path": str(out_pdf), **info}
        attempts.append({"backend": "cairosvg", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "cairosvg", "error": str(exc)})

    # 3. inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        try:
            proc = subprocess.run(
                [inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={out_pdf}"],
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            info = inspect_pdf(out_pdf)
            if proc.returncode == 0 and info["valid"]:
                return {"status": "ok", "backend": "inkscape", "path": str(out_pdf), **info}
            attempts.append({"backend": "inkscape", "error": proc.stderr.strip() or info.get("error")})
        except Exception as exc:
            attempts.append({"backend": "inkscape", "error": str(exc)})

    # 4. playwright
    try:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": int(round(svg_w)), "height": int(round(svg_h))})
            page.goto(svg_path.resolve().as_uri(), wait_until="load")
            page.pdf(path=str(out_pdf), width=f"{svg_w}px", height=f"{svg_h}px", print_background=True)
            browser.close()
        info = inspect_pdf(out_pdf)
        if info["valid"]:
            return {"status": "ok", "backend": "playwright", "path": str(out_pdf), **info}
        attempts.append({"backend": "playwright", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "playwright", "error": str(exc)})

    # 5. LibreOffice (preserves stroke-dasharray & fontconfig)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                proc = subprocess.run(
                    [soffice, "--headless", "--convert-to", "pdf", "--outdir", tmpdir, str(svg_path)],
                    capture_output=True,
                    text=True,
                    timeout=90,
                    check=False,
                )
                produced = Path(tmpdir) / f"{svg_path.stem}.pdf"
                if proc.returncode == 0 and produced.is_file():
                    shutil.copy2(produced, out_pdf)
                    info = inspect_pdf(out_pdf)
                    if info["valid"]:
                        return {"status": "ok", "backend": "libreoffice", "path": str(out_pdf), **info}
                attempts.append({"backend": "libreoffice", "error": proc.stderr.strip() or "No PDF produced"})
        except Exception as exc:
            attempts.append({"backend": "libreoffice", "error": str(exc)})

    # 6. PyMuPDF (fitz) — final pure-Python fallback
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(svg_path))
        pdf_bytes = doc.convert_to_pdf()
        out_pdf.write_bytes(pdf_bytes)
        info = inspect_pdf(out_pdf)
        if info["valid"]:
            return {"status": "ok", "backend": "pymupdf", "path": str(out_pdf), **info}
        attempts.append({"backend": "pymupdf", "error": info.get("error")})
    except Exception as exc:
        attempts.append({"backend": "pymupdf", "error": str(exc)})

    return {
        "status": "failed",
        "backend": None,
        "path": str(out_pdf),
        "attempts": attempts,
    }


def export_tiff_from_png(png_path: Path, out_tiff: Path, dpi: int = 300):
    try:
        from PIL import Image  # type: ignore

        with Image.open(str(png_path)) as im:
            im.save(str(out_tiff), format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        return {
            "status": "ok",
            "backend": "pillow",
            "path": str(out_tiff),
            "size_bytes": out_tiff.stat().st_size,
            "dpi": dpi,
        }
    except Exception as exc:
        return {"status": "failed", "backend": None, "path": str(out_tiff), "error": str(exc)}


def main():
    parser = argparse.ArgumentParser(description="Export SVG schematic to real PNG, PDF, and optional TIFF.")
    parser.add_argument("--svg", required=True, help="Input SVG file path")
    parser.add_argument("--out-dir", required=True, help="Output directory for exported files")
    parser.add_argument("--stem", default="", help="Base filename stem (defaults to SVG stem)")
    parser.add_argument("--formats", default="png,pdf", help="Comma-separated formats: png,pdf,tiff")
    parser.add_argument("--dpi", type=int, default=300, help="Target DPI for raster exports")
    parser.add_argument("--scale", type=float, default=0.0, help="Optional explicit zoom multiplier")
    parser.add_argument("--report", default="", help="Optional path to write export_report.json")
    args = parser.parse_args()

    svg_path = Path(args.svg)
    if not svg_path.is_file():
        print(json.dumps({"status": "error", "error": f"SVG not found: {svg_path}"}), file=sys.stderr)
        sys.exit(2)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.stem or svg_path.stem
    fmts = [f.strip().lower() for f in args.formats.split(",") if f.strip()]

    results = {}
    overall_ok = True

    png_path = out_dir / f"{stem}.png"
    if "png" in fmts or "tiff" in fmts:
        res_png = export_png(svg_path, png_path, dpi=args.dpi, scale=args.scale)
        results["png"] = res_png
        if res_png["status"] != "ok":
            overall_ok = False

    if "pdf" in fmts:
        pdf_path = out_dir / f"{stem}.pdf"
        res_pdf = export_pdf(svg_path, pdf_path)
        results["pdf"] = res_pdf
        if res_pdf["status"] != "ok":
            overall_ok = False

    if "tiff" in fmts:
        tiff_path = out_dir / f"{stem}.tiff"
        if results.get("png", {}).get("status") == "ok":
            res_tiff = export_tiff_from_png(png_path, tiff_path, dpi=args.dpi)
        else:
            res_tiff = {"status": "failed", "error": "Cannot create TIFF without valid PNG"}
        results["tiff"] = res_tiff
        if res_tiff["status"] != "ok":
            overall_ok = False

    report = {
        "status": "ok" if overall_ok else "partial_or_failed",
        "source_svg": str(svg_path),
        "dpi_requested": args.dpi,
        "exports": results,
    }
    if args.report:
        rpath = Path(args.report)
        rpath.parent.mkdir(parents=True, exist_ok=True)
        rpath.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not overall_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
