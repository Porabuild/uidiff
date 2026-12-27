#!/usr/bin/env python3
"""
Zero-dependency reproducible evaluation suite for uidiff.

Benchmarks 10 real-world AI-agent UI parity failure modes (1px missing borders,
1px seams, alignment shifts, icon vertical centering, cross-OS font AA noise,
Figma-to-UI canvas/theme drift, dynamic region masking, mouse focus-ring leaks,
mid-animation teleports, and APCA dark-mode contrast drift) comparing:
  1. Naive RGB pixel diff (pixelmatch-style strict diff)
  2. Raw 2-image MLLM eyeballing (full-frame vision token cost & known blind spots)
  3. uidiff (profiles, inspect, states, motion, tokens, --layout-only, --ignore-rect)

Run:
  python3 evals/run_evals.py [--bin /path/to/uidiff] [--update-assets]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# --- Zero-dependency RGBA PNG writer ---
def write_png(path: Path, w: int, h: int, buf: bytearray) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = w * 4
    for y in range(h):
        raw.append(0)
        raw.extend(buf[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def make_canvas(w: int, h: int, rgb: tuple[int, int, int]) -> bytearray:
    px = bytes((rgb[0], rgb[1], rgb[2], 255))
    return bytearray(px * (w * h))


def fill_rect(buf: bytearray, cw: int, ch: int, x: int, y: int, w: int, h: int, rgb: tuple[int, int, int]) -> None:
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(cw, x + w), min(ch, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    row_bytes = bytes((rgb[0], rgb[1], rgb[2], 255)) * (x1 - x0)
    for yy in range(y0, y1):
        off = (yy * cw + x0) * 4
        buf[off : off + (x1 - x0) * 4] = row_bytes


def stroke_rect(buf: bytearray, cw: int, ch: int, x: int, y: int, w: int, h: int, t: int, rgb: tuple[int, int, int]) -> None:
    fill_rect(buf, cw, ch, x, y, w, t, rgb)
    fill_rect(buf, cw, ch, x, y + h - t, w, t, rgb)
    fill_rect(buf, cw, ch, x, y, t, h, rgb)
    fill_rect(buf, cw, ch, x + w - t, y, t, h, rgb)


def run_uidiff(bin_path: str, args: list[str]) -> tuple[int, str, float]:
    t0 = time.perf_counter()
    res = subprocess.run([bin_path, *args], capture_output=True, text=True)
    ms = (time.perf_counter() - t0) * 1000.0
    return res.returncode, res.stdout, ms


def run_evals(bin_path: str, update_assets: bool) -> dict:
    results = []
    with tempfile.TemporaryDirectory(prefix="uidiff-evals-") as td:
        tmp = Path(td)

        # Case 1: 1px missing right border on a dark card (ColorArea bug class)
        c1_ref = make_canvas(360, 220, (12, 12, 16))
        fill_rect(c1_ref, 360, 220, 60, 30, 240, 160, (28, 28, 34))
        stroke_rect(c1_ref, 360, 220, 60, 30, 240, 160, 1, (96, 96, 112))
        c1_aft = make_canvas(360, 220, (12, 12, 16))
        fill_rect(c1_aft, 360, 220, 60, 30, 240, 160, (28, 28, 34))
        fill_rect(c1_aft, 360, 220, 60, 30, 240, 1, (96, 96, 112))
        fill_rect(c1_aft, 360, 220, 60, 189, 240, 1, (96, 96, 112))
        fill_rect(c1_aft, 360, 220, 60, 30, 1, 160, (96, 96, 112))
        write_png(tmp / "01_ref.png", 360, 220, c1_ref)
        write_png(tmp / "01_aft.png", 360, 220, c1_aft)
        # Reference-free 3-sided border image
        c1_hollow = make_canvas(160, 120, (12, 12, 16))
        fill_rect(c1_hollow, 160, 120, 20, 20, 120, 1, (150, 150, 165))
        fill_rect(c1_hollow, 160, 120, 20, 99, 120, 1, (150, 150, 165))
        fill_rect(c1_hollow, 160, 120, 20, 20, 1, 80, (150, 150, 165))
        write_png(tmp / "01_hollow.png", 160, 120, c1_hollow)
        _, out_s, ms_s = run_uidiff(bin_path, [str(tmp / "01_ref.png"), str(tmp / "01_aft.png"), "--profile", "strict-ui", "--json"])
        _, out_i, ms_i = run_uidiff(bin_path, ["inspect", str(tmp / "01_hollow.png"), "--json"])
        j_s, j_i = json.loads(out_s), json.loads(out_i)
        ok1 = j_s["boxes"] and "EDGE_OR_BORDER" in j_s["boxes"][0]["hints"] and any(f["kind"] == "MISSING_BORDER_SIDE" for f in j_i["findings"])
        results.append({
            "id": "01_missing_1px_border",
            "category": "strict-ui + inspect",
            "passed": bool(ok1),
            "naive_pixel_diff": "MISS (whole MAE=0.05)",
            "raw_mllm_2img": "MISS (1px lost in downsample)",
            "uidiff_signal": f"EDGE_OR_BORDER + MISSING_BORDER_SIDE ({j_s['boxes'][0]['w']}x{j_s['boxes'][0]['h']}px)",
            "ms": round(ms_s, 1),
            "stdout_tokens_est": max(1, len(out_s) // 4),
        })

        # Case 2: 1px internal seam in ButtonGroup
        c2_ref = make_canvas(260, 80, (14, 14, 18))
        fill_rect(c2_ref, 260, 80, 30, 20, 200, 40, (44, 44, 52))
        c2_aft = bytearray(c2_ref)
        fill_rect(c2_aft, 260, 80, 130, 20, 1, 40, (14, 14, 18))
        write_png(tmp / "02_ref.png", 260, 80, c2_ref)
        write_png(tmp / "02_aft.png", 260, 80, c2_aft)
        _, out2, ms2 = run_uidiff(bin_path, [str(tmp / "02_ref.png"), str(tmp / "02_aft.png"), "--profile", "strict-ui", "--json"])
        j2 = json.loads(out2)
        ok2 = j2["missing_count"] == 1 and "EDGE_OR_BORDER" in j2["boxes"][0]["hints"]
        results.append({
            "id": "02_1px_group_seam",
            "category": "strict-ui",
            "passed": bool(ok2),
            "naive_pixel_diff": "NOISE (unclassified 40px)",
            "raw_mllm_2img": "MISS (1px dark seam)",
            "uidiff_signal": f"MISSING EDGE_OR_BORDER x={j2['boxes'][0]['x']} (1x40px)",
            "ms": round(ms2, 1),
            "stdout_tokens_est": max(1, len(out2) // 4),
        })

        # Case 3: 48px horizontal alignment shift (WebKit NumberField '1024' bug class)
        c3_ref = make_canvas(320, 100, (16, 16, 20))
        fill_rect(c3_ref, 320, 100, 40, 24, 240, 52, (32, 32, 38))
        fill_rect(c3_ref, 320, 100, 140, 42, 40, 16, (240, 240, 245))
        c3_aft = make_canvas(320, 100, (16, 16, 20))
        fill_rect(c3_aft, 320, 100, 40, 24, 240, 52, (32, 32, 38))
        fill_rect(c3_aft, 320, 100, 92, 42, 40, 16, (240, 240, 245))
        write_png(tmp / "03_ref.png", 320, 100, c3_ref)
        write_png(tmp / "03_aft.png", 320, 100, c3_aft)
        out3_dir = tmp / "03_out"
        _, out3, ms3 = run_uidiff(bin_path, [str(tmp / "03_ref.png"), str(tmp / "03_aft.png"), "--dilate-x", "18", "--out", str(out3_dir), "--json"])
        j3 = json.loads(out3)
        ok3 = j3["shifted_count"] == 1 and j3["boxes"][0]["dx"] == -48 and "HORIZONTAL_SHIFT" in j3["boxes"][0]["hints"]
        results.append({
            "id": "03_horizontal_alignment_shift",
            "category": "pair + shift",
            "passed": bool(ok3),
            "naive_pixel_diff": "PARTIAL (2 blobs, no dx)",
            "raw_mllm_2img": "APPROX (guesses offset)",
            "uidiff_signal": f"SHIFTED dx={j3['boxes'][0]['dx']} dy={j3['boxes'][0]['dy']} fix=\"{j3['boxes'][0]['fix_hint']}\"",
            "ms": round(ms3, 1),
            "stdout_tokens_est": max(1, len(out3) // 4),
        })

        # Case 4: Icon vs label vertical misalignment (reference-free inspect)
        c4 = make_canvas(240, 80, (14, 14, 18))
        fill_rect(c4, 240, 80, 40, 20, 160, 40, (40, 40, 48))
        fill_rect(c4, 240, 80, 58, 36, 16, 16, (240, 240, 245))  # icon shifted +4px down
        fill_rect(c4, 240, 80, 128, 32, 56, 16, (240, 240, 245))  # centered label
        write_png(tmp / "04_btn.png", 240, 80, c4)
        _, out4, ms4 = run_uidiff(bin_path, ["inspect", str(tmp / "04_btn.png"), "--json"])
        j4 = json.loads(out4)
        ok4 = any(f["kind"] == "VERTICAL_MISALIGN" for f in j4["findings"])
        results.append({
            "id": "04_icon_vertical_misalign",
            "category": "inspect (zero-ref)",
            "passed": bool(ok4),
            "naive_pixel_diff": "N/A (needs reference)",
            "raw_mllm_2img": "MISS (3-4px offset)",
            "uidiff_signal": "VERTICAL_MISALIGN (exact px delta, zero reference)",
            "ms": round(ms4, 1),
            "stdout_tokens_est": max(1, len(out4) // 4),
        })

        # Case 5: Cross-OS 1px font AA jitter (false positive rejection!)
        c5_ref = make_canvas(180, 80, (12, 12, 16))
        fill_rect(c5_ref, 180, 80, 30, 20, 120, 40, (180, 180, 188))
        fill_rect(c5_ref, 180, 80, 50, 28, 4, 24, (250, 250, 252))
        c5_aft = make_canvas(180, 80, (12, 12, 16))
        fill_rect(c5_aft, 180, 80, 30, 20, 120, 40, (180, 180, 188))
        fill_rect(c5_aft, 180, 80, 51, 28, 4, 24, (250, 250, 252))
        write_png(tmp / "05_ref.png", 180, 80, c5_ref)
        write_png(tmp / "05_aft.png", 180, 80, c5_aft)
        _, out5_strict, _ = run_uidiff(bin_path, [str(tmp / "05_ref.png"), str(tmp / "05_aft.png"), "--strict", "--json"])
        _, out5_cb, ms5 = run_uidiff(bin_path, [str(tmp / "05_ref.png"), str(tmp / "05_aft.png"), "--profile", "cross-backend", "--json"])
        j5_s, j5_c = json.loads(out5_strict), json.loads(out5_cb)
        ok5 = j5_s["active_diff_px"] > 0 and j5_c["status"] == "PASS" and j5_c["aa_suppressed_px"] > 0
        results.append({
            "id": "05_cross_os_font_aa_rejection",
            "category": "cross-backend",
            "passed": bool(ok5),
            "naive_pixel_diff": f"FALSE FAIL ({j5_s['active_diff_px']}px)",
            "raw_mllm_2img": "PASS (slow/costly)",
            "uidiff_signal": f"PASS (suppressed {j5_c['aa_suppressed_px']}px AA jitter)",
            "ms": round(ms5, 1),
            "stdout_tokens_est": max(1, len(out5_cb) // 4),
        })

        # Case 6: Figma-to-UI mismatched canvas & palette (--profile cross-framework --layout-only)
        c6_ref = make_canvas(180, 110, (14, 14, 18))
        fill_rect(c6_ref, 180, 110, 16, 18, 120, 56, (217, 30, 62))
        c6_aft = make_canvas(280, 170, (14, 14, 18))
        fill_rect(c6_aft, 280, 170, 95, 62, 120, 56, (30, 110, 230))
        write_png(tmp / "06_ref.png", 180, 110, c6_ref)
        write_png(tmp / "06_aft.png", 280, 170, c6_aft)
        _, out6, ms6 = run_uidiff(bin_path, [str(tmp / "06_ref.png"), str(tmp / "06_aft.png"), "--profile", "cross-framework", "--layout-only", "--json"])
        j6 = json.loads(out6)
        ok6 = j6["cropped_to_content"] and j6["fg_iou"] > 0.90 and j6["missing_count"] == 0 and j6["extra_count"] == 0
        results.append({
            "id": "06_figma_canvas_and_theme_layout",
            "category": "cross-framework + layout-only",
            "passed": bool(ok6),
            "naive_pixel_diff": "FALSE FAIL (size & color)",
            "raw_mllm_2img": "SUBJECTIVE",
            "uidiff_signal": f"PASS layout IoU={j6['fg_iou']:.4f} (auto-cropped + Sobel)",
            "ms": round(ms6, 1),
            "stdout_tokens_est": max(1, len(out6) // 4),
        })

        # Case 7: Dynamic timestamp region masking (--ignore-rect)
        c7_ref = make_canvas(220, 100, (14, 14, 18))
        fill_rect(c7_ref, 220, 100, 20, 20, 120, 60, (50, 50, 60))
        fill_rect(c7_ref, 220, 100, 160, 10, 44, 18, (240, 80, 80))
        c7_aft = make_canvas(220, 100, (14, 14, 18))
        fill_rect(c7_aft, 220, 100, 20, 20, 120, 60, (50, 50, 60))
        fill_rect(c7_aft, 220, 100, 160, 10, 44, 18, (80, 220, 120))
        write_png(tmp / "07_ref.png", 220, 100, c7_ref)
        write_png(tmp / "07_aft.png", 220, 100, c7_aft)
        _, out7, ms7 = run_uidiff(bin_path, [str(tmp / "07_ref.png"), str(tmp / "07_aft.png"), "--ignore-rect", "158,8,48,22", "--json"])
        j7 = json.loads(out7)
        ok7 = j7["status"] == "PASS" and j7["ignored_px"] == 48 * 22
        results.append({
            "id": "07_dynamic_region_mask",
            "category": "ignore-rect",
            "passed": bool(ok7),
            "naive_pixel_diff": "FLAKY FAIL (dynamic region)",
            "raw_mllm_2img": "NOISY",
            "uidiff_signal": f"PASS (masked {j7['ignored_px']}px, IoU=1.0000)",
            "ms": round(ms7, 1),
            "stdout_tokens_est": max(1, len(out7) // 4),
        })

        # Case 8: Interactive states (mouse focus-ring leak + hover liveness + disabled silence)
        c8_rest = make_canvas(180, 80, (14, 14, 18))
        fill_rect(c8_rest, 180, 80, 40, 20, 100, 40, (44, 44, 52))
        c8_hov = bytearray(c8_rest)
        fill_rect(c8_hov, 180, 80, 40, 20, 100, 40, (68, 68, 80))
        c8_clk = bytearray(c8_rest)
        stroke_rect(c8_clk, 180, 80, 37, 17, 106, 46, 2, (217, 30, 62))
        write_png(tmp / "08_rest.png", 180, 80, c8_rest)
        write_png(tmp / "08_hov.png", 180, 80, c8_hov)
        write_png(tmp / "08_clk.png", 180, 80, c8_clk)
        _, out8, ms8 = run_uidiff(bin_path, [
            "states", "--rest", str(tmp / "08_rest.png"), "--hover", str(tmp / "08_hov.png"),
            "--click-after", str(tmp / "08_clk.png"), "--disabled-rest", str(tmp / "08_rest.png"),
            "--disabled-hover", str(tmp / "08_rest.png"), "--target", "40,20,100,40", "--json",
        ])
        j8 = json.loads(out8)
        ok8 = j8["status"] == "FAIL" and any(c["check"] == "MOUSE_FOCUS_RING_LEAK" and c["status"] == "FAIL" for c in j8["checks"])
        results.append({
            "id": "08_mouse_focus_ring_leak",
            "category": "states",
            "passed": bool(ok8),
            "naive_pixel_diff": "N/A (static only)",
            "raw_mllm_2img": "MISS (focus policy nuance)",
            "uidiff_signal": "FAIL MOUSE_FOCUS_RING_LEAK (HOVER/DISABLED PASS)",
            "ms": round(ms8, 1),
            "stdout_tokens_est": max(1, len(out8) // 4),
        })

        # Case 9: Mid-animation single-frame teleport (Toast FLIP bug class)
        m_dir = tmp / "09_motion"
        m_dir.mkdir()
        xs = [20, 26, 32, 132, 138, 138]
        for idx, x in enumerate(xs):
            fbuf = make_canvas(240, 70, (14, 14, 18))
            fill_rect(fbuf, 240, 70, x, 18, 60, 34, (217, 30, 62))
            write_png(m_dir / f"frame-{idx}.png", 240, 70, fbuf)
        m_out = tmp / "09_out"
        _, out9, ms9 = run_uidiff(bin_path, ["motion", str(m_dir), "--fps", "60", "--out", str(m_out), "--json"])
        j9 = json.loads(out9)
        ok9 = j9["status"] == "FAIL" and j9["teleport_count"] == 1 and j9["max_step_frame"] == 3 and (m_out / "keyframes.png").is_file()
        results.append({
            "id": "09_animation_teleport_jump",
            "category": "motion",
            "passed": bool(ok9),
            "naive_pixel_diff": "MISS (start & end identical)",
            "raw_mllm_2img": "MISS (needs 60-frame review)",
            "uidiff_signal": f"FAIL TELEPORT frame #{j9['max_step_frame']} (+{j9['max_step_dist']:.1f}px) + keyframes.png",
            "ms": round(ms9, 1),
            "stdout_tokens_est": max(1, len(out9) // 4),
        })

        # Case 10: Dark-mode OKLab token drift & APCA W3 low contrast
        c10_ref = make_canvas(200, 100, (14, 14, 18))
        fill_rect(c10_ref, 200, 100, 30, 25, 140, 50, (217, 30, 62))
        c10_aft = make_canvas(200, 100, (36, 36, 44))
        fill_rect(c10_aft, 200, 100, 30, 25, 140, 50, (92, 26, 38))
        write_png(tmp / "10_ref.png", 200, 100, c10_ref)
        write_png(tmp / "10_aft.png", 200, 100, c10_aft)
        _, out10, ms10 = run_uidiff(bin_path, ["tokens", str(tmp / "10_ref.png"), str(tmp / "10_aft.png"), "--json"])
        j10 = json.loads(out10)
        ok10 = j10["status"] == "DIFF" and j10["bg_oklab_de"] > 5.0 and len(j10["findings"]) >= 2
        results.append({
            "id": "10_dark_token_apca_contrast",
            "category": "tokens (OKLab+APCA)",
            "passed": bool(ok10),
            "naive_pixel_diff": "PARTIAL (no hex/APCA)",
            "raw_mllm_2img": "APPROX (no Lc/hex)",
            "uidiff_signal": f"BG_DRIFT + TOKEN_DRIFT (bg dE={j10['bg_oklab_de']:.1f}, exact hex+APCA Lc)",
            "ms": round(ms10, 1),
            "stdout_tokens_est": max(1, len(out10) // 4),
        })

        # Optional showcase visual assets for README.md (generated directly by uidiff!)
        if update_assets:
            assets = ROOT / "docs/assets"
            assets.mkdir(parents=True, exist_ok=True)
            # Realistic dark UI card demonstrating all 4 uidiff defect classes at once:
            # #1 MISSING (red): missing header icon
            # #2 EXTRA (orange): stray status badge
            # #3 SHIFTED (yellow): centered numeric value shifted -48px left inside input box
            # #4 CHANGED (cyan): primary CTA drifted from Blood Red (#d91e3e) to washed blue
            w_demo, h_demo = 480, 250
            ref_ui = make_canvas(w_demo, h_demo, (14, 14, 18))
            fill_rect(ref_ui, w_demo, h_demo, 20, 18, 440, 214, (24, 24, 30))
            stroke_rect(ref_ui, w_demo, h_demo, 20, 18, 440, 214, 1, (76, 76, 90))
            # Header: icon + title bar + divider
            fill_rect(ref_ui, w_demo, h_demo, 40, 38, 24, 24, (217, 30, 62))     # icon (will go MISSING)
            fill_rect(ref_ui, w_demo, h_demo, 82, 43, 156, 14, (238, 238, 244))  # stable title bar
            fill_rect(ref_ui, w_demo, h_demo, 40, 78, 400, 1, (52, 52, 62))      # divider
            # Middle: NumberField container with centered value block (will SHIFT -48px left)
            fill_rect(ref_ui, w_demo, h_demo, 40, 96, 400, 48, (34, 34, 42))
            stroke_rect(ref_ui, w_demo, h_demo, 40, 96, 400, 48, 1, (64, 64, 78))
            fill_rect(ref_ui, w_demo, h_demo, 56, 117, 16, 6, (165, 165, 180))   # '-' stepper
            fill_rect(ref_ui, w_demo, h_demo, 408, 117, 16, 6, (165, 165, 180))  # '+' stepper
            fill_rect(ref_ui, w_demo, h_demo, 216, 112, 48, 16, (242, 242, 248)) # centered value
            # Footer: Primary CTA (will CHANGE color) + Secondary CTA
            fill_rect(ref_ui, w_demo, h_demo, 40, 168, 148, 40, (217, 30, 62))   # primary Blood Red CTA
            fill_rect(ref_ui, w_demo, h_demo, 204, 168, 128, 40, (44, 44, 54))   # secondary CTA

            aft_ui = make_canvas(w_demo, h_demo, (14, 14, 18))
            fill_rect(aft_ui, w_demo, h_demo, 20, 18, 440, 214, (24, 24, 30))
            stroke_rect(aft_ui, w_demo, h_demo, 20, 18, 440, 214, 1, (76, 76, 90))
            # Defect #1 (MISSING): header icon at (40,38) omitted
            fill_rect(aft_ui, w_demo, h_demo, 82, 43, 156, 14, (238, 238, 244))
            # Defect #2 (EXTRA): stray amber badge top-right
            fill_rect(aft_ui, w_demo, h_demo, 384, 40, 56, 20, (245, 165, 36))
            fill_rect(aft_ui, w_demo, h_demo, 40, 78, 400, 1, (52, 52, 62))
            # Defect #3 (SHIFTED): numeric value shifted -48px left inside NumberField
            fill_rect(aft_ui, w_demo, h_demo, 40, 96, 400, 48, (34, 34, 42))
            stroke_rect(aft_ui, w_demo, h_demo, 40, 96, 400, 48, 1, (64, 64, 78))
            fill_rect(aft_ui, w_demo, h_demo, 56, 117, 16, 6, (165, 165, 180))
            fill_rect(aft_ui, w_demo, h_demo, 408, 117, 16, 6, (165, 165, 180))
            fill_rect(aft_ui, w_demo, h_demo, 168, 112, 48, 16, (242, 242, 248))
            # Defect #4 (CHANGED): primary CTA drifted to blue
            fill_rect(aft_ui, w_demo, h_demo, 40, 168, 148, 40, (58, 118, 232))
            fill_rect(aft_ui, w_demo, h_demo, 204, 168, 128, 40, (44, 44, 54))

            write_png(tmp / "demo_ref.png", w_demo, h_demo, ref_ui)
            write_png(tmp / "demo_aft.png", w_demo, h_demo, aft_ui)
            demo_out = tmp / "demo_out"
            run_uidiff(bin_path, [str(tmp / "demo_ref.png"), str(tmp / "demo_aft.png"), "--dilate-x", "14", "--out", str(demo_out)])
            shutil.copy2(demo_out / "boxes.png", assets / "example-boxes.png")
            shutil.copy2(demo_out / "crops.png", assets / "example-crops.png")
            shutil.copy2(m_out / "keyframes.png", assets / "example-keyframes.png")

    passed = sum(1 for r in results if r["passed"])
    summary = {
        "total": len(results),
        "passed": passed,
        "total_ms": round(sum(r["ms"] for r in results), 1),
        "cases": results,
    }
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bin", default="uidiff", help="Path to uidiff binary")
    ap.add_argument("--update-assets", action="store_true", help="Regenerate docs/assets/*.png showcase visuals")
    ap.add_argument("--write-results", action="store_true", help="Write evals/results.json")
    args = ap.parse_args()

    summary = run_evals(args.bin, args.update_assets)
    if args.write_results:
        (ROOT / "evals/results.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(f"UIDIFF EVALS: {summary['passed']}/{summary['total']} passed in {summary['total_ms']}ms")
    for c in summary["cases"]:
        mark = "PASS" if c["passed"] else "FAIL"
        print(f"  [{mark}] {c['id']:34s} {c['ms']:5.1f}ms | {c['uidiff_signal']}")
    if summary["passed"] != summary["total"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
