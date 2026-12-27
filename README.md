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

## Reproducible Evals: Why `uidiff` Beats Raw 2-Image Comparison

This repo ships a zero-dependency, deterministic evaluation suite ([`evals/run_evals.py`](evals/run_evals.py), results in [`evals/results.json`](evals/results.json)) covering **10 real-world UI defect classes** encountered during agent parity work.

Reproduce locally in ~0.1 seconds:

```sh
python3 evals/run_evals.py --bin uidiff
```

| # | Eval Case | Naive Pixel Diff | Raw 2-Image MLLM | `uidiff` Mode & Result | Latency |
|---:|---|---|---|---|---:|
| 1 | **1px missing card border side** | MISS (`MAE=0.05`) | MISS (lost in downsample) | **PASS** — `EDGE_OR_BORDER` + `MISSING_BORDER_SIDE` (`1×158px`) | `6.6 ms` |
| 2 | **1px `ButtonGroup` internal seam** | NOISE (unclassified 40px) | MISS (1px dark gap) | **PASS** — `MISSING EDGE_OR_BORDER x=130` (`1×40px`) | `6.1 ms` |
| 3 | **-48px interior alignment shift** | PARTIAL (2 blobs, no `dx`) | APPROX (guesses offset) | **PASS** — `SHIFTED dx=-48 dy=0`, `fix:"offset by dx=48,dy=0"` | `36.8 ms` |
| 4 | **Icon/label vertical misalign (4px)** | N/A (needs reference) | MISS (3–4px drift) | **PASS** — `inspect` zero-ref `VERTICAL_MISALIGN` (exact px) | `4.7 ms` |
| 5 | **Cross-OS 1px font AA jitter** | FALSE FAIL (`48px`) | PASS (slow/costly) | **PASS** — `cross-backend` suppresses `48px` AA noise (`PASS`) | `5.2 ms` |
| 6 | **Figma-to-UI canvas & theme drift** | FALSE FAIL (size + color) | SUBJECTIVE | **PASS** — `cross-framework --layout-only` `IoU=1.0000` | `5.4 ms` |
| 7 | **Dynamic timestamp region** | FLAKY FAIL | NOISY | **PASS** — `--ignore-rect` masks `1056px`, `IoU=1.0000` | `4.9 ms` |
| 8 | **Mouse-click focus-ring leak** | N/A (static only) | MISS (focus nuance) | **PASS** — `states` flags `MOUSE_FOCUS_RING_LEAK` (`HOVER`/`DISABLED` pass) | `5.4 ms` |
| 9 | **Mid-animation single-frame jump** | MISS (start/end match) | MISS (needs 60-frame scan) | **PASS** — `motion` flags `TELEPORT #3 (+100.0px)` + `keyframes.png` | `23.4 ms` |
| 10 | **Dark-mode OKLab & APCA drift** | PARTIAL (no hex/APCA) | APPROX (no $L_c$/hex) | **PASS** — `tokens` flags `BG_DRIFT` (`dE=9.8`) + exact hex & APCA $L_c$ | `5.4 ms` |
| | **Total (10/10)** | **0/10 clean** | **1/10 exact** | **`10/10` exact, deterministic, actionable** | **`103.9 ms`** |

### Token & Latency Study (Typical 10-Screen Agent Parity Loop)

| Workflow | Vision / Text Tokens per Loop | Wall Time (10 screens) | Exact `dx`/`dy`, Hex & APCA $L_c$? | Catches 1px Borders, Focus Leaks & Teleports? |
|---|---:|---:|:---:|:---:|
| **Raw 2-Image MLLM** (2× `1200×800` PNGs × 10) | ~32,000+ vision tokens | 25–60 s (API RTT) | No (visual guesses) | Rarely |
| **`uidiff` Batch + Targeted Crops** (compact JSON + worst-3 crops only) | **~2,200 tokens** (**~14× fewer**) | **< 0.25 s** | **Yes (deterministic)** | **Yes (`10/10` evals)** |
| **`uidiff mcp` Warm Verify Loop** (passing turn, `--no-images`) | **~60 tokens** (**~50× fewer**) | **9–19 ms / call** | **Yes (`structuredContent`)** | **Yes** |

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
