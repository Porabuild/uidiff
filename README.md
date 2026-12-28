# `uidiff`

<p align="center">
  <strong>Ultra-fast, agent-first visual, structural, state, token, lint &amp; motion diff CLI and MCP server.</strong><br/>
  Built in <a href="https://github.com/anomalyco/blood">Blood</a> &bull; Zero runtime dependencies &bull; Sub-10ms warm MCP &bull; macOS, Linux &amp; Windows &bull; MIT
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Platforms" src="https://img.shields.io/badge/platforms-macOS%20%7C%20Linux%20%7C%20Windows-informational">
  <img alt="MCP" src="https://img.shields.io/badge/MCP-2025--03--26%20stdio-blueviolet">
  <img alt="CLI evals" src="https://img.shields.io/badge/CLI%20evals-20%2F20%20pass-brightgreen">
</p>

`uidiff` turns screenshots, DOM/accessibility trees, interactive state captures, and animation clips (`.mp4`/`.webm`/`.gif` or frame directories) into **compact, deterministic, machine-actionable diagnoses** (`dx`/`dy` shifts, OKLab $\Delta E$, WCAG 2.1 + APCA W3 $L_c$ contrast, heuristic hints, `fix_hint` prescriptions, Set-of-Mark `boxes.png`, zoomed `crops.png`, and `keyframes.png`). Small captures take **4–20 ms**; a busy `2880×1800` pair takes about **0.11 s**, or **0.24 s** with images.

---

## Why We Created `uidiff`

While building cross-platform native GPU + WebAssembly UI component libraries ([BloodHeroUI](https://porabuild.com/bloodheroui)) with autonomous coding agents, we kept seeing vision models struggle with the same UI parity loop when asked to **"compare these two screenshots and fix any bugs"**:

1. **Small defects get lost on busy screens.** Given two real `2880×1800` screenshots, Claude Haiku 5.5 found 11% of planted small defects and Claude Opus 5.6 found 71% ([details](#real-screens-three-repeats)). On simple synthetic screens the flagship models find everything, so the benefit depends on the model and the screen.
2. **Naive pixel diffs (`pixelmatch` / raw MAE) drown agents in false positives.** Cross-OS font hinting (CoreText vs FreeType vs DirectWrite), mismatched Figma export padding, theme color swaps, and dynamic timestamps trigger large red diff clouds without telling the agent *what* broke or *how* to fix it.
3. **Eyeballing produces guesses, not coordinates.** An agent sees *"the number looks slightly left and the button looks dim"*. `uidiff` emits `SHIFTED dx=-48 dy=0 fix:"offset by dx=48,dy=0"` and `change color #3a76e8 to #d91e3e`.
4. **Static 2-image diffs are blind to interactive states and motion.** Mouse-click focus-ring leaks, dead hover/disabled states, and single-frame animation teleports (where start & end frames are identical!) are invisible to a single before/after screenshot.
5. **A passing check needs no screenshots.** It returns a few dozen text tokens, so an agent can skip loading two full images. A failing check adds **numbered boxes + 2×/3× zoomed `[REF | AFTER | 4× DIFF]` crops**.

---

## Visual Examples

### 1. Pair Diff: Set-of-Mark `boxes.png` + Zoomed `crops.png`

One command detects **all four defect classes** inside a dark UI card — missing header icon, extra stray badge, `-48px` interior horizontal shift inside an input container, and primary CTA color drift — in **< 20 ms**:

```sh
npx uidiff ref.png after.png --out ./diff
```

Compact agent-first stdout (~180 tokens):

```text
FAIL  480x250  IoU=1.0000  MAE=11.03  OKLab=3.36  FG_MAE=14.05  pixels=9120  aa=32
COUNTS  MISSING=1 EXTRA=1 SHIFTED=1 CHANGED=1
#1  MISSING  (40,38 24x24)   diff=576  ref=576  after=0     iou=0.00 oklab=41.85 dx=0   dy=0  hints:[TEXT_OR_GLYPH_CLIP]  fix:"render missing element/text at (40,38 24x24)"
#2  EXTRA    (384,40 56x20)  diff=1120 ref=0    after=1120  iou=0.00 oklab=59.45 dx=0   dy=0  hints:[TEXT_OR_GLYPH_CLIP]  fix:"remove extra element at (384,40 56x20)"
#3  SHIFTED  (168,112 96x16) diff=1504 ref=768  after=768   iou=0.00 oklab=70.75 dx=-48 dy=0  hints:[HORIZONTAL_SHIFT]    fix:"offset by dx=48,dy=0 to align (168,112 96x16)"
#4  CHANGED  (40,168 148x40) diff=5920 ref=5920 after=5920  iou=1.00 oklab=34.35 dx=0   dy=0  hints:[COLOR_OR_CONTRAST]   fix:"change color #3a76e8 to #d91e3e at (40,168 148x40)"
OUT   summary=./diff/summary.json  boxes=./diff/boxes.png  crops=./diff/crops.png
```

Every region is listed, up to `--max-regions` (default 200, `0` = all). The first 18 have full detail, the rest take one line each, and regions where only text smoothing differs are grouped at the end as `RENDER_ONLY`.

**Set-of-Mark Overview (`boxes.png`):** Red = `MISSING`, Orange = `EXTRA`, Magenta = `SHIFTED`, Cyan = `CHANGED`.

![uidiff Set-of-Mark boxes.png example](docs/assets/example-boxes.png)

**Zoomed Per-Defect Strip (`crops.png`):** 2×/3× nearest-neighbor `[REF | AFTER | 4× DIFF]` crops so an agent never squints at a full-page screenshot.

![uidiff zoomed crops.png example](docs/assets/example-crops.png)

---

### 2. Animation & Motion Audit: Teleport / Stutter Detection + `keyframes.png`

Pass a frame directory or video (`.mp4`, `.webm`, `.gif`) to verify animation duration, start delay, settle frame, stutter frames, and single-frame centroid **teleports**:

```sh
npx uidiff motion ./toast-frames --fps 60 --max-jump 15 --out ./motion
```

```text
MOTION  FAIL  frames=6  moving=4  stutter=0  dur=66.67ms  delay=16.67ms  first=1  settle=4  med_step=6.00px  max_step=100.00px(#3)  teleports=1
  #0  frame-0.png  diff=0     MAE=0.00   centroid=(49.50,34.50)   step=0.00px
  #1  frame-1.png  diff=408   MAE=2.13   centroid=(55.50,34.50)   step=6.00px    [MOVING]
  #2  frame-2.png  diff=408   MAE=2.13   centroid=(61.50,34.50)   step=6.00px    [MOVING]
  #3  frame-3.png  diff=4080  MAE=21.29  centroid=(161.50,34.50)  step=100.00px  [TELEPORT]
  #4  frame-4.png  diff=408   MAE=2.13   centroid=(167.50,34.50)  step=6.00px    [MOVING]
  #5  frame-5.png  diff=0     MAE=0.00   centroid=(167.50,34.50)  step=0.00px
OUT   summary=./motion/motion-summary.json  keyframes=./motion/keyframes.png
```

Auto-picked keyframe strip (`START`, `MID`, `TELEPORT`, `SETTLE`) — zero manual video scrubbing:

![uidiff animation keyframes.png example](docs/assets/example-keyframes.png)

---

## Evals: Models With and Without `uidiff`

### Real screens, three repeats

12 pairs of real app screenshots (6 light, 6 dark; ten at `2880×1800`, two at `2400×1600`), each pair rendered by two different engines, so 50–100 genuine small differences are already present. We planted small defects: 2–4 px moves, 20% contrast loss, 5% narrower text, 6% smaller elements, clipped edges, striped fills. We score only the 38 defects planted where the engines otherwise agree. A hit needs the right place **and** the right type of defect. Each condition ran three times (114 chances).

| Model | Screenshots only | Screenshots + `uidiff` | Gain (95% CI by screen) | Cost per screen |
|---|:---:|:---:|:---:|---:|
| `claude-haiku-5-5` | 12/114 (11%) | **80/114 (70%)** | +60 points (46–72) | `$0.006` → `$0.011` |
| `claude-opus-5-6` | 81/114 (71%) | **101/114 (89%)** | +18 points (4–30) | `$0.19` → `$0.32` |

What this does and does not show:

- Haiku with `uidiff` roughly matches Opus without it, at about 1/17 of the cost.
- For Opus the gain is almost all contrast changes (9/27 → 26/27). It already found every move and clipped edge. Neither setup is good at 6% size changes (4/15 → 6/15).
- Adding `uidiff` output to the screenshots **raises** the cost, by about 65% for Opus.
- `uidiff` alone lists all 38 defects with the right advice, but among 62–113 regions per screen. We used this set while improving the advice; on 15 defects from other screens, not used for that, it also got 15/15.
- The defects are planted, not found in the wild, and we chose the kinds. The screenshots are private, so you cannot rerun this one from the repo.

### Synthetic screens (in this repo)

[`evals/ab_llm_eval.py`](evals/ab_llm_eval.py) ([`evals/ab_results.json`](evals/ab_results.json)) draws ten `1280×800` screens from flat rectangles with no text and at most one defect each: a 1px missing border, a 1px seam, a `-27px` shift, a missing `12×12` badge, a color drift, two that should pass, a focus-ring leak, an animation teleport, and exact token values. **Treat it as a smoke test.** Sonnet and Opus solve all ten from the screenshots, so it cannot show an accuracy gain for them, and each model ran once.

| Setup | Correct | Input tokens | Output tokens | API cost |
|---|:---:|---:|---:|---:|
| Naive RGB pixel diff | `2/10` | – | – | – |
| `claude-haiku-5-5`, screenshots | `8/10` | `211,959` | `7,921` | `$0.0271` |
| `claude-haiku-5-5`, `uidiff` output only | `10/10` | `142,441` | `1,731` | `$0.0171` (-37%) |
| `claude-sonnet-5-6`, screenshots | `10/10` | `207,724` | `5,056` | `$0.4643` |
| `claude-sonnet-5-6`, `uidiff` output only | `10/10` | `138,755` | `1,055` | `$0.2855` (-39%) |
| `claude-opus-5-6`, screenshots | `10/10` | `200,789` | `4,839` | `$0.8778` |
| `claude-opus-5-6`, `uidiff` output only | `10/10` | `133,192` | `1,113` | `$0.5467` (-38%) |

The savings here come from **replacing** the screenshots with `uidiff`'s text and crops. If you send both, you pay more, as in the table above.

**Method:** the prompt lists the possible defect types but does not say whether a screen passes or where the defect is. Each call runs in its own directory holding only its own images under neutral names, `uidiff` uses default flags on every pair, and every file read is logged (none were outside the call's own images).

> **Correction:** earlier versions of this README claimed "zero leakage" and about 50% lower cost. That harness ran every case in one shared directory that also held `uidiff`'s own output files, and it picked `uidiff` flags per case for four of the ten. We fixed both, removed the stale pre-fix `gpt-6.3-astra` entry from `evals/ab_results.json`, switched Codex isolation to `--ignore-user-config`, and reran the Claude models: the scores did not change, and the saving is 37–39%.

### Realistic build-and-fix agent loop (in this repo)

[`evals/build_fix_eval.py`](evals/build_fix_eval.py) tests the real build-and-fix loop on 3 self-contained HTML/CSS/SVG UI screens (20 planted realistic defects across dark and light themes, zero private screenshots). The agent only receives `ref.png`, `app/index.html`, and `./render.sh` (plus `./check.sh` wrapping `uidiff` on the tool arm), and final screenshots are graded independently per defect against pixel ground-truth masks plus collateral-regression checks.

### Deterministic CLI suite

[`evals/run_evals.py`](evals/run_evals.py) ([`evals/results.json`](evals/results.json)) checks 20 fixed cases on every OS in CI (covering all profiles, `states`, `motion`, `tokens`, `inspect`, and regressions for populated-screen motion teleports, shrunk-icon separation, scale vs spacing advice, high-overlap shifts, evacuated shift edges, `@2x` focus-ring leaks, target-scoped disabled silence, dark-chrome contrast lint, symmetric `EXTRA_TOKEN`, and interior rounded-pill switch shifts), with no model involved.

```sh
python3 evals/run_evals.py --bin uidiff
python3 evals/ab_llm_eval.py --provider claude --model haiku --bin uidiff --write-results
python3 evals/build_fix_eval.py --provider dry-run --bin uidiff
```

---

## Verified Cross-Platform Performance

Measured on real `726×420` component captures and `1200×800` full-page captures across all three operating systems (identical metrics bit-for-bit on every OS). On busy `2880×1800` Retina pairs (macOS ARM64), scanline run-length CCL, fast state/motion masks, and parallel PNG decode/encode cut runtime to **113 ms** (`--no-images`, **64 MiB** RSS) and **241 ms** (with `boxes.png` + `crops.png`), **36 ms** for identical `2880×1800` pairs, and **60 ms** for `states`:

| Workload | macOS ARM64 (Apple Silicon) | Linux ARM64 (Ubuntu 24.04) | Windows 11 Pro x64 (4-vCPU VM) |
|---|---:|---:|---:|
| **MCP warm `uidiff_compare`** (`726×420`) | **`9.5 ms`** | **`8.8 ms`** | **`19.1 ms`** |
| **CLI `compare` identical** (`726×420`, `--no-images`) | **`11.0 ms`** | **`4.2 ms`** | **`35.5 ms`** |
| **CLI `compare --profile cross-framework`** (`726×420`) | **`12.8 ms`** | **`4.9 ms`** | **`30.8 ms`** |
| **CLI `inspect`** (`1200×800`, reference-free lint) | **`15.4 ms`** | **`6.7 ms`** | **`29.6 ms`** |
| **CLI `states`** (`726×420`, rest + hover + leak) | **`17.9 ms`** | **`10.4 ms`** | **`40.9 ms`** |
| **CLI `compare` differing** (`726×420`, `--no-images`) | **`18.2 ms`** | **`9.0 ms`** | **`46.7 ms`** |
| **CLI `tokens`** (`2× 1200×800`, OKLab + WCAG + APCA) | **`19.9 ms`** | **`10.6 ms`** | **`34.3 ms`** |
| **CLI `compare` full page** (`1200×800`, `--no-images`) | **`50.5 ms`** | **`36.2 ms`** | **`99.1 ms`** |
| **CLI `compare --layout-only`** (`1200×800`, Sobel) | **`56.5 ms`** | **`43.7 ms`** | **`98.1 ms`** |
| **Full 10-case eval suite** (`evals/run_evals.py`) | **`103.9 ms`** | **`22.0 ms`** | **`590 ms`** *(warm, 40–80 ms/case)* |

> **Why is `uidiff` so fast?** Native ahead-of-time Blood/LLVM codegen, zero hash-map allocations in hot loops (flat 4096-bucket histogram, Boyer-Moore zero-alloc interior ring sampling, separable O(N) sliding-window dilation, flat-array union-find, precomputed 256-entry sRGB/APCA LUTs, and 1-slot OKLab run-length caching).

---

## Quickstart

### CLI via `npx` (zero compilation)

Downloads only your OS/arch prebuilt native binary via npm `optionalDependencies` (`@porabuild/uidiff-{darwin-arm64,linux-x64,linux-arm64,win32-x64}`):

```sh
# 1. Strict 1px UI parity (borders, seams, corner bleed)
npx uidiff ref.png after.png --profile strict-ui --out ./diff

# 2. Cross-OS / cross-backend CI (macOS vs Linux vs Windows vs WebGPU)
npx uidiff batch ref/ after/ --profile cross-backend --format github-summary --min-iou 0.90

# 3. Figma design -> live app layout check (auto-crop + ignore copy/theme colors)
npx uidiff figma.png app.png --profile cross-framework --layout-only

# 4. Interactive states audit (hover, press, focus-visible, mouse focus-ring leak, disabled)
npx uidiff states --rest rest.png --hover hover.png --click-after click.png --target 100,80,180,40

# 5. Animation / video smoothness & teleport detection
npx uidiff motion clip.mp4 --fps 60 --max-jump 15 --out ./motion

# 6. Palette & WCAG 2.1 + APCA W3 Lc contrast audit
npx uidiff tokens design.png app.png

# 7. Reference-free UI lint (no baseline screenshot required!)
npx uidiff inspect screen.png
```

### Native MCP Server (Claude Code, Codex, Cursor, Windsurf, Antigravity)

`uidiff mcp` speaks pure JSON-RPC 2.0 (`2025-03-26`) over stdio — returning `structuredContent`, compact text, and optional inline base64 PNG `image` blocks in one ~9 ms tool call.

**Claude Code:**

```sh
claude mcp add uidiff -- npx -y uidiff mcp
```

**Cursor / Windsurf / Antigravity (`mcp_config.json`):**

```json
{
  "mcpServers": {
    "uidiff": {
      "command": "npx",
      "args": ["-y", "uidiff", "mcp"]
    }
  }
}
```

Exposed MCP tools: `uidiff_compare`, `uidiff_states`, `uidiff_motion`, `uidiff_sequence`, `uidiff_tokens`, `uidiff_inspect`.

### Agent Skill

Install the agent skill directly so coding agents know when to pick `strict-ui` vs `cross-backend` vs `states` vs `motion` vs `inspect`:

```sh
gh skill install Porabuild/uidiff
```

### GitHub Actions

```yaml
- uses: Porabuild/uidiff@v1
  with:
    mode: batch
    ref: captures-macos/
    after: captures-linux/
    profile: cross-backend
    args: "--min-iou 0.90 --max-missing 0"
```

---

## Modes & Profiles Reference

| Mode | Key Flags | What It Detects |
|---|---|---|
| **Pair** (default) | `--profile`, `--layout-only`, `--crop-to-content`, `--ignore-rect`, `--ref-tree`, `--after-tree`, `--previous`, `--min-iou`, `--max-missing`, `--fail-on-regression` | `MISSING`, `EXTRA`, `SHIFTED` (including elements inside cards/inputs!), `CHANGED` boxes, OKLab $\Delta E$, DOM/A11y tree diff, trend deltas, exit code `2` on threshold breach |
| **`batch`** | `--jobs`, `--ref-prefix`, `--after-prefix`, `--format compact\|json\|github-summary`, `--top` | Parallel multi-screen triage, symlink-safe scanning, prefix pairing, worst-N PNG rendering, collapsible Markdown PR summary |
| **`states`** | `--rest`, `--hover`, `--pressed`, `--focus`, `--click-after`, `--disabled-rest`, `--disabled-hover`, `--target x,y,w,h`, `--scale` | Hover/press liveness, sibling stability, keyboard focus-visible presence, **mouse focus-ring leak**, disabled non-reactivity |
| **`motion`** | `<dir\|video>`, `--fps`, `--max-jump`, `--out` | Duration (ms), start delay, settle frame, stutter frames, single-frame **centroid teleports** (isolated to dynamic region), auto-picked `keyframes.png` |
| **`sequence`** | `<ref_dir\|vid> <after_dir\|vid>`, `--normalize-progress`, `--min-iou` | Frame-by-frame or normalized `0%..100%` animation parity & duration ratio |
| **`tokens`** | `<img_a> [img_b]` | Dominant OKLab surface/accent/ink palettes, hex codes, WCAG 2.1 & exact **APCA W3 0.0.98G-4g ($L_c$)** contrast, `BG_DRIFT`, `TOKEN_DRIFT`, `EXTRA_TOKEN` |
| **`inspect`** | `<img_path>`, `--fg-thresh` | Reference-free UI lint: `MISSING_BORDER_SIDE`, `EDGE_CLIP` (all 4 edges), `VERTICAL_MISALIGN`, `LOW_CONTRAST` |
| **`mcp`** | *(stdio JSON-RPC 2.0)* | Persistent sub-10ms server for AI agents with `structuredContent` + optional `include_images` base64 PNGs |

**Profiles:**
- `default` — 1px foreground-only AA suppression (`aa_radius=1`, `diff_thresh=18`, `min_px=12`).
- `strict-ui` — catches 1px missing borders, seams, and corner bleed (`aa_radius=0`, `diff_thresh=10`, `min_px=4`).
- `cross-backend` — tolerates 2px cross-OS font rasterization differences (`aa_radius=2`, `diff_thresh=22`).
- `cross-framework` — auto-crops uniform backgrounds before Retina scaling and center-aligns content boxes for Figma/React vs native (`--crop-to-content` + `cross-backend`).

---

## Build from Source

Requires [Blood](https://github.com/anomalyco/blood) `0.0.23`:

```sh
blood pkg fetch
blood load .
blood check
blood --json lint        # 0 warnings, 0 advice, 0 findings
blood test --guard       # 54/54 guarded tests
blood build uidiff.main --release -o uidiff
python3 evals/run_evals.py --bin ./uidiff
```

---

## License

MIT © 2026 [Porabuild](https://porabuild.com)
