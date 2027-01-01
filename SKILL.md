---
name: uidiff
description: Ultra-fast native agent-first visual, state, token, lint & motion diff CLI and MCP server (`uidiff`, written in Blood). Supports OKLab perceptual diff, Figma-to-UI `--layout-only` Sobel comparison, profiles (`strict-ui`, `render-tolerant`, `relaxed`; aliases `cross-backend`, `cross-framework`), `--align viewport|content` (default `viewport`, alias `--crop-to-content`), `--ignore-rect`, `states` (hover/press/focus/disabled/mouse-ring-leak), `motion`/`sequence` (dirs & `.mp4`/`.webm` + `keyframes.png` + teleport/stutter detection), `tokens` (OKLab palette + WCAG 2.1 + APCA W3 Lc), reference-free `inspect` UI lint, and native `uidiff mcp` stdio JSON-RPC server.
---

# `uidiff` — Agent-First Visual, State, Token, Lint & Motion Diff

Zero-dependency native binary (`npx @porabuild/uidiff` or installed `uidiff`, `v1.2.5`, built with Blood `0.0.30`). Sub-20ms CLI (`~9.5ms` warm MCP), `schema_version: 2` structured JSON with `analysis` provenance fingerprints, Set-of-Mark `boxes.png`, zoomed `crops.png`, `keyframes.png`, focused `regions[]` sub-diffs, and actionable `fix_hint` prescriptions on every finding.

## Quick Commands

### 1. Screenshot Compare (`uidiff <ref> <after>`)
```sh
uidiff ref.png after.png --profile strict-ui --out /tmp/uidiff/pair
```
- **Profiles (`--profile`):** `default` (1px fg AA), `strict-ui` (1px borders/seams/corner bleed and faint tints, `aa_radius=0`, `min_px=4`, `oklab_thresh=2.5`), `render-tolerant` (2px font/rasterizer tolerance across OS, GPU backends, or frameworks while keeping viewport coordinates intact), `relaxed` (quietest UI-test profile: 3px AA/hinting tolerance, `diff_thresh=30`, `min_px=36`, ignores `RENDER_ONLY` text-smoothing boxes while catching real `MISSING`/`EXTRA`/`SHIFTED`/color/size regressions at viewport coordinates). Legacy aliases: `cross-backend` -> `render-tolerant`, `cross-framework` -> `--profile render-tolerant --align content`.
- **Dark-Mode / Perceptual Color Threshold (`--oklab-thresh`):** `strict-ui` already uses `2.5`. With other profiles, add `--oklab-thresh 2.5` when comparing subtle dark-mode surfaces or tinted elements whose RGB channel delta is below `--diff-thresh` (e.g. `#0b0b11` vs `#121217`). Pair compare also emits `BG_DRIFT` automatically whenever page background drifts by `oklab_dE >= 2.0`.
- **Alignment (`--align`), Design-to-UI & Masking:** `--align viewport` (default — preserves exact viewport coordinates and `--ref-tree`/`--after-tree` control mapping so real position errors stay visible) vs `--align content` (alias `--crop-to-content` — trims uniform bg and center-aligns differently framed references such as Figma/design exports), `--layout-only` (Sobel structural silhouette diff ignoring copy/photos/themes), repeatable `--ignore-rect X,Y,W,H`.
- **Reading the list:** every region is printed, up to `--max-regions` (default 200, `0` = all). Each line starts with the change to make. `x7 … at: #12(…) #13(…)` means seven regions need that same change, usually one CSS token. Per-region metrics are in `summary.json`. `RENDER_ONLY` regions at the end differ only in text smoothing, so skip them unless you are matching font rendering. They still count in `CHANGED`.
- **Reading a strict PASS:** a `FAINT` line under `PASS` means pixels still differ below the limits and lists `change color #after to #ref` for the main ones. Fix them if you need an exact match; without that line the images are identical.
- **Fast fix loop:** (1) run uidiff and read the text first; (2) map every line to a CSS value and edit them all in one pass; (3) rerun. Colors are read from the least blurred pixels and normally are the exact CSS values, so do not write your own pixel reader to confirm them. Open `crops.png` only for lines that say to look. Stop at `PASS` with no `FAINT` line.
- **Reading the fix:** `size differs … letter-spacing/width`, `font-size/element size` or `height/line-height` means resize, `move left/right and/or up/down Npx (dx=…,dy=…)` is the move to make (the `dx`/`dy` fields in JSON, tables and crop labels are the measured offset, so their sign is the opposite), `change color #after to #ref` means recolor, `change border color` means a border, outline or thin line has the wrong color, not the fill, `corner radius differs` means border-radius, `shadow or glow differs` means box-shadow, `shape or line thickness differs … most changed pixels are #after, should be #ref` means a border, ring or stroke got thicker or thinner, `close gap/seam` means a solid surface has a hole. `no clear size, position or color change` means look at the crop.
- **DOM/A11y Control Trees, Viewport Crop Rebasing, Focused Regions & Provenance Trends:** `--ref-tree ref.json --after-tree after.json --scale <DPR> [--tree-space crop|viewport]` (use `--tree-space viewport` with `--crop`/`--ref-crop`/`--after-crop` to clip and rebase full-page CSS coordinates to the cropped image), repeatable `--region-group id[:role:anchor]:lbl1,lbl2` or `--region-groups FILE` (isolates named control groups into independent `regions[]` with `containing_box_id`, stable `history_key`, per-region trends, and `<out>/regions/<id>/` artifacts without altering full-frame metrics), and `--previous prev/summary.json [--fail-on-regression]` (verifies `analysis` fingerprint — version, `algo_rev`, canonical profile, align, `tree_space`, scale, thresholds/crop/ignores, and tree hash — and reports exact incomparability reasons).

### 2. Batch Directory Triage (`uidiff batch <ref-dir> <after-dir>`)
```sh
uidiff batch ref-dir/ after-dir/ --profile render-tolerant --after-prefix focused- --format github-summary --out /tmp/uidiff/batch --jobs 3 --top-fail 8
```

### 3. Interactive States (`uidiff states` — reference-free)
```sh
uidiff states --rest rest.png --hover hover.png --pressed press.png --focus focus.png --click-after click.png --disabled-rest d-rest.png --disabled-hover d-hover.png --target 100,80,180,40 --scale 2 [--focus-inset N] --fail-on any
```
Checks `HOVER_LIVENESS`, `HOVER_NO_SIBLING_SHIFT`, `PRESS_LIVENESS`, `PRESS_DISTINCT_FROM_HOVER`, `KEYBOARD_FOCUS_VISIBLE`, `MOUSE_FOCUS_RING_LEAK` (both outer ring and inset focus wash via `--focus-inset`), and `DISABLED_SILENCE`.

### 4. Motion & Animation Sequences (`uidiff motion` / `uidiff sequence`)
Accepts frame directories **or** `.mp4`/`.webm`/`.mov`/`.gif` (via `ffmpeg`):
```sh
uidiff motion recording.mp4 --fps 60 --max-jump 15 --out /tmp/uidiff/motion --fail-on any
uidiff sequence ref-frames/ after-frames/ --normalize-progress --fps 60 --min-iou 0.90 --out /tmp/uidiff/seq
```
Reports `duration_ms`, `start_delay_ms`, `moving_frames`, `stutter_frames`, `settle_frame`, `teleport_count`, and writes one compact **`keyframes.png`** (`START`, `MID`, `PEAK`/`TELEPORT`, `SETTLE`).

### 5. Color Tokens, Per-Control Color Audit & Contrast (`uidiff tokens <ref.png> [after.png]`)
```sh
uidiff tokens design.png app.png --ref-tree ref.json --after-tree after.json --scale 2 [--tree-space crop|viewport] --fail-on color
```
Extracts 5-bit OKLab surface, accent, and ink palettes with **WCAG 2.1 ratio + APCA W3 0.0.98G-4g ($L_c$)** scores and flags `BG_DRIFT`, `TOKEN_DRIFT`, `EXTRA_TOKEN`, and `CONTRAST_LOW` (also exposed in pair mode via additive `contrast_status` + `contrast_findings` with `inherited` vs `introduced` origin). When `--ref-tree` and `--after-tree` are passed, audits every matched control's own **background, core text/icon ink, and 1–2px border** (including circular rims) independently of layout shifts (`CONTROL_BG_DRIFT`, `CONTROL_FG_DRIFT`, `CONTROL_BORDER_DRIFT`) and groups recurring theme drifts at the top as **`COLOR_MAP`** (`#after -> #ref` across N controls). Tune sensitivity with `--max-oklab-de F` and gate with `--fail-on none|any|color|bg|token|control|contrast|contrast-introduced` (`color` gates drift only; `any` gates drift or contrast; `contrast` gates any low-contrast finding; `contrast-introduced` gates newly introduced or single-image contrast findings).

### 6. Reference-Free UI Lint (`uidiff inspect <screen.png>`)
```sh
uidiff inspect screen.png --fail-on any
```
Flags `MISSING_BORDER_SIDE`, `EDGE_CLIP`, `VERTICAL_MISALIGN`, and `LOW_CONTRAST` without a reference image.

### 7. Native MCP Stdio Server (`uidiff mcp`)
Pure JSON-RPC 2.0 (`protocolVersion: 2025-03-26`, `v1.2.5`, `~9.5ms` warm latency) exposing `uidiff_compare` (with `ignore_rects`, `crop`, `profile`, `align`, `oklab_thresh`, `tree_space`, `region_groups`, `max_regions`, `include_images`), `uidiff_states` (with `scale`, `focus_inset`), `uidiff_motion`, `uidiff_sequence`, `uidiff_tokens` (with `ref_tree`, `after_tree`, `tree_space`, `scale`, `max_oklab_de`, `ignore_rects`, `out_dir`), and `uidiff_inspect`. Returns `structuredContent` + compact text + optional inline base64 PNG `image` block (`include_images: true`).

## CI Gates & Exit Codes
- `--format compact | json | markdown | github-summary` (`--json` alias).
- Exit codes: `0` pass, `2` regression/threshold failure, `1` CLI/IO error.
- Thresholds: `--fail-on none|missing|any|color|bg|token|control|contrast|contrast-introduced`, `--fail-on-regression`, `--max-mae F`, `--max-oklab-de F`, `--min-iou F`, `--max-missing N`, `--max-extra N`, `--max-shifted N`, `--max-diff-px N`, `--max-jump PX`.
