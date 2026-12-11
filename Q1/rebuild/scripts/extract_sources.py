#!/usr/bin/env python3
"""
extract_sources.py - Inspect /input/case.json, task.md, PDFs, tables, text, and SVGs
into a grounded source index without fabricating content.
"""

import argparse
import csv
import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


TEXT_EXTS = {".txt", ".md", ".yaml", ".yml", ".tex", ".bib"}
TABLE_EXTS = {".csv", ".tsv"}


def extract_pdf_text(pdf_path: Path, max_chars: int = 40000):
    """Extract page-indexed text from PDF using available local tools."""
    # 1. Try PyMuPDF (fitz)
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = []
        total = 0
        for idx, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if total + len(text) > max_chars:
                text = text[: max(0, max_chars - total)] + "\n[TRUNCATED]"
            pages.append({"page": idx, "text": text})
            total += len(text)
            if total >= max_chars:
                break
        return {
            "backend": "pymupdf",
            "page_count": len(doc),
            "pages": pages,
            "status": "ok",
        }
    except Exception:
        pass

    # 2. Try pdfplumber
    try:
        import pdfplumber  # type: ignore

        pages = []
        total = 0
        with pdfplumber.open(str(pdf_path)) as pdf:
            page_count = len(pdf.pages)
            for idx, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                if total + len(text) > max_chars:
                    text = text[: max(0, max_chars - total)] + "\n[TRUNCATED]"
                pages.append({"page": idx, "text": text})
                total += len(text)
                if total >= max_chars:
                    break
        return {
            "backend": "pdfplumber",
            "page_count": page_count,
            "pages": pages,
            "status": "ok",
        }
    except Exception:
        pass

    # 3. Try pypdf
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(pdf_path))
        pages = []
        total = 0
        for idx, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if total + len(text) > max_chars:
                text = text[: max(0, max_chars - total)] + "\n[TRUNCATED]"
            pages.append({"page": idx, "text": text})
            total += len(text)
            if total >= max_chars:
                break
        return {
            "backend": "pypdf",
            "page_count": len(reader.pages),
            "pages": pages,
            "status": "ok",
        }
    except Exception:
        pass

    # 4. Try pdftotext CLI
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        try:
            proc = subprocess.run(
                [pdftotext, "-layout", str(pdf_path), "-"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                raw = proc.stdout
                split_pages = raw.split("\f")
                pages = []
                total = 0
                for idx, chunk in enumerate(split_pages, start=1):
                    text = chunk.strip()
                    if not text and idx == len(split_pages):
                        continue
                    if total + len(text) > max_chars:
                        text = text[: max(0, max_chars - total)] + "\n[TRUNCATED]"
                    pages.append({"page": idx, "text": text})
                    total += len(text)
                    if total >= max_chars:
                        break
                return {
                    "backend": "pdftotext",
                    "page_count": len(pages),
                    "pages": pages,
                    "status": "ok",
                }
        except Exception as exc:
            return {"backend": "pdftotext", "status": "error", "error": str(exc)}

    return {
        "backend": None,
        "status": "unavailable",
        "error": "No PDF text extractor (pymupdf, pdfplumber, pypdf, pdftotext) found.",
    }


def extract_table(path: Path, max_rows: int = 200):
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        headers = reader.fieldnames or []
        for idx, row in enumerate(reader, start=1):
            if idx > max_rows:
                break
            rows.append({"row_index": idx, "data": row})
    return {
        "headers": headers,
        "row_count_sampled": len(rows),
        "rows": rows,
        "status": "ok",
    }


def extract_svg_inventory(path: Path):
    """Parse an existing SVG to inspect layers, IDs, text elements, and viewBox for source-preserving edits."""
    try:
        tree = ET.parse(str(path))
        root = tree.getroot()
    except Exception as exc:
        return {"status": "error", "error": str(exc)}

    def local_tag(tag):
        return tag.split("}", 1)[-1] if "}" in tag else tag

    layers = []
    text_items = []
    element_ids = []

    for elem in root.iter():
        tag = local_tag(elem.tag)
        eid = elem.attrib.get("id")
        if eid:
            element_ids.append({"id": eid, "tag": tag})
        if tag == "g" and (eid or elem.attrib.get("{http://www.inkscape.org/namespaces/inkscape}label")):
            layers.append(
                {
                    "id": eid,
                    "inkscape_label": elem.attrib.get("{http://www.inkscape.org/namespaces/inkscape}label"),
                    "child_count": len(list(elem)),
                }
            )
        if tag == "text":
            full_text = "".join(elem.itertext()).strip()
            if full_text:
                text_items.append(
                    {
                        "id": eid,
                        "text": full_text,
                        "x": elem.attrib.get("x"),
                        "y": elem.attrib.get("y"),
                        "font_size": elem.attrib.get("font-size"),
                    }
                )

    return {
        "status": "ok",
        "viewBox": root.attrib.get("viewBox"),
        "width": root.attrib.get("width"),
        "height": root.attrib.get("height"),
        "layer_count": len(layers),
        "layers": layers[:80],
        "text_count": len(text_items),
        "texts": text_items[:150],
        "id_count": len(element_ids),
    }


def inspect_file(path: Path, base_dir: Path, max_text_chars: int):
    rel = str(path.relative_to(base_dir)).replace("\\", "/")
    ext = path.suffix.lower()
    entry = {
        "relative_path": rel,
        "absolute_path": str(path),
        "size_bytes": path.stat().st_size,
        "extension": ext,
    }

    if ext == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            entry["kind"] = "json"
            entry["top_keys"] = list(data.keys()) if isinstance(data, dict) else f"list[{len(data)}]"
            raw = json.dumps(data, ensure_ascii=False, indent=2)
            entry["preview"] = raw[:max_text_chars]
            entry["truncated"] = len(raw) > max_text_chars
            entry["status"] = "ok"
        except Exception as exc:
            entry["kind"] = "json"
            entry["status"] = "error"
            entry["error"] = str(exc)
    elif ext in TEXT_EXTS:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        entry["kind"] = "text"
        entry["line_count"] = len(text.splitlines())
        entry["preview"] = text[:max_text_chars]
        entry["truncated"] = len(text) > max_text_chars
        entry["status"] = "ok"
    elif ext in TABLE_EXTS:
        entry["kind"] = "table"
        entry.update(extract_table(path))
    elif ext == ".pdf":
        entry["kind"] = "pdf"
        entry.update(extract_pdf_text(path, max_chars=max_text_chars))
    elif ext == ".svg":
        entry["kind"] = "svg"
        entry.update(extract_svg_inventory(path))
    else:
        entry["kind"] = "binary_or_other"
        entry["status"] = "metadata_only"

    return entry


def main():
    parser = argparse.ArgumentParser(description="Extract grounded source index from an input directory.")
    parser.add_argument("--input-dir", required=True, help="Directory containing case.json, task.md, and source materials")
    parser.add_argument("--out", required=True, help="Output path for source_index.json")
    parser.add_argument("--max-chars", type=int, default=25000, help="Max text chars per file preview")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    if not input_dir.exists():
        print(json.dumps({"error": f"Input directory not found: {input_dir}"}), file=sys.stderr)
        sys.exit(2)

    files = sorted(p for p in input_dir.rglob("*") if p.is_file())
    records = [inspect_file(p, input_dir, args.max_chars) for p in files]

    case_contract = None
    case_json_path = input_dir / "case.json"
    if case_json_path.is_file():
        try:
            case_data = json.loads(case_json_path.read_text(encoding="utf-8-sig"))
            case_contract = {
                "case_id": case_data.get("case_id") or case_data.get("id"),
                "output_contract": case_data.get("output_contract"),
                "top_level_keys": list(case_data.keys()),
            }
        except Exception as exc:
            case_contract = {"error": str(exc)}

    result = {
        "input_dir": str(input_dir),
        "file_count": len(records),
        "case_contract_summary": case_contract,
        "files": records,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Indexed {len(records)} files -> {out_path}")


if __name__ == "__main__":
    main()
