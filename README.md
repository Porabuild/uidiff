# `uidiff`

<p align="center">
  <strong>Ultra-fast, agent-first visual, structural, state, token, lint &amp; motion diff CLI and MCP server.</strong><br/>
  Built in <a href="https://github.com/anomalyco/blood">Blood</a> &bull; Zero runtime dependencies &bull; Sub-10ms warm MCP &bull; macOS, Linux &amp; Windows &bull; MIT
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg"></a>
  <img alt="Platforms" src="https://img.shields.io/badge/platforms-macOS%20%7C%20Linux%20%7C%20Windows-informational">
  <img alt="MCP" src="https://img.shields.io/badge/MCP-2025--03--26%20stdio-blueviolet">
  <img alt="Evals" src="https://img.shields.io/badge/evals-10%2F10%20pass-brightgreen">
</p>

`uidiff` turns screenshots, DOM/accessibility trees, interactive state captures, and animation clips (`.mp4`/`.webm`/`.gif` or frame directories) into **compact, deterministic, machine-actionable diagnoses** (`dx`/`dy` shifts, OKLab $\Delta E$, WCAG 2.1 + APCA W3 $L_c$ contrast, heuristic hints, `fix_hint` prescriptions, Set-of-Mark `boxes.png`, zoomed `crops.png`, and `keyframes.png`) in **4–20 ms**.

---

## Why We Created `uidiff`

While building cross-platform native GPU + WebAssembly UI component libraries ([BloodHeroUI](https://porabuild.com/bloodheroui)) with autonomous coding agents, we kept watching capable vision models fail the same UI parity loop over and over when asked to **"compare these two screenshots and fix any bugs"**:

1. **Vision encoders downsample away 1px–3px UI bugs.** A missing 1px card border side, a 1px dark seam inside a `ButtonGroup`, corner radius bleed, or a 3px icon/label vertical misalignment disappears inside a full-screen 1440×900 patch grid. Agents confidently reply *"Looks identical!"*
2. **Naive pixel diffs (`pixelmatch` / raw MAE) drown agents in false positives.** Cross-OS font hinting (CoreText vs FreeType vs DirectWrite), mismatched Figma export padding, theme color swaps, and dynamic timestamps trigger giant red diff clouds without telling the agent *what* broke or *how* to fix it.
3. **Raw 2-image eyeballing produces vague guesses, not coordinates.** An agent sees *"the number looks slightly left and the button looks dim"* and burns 3–5 edit-rebuild-screenshot iterations guessing offsets and hex values. `uidiff` emits `SHIFTED dx=-48 dy=0 fix:"offset by dx=48,dy=0"` and `bg_oklab_dE=9.8 APCA Lc=-31.4` on the first pass.
4. **Static 2-image diffs are blind to interactive states and motion.** Mouse-click focus-ring leaks, dead hover/disabled states, and single-frame animation teleports (where start & end frames are identical!) are invisible to a single before/after screenshot.
5. **Full-frame image loops burn vision tokens and latency.** Shipping two full screenshots on every verify turn costs **~3,000+ vision tokens** even when the UI passes. With `uidiff`, passing checks return **~40 text tokens in <10 ms**; failing checks emit **numbered boxes + 2×/3× zoomed `[REF | AFTER | 4× DIFF]` crops** so the agent only inspects pixels where something actually broke.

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
#4  CHANGED  (40,168 148x40) diff=5920 ref=5920 after=5920  iou=1.00 oklab=34.35 dx=0   dy=0  hints:[COLOR_OR_CONTRAST]   fix:"adjust fill/ink color at (40,168 148x40) (oklab_dE=34)"
OUT   summary=./diff/summary.json  boxes=./diff/boxes.png  crops=./diff/crops.png
```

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

## Reproducible Evals: Raw Models vs Models + `uidiff`

This repo ships **two reproducible evaluation suites**:

1. **[`evals/run_evals.py`](evals/run_evals.py)** ([`evals/results.json`](evals/results.json)) — fast, zero-dependency 10-case deterministic CLI suite run on every OS in CI (`22.0 ms` Linux ARM64 · `103.9 ms` macOS ARM64 · `590 ms` warm Windows 11).
2. **[`evals/ab_llm_eval.py`](evals/ab_llm_eval.py)** ([`evals/ab_results.json`](evals/ab_results.json)) — **blind, isolated head-to-head A/B benchmark** across 10 dense 12-card `1280×800` UI scenarios (1px missing border, 1px `ButtonGroup` seam, `-27px` `NumberField` shift, missing `12×12` status badge, subtle dark-mode color drift, cross-OS 1px AA jitter true-negative, identical-screen hallucination check, mouse focus-ring leak, 20-frame 60fps animation teleport at `#13`, and exact dark surface hex + OKLab $\Delta E$).

> **Methodology (zero leakage, zero leading prompts):** Every LLM call runs in an isolated empty `/tmp` working directory (`--skip-git-repo-check`, MCP disabled) with identical blind prompts (the model is NOT told whether a pair passes or which of the 12 cards changed). Naive RGB Pixel Diff is executed live in Python on the exact same PNGs.

### Empirical Head-to-Head Results (10 Blind `1280×800` Cases)

| System / Model | Accuracy | Total Input Tokens | Total Output Tokens | Wall Time (10 cases) | API Cost (10 cases) |
|---|:---:|---:|---:|---:|---:|
| **Naive RGB Pixel Diff** (executed Python) | `2/10` | `0` | `0` | `1.10 s` | `$0.0000` |
| **`uidiff` standalone** (native Blood CLI) | **`10/10`** | **`0`** | **`0`** | **`0.52 s`** | **`$0.0000`** |
| **Raw `claude-haiku-5-5`** (images only) | `8/10` *(missed 1px border & 12px badge)* | `206,663` | `8,069` | `56.2 s` | `$0.0215` |
| **`claude-haiku-5-5` + `uidiff`** | **`10/10`** *(+20 pp)* | **`140,240`** *(-32%)* | **`1,524`** *(-81%)* | **`26.6 s`** *(2.1× faster)* | **`$0.0104`** *(-52%)* |
| **Raw `claude-sonnet-5-6`** (images only) | `10/10` | `202,699` | `5,418` | `58.2 s` | `$0.3870` |
| **`claude-sonnet-5-6` + `uidiff`** | **`10/10`** | **`137,104`** *(-32%)* | **`1,407`** *(-74%)* | **`34.4 s`** *(1.7× faster)* | **`$0.1952`** *(-50%)* |
| **Raw `claude-opus-5-6`** (images only) | `10/10` | `195,602` | `5,149` | `61.2 s` | `$0.7423` |
| **`claude-opus-5-6` + `uidiff`** | **`10/10`** | **`131,466`** *(-33%)* | **`1,189`** *(-77%)* | **`32.9 s`** *(1.9× faster)* | **`$0.3763`** *(-49%)* |
| **Raw `gpt-6.3-astra`** (images only) | `10/10` | `213,991` | `381` | `70.9 s` | — |
| **`gpt-6.3-astra` + `uidiff`** | **`10/10`** | **`189,892`** *(-11%)* | **`292`** *(-23%)* | **`68.3 s`** | — |

### Key Takeaways From the Data

1. **Fast model + `uidiff` matches flagship Opus at `71×` lower cost and `2.3×` faster speed:** `claude-haiku-5-5` + `uidiff` achieved **`10/10`** in **`26.6 s`** for **`$0.0104`**, compared to raw `claude-opus-5-6` (`10/10` in `61.2 s` for `$0.7423`). Without `uidiff`, `haiku` dropped to **`8/10`** (mislocalizing the 1px missing right border and misclassifying the missing `12×12` status badge).
2. **Half the API cost & `-74%` to `-81%` fewer output tokens on every Claude tier:** Even when flagship models (`sonnet`/`opus`) can visually spot defects raw, `uidiff` cuts API cost by **`-49%` to `-52%`**, output tokens by **`-74%` to `-81%`**, and total latency by **`1.7×–2.1×`** (and **`3.6×–3.8×` faster** on the 20-frame animation: `2.9–4.4 s` vs `10.4–16.5 s`).
3. **Bit-exact values instead of visual approximations:** On Case 10 (`#1f2129`, `OKLab ΔE=8.39`), raw vision models approximated the background hex as `#1e222a` (Haiku), `#1e2028` (Sonnet), `#1f2229` (Opus), and `#202128` (Astra). With `uidiff`, every model returned exact `#1f2129` and `8.39`.
4. **Naive pixel diff fails 8/10 cases (`2/10`):** Standard `>= 0.1%` pixel-diff thresholds miss 1px missing borders (`0.0205%`), 1px seams (`0.0035%`), `-27px` interior shifts (`0.0738%`), and missing `12×12` badges (`0.0141%`), cannot evaluate interactive states or mid-animation teleports, and return zero actionable coordinates or hex/OKLab values.
5. **Zero-LLM CI gating on passing runs:** On passing screens, `uidiff` finishes locally in **`4–43 ms`** at **`$0.00`** — agents only spend vision tokens when a real defect occurs.

Reproduce locally:

```sh
# Fast 10-case deterministic CLI evals (~0.02–0.1s, zero dependencies)
python3 evals/run_evals.py --bin uidiff

# Full blind isolated 1280x800 A/B benchmark (supports --provider dry-run | claude | codex)
python3 evals/ab_llm_eval.py --provider claude --model haiku --bin uidiff --write-results
```

---

## Verified Cross-Platform Performance

Measured on real `726×420` component captures and `1200×800` full-page captures across all three operating systems (identical metrics bit-for-bit on every OS):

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

Exposed MCP tools: `uidiff_compare`, `uidiff_states`, `uidiff_motion`, `uidiff_tokens`, `uidiff_inspect`.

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
| **`states`** | `--rest`, `--hover`, `--press`, `--focus-kb`, `--click-after`, `--disabled-rest`, `--disabled-hover`, `--target x,y,w,h` | Hover/press liveness, sibling stability, keyboard focus-visible presence, **mouse focus-ring leak**, disabled non-reactivity |
| **`motion`** | `<dir\|video>`, `--fps`, `--max-jump`, `--max-stutter`, `--min-duration-ms`, `--max-duration-ms`, `--out` | Duration (ms), start delay, settle frame, stutter frames, single-frame **centroid teleports**, auto-picked `keyframes.png` |
| **`sequence`** | `<ref_dir\|vid> <after_dir\|vid>`, `--normalize-progress`, `--min-iou` | Frame-by-frame or normalized `0%..100%` animation parity & duration ratio |
| **`tokens`** | `<img_a> [img_b]` | Dominant OKLab surface/accent/ink palettes, hex codes, WCAG 2.1 & exact **APCA W3 0.0.98G-4g ($L_c$)** contrast |
| **`inspect`** | `<img_path>`, `--fg-thresh` | Reference-free UI lint: `MISSING_BORDER_SIDE`, `EDGE_CLIP`, `VERTICAL_MISALIGN`, `LOW_CONTRAST` |
| **`mcp`** | *(stdio JSON-RPC 2.0)* | Persistent sub-10ms server for AI agents with `structuredContent` + optional `inline_image` base64 PNGs |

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
blood test --guard       # 33/33 guarded tests
blood build uidiff.main --release -o uidiff
python3 evals/run_evals.py --bin ./uidiff
```

---

## License

MIT © 2026 [Porabuild](https://porabuild.com)
