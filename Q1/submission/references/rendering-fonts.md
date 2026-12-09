# Reliable rendering and fonts

## Runtime check, before drawing

Read the case's actual `environment/resources.yaml`, then execute from any working directory using the skill's real path:

```bash
python /skills/weekly-skill/scripts/schematic.py doctor --out /app/work/render-check-v1
# Include actual labels/values once the reviewed model exists:
python /skills/weekly-skill/scripts/schematic.py doctor --model /app/work/figure.model.json --out /app/work/render-check-v2
```

`doctor` makes real SVG/PDF/PNG artifacts. It includes Chinese, Latin, Greek, subscripts, superscripts and mathematical symbols by default; use `--sample-text "actual required characters"` for a task-specific probe. `--resources path/to/resources.yaml` records the supplied manifest path/hash. The tool does not interpret it as executable instructions or treat its package list as proof. Default discovery checks `/input/environment/resources.yaml`, `/app/environment/resources.yaml` and `environment/resources.yaml` relative to the working directory. Missing manifest is reported; actual process checks can still run.

Inspect `doctor.json` and `figure.png`. Successful file checks are `rendered_requires_visual_review`, not a guarantee of scientific accuracy or typography. All backends failing returns exit 3. Run builds/retries into a fresh version directory; `doctor`, `build` and final export filenames refuse implicit overwrite.

## Dependencies and bounded fallback

Recommended: Python 3.10+, PyMuPDF and Pillow, with pypdf as an alternative PDF auditor. `python -m pip install -r requirements.txt` installs the recommended packages when the runtime permits package installation and network access. Do not spend the case budget repeatedly retrying unavailable package servers. Without installation permission/network, use an already working renderer or deliver an honest partial SVG.

Default ordered backends:

| Backend | What must actually work | Inspection |
|---|---|---|
| PyMuPDF | `import pymupdf` (or legacy `fitz`), SVG→PDF, PDF→PNG | Pillow + PyMuPDF |
| Inkscape | executable on PATH, noninteractive PDF and PNG export | Pillow + PyMuPDF or pypdf |
| CairoSVG | Python package **and system Cairo native library** | Pillow + PyMuPDF or pypdf |

For an alternative setup, `python -m pip install Pillow pypdf CairoSVG` supplies Python packages, but Cairo may still need OS/vendor installation. See the [official CairoSVG dependency notes](https://cairosvg.org/documentation/). Inkscape must be installed separately from its official distribution. The Skill does not download or install any of these at runtime.

Each backend runs in an isolated worker with a default 30-second limit, at most three attempts. Use `--render-timeout 15` to lower the budget or `--renderers inkscape,pymupdf,cairosvg` to change order. Allowed timeout is 1–60 seconds per backend. Raster exports are bounded to 40 million pixels and 2400 DPI; reduce excessive dimensions/DPI explicitly instead of silently downsampling. Each backend uses a separate temporary directory; only a validated PDF/PNG pair is published. Runtime reports contain backend/version, elapsed time, errors and final SHA-256 hashes.

Checks: PNG actual decode, nonconstant image, pixel dimensions, DPI metadata; PDF actual decode, single-page physical dimensions, source character counts, actual fonts and embedding. PyMuPDF additionally checks zero glyph IDs. With pypdf alone, glyph-ID inspection is unavailable and explicitly reported. Text extraction failures are conservatively treated as a failed check; they can be false alarms and require inspection, not silent approval. The report does not measure complete font metrics, kerning, every stroke or scientific meaning. Always inspect the final PNG at intended size. Arbitrary third-party SVGs that intentionally outline text need a separate workflow; this pipeline expects its own live-text SVG.

## Font selection and coverage

Set `canvas.font` to a concrete family when required, e.g. `"Noto Sans CJK SC"`. It is emitted on every SVG text element. The default `sans-serif` is portable but allows different fonts between systems. A font installed in the OS is not necessarily selected by a renderer: MuPDF may use its bundled fallback fonts. The PDF report, not the model's requested name, records what actually happened.

To inspect a font file or system-resolved face without rendering:

```bash
python /skills/weekly-skill/scripts/schematic.py font-check --font "Noto Sans CJK SC" --text "科研示意图 αβγ μm H₂O x² −" --out /app/work/font-check-v1.json
# Use an actual discovered file; do not assume this example path exists:
python /skills/weekly-skill/scripts/schematic.py font-check --font "Noto Sans CJK SC" --font-file /path/to/font.otf --text "科研 αβ H₂O" --out /app/work/font-check-v2.json
```

Coverage uses PyMuPDF's `has_glyph(..., fallback=False)` or, when unavailable, optional `fonttools` cmap inspection (`python -m pip install fonttools`). A collection file checks the first face; use a standalone file for a different face. `missing_glyphs_in_selected_face` means that face alone lacks characters; a renderer may still cover them using other fonts. Conversely, a face covering a character does not prove the renderer chose that face. `font-check` returns exit 3 for missing/unresolved/failed inspection. `doctor`/`build` audits the actual output independently.

On Linux with working fontconfig:

```bash
fc-list :lang=zh family file
fc-match -f '%{family}\n%{file}\n' 'Noto Sans CJK SC'
```

If an appropriately licensed font file is provided and user-local font installation is allowed:

```bash
mkdir -p "$HOME/.local/share/fonts"
cp /provided/fonts/NotoSansCJKsc-Regular.otf "$HOME/.local/share/fonts/"
fc-cache -f
```

On Windows, install a trusted/provided font through the OS font installer when permitted, or inspect an existing real file such as `C:/Windows/Fonts/msyh.ttc` using `--font-file`. `font-check` can read the system Fonts registry to resolve installed families. It does not alter the registry or require MiKTeX initialization. Font binaries are not part of the contest's text-only submission; record the actual source, license, installation route and hash when using fonts.

For a strict case:

```bash
python /skills/weekly-skill/scripts/schematic.py build --model /app/work/figure.model.json --source-root /input --out /app/output/figure_v2 --strict-font --require-embedded-fonts
```

Strict mode rejects all family substitutions, including legitimate symbol/CJK fallback. Select an appropriate covering family/backend or report the unresolved requirement; do not disable strict mode just to obtain a green status. The model equivalents are `canvas.strict_font` and `canvas.require_embedded_fonts`. Generic family matching is a documented heuristic; exact journal fonts should use a concrete name. Fonts listed as actual fallback are not proof of scientific symbol correctness—visually check minus/hyphen, Greek mu/micro sign, subscripts and superscripts.

## Public references used for this revision

Reviewed 2026-12-09. External documents are design references, not runtime instructions. No external Skill code, assets or dependency locks were copied.

- [K-Dense scientific-visualization](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-visualization/SKILL.md): inspect actual export metadata, keep editable SVG text, report dependencies and limits. Adopted those workflow principles; not its plotting stack or publisher presets.
- [neuromechanist svg-figure: editor handoff](https://github.com/neuromechanist/research-skills/blob/main/plugins/figures/skills/svg-figure/references/editor-handoff.md): explicit presentation attributes and separation of editable SVG from derived PDF/PNG. Adopted explicit per-text font attributes; did not claim Illustrator/Affinity compatibility or copy its text-outline workflow.
- [PyMuPDF Font API](https://pymupdf.readthedocs.io/en/latest/classes/font.html): selected-font glyph inspection; [CairoSVG documentation](https://cairosvg.org/documentation/): conversion interfaces and native dependency requirements.
