#!/usr/bin/env python3
"""
Zero-dependency deterministic CLI evaluation & regression suite for uidiff.

Benchmarks 20 real-world UI parity, profile, state, motion, token, and lint
cases (including regression cases for populated-screen motion teleports,
shrunk-icon vs widened-label separation, proportional scale vs spacing advice,
high-overlap shift promotion, evacuated shift edges, @2x focus-ring leaks,
target-scoped disabled silence, dark-chrome contrast lint, symmetric extra
tokens, and white-on-accent-on-white switch thumb shifts).

Run:
  python3 evals/run_evals.py [--bin /path/to/uidiff] [--update-assets] [--write-results]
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
            "uidiff_flags": "--profile strict-ui; inspect",
            "passed": bool(ok1),
            "naive_pixel_diff": "MISS (whole MAE=0.05)",
            "uidiff_signal": f"EDGE_OR_BORDER + MISSING_BORDER_SIDE ({j_s['boxes'][0]['w']}x{j_s['boxes'][0]['h']}px)" if j_s["boxes"] else "NO_BOX",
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
        ok2 = j2["missing_count"] == 1 and j2["boxes"] and "EDGE_OR_BORDER" in j2["boxes"][0]["hints"]
        results.append({
            "id": "02_1px_group_seam",
            "category": "strict-ui",
            "uidiff_flags": "--profile strict-ui",
            "passed": bool(ok2),
            "naive_pixel_diff": "NOISE (unclassified 40px)",
            "uidiff_signal": f"MISSING EDGE_OR_BORDER x={j2['boxes'][0]['x']} (1x40px)" if j2["boxes"] else "NO_BOX",
            "ms": round(ms2, 1),
            "stdout_tokens_est": max(1, len(out2) // 4),
        })

        # Case 3: 48px horizontal alignment shift (WebKit NumberField '1024' bug class, default flags)
        c3_ref = make_canvas(320, 100, (16, 16, 20))
        fill_rect(c3_ref, 320, 100, 40, 24, 240, 52, (32, 32, 38))
        fill_rect(c3_ref, 320, 100, 140, 42, 40, 16, (240, 240, 245))
        c3_aft = make_canvas(320, 100, (16, 16, 20))
        fill_rect(c3_aft, 320, 100, 40, 24, 240, 52, (32, 32, 38))
        fill_rect(c3_aft, 320, 100, 92, 42, 40, 16, (240, 240, 245))
        write_png(tmp / "03_ref.png", 320, 100, c3_ref)
        write_png(tmp / "03_aft.png", 320, 100, c3_aft)
        out3_dir = tmp / "03_out"
        _, out3, ms3 = run_uidiff(bin_path, [str(tmp / "03_ref.png"), str(tmp / "03_aft.png"), "--out", str(out3_dir), "--json"])
        j3 = json.loads(out3)
        ok3 = j3["shifted_count"] == 1 and j3["boxes"] and j3["boxes"][0]["dx"] == -48 and "HORIZONTAL_SHIFT" in j3["boxes"][0]["hints"]
        results.append({
            "id": "03_horizontal_alignment_shift",
            "category": "pair + shift",
            "uidiff_flags": "default",
            "passed": bool(ok3),
            "naive_pixel_diff": "PARTIAL (2 blobs, no dx)",
            "uidiff_signal": f"SHIFTED dx={j3['boxes'][0]['dx']} dy={j3['boxes'][0]['dy']} fix=\"{j3['boxes'][0]['fix_hint']}\"" if j3["boxes"] else "NO_BOX",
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
            "uidiff_flags": "inspect",
            "passed": bool(ok4),
            "naive_pixel_diff": "N/A (needs reference)",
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
        _, out5_rt, ms5 = run_uidiff(bin_path, [str(tmp / "05_ref.png"), str(tmp / "05_aft.png"), "--profile", "render-tolerant", "--json"])
        _, out5_cb, _ = run_uidiff(bin_path, [str(tmp / "05_ref.png"), str(tmp / "05_aft.png"), "--profile", "cross-backend", "--json"])
        j5_s, j5_r, j5_c = json.loads(out5_strict), json.loads(out5_rt), json.loads(out5_cb)
        ok5 = (
            j5_s["active_diff_px"] > 0
            and j5_r["status"] == "PASS"
            and j5_r["aa_suppressed_px"] > 0
            and j5_r["profile"] == "render-tolerant"
            and j5_r["align"] == "viewport"
            and not j5_r["cropped_to_content"]
            and j5_c["status"] == "PASS"
            and j5_c["profile"] == "render-tolerant"
            and j5_c["align"] == "viewport"
        )
        results.append({
            "id": "05_cross_os_font_aa_rejection",
            "category": "render-tolerant",
            "uidiff_flags": "--profile render-tolerant",
            "passed": bool(ok5),
            "naive_pixel_diff": f"FALSE FAIL ({j5_s['active_diff_px']}px)",
            "uidiff_signal": f"PASS (suppressed {j5_r['aa_suppressed_px']}px AA jitter)",
            "ms": round(ms5, 1),
            "stdout_tokens_est": max(1, len(out5_rt) // 4),
        })

        # Case 6: Figma-to-UI mismatched canvas & palette (--profile render-tolerant --align content --layout-only)
        c6_ref = make_canvas(180, 110, (14, 14, 18))
        fill_rect(c6_ref, 180, 110, 16, 18, 120, 56, (217, 30, 62))
        c6_aft = make_canvas(280, 170, (14, 14, 18))
        fill_rect(c6_aft, 280, 170, 95, 62, 120, 56, (30, 110, 230))
        write_png(tmp / "06_ref.png", 180, 110, c6_ref)
        write_png(tmp / "06_aft.png", 280, 170, c6_aft)
        _, out6, ms6 = run_uidiff(bin_path, [str(tmp / "06_ref.png"), str(tmp / "06_aft.png"), "--profile", "render-tolerant", "--align", "content", "--layout-only", "--json"])
        _, out6_alias, _ = run_uidiff(bin_path, [str(tmp / "06_ref.png"), str(tmp / "06_aft.png"), "--profile", "cross-framework", "--layout-only", "--json"])
        _, out6_vp, _ = run_uidiff(bin_path, [str(tmp / "06_ref.png"), str(tmp / "06_aft.png"), "--profile", "cross-framework", "--align", "viewport", "--layout-only", "--json"])
        j6, j6_a, j6_v = json.loads(out6), json.loads(out6_alias), json.loads(out6_vp)
        ok6 = (
            j6["profile"] == "render-tolerant"
            and j6["align"] == "content"
            and j6["cropped_to_content"]
            and j6["fg_iou"] > 0.90
            and j6["missing_count"] == 0
            and j6["extra_count"] == 0
            and j6_a["profile"] == "render-tolerant"
            and j6_a["align"] == "content"
            and j6_a["cropped_to_content"]
            and j6_a["fg_iou"] > 0.90
            and j6_v["profile"] == "render-tolerant"
            and j6_v["align"] == "viewport"
            and not j6_v["cropped_to_content"]
        )
        results.append({
            "id": "06_figma_canvas_and_theme_layout",
            "category": "render-tolerant + align content + layout-only",
            "uidiff_flags": "--profile render-tolerant --align content --layout-only",
            "passed": bool(ok6),
            "naive_pixel_diff": "FALSE FAIL (size & color)",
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
            "uidiff_flags": "--ignore-rect 158,8,48,22",
            "passed": bool(ok7),
            "naive_pixel_diff": "FLAKY FAIL (dynamic region)",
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
            "uidiff_flags": "states --target 40,20,100,40",
            "passed": bool(ok8),
            "naive_pixel_diff": "N/A (static only)",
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
            "uidiff_flags": "motion --fps 60",
            "passed": bool(ok9),
            "naive_pixel_diff": "MISS (start & end identical)",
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
            "uidiff_flags": "tokens",
            "passed": bool(ok10),
            "naive_pixel_diff": "PARTIAL (no hex/APCA)",
            "uidiff_signal": f"BG_DRIFT + TOKEN_DRIFT (bg dE={j10['bg_oklab_de']:.1f}, exact hex+APCA Lc)",
            "ms": round(ms10, 1),
            "stdout_tokens_est": max(1, len(out10) // 4),
        })

        # Case 11: Populated-screen motion teleport (static chrome must not dilute moving toast centroid)
        m11_dir = tmp / "11_motion"
        m11_dir.mkdir()
        mw, mh = 640, 360
        m11_base = make_canvas(mw, mh, (14, 14, 18))
        fill_rect(m11_base, mw, mh, 0, 0, mw, 40, (28, 28, 36))        # topbar
        fill_rect(m11_base, mw, mh, 0, 40, 140, mh - 40, (22, 22, 29)) # sidebar
        for r in range(2):
            for c in range(3):
                fill_rect(m11_base, mw, mh, 160 + c * 155, 60 + r * 110, 140, 92, (40, 40, 52))
                fill_rect(m11_base, mw, mh, 172 + c * 155, 76 + r * 110, 90, 12, (215, 215, 228))
        for idx, tx in enumerate([200, 206, 212, 332, 338, 338]):
            fbuf = bytearray(m11_base)
            fill_rect(fbuf, mw, mh, tx, 292, 92, 32, (217, 30, 62))
            write_png(m11_dir / f"frame-{idx}.png", mw, mh, fbuf)
        _, out11, ms11 = run_uidiff(bin_path, ["motion", str(m11_dir), "--fps", "60", "--json"])
        j11 = json.loads(out11)
        ok11 = j11["status"] == "FAIL" and j11["teleport_count"] == 1 and j11["max_step_frame"] == 3 and j11["max_step_dist"] >= 80.0
        results.append({
            "id": "11_populated_motion_teleport",
            "category": "motion (populated UI)",
            "uidiff_flags": "motion --fps 60",
            "passed": bool(ok11),
            "naive_pixel_diff": "MISS (start & end static)",
            "uidiff_signal": f"status={j11['status']} max_step={j11['max_step_dist']:.1f}px(#{j11['max_step_frame']}) teleports={j11['teleport_count']}",
            "ms": round(ms11, 1),
            "stdout_tokens_est": max(1, len(out11) // 4),
        })

        def draw_word(buf: bytearray, cw: int, ch: int, x: int, y: int, n: int, pitch: int, rgb: tuple[int, int, int]) -> None:
            for gi in range(n):
                fill_rect(buf, cw, ch, x + gi * pitch, y, 3, 16, rgb)

        # Case 12: Shrunk icon beside widened adjacent text label must stay separate (no over-merge)
        c12_ref = make_canvas(280, 70, (250, 250, 252))
        fill_rect(c12_ref, 280, 70, 20, 18, 28, 28, (30, 30, 36))      # 28x28 icon (x=20..48)
        draw_word(c12_ref, 280, 70, 62, 24, 14, 9, (30, 30, 36))       # label 14px right (x=62..)
        c12_aft = make_canvas(280, 70, (250, 250, 252))
        fill_rect(c12_aft, 280, 70, 21, 19, 25, 25, (30, 30, 36))      # icon shrunk proportionally
        draw_word(c12_aft, 280, 70, 60, 24, 14, 10, (30, 30, 36))      # adjacent label widened (12px gap: CCL merges, split_region separates)
        write_png(tmp / "12_ref.png", 280, 70, c12_ref)
        write_png(tmp / "12_aft.png", 280, 70, c12_aft)
        _, out12, ms12 = run_uidiff(bin_path, [str(tmp / "12_ref.png"), str(tmp / "12_aft.png"), "--json"])
        j12 = json.loads(out12)
        icon_boxes = [b for b in j12["boxes"] if b["x"] < 50 and b["w"] <= 34]
        label_boxes = [b for b in j12["boxes"] if b["x"] >= 55]
        ok12 = (
            len(j12["boxes"]) == 2
            and len(icon_boxes) == 1 and "font-size/element size" in icon_boxes[0]["fix_hint"]
            and len(label_boxes) == 1 and "letter-spacing/width" in label_boxes[0]["fix_hint"]
        )
        results.append({
            "id": "12_icon_scale_no_overmerge",
            "category": "pair (region split)",
            "uidiff_flags": "default",
            "passed": bool(ok12),
            "naive_pixel_diff": "NOISE (merged blob)",
            "uidiff_signal": f"boxes={len(j12['boxes'])} icon={icon_boxes[0]['w']}x{icon_boxes[0]['h']} hint=\"{icon_boxes[0]['fix_hint']}\"" if icon_boxes else f"boxes={len(j12['boxes'])} (merged w={j12['boxes'][0]['w'] if j12['boxes'] else 0})",
            "ms": round(ms12, 1),
            "stdout_tokens_est": max(1, len(out12) // 4),
        })

        # Case 13: Proportional shrink on wide element vs horizontal letter-spacing change
        c13_ref = make_canvas(260, 140, (250, 250, 252))
        fill_rect(c13_ref, 260, 140, 30, 20, 56, 20, (30, 30, 36))     # wide pill to shrink proportionally
        draw_word(c13_ref, 260, 140, 20, 92, 14, 9, (30, 30, 36))      # text label to narrow spacing
        c13_aft = make_canvas(260, 140, (250, 250, 252))
        fill_rect(c13_aft, 260, 140, 30, 20, 53, 19, (30, 30, 36))     # proportional shrink (dw=-3, dh=-1)
        draw_word(c13_aft, 260, 140, 20, 92, 14, 8, (30, 30, 36))      # narrower letter spacing only
        write_png(tmp / "13_ref.png", 260, 140, c13_ref)
        write_png(tmp / "13_aft.png", 260, 140, c13_aft)
        _, out13, ms13 = run_uidiff(bin_path, [str(tmp / "13_ref.png"), str(tmp / "13_aft.png"), "--json"])
        j13 = json.loads(out13)
        top_b = [b for b in j13["boxes"] if b["y"] < 65]
        bot_b = [b for b in j13["boxes"] if b["y"] >= 65]
        ok13 = (
            len(top_b) == 1 and "font-size/element size" in top_b[0]["fix_hint"]
            and "letter-spacing" not in top_b[0]["fix_hint"]
            and len(bot_b) == 1 and "letter-spacing/width" in bot_b[0]["fix_hint"]
        )
        results.append({
            "id": "13_scale_vs_spacing_advice",
            "category": "pair (diagnosis)",
            "uidiff_flags": "default",
            "passed": bool(ok13),
            "naive_pixel_diff": "NOISE (no diagnosis)",
            "uidiff_signal": f"scale=\"{top_b[0]['fix_hint'] if top_b else 'NONE'}\" | spacing=\"{bot_b[0]['fix_hint'] if bot_b else 'NONE'}\"",
            "ms": round(ms13, 1),
            "stdout_tokens_est": max(1, len(out13) // 4),
        })

        # Case 14: Rigid high-overlap shift promoted from CHANGED to SHIFTED
        c14_ref = make_canvas(160, 140, (250, 250, 252))
        c14_aft = make_canvas(160, 140, (250, 250, 252))
        def draw_tile(buf: bytearray, ox: int, oy: int) -> None:
            fill_rect(buf, 160, 140, ox, oy, 64, 64, (217, 30, 62))
            for k in range(5):
                fill_rect(buf, 160, 140, ox + 12, oy + 10 + k * 10, 40, 4, (250, 250, 252))
        draw_tile(c14_ref, 40, 30)
        draw_tile(c14_aft, 40, 27)  # rigid -3px vertical shift
        write_png(tmp / "14_ref.png", 160, 140, c14_ref)
        write_png(tmp / "14_aft.png", 160, 140, c14_aft)
        _, out14, ms14 = run_uidiff(bin_path, [str(tmp / "14_ref.png"), str(tmp / "14_aft.png"), "--json"])
        j14 = json.loads(out14)
        ok14 = j14["shifted_count"] == 1 and j14["boxes"] and j14["boxes"][0]["kind"] == "SHIFTED" and j14["boxes"][0]["dx"] == 0 and j14["boxes"][0]["dy"] == -3
        results.append({
            "id": "14_rigid_high_overlap_shift",
            "category": "pair (shift promotion)",
            "uidiff_flags": "default",
            "passed": bool(ok14),
            "naive_pixel_diff": "PARTIAL (no shift)",
            "uidiff_signal": f"{j14['boxes'][0]['kind']} dx={j14['boxes'][0]['dx']} dy={j14['boxes'][0]['dy']}" if j14["boxes"] else "NO_BOX",
            "ms": round(ms14, 1),
            "stdout_tokens_est": max(1, len(out14) // 4),
        })

        # Case 15: Vertically shifted bordered card must not emit fake MISSING/EXTRA edge strips
        c15_ref = make_canvas(240, 160, (14, 14, 18))
        c15_aft = make_canvas(240, 160, (14, 14, 18))
        def draw_card(buf: bytearray, ox: int, oy: int) -> None:
            stroke_rect(buf, 240, 160, ox, oy, 200, 90, 2, (90, 90, 105))
            draw_word(buf, 240, 160, ox + 20, oy + 24, 14, 9, (230, 230, 240))
        draw_card(c15_ref, 20, 24)
        draw_card(c15_aft, 20, 39)  # +15px shift
        write_png(tmp / "15_ref.png", 240, 160, c15_ref)
        write_png(tmp / "15_aft.png", 240, 160, c15_aft)
        _, out15, ms15 = run_uidiff(bin_path, [str(tmp / "15_ref.png"), str(tmp / "15_aft.png"), "--json"])
        j15 = json.loads(out15)
        ok15 = j15["shifted_count"] >= 1 and j15["missing_count"] == 0 and j15["extra_count"] == 0
        results.append({
            "id": "15_shifted_evacuated_edge",
            "category": "pair (shift edge guard)",
            "uidiff_flags": "default",
            "passed": bool(ok15),
            "naive_pixel_diff": "PARTIAL (edge blobs)",
            "uidiff_signal": f"SHIFTED={j15['shifted_count']} MISSING={j15['missing_count']} EXTRA={j15['extra_count']}",
            "ms": round(ms15, 1),
            "stdout_tokens_est": max(1, len(out15) // 4),
        })

        # Case 16: @2x Retina focus-ring leak outside 6px logical ring margin
        c16_rest = make_canvas(240, 120, (14, 14, 18))
        fill_rect(c16_rest, 240, 120, 60, 36, 120, 48, (44, 44, 54))
        c16_clk = bytearray(c16_rest)
        stroke_rect(c16_clk, 240, 120, 50, 26, 140, 68, 2, (217, 30, 62))  # 10px outside target (2x ring)
        write_png(tmp / "16_rest.png", 240, 120, c16_rest)
        write_png(tmp / "16_clk.png", 240, 120, c16_clk)
        _, out16, ms16 = run_uidiff(bin_path, [
            "states", "--rest", str(tmp / "16_rest.png"), "--click-after", str(tmp / "16_clk.png"),
            "--target", "60,36,120,48", "--scale", "2", "--json",
        ])
        j16 = json.loads(out16)
        ok16 = j16["status"] == "FAIL" and any(c["check"] == "MOUSE_FOCUS_RING_LEAK" and c["status"] == "FAIL" for c in j16["checks"])
        results.append({
            "id": "16_retina_2x_focus_ring_leak",
            "category": "states (--scale 2)",
            "uidiff_flags": "states --scale 2",
            "passed": bool(ok16),
            "naive_pixel_diff": "N/A (static only)",
            "uidiff_signal": f"status={j16['status']} checks={[c['check'] + ':' + c['status'] for c in j16['checks']]}",
            "ms": round(ms16, 1),
            "stdout_tokens_est": max(1, len(out16) // 4),
        })

        # Case 17: DISABLED_SILENCE scoped to --target (ignores ambient change elsewhere)
        c17_drest = make_canvas(240, 100, (14, 14, 18))
        fill_rect(c17_drest, 240, 100, 30, 30, 100, 40, (44, 44, 54))   # disabled target
        fill_rect(c17_drest, 240, 100, 185, 16, 36, 16, (80, 180, 120)) # unrelated ambient badge
        c17_dhov = bytearray(c17_drest)
        fill_rect(c17_dhov, 240, 100, 185, 16, 36, 16, (220, 140, 40))  # ambient badge updates
        write_png(tmp / "17_drest.png", 240, 100, c17_drest)
        write_png(tmp / "17_dhov.png", 240, 100, c17_dhov)
        _, out17, ms17 = run_uidiff(bin_path, [
            "states", "--rest", str(tmp / "17_drest.png"),
            "--disabled-rest", str(tmp / "17_drest.png"),
            "--disabled-hover", str(tmp / "17_dhov.png"),
            "--target", "30,30,100,40", "--json",
        ])
        j17 = json.loads(out17)
        ds17 = next((c["status"] for c in j17["checks"] if c["check"] == "DISABLED_SILENCE"), "MISSING")
        ok17 = j17["status"] == "PASS" and ds17 == "PASS"
        results.append({
            "id": "17_disabled_silence_scoped",
            "category": "states (--target)",
            "uidiff_flags": "states --target 30,30,100,40",
            "passed": bool(ok17),
            "naive_pixel_diff": "FALSE FAIL (ambient diff)",
            "uidiff_signal": f"status={j17['status']} DISABLED_SILENCE={ds17} (ambient badge changed outside target)",
            "ms": round(ms17, 1),
            "stdout_tokens_est": max(1, len(out17) // 4),
        })

        # Case 18: inspect ignores neutral dark chrome in LOW_CONTRAST and catches left EDGE_CLIP
        c18 = make_canvas(240, 120, (16, 16, 20))
        stroke_rect(c18, 240, 120, 40, 20, 180, 80, 2, (58, 58, 66))     # neutral dark border: bg_de>=12, ratio<=0.08, |Lc|<15
        fill_rect(c18, 240, 120, 0, 44, 20, 32, (235, 235, 242))         # bright element clipped at left edge x=0
        write_png(tmp / "18_inspect.png", 240, 120, c18)
        _, out18, ms18 = run_uidiff(bin_path, ["inspect", str(tmp / "18_inspect.png"), "--json"])
        j18 = json.loads(out18)
        low_c = [f for f in j18["findings"] if f["kind"] == "LOW_CONTRAST"]
        left_clip = [f for f in j18["findings"] if f["kind"] == "EDGE_CLIP" and "left" in f["fix_hint"].lower()]
        ok18 = len(low_c) == 0 and len(left_clip) >= 1
        results.append({
            "id": "18_inspect_chrome_and_left_clip",
            "category": "inspect (dark chrome + clip)",
            "uidiff_flags": "inspect",
            "passed": bool(ok18),
            "naive_pixel_diff": "N/A (needs reference)",
            "uidiff_signal": f"LOW_CONTRAST={len(low_c)} left_EDGE_CLIP={len(left_clip)}",
            "ms": round(ms18, 1),
            "stdout_tokens_est": max(1, len(out18) // 4),
        })

        # Case 19: Symmetric EXTRA_TOKEN detection when after introduces a new accent palette color
        c19_ref = make_canvas(200, 100, (14, 14, 18))
        fill_rect(c19_ref, 200, 100, 20, 25, 70, 50, (217, 30, 62))
        c19_aft = bytearray(c19_ref)
        fill_rect(c19_aft, 200, 100, 110, 25, 70, 50, (40, 185, 115))  # brand-new dominant green token
        write_png(tmp / "19_ref.png", 200, 100, c19_ref)
        write_png(tmp / "19_aft.png", 200, 100, c19_aft)
        _, out19, ms19 = run_uidiff(bin_path, ["tokens", str(tmp / "19_ref.png"), str(tmp / "19_aft.png"), "--json"])
        j19 = json.loads(out19)
        extra_t = [f for f in j19["findings"] if f["kind"] == "EXTRA_TOKEN"]
        ok19 = j19["status"] == "DIFF" and len(extra_t) >= 1
        results.append({
            "id": "19_tokens_extra_token",
            "category": "tokens (symmetry)",
            "uidiff_flags": "tokens",
            "passed": bool(ok19),
            "naive_pixel_diff": "PARTIAL (no token hex)",
            "uidiff_signal": f"status={j19['status']} EXTRA_TOKEN={len(extra_t)}",
            "ms": round(ms19, 1),
            "stdout_tokens_est": max(1, len(out19) // 4),
        })

        # Case 20: White circular switch thumb shifted +2px inside rounded blue pill on white card
        def draw_pill_switch(buf: bytearray, cw: int, ch: int, ox: int, oy: int, thumb_cy: int) -> None:
            pw, ph, r = 44, 24, 12
            r2 = r * r
            for dy in range(ph):
                for dx in range(pw):
                    cy = dy - r
                    if dx < r:
                        cx = dx - r
                        inside = cx * cx + cy * cy <= r2
                    elif dx >= pw - r:
                        cx = dx - (pw - r - 1)
                        inside = cx * cx + cy * cy <= r2
                    else:
                        inside = True
                    if inside:
                        fill_rect(buf, cw, ch, ox + dx, oy + dy, 1, 1, (37, 99, 235))
            tcx, tr = ox + 32, 9
            tr2 = tr * tr
            for dy in range(-tr, tr + 1):
                for dx in range(-tr, tr + 1):
                    if dx * dx + dy * dy <= tr2:
                        fill_rect(buf, cw, ch, tcx + dx, thumb_cy + dy, 1, 1, (255, 255, 255))

        c20_ref = make_canvas(140, 80, (255, 255, 255))
        draw_pill_switch(c20_ref, 140, 80, 48, 28, 40)
        c20_aft = make_canvas(140, 80, (255, 255, 255))
        draw_pill_switch(c20_aft, 140, 80, 48, 28, 42)  # +2px vertical shift
        write_png(tmp / "20_ref.png", 140, 80, c20_ref)
        write_png(tmp / "20_aft.png", 140, 80, c20_aft)
        _, out20_def, ms20 = run_uidiff(bin_path, [str(tmp / "20_ref.png"), str(tmp / "20_aft.png"), "--json"])
        _, out20_str, _ = run_uidiff(bin_path, [str(tmp / "20_ref.png"), str(tmp / "20_aft.png"), "--profile", "strict-ui", "--json"])
        j20_d, j20_s = json.loads(out20_def), json.loads(out20_str)
        ok20 = (
            j20_d["shifted_count"] == 1 and j20_d["boxes"] and j20_d["boxes"][0]["kind"] == "SHIFTED"
            and j20_d["boxes"][0]["dx"] == 0 and j20_d["boxes"][0]["dy"] == 2
            and j20_s["shifted_count"] == 1 and j20_s["boxes"] and j20_s["boxes"][0]["kind"] == "SHIFTED"
            and j20_s["boxes"][0]["dx"] == 0 and j20_s["boxes"][0]["dy"] == 2
        )
        b20 = j20_s["boxes"][0] if j20_s["boxes"] else {"kind": "NONE", "dx": 0, "dy": 0, "fix_hint": ""}
        results.append({
            "id": "20_interior_pill_switch_shift",
            "category": "pair (rounded-pill shift)",
            "uidiff_flags": "default + strict-ui",
            "passed": bool(ok20),
            "naive_pixel_diff": "PARTIAL (no shift)",
            "uidiff_signal": f"{b20['kind']} dx={b20['dx']} dy={b20['dy']} fix=\"{b20['fix_hint']}\"",
            "ms": round(ms20, 1),
            "stdout_tokens_est": max(1, len(out20_str) // 4),
        })

        # Case 21: relaxed profile ignores RENDER_ONLY text smoothing while catching real MISSING regressions
        w21, h21 = 400, 90
        c21_ref = make_canvas(w21, h21, (250, 250, 252))
        for k in range(30):
            gx = 20 + k * 9
            fill_rect(c21_ref, w21, h21, gx, 28, 2, 14, (30, 30, 36))
            fill_rect(c21_ref, w21, h21, gx + 4, 28, 2, 14, (30, 30, 36))
            fill_rect(c21_ref, w21, h21, gx, 28, 6, 2, (30, 30, 36))
            fill_rect(c21_ref, w21, h21, gx, 40, 6, 2, (30, 30, 36))
        c21_aft = bytearray(c21_ref)
        for y in range(h21):
            for x in range(1, w21 - 1):
                o = (y * w21 + x) * 4
                for ch in range(3):
                    c21_aft[o + ch] = (c21_ref[o + ch - 4] + c21_ref[o + ch] * 2 + c21_ref[o + ch + 4] + 2) // 4
        write_png(tmp / "21_ref.png", w21, h21, c21_ref)
        write_png(tmp / "21_aft.png", w21, h21, c21_aft)
        # Same pair with a real missing CTA block
        c21_ref_m = bytearray(c21_ref)
        fill_rect(c21_ref_m, w21, h21, 320, 24, 48, 24, (217, 30, 62))
        write_png(tmp / "21_ref_miss.png", w21, h21, c21_ref_m)
        write_png(tmp / "21_aft_miss.png", w21, h21, c21_aft)
        _, out21_rt, _ = run_uidiff(bin_path, [str(tmp / "21_ref.png"), str(tmp / "21_aft.png"), "--profile", "render-tolerant", "--json"])
        _, out21_rx, ms21 = run_uidiff(bin_path, [str(tmp / "21_ref.png"), str(tmp / "21_aft.png"), "--profile", "relaxed", "--json"])
        _, out21_fail, _ = run_uidiff(bin_path, [str(tmp / "21_ref_miss.png"), str(tmp / "21_aft_miss.png"), "--profile", "relaxed", "--json"])
        j21_rt, j21_rx, j21_f = json.loads(out21_rt), json.loads(out21_rx), json.loads(out21_fail)
        ok21 = (
            j21_rt["status"] == "DIFF"
            and j21_rt["render_only_count"] >= 1
            and j21_rx["status"] == "PASS"
            and j21_rx["profile"] == "relaxed"
            and j21_rx["align"] == "viewport"
            and j21_rx["changed_count"] == 0
            and j21_rx["render_only_count"] == 0
            and j21_f["status"] == "FAIL"
            and j21_f["missing_count"] == 1
        )
        results.append({
            "id": "21_relaxed_ignores_render_only",
            "category": "relaxed (UI tests)",
            "uidiff_flags": "--profile relaxed",
            "passed": bool(ok21),
            "naive_pixel_diff": f"FALSE FAIL ({j21_rt['active_diff_px']}px)",
            "uidiff_signal": f"PASS on RENDER_ONLY ({j21_rt['render_only_count']} ignored), FAIL on MISSING=1",
            "ms": round(ms21, 1),
            "stdout_tokens_est": max(1, len(out21_rx) // 4),
        })

        # Case 22: Per-control color audit (bg + text/icon fg + border) with grouped COLOR_MAP across shifted rows
        c22_ref = make_canvas(360, 220, (11, 11, 17))
        c22_aft = make_canvas(360, 220, (11, 11, 17))
        t22_ref, t22_aft = [], []
        for idx, label in enumerate(["Profile", "Workspaces", "General"]):
            ry = 20 + idx * 56
            ay = ry + 6  # shifted +6px down
            fill_rect(c22_ref, 360, 220, 20, ry, 280, 40, (22, 22, 28))
            stroke_rect(c22_ref, 360, 220, 20, ry, 280, 40, 1, (84, 86, 96))
            draw_word(c22_ref, 360, 220, 36, ry + 12, 10, 9, (168, 172, 178))
            fill_rect(c22_aft, 360, 220, 20, ay, 280, 40, (34, 34, 44))
            stroke_rect(c22_aft, 360, 220, 20, ay, 280, 40, 1, (52, 54, 60))
            draw_word(c22_aft, 360, 220, 36, ay + 12, 10, 9, (118, 122, 132))
            t22_ref.append({"role": "button", "label": label, "text": label, "x": 20, "y": ry, "w": 280, "h": 40})
            t22_aft.append({"role": "button", "label": label, "text": "", "x": 20, "y": ay, "w": 280, "h": 40})
        write_png(tmp / "22_ref.png", 360, 220, c22_ref)
        write_png(tmp / "22_aft.png", 360, 220, c22_aft)
        (tmp / "22_ref.json").write_text(json.dumps(t22_ref), encoding="utf-8")
        (tmp / "22_aft.json").write_text(json.dumps(t22_aft), encoding="utf-8")
        rc22, out22, ms22 = run_uidiff(bin_path, [
            "tokens", str(tmp / "22_ref.png"), str(tmp / "22_aft.png"),
            "--ref-tree", str(tmp / "22_ref.json"), "--after-tree", str(tmp / "22_aft.json"),
            "--scale", "1", "--fail-on", "control", "--json",
        ])
        j22 = json.loads(out22)
        kinds22 = {f["kind"] for f in j22.get("control_findings", [])}
        cmap22 = j22.get("color_map", [])
        ok22 = (
            rc22 == 2
            and j22["control_count"] == 3
            and {"CONTROL_BG_DRIFT", "CONTROL_FG_DRIFT", "CONTROL_BORDER_DRIFT"}.issubset(kinds22)
            and len(cmap22) == 3
            and all(m["count"] == 3 for m in cmap22)
        )
        results.append({
            "id": "22_tokens_per_control_color_map",
            "category": "tokens (per-control + COLOR_MAP)",
            "uidiff_flags": "tokens --ref-tree --after-tree --fail-on control",
            "passed": bool(ok22),
            "naive_pixel_diff": "NOISE (buried in +6px shift)",
            "uidiff_signal": f"controls={j22['control_count']} findings={len(j22['control_findings'])} color_map={len(cmap22)}x3",
            "ms": round(ms22, 1),
            "stdout_tokens_est": max(1, len(out22) // 4),
        })

        # Case 23: Subtle dark-mode surface shift below RGB diff_thresh caught by --oklab-thresh
        c23_ref = make_canvas(180, 110, (4, 4, 7))
        fill_rect(c23_ref, 180, 110, 24, 20, 132, 70, (11, 11, 17))
        c23_aft = make_canvas(180, 110, (4, 4, 7))
        fill_rect(c23_aft, 180, 110, 24, 20, 132, 70, (21, 21, 30))  # RGB delta=13 (<18), OKLab dE~=4.5
        write_png(tmp / "23_ref.png", 180, 110, c23_ref)
        write_png(tmp / "23_aft.png", 180, 110, c23_aft)
        _, out23_def, _ = run_uidiff(bin_path, [str(tmp / "23_ref.png"), str(tmp / "23_aft.png"), "--json"])
        _, out23_ok, ms23 = run_uidiff(bin_path, [str(tmp / "23_ref.png"), str(tmp / "23_aft.png"), "--oklab-thresh", "2.5", "--json"])
        j23_d, j23_o = json.loads(out23_def), json.loads(out23_ok)
        ok23 = (
            j23_d["status"] == "PASS"
            and j23_o["changed_count"] == 1
            and j23_o["boxes"]
            and "change color #15151e to #0b0b11" in j23_o["boxes"][0]["fix_hint"]
        )
        results.append({
            "id": "23_dark_mode_oklab_thresh",
            "category": "pair (--oklab-thresh)",
            "uidiff_flags": "--oklab-thresh 2.5",
            "passed": bool(ok23),
            "naive_pixel_diff": "MISS (RGB delta 13 < 18)",
            "uidiff_signal": j23_o["boxes"][0]["fix_hint"] if j23_o["boxes"] else "NO_BOX",
            "ms": round(ms23, 1),
            "stdout_tokens_est": max(1, len(out23_ok) // 4),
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
