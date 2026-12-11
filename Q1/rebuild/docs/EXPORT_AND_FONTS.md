# Export Specifications & Font Management

## 1. Journal Presets (`presets/journal_presets.json`)

| Preset Key | Target Venue | Print Width | Min Print Font | Raster DPI | Preferred Formats |
| --- | --- | --- | --- | --- | --- |
| `nature_single` | Nature Single Column | 89 mm | 5.0 pt | 300–600 | SVG, PDF, PNG |
| `nature_double` | Nature Double Column | 183 mm | 5.5 pt | 300–600 | SVG, PDF, PNG |
| `science_double` | Science Full Width | 184 mm | 6.0 pt | 300–600 | SVG, PDF, EPS, PNG |
| `cell_full` | Cell Full Width | 174 mm | 6.0 pt | 300–600 | SVG, PDF, TIFF, PNG |
| `pnas_double` | PNAS Two Column | 178 mm | 6.0 pt | 300–600 | SVG, PDF, PNG |
| `ieee_double` | IEEE Two Column | 181 mm | 7.0 pt | 300–600 | SVG, PDF, EPS, PNG |
| `grant_proposal` | NSFC / NIH Grant | 165 mm | 7.0 pt | 300 | SVG, PDF, PNG |
| `slide_16_9` | Academic Defense 16:9 | 338.7 mm | 11.0 pt | 150–300 | SVG, PNG, PDF |

### Print Font Size Calculation
When an SVG of `viewBox` width $W_{\text{px}}$ is printed at physical width $W_{\text{mm}}$, an SVG font size $f_{\text{px}}$ prints at:

$$f_{\text{pt}} = f_{\text{px}} \times \frac{W_{\text{mm}}}{W_{\text{px}}} \times 2.83465$$

For example, in `nature_double` ($W_{\text{mm}} = 183\text{ mm}$, $W_{\text{px}} = 1080\text{ px}$), an SVG `font-size="12.5"` renders at $\approx 6.0\text{ pt}$ (safely above Nature's 5.5 pt minimum). `audit_schematic.py` checks this automatically.

## 2. Font Discovery & Installation

Headless Linux containers rarely ship proprietary fonts like `Arial` or `Helvetica`. Always run `scripts/discover_env.py` first to inspect installed font families via `fc-list`.

- **Recommended Open-Source Substitutes**:
  - Latin Sans-Serif: `Liberation Sans` (metric-compatible with Arial), `DejaVu Sans`, `Noto Sans`.
  - Chinese / CJK: `Noto Sans CJK SC`, `Source Han Sans SC`, `WenQuanYi Zen Hei`.
- **Installing Fonts on Debian/Ubuntu**:
  ```bash
  sudo apt-get update && sudo apt-get install -y \
    fonts-liberation fonts-dejavu-core fonts-noto-cjk fontconfig
  fc-cache -fv
  ```
- **Applying Discovered Fonts**:
  Pass `--font-family "<recommended_sans or recommended_cjk>"` to `compile_schematic.py`, or run a `set_font_family` operation via `patch_svg.py` when editing an existing SVG.

## 3. SVG Layer Structure (Inkscape & Illustrator Compatible)

Every compiled SVG organizes vector objects into 7 semantic layers in strict back-to-front order:
1. `layer-background` — canvas backdrop
2. `layer-panels` — multi-panel frames & panel letters (`A`, `B`, `C`)
3. `layer-compartments` — nested biological compartments / system containers
4. `layer-edges` — semantic arrows, T-bars, catalysis circles, and edge labels
5. `layer-nodes` — shapes and multi-line `<tspan>` editable text
6. `layer-annotations` — figure title, subtitle, scale bars, and callouts
7. `layer-legend` — data-synchronized node category and edge relation legend

All text remains true `<text>` / `<tspan>` elements (never converted to outlines or embedded rasters), enabling immediate editing in Inkscape, Adobe Illustrator, or Affinity Designer.
