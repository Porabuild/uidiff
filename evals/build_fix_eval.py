#!/usr/bin/env python3
"""
Public realistic build-and-fix agent-loop evaluation harness for uidiff.

Zero private screenshots and zero required Python dependencies (uses stdlib +
auto-detected headless Chrome/Chromium/Brave/Edge; uses Pillow/numpy as an
optional speedup when present).

Evaluates the real UI-engineering loop rather than one-shot defect listing:
  1. Renders 3 realistic HTML/CSS/SVG screens (dark billing dashboard, light
     settings panel, dark telemetry grid; 20 planted CSS/HTML bugs total).
     Every broken value is a plausible design token or layout choice that cannot
     be inferred by linting CSS alone — the agent must match `ref.png`.
  2. Hands an agent ONLY `ref.png`, `app/index.html` (the broken implementation,
     with zero hints or comments), and `./render.sh` (which renders `app/index.html`
     to `after.png`). `ref.html` is never visible to the agent.
  3. Compares two arms under the same turn budget:
       - raw:    agent edits `app/index.html`, runs `./render.sh`, eyeballs PNGs
       - uidiff: same workspace + `./check.sh` running `uidiff --profile strict-ui`
  4. Grades the agent's final `app/index.html` with an independent ground-truth
     pixel-mask grader (per-defect pixel error reduction >= 88% or <= 1.5 RGB MAE,
     AND collateral regression MAE <= 1.0 outside defect masks), plus secondary
     `uidiff` strict-ui metrics.

Run:
  python3 evals/build_fix_eval.py --provider dry-run --bin ./uidiff
  python3 evals/build_fix_eval.py --provider claude --model haiku --bin ./uidiff --write-results
  python3 evals/build_fix_eval.py --provider codex  --model gpt-6.3-astra --bin ./uidiff --write-results
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import platform
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

try:
    import numpy as _np  # type: ignore
    from PIL import Image as _PILImage  # type: ignore
    HAS_PIL_NUMPY = True
except Exception:
    HAS_PIL_NUMPY = False


# ---------------------------------------------------------------------------
# Headless browser discovery & deterministic HTML -> PNG rendering
# ---------------------------------------------------------------------------

def find_browser(explicit: str | None = None) -> str:
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return str(p)
        found = shutil.which(explicit)
        if found:
            return found
        raise FileNotFoundError(f"Browser not found: {explicit}")

    candidates: list[str] = []
    sys_name = platform.system()
    if sys_name == "Darwin":
        candidates.extend([
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ])
    elif sys_name == "Windows":
        for root in (os.environ.get("PROGRAMFILES", ""), os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("LOCALAPPDATA", "")):
            if root:
                candidates.extend([
                    str(Path(root) / "Google/Chrome/Application/chrome.exe"),
                    str(Path(root) / "Microsoft/Edge/Application/msedge.exe"),
                    str(Path(root) / "BraveSoftware/Brave-Browser/Application/brave.exe"),
                ])
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "msedge"):
        w = shutil.which(name)
        if w:
            candidates.append(w)
    for c in candidates:
        if Path(c).is_file():
            return c
    raise FileNotFoundError(
        "No Chromium-based browser found for rendering HTML fixtures. "
        "Install Chrome/Chromium/Edge or pass --browser /path/to/chrome."
    )


def render_html_to_png(
    browser: str,
    html_path: Path,
    png_path: Path,
    profile_dir: Path,
    width: int = 1280,
    height: int = 800,
    scale: int = 1,
) -> float:
    png_path.parent.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
        "--metrics-recording-only",
        "--hide-scrollbars",
        f"--force-device-scale-factor={scale}",
        f"--window-size={width},{height}",
        f"--user-data-dir={profile_dir}",
        f"--screenshot={png_path}",
        html_path.resolve().as_uri(),
    ]
    if platform.system() == "Linux":
        cmd.insert(2, "--no-sandbox")
    t0 = time.perf_counter()
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=60)
    if res.returncode != 0 or not png_path.is_file():
        raise RuntimeError(f"Browser screenshot failed ({res.returncode}): {res.stderr[-300:]}")
    return round((time.perf_counter() - t0) * 1000.0, 1)


# ---------------------------------------------------------------------------
# Independent PNG decoder & pixel-level ground-truth grader (no uidiff bias)
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_rgb_png(path: Path) -> tuple[int, int, bytes]:
    """Decode any 8-bit RGB/RGBA PNG into packed RGB bytes (uses PIL fast path when installed)."""
    if HAS_PIL_NUMPY:
        im = _PILImage.open(path).convert("RGB")
        return im.width, im.height, im.tobytes()

    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG: {path}")
    pos = 8
    w = h = bd = ct = 0
    idat = bytearray()
    while pos < len(raw):
        ln = int.from_bytes(raw[pos : pos + 4], "big")
        tag = raw[pos + 4 : pos + 8]
        chunk = raw[pos + 8 : pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", chunk[:10])
        elif tag == b"IDAT":
            idat.extend(chunk)
        elif tag == b"IEND":
            break
    if bd != 8 or ct not in (2, 6):
        raise ValueError(f"Unsupported PNG format bit_depth={bd} color_type={ct} in {path}")
    bpp = 3 if ct == 2 else 4
    stride = w * bpp
    dec = zlib.decompress(bytes(idat))
    zero_row = bytes(stride)
    prev = bytearray(stride)
    rgb = bytearray(w * h * 3)
    in_off = 0
    for y in range(h):
        ftype = dec[in_off]
        in_off += 1
        row_in = dec[in_off : in_off + stride]
        in_off += stride
        if ftype == 0:
            cur = bytearray(row_in)
        elif ftype == 2 and row_in == zero_row:
            cur = bytearray(prev)
        elif ftype == 2:
            cur = bytearray((row_in[i] + prev[i]) & 0xFF for i in range(stride))
        elif ftype == 1:
            cur = bytearray(stride)
            cur[:bpp] = row_in[:bpp]
            for i in range(bpp, stride):
                cur[i] = (row_in[i] + cur[i - bpp]) & 0xFF
        elif ftype == 3:
            cur = bytearray(stride)
            for i in range(bpp):
                cur[i] = (row_in[i] + (prev[i] >> 1)) & 0xFF
            for i in range(bpp, stride):
                cur[i] = (row_in[i] + ((cur[i - bpp] + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            cur = bytearray(stride)
            for i in range(bpp):
                cur[i] = (row_in[i] + prev[i]) & 0xFF
            for i in range(bpp, stride):
                cur[i] = (row_in[i] + _paeth(cur[i - bpp], prev[i], prev[i - bpp])) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter {ftype}")
        prev = cur
        dst_off = y * w * 3
        if bpp == 3:
            rgb[dst_off : dst_off + stride] = cur
        else:
            rgb[dst_off : dst_off + w * 3 : 3] = cur[0::4]
            rgb[dst_off + 1 : dst_off + w * 3 : 3] = cur[1::4]
            rgb[dst_off + 2 : dst_off + w * 3 : 3] = cur[2::4]
    return w, h, bytes(rgb)


def diff_bbox_and_pixels(
    w: int, h: int, ref_rgb: bytes, other_rgb: bytes, thresh: int = 6
) -> tuple[list[int] | None, list[int], float]:
    """Return (bbox [x0,y0,x1,y1], changed_pixel_indices, mean_abs_err_over_changed)."""
    if HAS_PIL_NUMPY:
        a = _np.frombuffer(ref_rgb, dtype=_np.uint8).reshape(h, w, 3).astype(_np.int16)
        b = _np.frombuffer(other_rgb, dtype=_np.uint8).reshape(h, w, 3).astype(_np.int16)
        diff = _np.abs(a - b)
        maxd = diff.max(axis=2)
        ys, xs = _np.where(maxd > thresh)
        if len(xs) == 0:
            return None, [], 0.0
        bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
        idxs = (ys * w + xs).tolist()
        err = float(diff[ys, xs].mean())
        return bbox, idxs, err

    min_x, min_y, max_x, max_y = w, h, -1, -1
    idxs: list[int] = []
    err_sum = 0
    for y in range(h):
        row_off = y * w * 3
        row_ref = ref_rgb[row_off : row_off + w * 3]
        row_oth = other_rgb[row_off : row_off + w * 3]
        if row_ref == row_oth:
            continue
        base_idx = y * w
        for x in range(w):
            o = x * 3
            dr = abs(row_ref[o] - row_oth[o])
            dg = abs(row_ref[o + 1] - row_oth[o + 1])
            db = abs(row_ref[o + 2] - row_oth[o + 2])
            if dr > thresh or dg > thresh or db > thresh:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                idxs.append(base_idx + x)
                err_sum += dr + dg + db
    if not idxs:
        return None, [], 0.0
    return [min_x, min_y, max_x + 1, max_y + 1], idxs, err_sum / (len(idxs) * 3.0)


def pixel_error_on_indices(ref_rgb: bytes, cand_rgb: bytes, idxs: list[int]) -> float:
    if not idxs:
        return 0.0
    if HAS_PIL_NUMPY:
        a = _np.frombuffer(ref_rgb, dtype=_np.uint8).reshape(-1, 3).astype(_np.int16)
        b = _np.frombuffer(cand_rgb, dtype=_np.uint8).reshape(-1, 3).astype(_np.int16)
        arr = _np.asarray(idxs, dtype=_np.int64)
        return float(_np.abs(a[arr] - b[arr]).mean())
    total = 0
    for idx in idxs:
        o = idx * 3
        total += (
            abs(ref_rgb[o] - cand_rgb[o])
            + abs(ref_rgb[o + 1] - cand_rgb[o + 1])
            + abs(ref_rgb[o + 2] - cand_rgb[o + 2])
        )
    return total / (len(idxs) * 3.0)


def outside_collateral_metrics(
    w: int, h: int, ref_rgb: bytes, cand_rgb: bytes, bboxes: list[list[int]], pad: int = 8
) -> tuple[float, float]:
    """Return (outside_mae, outside_diff_pct) over all pixels outside padded defect bboxes."""
    if HAS_PIL_NUMPY:
        mask = _np.ones((h, w), dtype=bool)
        for x0, y0, x1, y1 in bboxes:
            mask[max(0, y0 - pad) : min(h, y1 + pad), max(0, x0 - pad) : min(w, x1 + pad)] = False
        a = _np.frombuffer(ref_rgb, dtype=_np.uint8).reshape(h, w, 3).astype(_np.int16)
        b = _np.frombuffer(cand_rgb, dtype=_np.uint8).reshape(h, w, 3).astype(_np.int16)
        diff = _np.abs(a - b)
        out_diff = diff[mask]
        if out_diff.size == 0:
            return 0.0, 0.0
        mae = float(out_diff.mean())
        pct = float((out_diff.max(axis=1) > 8).mean() * 100.0)
        return round(mae, 4), round(pct, 4)

    padded = [
        (max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad))
        for x0, y0, x1, y1 in bboxes
    ]
    out_px = 0
    diff_px = 0
    err_sum = 0
    for y in range(h):
        row_off = y * w * 3
        row_ref = ref_rgb[row_off : row_off + w * 3]
        row_cnd = cand_rgb[row_off : row_off + w * 3]
        row_boxes = [(x0, x1) for x0, y0, x1, y1 in padded if y0 <= y < y1]
        if row_ref == row_cnd:
            masked_cols = 0
            if row_boxes:
                for x in range(w):
                    if any(x0 <= x < x1 for x0, x1 in row_boxes):
                        masked_cols += 1
            out_px += w - masked_cols
            continue
        for x in range(w):
            if row_boxes and any(x0 <= x < x1 for x0, x1 in row_boxes):
                continue
            out_px += 1
            o = x * 3
            dr = abs(row_ref[o] - row_cnd[o])
            dg = abs(row_ref[o + 1] - row_cnd[o + 1])
            db = abs(row_ref[o + 2] - row_cnd[o + 2])
            err_sum += dr + dg + db
            if dr > 8 or dg > 8 or db > 8:
                diff_px += 1
    if out_px == 0:
        return 0.0, 0.0
    return round(err_sum / (out_px * 3.0), 4), round(diff_px / out_px * 100.0, 4)


def grade_candidate(
    w: int,
    h: int,
    ref_rgb: bytes,
    cand_rgb: bytes,
    ground_truth: list[dict[str, Any]],
) -> dict[str, Any]:
    per_defect: list[dict[str, Any]] = []
    fixed_count = 0
    bboxes = []
    for gt in ground_truth:
        bboxes.append(gt["bbox"])
        err_cand = pixel_error_on_indices(ref_rgb, cand_rgb, gt["pixel_indices"])
        err_broken = gt["broken_err"]
        # Fixed iff error over the defect's ground-truth mask drops by >=88% (or <= 1.5 RGB MAE).
        fixed = err_cand <= max(1.5, 0.12 * err_broken)
        if fixed:
            fixed_count += 1
        per_defect.append({
            "id": gt["id"],
            "kind": gt["kind"],
            "bbox": gt["bbox"],
            "changed_px": len(gt["pixel_indices"]),
            "broken_err": round(err_broken, 2),
            "final_err": round(err_cand, 2),
            "fixed": fixed,
        })
    col_mae, col_pct = outside_collateral_metrics(w, h, ref_rgb, cand_rgb, bboxes)
    collateral_ok = col_mae <= 1.0 and col_pct <= 0.25
    return {
        "fixed_count": fixed_count,
        "total_defects": len(ground_truth),
        "all_fixed": fixed_count == len(ground_truth) and collateral_ok,
        "collateral_mae": col_mae,
        "collateral_diff_pct": col_pct,
        "collateral_ok": collateral_ok,
        "defects": per_defect,
    }


# ---------------------------------------------------------------------------
# Three realistic public HTML/CSS/SVG UI tasks (20 plausible-CSS defects)
# Every broken token/style is plausible in isolation; ONLY `ref.png` reveals
# the target design values, and every defect is localized (no layout cascade).
# ---------------------------------------------------------------------------

def apply_patches(html: str, patches: list[tuple[str, str]]) -> str:
    out = html
    for old, new in patches:
        assert old in out, f"Patch target not found in HTML: {old[:80]!r}"
        assert out.count(old) == 1, f"Patch target matched {out.count(old)} times: {old[:80]!r}"
        out = out.replace(old, new, 1)
    return out


TASK_01_REF = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  :root {
    --bg: #0d0e13;
    --bar-bg: #13141c;
    --surface: #151721;
    --surface-pro: #171722;
    --border-subtle: #252735;
    --border-card: #2d3145;
    --border-ent: #2d3145;
    --border-pro: #542838;
    --text-main: #eceef5;
    --text-muted: #8d92a6;
    --brand-accent: #e11d48;
    --badge-bg: #d91e3e;
    --cta-bg: #d91e3e;
    --hdr-icon-size: 20px;
    --seat-align: center;
    --pro-chk-dy: 0px;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1280px; height: 800px; overflow: hidden;
    background: var(--bg); color: var(--text-main);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .topbar {
    height: 58px; padding: 0 32px; background: var(--bar-bg);
    border-bottom: 1px solid var(--border-subtle);
    display: flex; align-items: center; justify-content: space-between;
  }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 600; font-size: 15px; }
  .brand-mark { width: 22px; height: 22px; border-radius: 6px; background: var(--brand-accent); display: grid; place-items: center; }
  .nav { display: flex; gap: 26px; font-size: 13px; color: #9599ad; }
  .nav .active { color: #f5f6fa; font-weight: 500; }
  .seat-box {
    display: flex; align-items: center; background: #1b1d28;
    border: 1px solid #2d3042; border-radius: 8px; height: 34px; width: 176px;
    justify-content: space-between; padding: 0 10px; font-size: 13px;
  }
  .seat-btn { color: #9599ad; font-weight: 600; width: 18px; text-align: center; flex-shrink: 0; }
  .seat-val { width: 112px; text-align: var(--seat-align); font-variant-numeric: tabular-nums; font-weight: 600; color: #f3f4f8; }
  .main { padding: 28px 32px; display: flex; flex-direction: column; gap: 22px; }
  .hdr { display: flex; align-items: center; justify-content: space-between; height: 34px; }
  .hdr-title { display: flex; align-items: center; gap: 10px; }
  .hdr-icon-slot { width: 24px; height: 24px; display: grid; place-items: center; flex-shrink: 0; }
  .hdr-icon { width: var(--hdr-icon-size); height: var(--hdr-icon-size); color: var(--brand-accent); }
  .hdr h1 { font-size: 20px; font-weight: 600; }
  .toggle {
    display: inline-flex; background: #171822; border: 1px solid #282b3a;
    border-radius: 8px; padding: 3px; gap: 4px; font-size: 12px;
  }
  .toggle span { padding: 5px 12px; border-radius: 6px; color: #9094a8; }
  .toggle .on { background: #26293a; color: #f4f5f9; font-weight: 500; }
  .plans { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }
  .card {
    background: var(--surface); border: 1px solid var(--border-card); border-radius: 12px;
    padding: 20px; display: flex; flex-direction: column; gap: 14px; height: 242px;
  }
  .card-starter { border-color: var(--border-card); }
  .card-pro { border-color: var(--border-pro); background: var(--surface-pro); }
  .card-ent { border-color: var(--border-ent); }
  .card-top { display: flex; align-items: center; justify-content: space-between; }
  .tier { font-size: 15px; font-weight: 600; }
  .popular-pill {
    font-size: 11px; font-weight: 600; padding: 3px 9px; border-radius: 99px;
    background: var(--badge-bg); color: #ffffff;
  }
  .price { font-size: 28px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .price small { font-size: 13px; font-weight: 400; color: #8c90a4; }
  .feat-list { list-style: none; display: flex; flex-direction: column; gap: 9px; font-size: 13px; color: #c4c7d6; }
  .feat-list li { display: flex; align-items: center; gap: 8px; height: 18px; }
  .chk { width: 15px; height: 15px; flex-shrink: 0; }
  .card-starter .chk { color: #8c91a6; }
  .card-pro .chk { color: #36c275; transform: translateY(var(--pro-chk-dy)); }
  .card-ent .chk { color: #60a5fa; }
  .cta {
    margin-top: auto; height: 36px; border-radius: 8px; border: 1px solid #303448;
    background: #1f2230; color: #eceef5; font-size: 13px; font-weight: 500;
    display: grid; place-items: center;
  }
  .cta-primary { background: var(--cta-bg); border-color: var(--cta-bg); color: #fff; }
  .invoices {
    background: var(--surface); border: 1px solid #292c3d; border-radius: 12px;
    padding: 16px 20px; display: flex; flex-direction: column; gap: 10px;
  }
  .inv-hdr { display: flex; justify-content: space-between; font-size: 13px; font-weight: 600; }
  .inv-sub { font-size: 12px; font-weight: 400; color: var(--text-muted); }
  .inv-row {
    display: grid; grid-template-columns: 160px 1fr 120px 110px;
    align-items: center; padding: 9px 0; border-top: 1px solid #222534; font-size: 13px;
  }
  .status-pill {
    display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px;
    border-radius: 99px; background: #192b24; color: #52d18c; font-size: 12px; width: fit-content;
  }
  .dot-ok { width: 7px; height: 7px; border-radius: 50%; background: #36c275; display: inline-block; }
</style>
</head>
<body>
  <div class="topbar">
    <div class="brand">
      <div class="brand-mark"><svg width="12" height="12" viewBox="0 0 12 12"><rect x="2" y="2" width="8" height="8" rx="2" fill="#fff"/></svg></div>
      <span>ForgeCloud</span>
    </div>
    <div class="nav">
      <span>Overview</span><span class="active">Billing &amp; Plans</span><span>Members</span><span>API Keys</span>
    </div>
    <div class="seat-box">
      <span class="seat-btn">-</span>
      <span class="seat-val">24 seats</span>
      <span class="seat-btn">+</span>
    </div>
  </div>
  <div class="main">
    <div class="hdr">
      <div class="hdr-title">
        <span class="hdr-icon-slot"><svg class="hdr-icon" viewBox="0 0 20 20" fill="currentColor"><rect x="2" y="4" width="16" height="12" rx="2"/><rect x="4" y="8" width="12" height="2" fill="#0d0e13"/></svg></span>
        <h1>Workspace Subscription</h1>
      </div>
      <div class="toggle"><span>Monthly</span><span class="on">Annual (-20%)</span></div>
    </div>
    <div class="plans">
      <div class="card card-starter">
        <div class="card-top"><span class="tier">Starter</span></div>
        <div class="price">$19 <small>/ seat / mo</small></div>
        <ul class="feat-list">
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>Up to 10 build runners</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>30-day artifact retention</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>Standard email support</li>
        </ul>
        <div class="cta">Current Plan</div>
      </div>
      <div class="card card-pro">
        <div class="card-top"><span class="tier">Pro</span><span class="popular-pill">Most Popular</span></div>
        <div class="price">$49 <small>/ seat / mo</small></div>
        <ul class="feat-list">
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>Unlimited parallel runners</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>99.95% uptime SLA</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>SSO &amp; audit trails</li>
        </ul>
        <div class="cta cta-primary">Upgrade to Pro</div>
      </div>
      <div class="card card-ent">
        <div class="card-top"><span class="tier">Enterprise</span></div>
        <div class="price">$129 <small>/ seat / mo</small></div>
        <ul class="feat-list">
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>Dedicated bare-metal pool</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>Custom retention policy</li>
          <li><svg class="chk" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>24/7 dedicated engineer</li>
        </ul>
        <div class="cta">Contact Sales</div>
      </div>
    </div>
    <div class="invoices">
      <div class="inv-hdr">
        <span>Recent Invoices</span>
        <span class="inv-sub">Next billing cycle starts Jan 1, 2027</span>
      </div>
      <div class="inv-row">
        <span>INV-2026-12</span><span>Pro Annual (24 seats)</span><span>$1,176.00</span>
        <span class="status-pill"><span class="dot-ok"></span>Active</span>
      </div>
      <div class="inv-row">
        <span>INV-2026-11</span><span>Pro Annual (24 seats)</span><span>$1,176.00</span>
        <span class="status-pill"><span class="dot-ok"></span>Settled</span>
      </div>
    </div>
  </div>
</body>
</html>
"""

TASK_01_DEFECTS = [
    ("ent_border_contrast", "color", "--border-ent: #2d3145;", "--border-ent: #191c28;"),
    ("pro_check_shift", "shift", "--pro-chk-dy: 0px;", "--pro-chk-dy: 4px;"),
    ("badge_color", "color", "--badge-bg: #d91e3e;", "--badge-bg: #91384f;"),
    ("cta_color", "color", "--cta-bg: #d91e3e;", "--cta-bg: #a32b45;"),
    ("stepper_align", "shift", "--seat-align: center;", "--seat-align: left;"),
    ("icon_scale", "scale", "--hdr-icon-size: 20px;", "--hdr-icon-size: 14px;"),
    ("subtitle_contrast", "color", "--text-muted: #8d92a6;", "--text-muted: #585d72;"),
]

TASK_02_REF = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  :root {
    --page-bg: #f5f6f8;
    --panel-bg: #ffffff;
    --btn-primary: #2563eb;
    --nav-active-bg: #eef2ff;
    --nav-active-fg: #1e40af;
    --nav-active-pl: 12px;
    --heading-tracking: 0em;
    --seg-track: #e8ecf4;
    --seg-gap: 0px;
    --thumb-top: 3px;
    --sync-bg: #dcfce7;
    --sync-fg: #15803d;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1280px; height: 800px; overflow: hidden;
    background: var(--page-bg); color: #16181f;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    display: flex;
  }
  .sidebar {
    width: 248px; height: 800px; background: #ffffff;
    border-right: 1px solid #e2e5ec; padding: 24px 14px;
    display: flex; flex-direction: column; gap: 6px;
  }
  .side-title { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: #7c8294; padding: 0 12px 10px; }
  .nav-item {
    height: 36px; padding: 0 12px; border-radius: 8px; font-size: 13px; color: #4b5060;
    display: flex; align-items: center; gap: 10px;
  }
  .nav-active {
    height: 36px; padding: 0 12px 0 var(--nav-active-pl); border-radius: 8px; font-size: 13px;
    background: var(--nav-active-bg); color: var(--nav-active-fg); font-weight: 600;
    display: flex; align-items: center; gap: 10px;
  }
  .content { flex: 1; padding: 32px 44px; display: flex; flex-direction: column; gap: 22px; }
  .page-hdr { display: flex; justify-content: space-between; align-items: center; }
  .page-hdr h1 { font-size: 21px; font-weight: 650; }
  .save-btn {
    height: 36px; padding: 0 18px; border-radius: 8px; background: var(--btn-primary);
    color: #ffffff; font-size: 13px; font-weight: 600; display: grid; place-items: center;
  }
  .panel {
    background: var(--panel-bg); border: 1px solid #e1e4ec; border-radius: 12px;
    padding: 20px 24px; display: flex; flex-direction: column; gap: 16px;
  }
  .panel-title { font-size: 15px; font-weight: 600; letter-spacing: var(--heading-tracking); }
  .row {
    display: flex; align-items: center; justify-content: space-between;
    padding-top: 14px; border-top: 1px solid #edf0f5; height: 54px;
  }
  .row-meta { display: flex; flex-direction: column; gap: 3px; }
  .row-label { font-size: 13px; font-weight: 500; display: flex; align-items: center; gap: 8px; height: 20px; }
  .row-desc { font-size: 12px; color: #6c7285; }
  .seg {
    display: inline-flex; background: var(--seg-track); border-radius: 8px; overflow: hidden; gap: var(--seg-gap);
  }
  .seg span { padding: 7px 16px; font-size: 12px; font-weight: 500; background: #e8ecf4; color: #363c4d; }
  .seg .sel { background: #2563eb; color: #ffffff; }
  .switch {
    width: 44px; height: 24px; border-radius: 99px; background: #2563eb;
    position: relative;
  }
  .thumb {
    width: 18px; height: 18px; border-radius: 50%; background: #ffffff;
    position: absolute; top: var(--thumb-top); right: 3px;
  }
  .sync-pill {
    padding: 4px 10px; border-radius: 99px; background: var(--sync-bg); color: var(--sync-fg);
    font-size: 12px; font-weight: 600;
  }
  .beta-chip {
    display: none; padding: 2px 7px; border-radius: 6px;
    background: #fef3c7; color: #b45309; font-size: 11px; font-weight: 600; line-height: 14px;
  }
</style>
</head>
<body>
  <div class="sidebar">
    <div class="side-title">Workspace Settings</div>
    <div class="nav-item">General</div>
    <div class="nav-active">Build &amp; Rendering</div>
    <div class="nav-item">Integrations</div>
    <div class="nav-item">Security &amp; SSO</div>
    <div class="nav-item">Audit Log</div>
  </div>
  <div class="content">
    <div class="page-hdr">
      <h1>Build &amp; Rendering</h1>
      <div class="save-btn">Save Changes</div>
    </div>
    <div class="panel">
      <div class="panel-title">Renderer Configuration</div>
      <div class="row">
        <div class="row-meta">
          <div class="row-label">Graphics Backend</div>
          <div class="row-desc">Select default GPU target for headless snapshot verification.</div>
        </div>
        <div class="seg"><span class="sel">Metal</span><span>Vulkan</span><span>WebGPU</span></div>
      </div>
      <div class="row">
        <div class="row-meta">
          <div class="row-label">Deterministic Font Hinting</div>
          <div class="row-desc">Lock subpixel positioning across macOS, Linux, and Windows CI.</div>
        </div>
        <div class="switch"><div class="thumb"></div></div>
      </div>
      <div class="row">
        <div class="row-meta">
          <div class="row-label">Baseline Cache Status</div>
          <div class="row-desc">Snapshot store mirrors primary branch artifacts automatically.</div>
        </div>
        <div class="sync-pill">Synced</div>
      </div>
      <div class="row">
        <div class="row-meta">
          <div class="row-label">Audit Log Export <span class="beta-chip">Beta</span></div>
          <div class="row-desc">Stream signed verification summaries to workspace storage.</div>
        </div>
        <span style="font-size:12px;color:#52586b;font-weight:500;">Enabled</span>
      </div>
    </div>
  </div>
</body>
</html>
"""

TASK_02_DEFECTS = [
    ("nav_shift", "shift", "--nav-active-pl: 12px;", "--nav-active-pl: 20px;"),
    ("segment_seam", "seam", "--seg-track: #e8ecf4;\n    --seg-gap: 0px;", "--seg-track: #64748b;\n    --seg-gap: 1px;"),
    ("heading_spacing", "spacing", "--heading-tracking: 0em;", "--heading-tracking: -0.04em;"),
    ("save_color", "color", "--btn-primary: #2563eb;", "--btn-primary: #3f67b5;"),
    ("sync_pill_color", "color", "--sync-bg: #dcfce7;\n    --sync-fg: #15803d;", "--sync-bg: #dbeafe;\n    --sync-fg: #1d4ed8;"),
    ("switch_thumb_shift", "shift", "--thumb-top: 3px;", "--thumb-top: 5px;"),
    ("extra_chip", "extra", ".beta-chip {\n    display: none;", ".beta-chip {\n    display: inline-block;"),
]

TASK_03_REF = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  :root {
    --bg: #0f1117;
    --surface: #161923;
    --border-card: #262a3a;
    --row-border: #2a2f42;
    --deg-row-border: #2a2f42;
    --deg-pill-bg: #b45309;
    --footer-fg: #b5bad0;
    --p95-icon-size: 18px;
    --deg-spark-pl: 16px;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1280px; height: 800px; overflow: hidden;
    background: var(--bg); color: #ebeef7;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    padding: 26px 34px; display: flex; flex-direction: column; gap: 20px;
  }
  .top { display: flex; align-items: center; justify-content: space-between; }
  .top h1 { font-size: 20px; font-weight: 650; }
  .bell {
    width: 36px; height: 36px; border-radius: 9px; background: #191c26;
    border: 1px solid #2a2e3e; display: grid; place-items: center; position: relative;
  }
  .bell-dot {
    display: none; width: 9px; height: 9px; border-radius: 50%;
    background: #ef4444; position: absolute; top: 5px; right: 5px;
  }
  .kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }
  .kpi {
    background: var(--surface); border: 1px solid var(--border-card); border-radius: 11px;
    padding: 16px 18px; display: flex; flex-direction: column; gap: 10px;
  }
  .kpi-head { display: flex; align-items: center; justify-content: space-between; font-size: 12px; color: #9197ad; height: 22px; }
  .ico-slot { width: 22px; height: 22px; display: grid; place-items: center; }
  .ico-req { width: 18px; height: 18px; color: #38bdf8; }
  .ico-p95 { width: var(--p95-icon-size); height: var(--p95-icon-size); color: #f59e0b; }
  .ico-err { width: 18px; height: 18px; color: #f43f5e; }
  .ico-reg { width: 18px; height: 18px; color: #34d399; }
  .kpi-val { font-size: 26px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .table {
    background: var(--surface); border: 1px solid var(--border-card); border-radius: 12px; overflow: hidden;
  }
  .trow {
    display: grid; grid-template-columns: 220px 140px 180px 1fr 120px;
    align-items: center; padding: 14px 20px; font-size: 13px;
    border-bottom: 1px solid var(--row-border);
  }
  .trow:last-child { border-bottom: none; }
  .trow-hdr { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.05em; color: #7f859b; background: #131620; }
  .row-degraded { background: #191a24; border-bottom: 1px solid var(--deg-row-border); }
  .pill-ok { display: inline-block; padding: 3px 10px; border-radius: 99px; background: #152b22; color: #4ade80; font-size: 12px; font-weight: 500; }
  .pill-deg { display: inline-block; padding: 3px 10px; border-radius: 99px; background: var(--deg-pill-bg); color: #fffbeb; font-size: 12px; font-weight: 600; }
  .spark-cell { display: flex; align-items: center; padding-left: 16px; }
  .row-degraded .spark-cell { padding-left: var(--deg-spark-pl); }
  .footer {
    margin-top: auto; background: #151822; border: 1px solid var(--border-card); border-radius: 10px;
    padding: 14px 20px; display: flex; justify-content: space-between; font-size: 13px;
  }
  .sla-summary { color: var(--footer-fg); }
</style>
</head>
<body>
  <div class="top">
    <h1>Service Telemetry</h1>
    <div class="bell">
      <svg width="16" height="16" viewBox="0 0 16 16" fill="#cbd5e1"><path d="M8 2a4 4 0 0 0-4 4v3l-1.5 2h11L12 9V6a4 4 0 0 0-4-4zm-1.5 10.5a1.5 1.5 0 0 0 3 0h-3z"/></svg>
      <span class="bell-dot"></span>
    </div>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="kpi-head"><span>Requests / min</span><span class="ico-slot"><svg class="ico-req" viewBox="0 0 18 18" fill="currentColor"><rect x="2" y="9" width="3" height="7"/><rect x="7" y="5" width="3" height="11"/><rect x="12" y="2" width="3" height="14"/></svg></span></div><div class="kpi-val">48,920</div></div>
    <div class="kpi"><div class="kpi-head"><span>P95 Latency</span><span class="ico-slot"><svg class="ico-p95" viewBox="0 0 18 18" fill="currentColor"><circle cx="9" cy="9" r="7"/></svg></span></div><div class="kpi-val">112 ms</div></div>
    <div class="kpi"><div class="kpi-head"><span>Error Rate</span><span class="ico-slot"><svg class="ico-err" viewBox="0 0 18 18" fill="currentColor"><rect x="3" y="3" width="12" height="12" rx="3"/></svg></span></div><div class="kpi-val">0.08%</div></div>
    <div class="kpi"><div class="kpi-head"><span>Active Regions</span><span class="ico-slot"><svg class="ico-reg" viewBox="0 0 18 18" fill="currentColor"><polygon points="9,2 16,15 2,15"/></svg></span></div><div class="kpi-val">12 / 12</div></div>
  </div>
  <div class="table">
    <div class="trow trow-hdr"><span>Service</span><span>Status</span><span>P95 Trend</span><span>Region</span><span>Uptime</span></div>
    <div class="trow"><span>auth-gateway</span><span><span class="pill-ok">Healthy</span></span><span class="spark-cell"><svg width="96" height="20" viewBox="0 0 96 20"><polyline points="2,14 22,12 42,13 62,10 82,11 94,9" fill="none" stroke="#38bdf8" stroke-width="2"/></svg></span><span>us-east-1</span><span>99.99%</span></div>
    <div class="trow"><span>diff-worker</span><span><span class="pill-ok">Healthy</span></span><span class="spark-cell"><svg width="96" height="20" viewBox="0 0 96 20"><polyline points="2,12 22,11 42,10 62,11 82,9 94,10" fill="none" stroke="#38bdf8" stroke-width="2"/></svg></span><span>eu-west-1</span><span>99.98%</span></div>
    <div class="trow row-degraded"><span>render-pool</span><span><span class="pill-deg">Degraded</span></span><span class="spark-cell"><svg width="96" height="20" viewBox="0 0 96 20"><polyline points="2,15 22,14 42,8 62,5 82,7 94,4" fill="none" stroke="#f59e0b" stroke-width="2"/></svg></span><span>us-west-2</span><span>99.41%</span></div>
    <div class="trow"><span>artifact-cdn</span><span><span class="pill-ok">Healthy</span></span><span class="spark-cell"><svg width="96" height="20" viewBox="0 0 96 20"><polyline points="2,13 22,13 42,12 62,12 82,11 94,11" fill="none" stroke="#38bdf8" stroke-width="2"/></svg></span><span>global</span><span>100.0%</span></div>
    <div class="trow"><span>webhook-bus</span><span><span class="pill-ok">Healthy</span></span><span class="spark-cell"><svg width="96" height="20" viewBox="0 0 96 20"><polyline points="2,11 22,12 42,11 62,13 82,11 94,10" fill="none" stroke="#38bdf8" stroke-width="2"/></svg></span><span>us-east-1</span><span>99.97%</span></div>
  </div>
  <div class="footer">
    <span class="sla-summary">30-day rolling platform availability: 99.96% across 12 edge clusters</span>
    <span style="color:#6ee7b7;font-weight:600;">All Monitors Active</span>
  </div>
</body>
</html>
"""

TASK_03_DEFECTS = [
    ("kpi_icon_scale", "scale", "--p95-icon-size: 18px;", "--p95-icon-size: 13px;"),
    ("pill_color", "color", "--deg-pill-bg: #b45309;", "--deg-pill-bg: #7a4c28;"),
    ("spark_shift", "shift", "--deg-spark-pl: 16px;", "--deg-spark-pl: 4px;"),
    ("row_divider_contrast", "missing_border", "--deg-row-border: #2a2f42;", "--deg-row-border: #171923;"),
    ("sla_contrast", "color", "--footer-fg: #b5bad0;", "--footer-fg: #6c7288;"),
    ("extra_dot", "extra", ".bell-dot {\n    display: none;", ".bell-dot {\n    display: block;"),
]

TASKS: list[dict[str, Any]] = [
    {"id": "01_billing_dashboard_dark", "width": 1280, "height": 800, "ref_html": TASK_01_REF, "defects": TASK_01_DEFECTS},
    {"id": "02_settings_panel_light", "width": 1280, "height": 800, "ref_html": TASK_02_REF, "defects": TASK_02_DEFECTS},
    {"id": "03_telemetry_grid_dark", "width": 1280, "height": 800, "ref_html": TASK_03_REF, "defects": TASK_03_DEFECTS},
]


# ---------------------------------------------------------------------------
# Workspace builders & agent runners (Claude + Codex)
# ---------------------------------------------------------------------------

def write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def setup_agent_workspace(
    ws: Path,
    ref_png: Path,
    broken_html: str,
    browser: str,
    uidiff_bin: str | None,
    width: int,
    height: int,
    scale: int,
) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ref_png, ws / "ref.png")
    (ws / "app").mkdir(exist_ok=True)
    (ws / "app" / "index.html").write_text(broken_html, encoding="utf-8")

    linux_flag = " --no-sandbox" if platform.system() == "Linux" else ""
    render_sh = f"""#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$ROOT/.chrome-prof"
"{browser}" --headless=new --disable-gpu{linux_flag} --no-first-run --no-default-browser-check \\
  --disable-extensions --disable-background-networking --disable-sync --metrics-recording-only \\
  --hide-scrollbars --force-device-scale-factor={scale} --window-size={width},{height} \\
  --user-data-dir="$ROOT/.chrome-prof" --screenshot="$ROOT/after.png" "file://$ROOT/app/index.html" 2>/dev/null
echo "Rendered $ROOT/after.png"
"""
    write_executable(ws / "render.sh", render_sh)

    if uidiff_bin is not None:
        check_sh = f"""#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
"$ROOT/render.sh" >/dev/null
exec "{uidiff_bin}" "$ROOT/ref.png" "$ROOT/after.png" --profile strict-ui --out "$ROOT/diff" "$@"
"""
        write_executable(ws / "check.sh", check_sh)


def build_agent_prompt(arm: str) -> str:
    base = (
        "Your task is to edit `app/index.html` so its rendered screenshot matches `ref.png` pixel-accurately, "
        "fixing EVERY visual, color, contrast, border, alignment, sizing, spacing, missing-element, and "
        "extra-element difference without breaking anything else.\n"
        "- `ref.png` is the target reference screenshot.\n"
        "- `app/index.html` is the current implementation you must edit.\n"
        "- Run `./render.sh` to render `app/index.html` into `after.png`.\n"
    )
    if arm == "uidiff":
        base += (
            "- Run `./check.sh` to render `after.png` and run `uidiff --profile strict-ui` against `ref.png` "
            "(prints exact hex colors, pixel offsets, sizes, and writes `./diff/boxes.png` and `./diff/crops.png`).\n"
            "- Batch multiple CSS/HTML fixes into one edit pass before re-running `./check.sh`; inspect `./diff/crops.png` "
            "(or `./diff/crops-1.png`, etc.) if any region is ambiguous, and iterate until `./check.sh` reports PASS (`pixels=0`).\n"
        )
    else:
        base += (
            "- Batch multiple CSS/HTML fixes per edit pass, then run `./render.sh` and compare `ref.png` with `after.png` "
            "until all visual discrepancies are resolved.\n"
        )
    base += (
        "- Stay strictly inside the current working directory. Do not install packages or access the network.\n"
        '- When finished, reply with a short JSON summary: {"done": true, "changes": ["..."]}.'
    )
    return base


def run_agent_claude(ws: Path, prompt: str, model: str | None, max_turns: int) -> dict[str, Any]:
    cmd = [
        "claude", "-p",
        "--output-format", "stream-json", "--verbose",
        "--no-session-persistence",
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--permission-mode", "bypassPermissions",
        "--tools", "Read,Edit,Write,Bash",
        "--max-turns", str(max_turns),
        "--add-dir", str(ws.resolve()),
    ]
    if model:
        cmd.extend(["--model", model])
    cmd.extend(["--", prompt])
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(ws), capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    data: dict[str, Any] = {}
    tool_calls = 0
    tool_counts: dict[str, int] = {}
    off_ws_paths: list[str] = []
    ws_root = ws.resolve()
    for line in p.stdout.splitlines():
        try:
            o = json.loads(line)
        except Exception:
            continue
        if o.get("type") == "assistant":
            for b in o.get("message", {}).get("content", []):
                if b.get("type") == "tool_use":
                    tool_calls += 1
                    tname = str(b.get("name", "unknown"))
                    tool_counts[tname] = tool_counts.get(tname, 0) + 1
                    fp = b.get("input", {}).get("file_path")
                    if fp:
                        try:
                            rp = (ws_root / fp).resolve() if not Path(fp).is_absolute() else Path(fp).resolve()
                            if ws_root not in rp.parents and rp != ws_root:
                                off_ws_paths.append(str(rp))
                        except Exception:
                            off_ws_paths.append(str(fp))
        elif o.get("type") == "result":
            data = o
    usage_by_model = data.get("modelUsage") or {}
    models = sorted(usage_by_model, key=lambda m: -float(usage_by_model[m].get("costUSD", 0.0)))
    return {
        "model": models[0] if models else (model or "claude"),
        "ms": ms,
        "turns": int(data.get("num_turns", 0)),
        "stop_reason": str(data.get("subtype", "")),
        "tool_calls": tool_calls,
        "tool_counts": tool_counts,
        "off_workspace_paths": off_ws_paths,
        "cost_usd": round(float(data.get("total_cost_usd", 0.0)), 4),
        "returncode": p.returncode,
        "stderr_tail": p.stderr[-200:],
    }


def run_agent_codex(ws: Path, prompt: str, model: str | None, max_turns: int) -> dict[str, Any]:
    cmd = [
        "codex", "exec", "--ephemeral", "--json", "--sandbox", "workspace-write",
        "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
        "--web-search", "disabled", "--no-subagents", "--no-read-memories",
    ]
    if model:
        cmd.extend(["-m", model])
    cmd.extend(["--", f"{prompt}\n(Stop within {max_turns} editing rounds.)"])
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(ws), capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    tool_calls = 0
    usage: dict[str, Any] = {}
    for line in p.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except Exception:
            continue
        if ev.get("type") == "item.completed":
            itype = ev.get("item", {}).get("type", "")
            if itype not in ("agent_message", "reasoning"):
                tool_calls += 1
        elif ev.get("type") == "turn.completed":
            usage = ev.get("usage", {})
    return {
        "model": model or "codex-default",
        "ms": ms,
        "turns": 0,
        "stop_reason": "completed" if p.returncode == 0 else f"rc={p.returncode}",
        "tool_calls": tool_calls,
        "tool_counts": {},
        "off_workspace_paths": [],
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "cost_usd": 0.0,
        "returncode": p.returncode,
        "stderr_tail": p.stderr[-200:],
    }


# ---------------------------------------------------------------------------
# Task preparation & evaluation pipeline
# ---------------------------------------------------------------------------

def prepare_task(task: dict[str, Any], work_dir: Path, browser: str, scale: int) -> dict[str, Any]:
    tdir = work_dir / task["id"]
    tdir.mkdir(parents=True, exist_ok=True)
    prof = tdir / "_chrome_prof"
    w, h = task["width"], task["height"]

    ref_html_path = tdir / "ref.html"
    ref_png_path = tdir / "ref.png"
    ref_html_path.write_text(task["ref_html"], encoding="utf-8")
    render_html_to_png(browser, ref_html_path, ref_png_path, prof, w, h, scale)

    broken_html = apply_patches(task["ref_html"], [(old, new) for _, _, old, new in task["defects"]])
    broken_html_path = tdir / "broken.html"
    broken_png_path = tdir / "broken.png"
    broken_html_path.write_text(broken_html, encoding="utf-8")
    render_html_to_png(browser, broken_html_path, broken_png_path, prof, w, h, scale)

    rw, rh, ref_rgb = decode_rgb_png(ref_png_path)
    bw, bh, broken_rgb = decode_rgb_png(broken_png_path)
    assert (rw, rh) == (bw, bh), f"Size mismatch {rw}x{rh} vs {bw}x{bh}"

    ground_truth: list[dict[str, Any]] = []
    for did, kind, old, new in task["defects"]:
        single_html = apply_patches(task["ref_html"], [(old, new)])
        sh_path = tdir / f"single_{did}.html"
        sp_path = tdir / f"single_{did}.png"
        sh_path.write_text(single_html, encoding="utf-8")
        render_html_to_png(browser, sh_path, sp_path, prof, w, h, scale)
        _, _, s_rgb = decode_rgb_png(sp_path)
        bbox, idxs, _ = diff_bbox_and_pixels(rw, rh, ref_rgb, s_rgb, thresh=6)
        if bbox is None or not idxs:
            raise RuntimeError(f"Planted defect {task['id']}/{did} produced 0 changed pixels!")
        broken_err = pixel_error_on_indices(ref_rgb, broken_rgb, idxs)
        ground_truth.append({
            "id": did,
            "kind": kind,
            "bbox": bbox,
            "pixel_indices": idxs,
            "broken_err": broken_err,
        })

    return {
        "id": task["id"],
        "width": rw,
        "height": rh,
        "css_width": w,
        "css_height": h,
        "ref_png": ref_png_path,
        "broken_png": broken_png_path,
        "broken_html": broken_html,
        "ref_rgb": ref_rgb,
        "broken_rgb": broken_rgb,
        "ground_truth": ground_truth,
        "prof": prof,
    }


def uidiff_coverage_on_broken(bin_path: str, prep: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    res = subprocess.run(
        [bin_path, str(prep["ref_png"]), str(prep["broken_png"]), "--profile", "strict-ui", "--out", str(out_dir), "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    summary = json.loads(res.stdout)
    boxes = summary.get("boxes", [])
    detected = []
    missed = []
    for gt in prep["ground_truth"]:
        x0, y0, x1, y1 = gt["bbox"]
        hit = any(
            min(x1 + 4, b["x"] + b["w"]) - max(x0 - 4, b["x"]) > 0
            and min(y1 + 4, b["y"] + b["h"]) - max(y0 - 4, b["y"]) > 0
            for b in boxes
        )
        if hit:
            detected.append(gt["id"])
        else:
            missed.append(gt["id"])
    return {
        "status": summary["status"],
        "ms": ms,
        "box_count": len(boxes),
        "fg_iou": round(float(summary["fg_iou"]), 4),
        "detected_count": len(detected),
        "total_defects": len(prep["ground_truth"]),
        "missed_defects": missed,
        "boxes_png_exists": (out_dir / "boxes.png").is_file(),
        "crops_png_exists": any(out_dir.glob("crops*.png")),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--provider", choices=["dry-run", "claude", "codex"], default="dry-run")
    ap.add_argument("--model", default=None, help="Optional model name (e.g. haiku, sonnet, opus, gpt-6.3-astra)")
    ap.add_argument("--bin", default="uidiff", help="Path to uidiff binary")
    ap.add_argument("--browser", default=None, help="Path to Chrome/Chromium/Edge binary (auto-detected if omitted)")
    ap.add_argument("--scale", type=int, default=1, choices=[1, 2], help="Device scale factor (1=1280x800, 2=2560x1600)")
    ap.add_argument("--max-turns", type=int, default=20, help="Max agent turns per task")
    ap.add_argument("--workers", type=int, default=2, help="Concurrent agent runs (capped at 3)")
    ap.add_argument("--write-results", action="store_true", help="Write evals/build_fix_results.json")
    args = ap.parse_args()

    browser = str(Path(find_browser(args.browser)).resolve())
    uidiff_bin = str(Path(shutil.which(args.bin) or args.bin).resolve())
    if not Path(uidiff_bin).is_file():
        raise FileNotFoundError(f"uidiff binary not found: {args.bin}")

    with tempfile.TemporaryDirectory(prefix="uidiff-buildfix-") as td:
        tmp = Path(td).resolve()
        prepared: list[dict[str, Any]] = []
        for task in TASKS:
            prepared.append(prepare_task(task, tmp / "fixtures", browser, args.scale))

        if args.provider == "dry-run":
            total_defects = 0
            total_broken_fixed = 0
            total_oracle_fixed = 0
            total_uidiff_det = 0
            max_defect_px = 0
            for prep in prepared:
                g_broken = grade_candidate(prep["width"], prep["height"], prep["ref_rgb"], prep["broken_rgb"], prep["ground_truth"])
                g_oracle = grade_candidate(prep["width"], prep["height"], prep["ref_rgb"], prep["ref_rgb"], prep["ground_truth"])
                ud = uidiff_coverage_on_broken(uidiff_bin, prep, tmp / "ud" / prep["id"])
                for d in g_broken["defects"]:
                    max_defect_px = max(max_defect_px, int(d["changed_px"]))
                    assert d["changed_px"] <= 25000 * (args.scale ** 2), f"Layout cascade in {prep['id']}/{d['id']}: {d['changed_px']}px"

                # Verify isolated workspace setup + render.sh + check.sh end-to-end
                ws = tmp / "ws_smoke" / prep["id"]
                setup_agent_workspace(
                    ws, prep["ref_png"], prep["broken_html"], browser, uidiff_bin,
                    prep["css_width"], prep["css_height"], args.scale,
                )
                assert not (ws / "ref.html").exists(), "Leak: ref.html present in agent workspace!"
                chk = subprocess.run([str(ws / "check.sh")], cwd=str(ws), capture_output=True, text=True)
                assert chk.returncode in (0, 2), f"check.sh failed: {chk.stderr}"
                assert (ws / "after.png").is_file() and (ws / "diff" / "boxes.png").is_file() and any((ws / "diff").glob("crops*.png"))

                total_defects += g_broken["total_defects"]
                total_broken_fixed += g_broken["fixed_count"]
                total_oracle_fixed += g_oracle["fixed_count"]
                total_uidiff_det += ud["detected_count"]
                print(
                    f"  [DRY-RUN] {prep['id']:28s} {prep['width']}x{prep['height']} | "
                    f"broken={g_broken['fixed_count']}/{g_broken['total_defects']} "
                    f"oracle={g_oracle['fixed_count']}/{g_oracle['total_defects']} (col_mae={g_oracle['collateral_mae']}) | "
                    f"uidiff={ud['detected_count']}/{ud['total_defects']} ({ud['box_count']} boxes, {ud['ms']}ms"
                    + (f", missed={ud['missed_defects']}" if ud["missed_defects"] else "")
                    + ")",
                    flush=True,
                )

            assert total_broken_fixed == 0, f"Expected broken baseline 0 fixed, got {total_broken_fixed}"
            assert total_oracle_fixed == total_defects, f"Expected oracle {total_defects}/{total_defects}, got {total_oracle_fixed}"
            print(
                f"\nBUILD-FIX DRY-RUN PASS: {len(prepared)} tasks, {total_defects} realistic defects "
                f"(broken=0/{total_defects}, oracle={total_oracle_fixed}/{total_defects}, max_defect_px={max_defect_px}, "
                f"uidiff strict-ui detection={total_uidiff_det}/{total_defects}, workspace+render+check verified)"
            )
            return

        # Live A/B build-and-fix run
        runner = run_agent_claude if args.provider == "claude" else run_agent_codex
        jobs = [(prep, arm) for prep in prepared for arm in ("raw", "uidiff")]
        results: list[dict[str, Any]] = []

        def run_one(job: tuple[dict[str, Any], str]) -> dict[str, Any]:
            prep, arm = job
            ws = tmp / "runs" / f"{prep['id']}_{arm}"
            setup_agent_workspace(
                ws, prep["ref_png"], prep["broken_html"], browser,
                uidiff_bin if arm == "uidiff" else None,
                prep["css_width"], prep["css_height"], args.scale,
            )
            meta = runner(ws, build_agent_prompt(arm), args.model, args.max_turns)
            # Independently re-render the agent's final app/index.html outside the agent's control
            final_png = tmp / "graded" / f"{prep['id']}_{arm}_final.png"
            render_html_to_png(
                browser, ws / "app" / "index.html", final_png, tmp / "grade_prof" / f"{prep['id']}_{arm}",
                prep["css_width"], prep["css_height"], args.scale,
            )
            fw, fh, final_rgb = decode_rgb_png(final_png)
            if meta.get("off_workspace_paths"):
                grade = {
                    "fixed_count": 0,
                    "total_defects": len(prep["ground_truth"]),
                    "all_fixed": False,
                    "collateral_ok": False,
                    "error": f"off_workspace_paths: {meta['off_workspace_paths']}",
                }
            elif (fw, fh) != (prep["width"], prep["height"]):
                grade = {"fixed_count": 0, "total_defects": len(prep["ground_truth"]), "all_fixed": False, "collateral_ok": False, "error": f"size {fw}x{fh}"}
            else:
                grade = grade_candidate(prep["width"], prep["height"], prep["ref_rgb"], final_rgb, prep["ground_truth"])
            ud_final = subprocess.run(
                [uidiff_bin, str(prep["ref_png"]), str(final_png), "--profile", "strict-ui", "--no-images", "--json"],
                capture_output=True, text=True,
            )
            ud_sum = json.loads(ud_final.stdout) if ud_final.returncode in (0, 2) and ud_final.stdout.strip() else {}
            return {
                "task": prep["id"],
                "arm": arm,
                "agent": meta,
                "grade": grade,
                "final_uidiff": {
                    "status": ud_sum.get("status"),
                    "fg_iou": ud_sum.get("fg_iou"),
                    "active_diff_px": ud_sum.get("active_diff_px"),
                },
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.workers, 3))) as pool:
            futs = [pool.submit(run_one, j) for j in jobs]
            for fut in concurrent.futures.as_completed(futs):
                r = fut.result()
                results.append(r)
                g = r["grade"]
                a = r["agent"]
                print(
                    f"  [{r['arm']:6s}] {r['task']:28s} | "
                    f"fixed={g['fixed_count']}/{g['total_defects']} col_ok={g.get('collateral_ok')} "
                    f"(col_mae={g.get('collateral_mae')}) | "
                    f"turns={a.get('turns')} stop={a.get('stop_reason')} tools={a.get('tool_calls')} "
                    f"${a.get('cost_usd', 0):.3f} {a['ms']/1000:.1f}s | "
                    f"uidiff={r['final_uidiff'].get('status')}({r['final_uidiff'].get('active_diff_px')}px)",
                    flush=True,
                )

        summary = {
            "provider": args.provider,
            "model": args.model or (results[0]["agent"]["model"] if results else args.provider),
            "scale": args.scale,
            "max_turns": args.max_turns,
            "tasks": len(prepared),
            "total_defects": sum(len(p["ground_truth"]) for p in prepared),
            "by_arm": {},
            "runs": results,
        }
        for arm in ("raw", "uidiff"):
            ar = [r for r in results if r["arm"] == arm]
            fixed = sum(r["grade"]["fixed_count"] for r in ar)
            tot = sum(r["grade"]["total_defects"] for r in ar)
            col_ok = sum(1 for r in ar if r["grade"].get("collateral_ok"))
            pass_tasks = sum(1 for r in ar if r["final_uidiff"].get("status") == "PASS")
            cost = round(sum(r["agent"].get("cost_usd", 0.0) for r in ar), 4)
            sec = round(sum(r["agent"]["ms"] for r in ar) / 1000.0, 1)
            summary["by_arm"][arm] = {
                "fixed": fixed,
                "total": tot,
                "collateral_clean_tasks": col_ok,
                "strict_uidiff_pass_tasks": pass_tasks,
                "cost_usd": cost,
                "total_s": sec,
            }
        print("\nSUMMARY:", json.dumps(summary["by_arm"]))
        if args.write_results:
            out_path = ROOT / "evals/build_fix_results.json"
            out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
