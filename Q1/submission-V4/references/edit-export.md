# Existing figures and exports

## Source-preserving changes

Inspect existing SVG element IDs, text nodes, groups, transforms and embedded rasters. Preserve the original untouched and edit only requested elements; do not discard unrelated content. If a relation changes, inspect its marker definition and orientation, endpoints and legend. If group membership changes, update the enclosing boundary and route crossing edges. For a raster reference, identify which content is actually reconstructable from evidence; deliver editable reconstruction plus the original reference and clearly label fidelity limitations. Avoid raster images pretending to be editable vectors.

The JSON model is one reproducible editing path. It cannot round-trip every external SVG; manual XML editing is appropriate. Export all versions from the exact final source, not from a separate drawing implementation. Run a diff of model values/source hashes and record semantic versus cosmetic changes.

## Export parameters

`schematic.py build` hands real SVG rendering to an engine in this order: PyMuPDF → Inkscape → CairoSVG. Run `python scripts/schematic.py rendercheck` to see which engines are actually installed before promising PNG/PDF; the exported `qa.json` records the engine used and its warnings. All engines convert from the same SVG source, so never regenerate a preview from a different drawing path.

Check the actual case's physical dimensions, resolution, color profile, font and line width. Default presets are assumptions, not journal rules. For PNG, required pixels = round(mm / 25.4 × DPI). Both pixel count and DPI metadata matter. PDF page dimensions must agree in points; inspect whether fonts are embedded, substituted or converted to paths. Editable text remains in SVG even if a PDF renderer outlines it, but disclose this and follow any required PDF text/font constraint.

Optional Inkscape commands (confirm installed version/help):

```
inkscape figure.svg --export-type=pdf --export-filename=figure.pdf
inkscape figure.svg --export-type=png --export-dpi=300 --export-filename=figure.png
```

Optional CairoSVG: `cairosvg.svg2pdf(url=..., write_to=...)` and `svg2png` with explicitly computed output pixel dimensions. Use Pillow to set actual DPI metadata. TIFF requires Pillow and genuine TIFF encoding; choose RGB/CMYK and compression as required. EPS needs a converter that actually supports it (Inkscape or installed vector tools), followed by opening/rasterizing it. Do not rename an SVG/PNG as another format. CMYK/profile conversion requires a supplied or installed real ICC profile and verification; RGB color strings are not proof of CMYK compliance. Missing profile or font is a declared limitation, not a green check.

## Visual QA and failure triage

Check each requested panel against source, then inspect final-size raster: labels inside nodes, no clipped letters, inhibition clearly distinct from activation, group titles clear of children, connectors clear of unrelated nodes, consistent legend, units legible. A bridge or waypoint may resolve crossings; do not silently remove scientifically required edges. Warn on dense graphs and split panels only when task permits. Source/relationship errors block claiming scientific completion. Layout warnings require inspection; converter failure permits honest SVG-only partial delivery while attempting an installed alternative.

For source conflicts, keep alternate assertions and locators in uncertainty; ask only if the task can wait. Never invent a missing numerical value to complete a legend. Record a rendered export failure verbatim in diagnostics without secrets. A successful shell exit or existing stale preview does not prove the current source was rendered: tie outputs to SHA-256 and remove only temporary files owned by that rendering attempt.
