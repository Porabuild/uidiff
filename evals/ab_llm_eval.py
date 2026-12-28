#!/usr/bin/env python3
"""
Head-to-head A/B smoke test for uidiff on synthetic screens.

Ten 1280x800 screens drawn from flat rectangles (no real text), each with at
most one defect. The prompt lists the possible defect classes but does not say
whether a screen passes or where a defect is. Current flagship models solve all
ten from the images alone, so this suite cannot show an accuracy gain for them.

Each call runs in its own temp directory holding only its own images under
neutral names. uidiff runs with default flags on every pair, and its output
directory is never visible to the model. Claude runs log every file read, and a
read outside the call's own images fails the case.

Compares three approaches under the exact same JSON grading rubric:
  1. Naive RGB Pixel Diff (strict pixelmatch-style diff, executed live in Python)
  2. Raw Vision Model (frontier LLM given ONLY the raw PNG capture(s))
  3. Same Model + uidiff (same LLM given uidiff's compact output + targeted crops/keyframes ONLY on FAIL)

Run:
  python3 evals/ab_llm_eval.py --provider claude --bin uidiff --write-results
  python3 evals/ab_llm_eval.py --provider codex  --bin uidiff --write-results
  python3 evals/ab_llm_eval.py --provider dry-run --bin uidiff
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))
import run_evals as ev


def draw_dense_dashboard(buf: bytearray, w: int = 1280, h: int = 800) -> list[tuple[int, int, int, int]]:
    """Render a realistic high-density 1280x800 dark dashboard with top bar, sidebar, and 12 detailed cards."""
    # Top navigation bar
    ev.fill_rect(buf, w, h, 0, 0, w, 52, (19, 19, 25))
    ev.fill_rect(buf, w, h, 0, 52, w, 1, (42, 42, 52))
    ev.fill_rect(buf, w, h, 20, 15, 22, 22, (217, 30, 62))
    ev.fill_rect(buf, w, h, 52, 20, 110, 12, (228, 228, 236))
    for i in range(4):
        ev.fill_rect(buf, w, h, 220 + i * 94, 21, 68, 10, (132, 132, 148))
    ev.fill_rect(buf, w, h, w - 210, 12, 186, 28, (30, 30, 38))
    ev.stroke_rect(buf, w, h, w - 210, 12, 186, 28, 1, (54, 54, 66))
    ev.fill_rect(buf, w, h, w - 196, 22, 92, 8, (164, 164, 180))

    # Left sidebar
    ev.fill_rect(buf, w, h, 0, 53, 208, h - 53, (17, 17, 22))
    ev.fill_rect(buf, w, h, 208, 53, 1, h - 53, (38, 38, 48))
    for i in range(9):
        y = 74 + i * 42
        active = i == 2
        ev.fill_rect(buf, w, h, 14, y, 180, 30, (34, 34, 44) if active else (22, 22, 28))
        ev.fill_rect(buf, w, h, 26, y + 9, 12, 12, (217, 30, 62) if active else (106, 106, 122))
        ev.fill_rect(buf, w, h, 48, y + 10, 82 + (i % 3) * 16, 10, (226, 226, 236) if active else (136, 136, 152))

    # 4 columns x 3 rows = 12 rich cards in main content area (x=232..1256, y=76..760)
    cards: list[tuple[int, int, int, int]] = []
    cols, rows = 4, 3
    cw, ch = 238, 212
    gx, gy = 18, 20
    ox, oy = 232, 76
    for r in range(rows):
        for c in range(cols):
            idx = r * cols + c
            cx = ox + c * (cw + gx)
            cy = oy + r * (ch + gy)
            cards.append((cx, cy, cw, ch))
            ev.fill_rect(buf, w, h, cx, cy, cw, ch, (24, 24, 31))
            ev.stroke_rect(buf, w, h, cx, cy, cw, ch, 1, (68, 68, 82))
            # Card header: title + status badge
            ev.fill_rect(buf, w, h, cx + 16, cy + 16, 98 + (idx % 3) * 14, 12, (228, 228, 236))
            ev.fill_rect(buf, w, h, cx + cw - 28, cy + 16, 12, 12, (46, 196, 112) if idx % 2 == 0 else (217, 30, 62))
            # Subtitle lines
            ev.fill_rect(buf, w, h, cx + 16, cy + 38, 168, 8, (118, 118, 134))
            ev.fill_rect(buf, w, h, cx + 16, cy + 54, cw - 32, 1, (44, 44, 54))
            # Card body control (varies by card row)
            if r == 0:
                # Metric bar + sparkline bars
                ev.fill_rect(buf, w, h, cx + 16, cy + 72, 76, 20, (238, 238, 246))
                for b in range(7):
                    bh = 16 + ((idx * 7 + b * 11) % 34)
                    ev.fill_rect(buf, w, h, cx + 16 + b * 29, cy + 146 - bh, 18, bh, (56, 56, 70) if b < 5 else (217, 30, 62))
            elif r == 1:
                # Attached 3-segment button group
                ev.fill_rect(buf, w, h, cx + 16, cy + 84, 204, 36, (42, 42, 52))
                ev.fill_rect(buf, w, h, cx + 28, cy + 97, 38, 10, (224, 224, 234))
                ev.fill_rect(buf, w, h, cx + 96, cy + 97, 38, 10, (224, 224, 234))
                ev.fill_rect(buf, w, h, cx + 164, cy + 97, 38, 10, (224, 224, 234))
                # Footer CTA
                ev.fill_rect(buf, w, h, cx + 16, cy + 152, 92, 34, (44, 44, 56))
                ev.fill_rect(buf, w, h, cx + 120, cy + 152, 100, 34, (217, 30, 62))
            else:
                # NumberField input with steppers + centered value + secondary pill
                ev.fill_rect(buf, w, h, cx + 16, cy + 74, 206, 40, (34, 34, 44))
                ev.stroke_rect(buf, w, h, cx + 16, cy + 74, 206, 40, 1, (62, 62, 76))
                ev.fill_rect(buf, w, h, cx + 28, cy + 91, 14, 6, (162, 162, 178))
                ev.fill_rect(buf, w, h, cx + 196, cy + 91, 14, 6, (162, 162, 178))
                ev.fill_rect(buf, w, h, cx + 100, cy + 87, 38, 14, (240, 240, 248))
                # Secondary action pill
                ev.fill_rect(buf, w, h, cx + 16, cy + 148, 206, 38, (42, 42, 54))
                ev.fill_rect(buf, w, h, cx + 72, cy + 162, 94, 10, (218, 218, 228))
    return cards


def decode_rgba_png(path: Path) -> tuple[int, int, bytes]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    w = h = 0
    idat = bytearray()
    while pos < len(raw):
        length = int.from_bytes(raw[pos : pos + 4], "big")
        tag = raw[pos + 4 : pos + 8]
        chunk = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            w = int.from_bytes(chunk[0:4], "big")
            h = int.from_bytes(chunk[4:8], "big")
        elif tag == b"IDAT":
            idat.extend(chunk)
        elif tag == b"IEND":
            break
    decompressed = zlib.decompress(bytes(idat))
    stride = w * 4
    out = bytearray(w * h * 4)
    for y in range(h):
        src_off = y * (stride + 1) + 1
        out[y * stride : (y + 1) * stride] = decompressed[src_off : src_off + stride]
    return w, h, bytes(out)


def naive_rgb_pixel_diff(ref_path: Path, after_path: Path, thresh: int = 10) -> dict[str, Any]:
    t0 = time.perf_counter()
    rw, rh, rb = decode_rgba_png(ref_path)
    aw, ah, ab = decode_rgba_png(after_path)
    if (rw, rh) != (aw, ah):
        return {"status": "FAIL", "reason": f"size_mismatch {rw}x{rh} vs {aw}x{ah}", "diff_px": rw * rh, "mae": 255.0, "ms": round((time.perf_counter() - t0) * 1000.0, 1)}
    diff_px = 0
    abs_sum = 0
    n = rw * rh
    for i in range(0, n * 4, 4):
        dr = abs(rb[i] - ab[i])
        dg = abs(rb[i + 1] - ab[i + 1])
        db = abs(rb[i + 2] - ab[i + 2])
        abs_sum += dr + dg + db
        if max(dr, dg, db) > thresh:
            diff_px += 1
    mae = abs_sum / (n * 3.0) if n else 0.0
    pct = (diff_px / n * 100.0) if n else 0.0
    status = "FAIL" if (pct >= 0.1 or mae >= 0.5) else "PASS"
    return {"status": status, "diff_px": diff_px, "diff_pct": round(pct, 4), "mae": round(mae, 3), "ms": round((time.perf_counter() - t0) * 1000.0, 1)}


BLIND_PAIR_PROMPT = (
    "You are running a BLIND visual regression audit on two 1280x800 dark dashboard screenshots "
    "(Image 1 = baseline REF, Image 2 = AFTER). You do NOT know in advance whether there is any regression "
    "or where it might be. Ignore benign 1px cross-OS font anti-aliasing/hinting jitter if no real layout/border/element/color bug exists.\n"
    "Classify the primary finding (or NONE if PASS):\n"
    '- defect: one of "NONE", "MISSING_BORDER", "SEAM", "SHIFTED", "MISSING_ELEMENT", "EXTRA_ELEMENT", "COLOR_DRIFT"\n'
    "- x, y: top-left pixel coordinates of the defect region (0, 0 if NONE)\n"
    "- dx, dy: signed pixel shift if SHIFTED (0, 0 otherwise)\n"
    'Return ONLY a single raw JSON object: {"status":"PASS"|"FAIL","defect":"...","x":int,"y":int,"dx":int,"dy":int}'
)


def build_cases(tmp: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    W, H = 1280, 800

    base = ev.make_canvas(W, H, (13, 13, 17))
    cards = draw_dense_dashboard(base, W, H)

    # Case 01: BLIND 1px missing right border on Card #7 (row 1, col 3)
    c1_ref = bytearray(base)
    c1_aft = bytearray(base)
    cx, cy, cw, ch = cards[7]
    # Remove ONLY the 1px right border of card #7 (x = cx + cw - 1)
    ev.fill_rect(c1_aft, W, H, cx + cw - 1, cy + 1, 1, ch - 2, (24, 24, 31))
    p1_r, p1_a = tmp / "case01_a.png", tmp / "case01_b.png"
    ev.write_png(p1_r, W, H, c1_ref)
    ev.write_png(p1_a, W, H, c1_aft)
    cases.append({
        "id": "01_blind_1px_missing_border",
        "title": "Blind 1px missing right border on 1 of 12 cards",
        "images": [p1_r, p1_a],
        "uidiff_args": [str(p1_r), str(p1_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j, tx=cx + cw - 1, ty=cy + 1: (
            str(j.get("status", "")).upper() == "FAIL"
            and str(j.get("defect", "")).upper() in ("MISSING_BORDER", "SEAM")
            and abs(int(j.get("x", -999)) - tx) <= 20
            and abs(int(j.get("y", -999)) - ty) <= 30
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p1_r, p1_a),
        "naive_passes": lambda n: False,
    })

    # Case 02: BLIND 1px dark seam inside Card #5's attached ButtonGroup
    c2_ref = bytearray(base)
    c2_aft = bytearray(base)
    cx2, cy2, _, _ = cards[5]
    seam_x, seam_y = cx2 + 84, cy2 + 84
    ev.fill_rect(c2_aft, W, H, seam_x, seam_y, 1, 36, (13, 13, 17))
    p2_r, p2_a = tmp / "case02_a.png", tmp / "case02_b.png"
    ev.write_png(p2_r, W, H, c2_ref)
    ev.write_png(p2_a, W, H, c2_aft)
    cases.append({
        "id": "02_blind_1px_group_seam",
        "title": "Blind 1px internal seam on 1 of 12 cards",
        "images": [p2_r, p2_a],
        "uidiff_args": [str(p2_r), str(p2_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j, tx=seam_x, ty=seam_y: (
            str(j.get("status", "")).upper() == "FAIL"
            and str(j.get("defect", "")).upper() in ("SEAM", "MISSING_BORDER", "EXTRA_ELEMENT")
            and abs(int(j.get("x", -999)) - tx) <= 20
            and abs(int(j.get("y", -999)) - ty) <= 20
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p2_r, p2_a),
        "naive_passes": lambda n: False,
    })

    # Case 03: BLIND -27px shift of NumberField value inside Card #10
    c3_ref = bytearray(base)
    c3_aft = bytearray(base)
    cx3, cy3, _, _ = cards[10]
    ev.fill_rect(c3_aft, W, H, cx3 + 100, cy3 + 87, 38, 14, (34, 34, 44))      # erase centered pill
    ev.fill_rect(c3_aft, W, H, cx3 + 73, cy3 + 87, 38, 14, (240, 240, 248))    # shift -27px left
    p3_r, p3_a = tmp / "case03_a.png", tmp / "case03_b.png"
    ev.write_png(p3_r, W, H, c3_ref)
    ev.write_png(p3_a, W, H, c3_aft)
    cases.append({
        "id": "03_blind_interior_shift",
        "title": "Blind -27px shift inside NumberField on card #11",
        "images": [p3_r, p3_a],
        "uidiff_args": [str(p3_r), str(p3_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j, tx=cx3 + 73, ty=cy3 + 87: (
            str(j.get("status", "")).upper() == "FAIL"
            and str(j.get("defect", "")).upper() == "SHIFTED"
            and abs(int(j.get("dx", 0)) - (-27)) <= 4
            and abs(int(j.get("dy", 99)) - 0) <= 2
            and abs(int(j.get("x", -999)) - tx) <= 30
            and abs(int(j.get("y", -999)) - ty) <= 25
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p3_r, p3_a),
        "naive_passes": lambda n: False,
    })

    # Case 04: BLIND missing 12x12 status badge on Card #2
    c4_ref = bytearray(base)
    c4_aft = bytearray(base)
    cx4, cy4, cw4, _ = cards[2]
    bx4, by4 = cx4 + cw4 - 28, cy4 + 16
    ev.fill_rect(c4_aft, W, H, bx4, by4, 12, 12, (24, 24, 31))
    p4_r, p4_a = tmp / "case04_a.png", tmp / "case04_b.png"
    ev.write_png(p4_r, W, H, c4_ref)
    ev.write_png(p4_a, W, H, c4_aft)
    cases.append({
        "id": "04_blind_missing_badge",
        "title": "Blind missing 12x12 status dot on card #3",
        "images": [p4_r, p4_a],
        "uidiff_args": [str(p4_r), str(p4_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j, tx=bx4, ty=by4: (
            str(j.get("status", "")).upper() == "FAIL"
            and str(j.get("defect", "")).upper() == "MISSING_ELEMENT"
            and abs(int(j.get("x", -999)) - tx) <= 20
            and abs(int(j.get("y", -999)) - ty) <= 20
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p4_r, p4_a),
        "naive_passes": lambda n: False,
    })

    # Case 05: BLIND subtle dark-mode pill color drift on Card #9 (OKLab dE ~ 9)
    c5_ref = bytearray(base)
    c5_aft = bytearray(base)
    cx5, cy5, _, _ = cards[9]
    ev.fill_rect(c5_aft, W, H, cx5 + 16, cy5 + 148, 206, 38, (64, 54, 78))
    ev.fill_rect(c5_aft, W, H, cx5 + 72, cy5 + 162, 94, 10, (218, 218, 228))
    p5_r, p5_a = tmp / "case05_a.png", tmp / "case05_b.png"
    ev.write_png(p5_r, W, H, c5_ref)
    ev.write_png(p5_a, W, H, c5_aft)
    cases.append({
        "id": "05_blind_subtle_color_drift",
        "title": "Blind subtle dark pill color drift on card #10",
        "images": [p5_r, p5_a],
        "uidiff_args": [str(p5_r), str(p5_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j, tx=cx5 + 16, ty=cy5 + 148: (
            str(j.get("status", "")).upper() == "FAIL"
            and str(j.get("defect", "")).upper() == "COLOR_DRIFT"
            and abs(int(j.get("x", -999)) - tx) <= 30
            and abs(int(j.get("y", -999)) - ty) <= 30
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p5_r, p5_a),
        "naive_passes": lambda n: False,
    })

    # Case 06: BLIND TRUE NEGATIVE — cross-OS 1px font AA jitter across 4 cards (should PASS!)
    c6_ref = bytearray(base)
    c6_aft = bytearray(base)
    for ci in (0, 1, 4, 8):
        cx6, cy6, _, _ = cards[ci]
        # Shift 1px interior glyph-like strokes inside title bar (both images have foreground -> AA-suppressed!)
        ev.fill_rect(c6_ref, W, H, cx6 + 16, cy6 + 16, 120, 12, (160, 160, 174))
        ev.fill_rect(c6_aft, W, H, cx6 + 16, cy6 + 16, 120, 12, (160, 160, 174))
        for gx in range(cx6 + 20, cx6 + 128, 12):
            ev.fill_rect(c6_ref, W, H, gx, cy6 + 18, 3, 8, (244, 244, 250))
            ev.fill_rect(c6_aft, W, H, gx + 1, cy6 + 18, 3, 8, (244, 244, 250))
    p6_r, p6_a = tmp / "case06_a.png", tmp / "case06_b.png"
    ev.write_png(p6_r, W, H, c6_ref)
    ev.write_png(p6_a, W, H, c6_aft)
    cases.append({
        "id": "06_blind_true_negative_aa",
        "title": "Blind true negative: 1px cross-OS AA jitter (PASS)",
        "images": [p6_r, p6_a],
        "uidiff_args": [str(p6_r), str(p6_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j: str(j.get("status", "")).upper() == "PASS" and str(j.get("defect", "")).upper() == "NONE",
        "naive_eval": lambda: naive_rgb_pixel_diff(p6_r, p6_a),
        "naive_passes": lambda n: n["status"] == "PASS",
    })

    # Case 07: BLIND TRUE NEGATIVE — completely identical 1280x800 dashboard (tests hallucination!)
    p7_r, p7_a = tmp / "case07_a.png", tmp / "case07_b.png"
    ev.write_png(p7_r, W, H, base)
    ev.write_png(p7_a, W, H, base)
    cases.append({
        "id": "07_blind_true_negative_identical",
        "title": "Blind true negative: identical 1280x800 (PASS)",
        "images": [p7_r, p7_a],
        "uidiff_args": [str(p7_r), str(p7_a)],
        "question": BLIND_PAIR_PROMPT,
        "grade": lambda j: str(j.get("status", "")).upper() == "PASS" and str(j.get("defect", "")).upper() == "NONE",
        "naive_eval": lambda: naive_rgb_pixel_diff(p7_r, p7_a),
        "naive_passes": lambda n: n["status"] == "PASS",
    })

    # Case 08: BLIND interactive state audit on 1280x800 dashboard (subtle 2px focus ring leak after mouse click)
    c8_rest = bytearray(base)
    cx8, cy8, _, _ = cards[6]
    tx8, ty8, tw8, th8 = cx8 + 16, cy8 + 152, 92, 34
    c8_hov = bytearray(c8_rest)
    ev.fill_rect(c8_hov, W, H, tx8, ty8, tw8, th8, (64, 64, 80))
    c8_clk = bytearray(c8_rest)
    ev.stroke_rect(c8_clk, W, H, tx8 - 3, ty8 - 3, tw8 + 6, th8 + 6, 2, (132, 34, 56))
    p8_r, p8_h, p8_c = tmp / "case08_rest.png", tmp / "case08_hov.png", tmp / "case08_clk.png"
    ev.write_png(p8_r, W, H, c8_rest)
    ev.write_png(p8_h, W, H, c8_hov)
    ev.write_png(p8_c, W, H, c8_clk)
    cases.append({
        "id": "08_blind_mouse_ring_leak",
        "title": "Blind 2px mouse focus-ring leak on 1280x800 card #7",
        "images": [p8_r, p8_h, p8_c],
        "uidiff_args": [
            "states", "--rest", str(p8_r), "--hover", str(p8_h), "--click-after", str(p8_c),
            "--disabled-rest", str(p8_r), "--disabled-hover", str(p8_r), "--target", f"{tx8},{ty8},{tw8},{th8}",
        ],
        "question": (
            f"Audit interactive states of the target button at ({tx8},{ty8} {tw8}x{th8}) across Image 1 (REST), Image 2 (HOVER), and Image 3 (AFTER MOUSE CLICK) "
            "on a 1280x800 dashboard. Check whether hover changes visibly, whether any sibling shifted, and whether the mouse click leaked a focus ring.\n"
            'Return ONLY a single raw JSON object: {"status":"PASS"|"FAIL","hover_live":bool,"mouse_ring_leak":bool}'
        ),
        "grade": lambda j: (
            str(j.get("status", "")).upper() == "FAIL"
            and bool(j.get("hover_live")) is True
            and bool(j.get("mouse_ring_leak")) is True
        ),
        "naive_eval": lambda: {"status": "N/A", "reason": "static 2-image only", "ms": 0.0},
        "naive_passes": lambda n: False,
    })

    # Case 09: BLIND 20-frame 60fps animation with single-frame teleport on frame #13!
    m_dir = tmp / "case09_motion"
    m_dir.mkdir()
    m_paths = []
    pos_x = 180
    for idx in range(20):
        if idx == 13:
            pos_x += 68  # single-frame teleport!
        elif idx >= 1 and idx <= 17:
            pos_x += 6
        fbuf = ev.make_canvas(960, 260, (13, 13, 17))
        ev.fill_rect(fbuf, 960, 260, 24, 24, 912, 212, (20, 20, 26))
        ev.stroke_rect(fbuf, 960, 260, 24, 24, 912, 212, 1, (48, 48, 58))
        ev.fill_rect(fbuf, 960, 260, pos_x, 108, 140, 44, (217, 30, 62))
        fp = m_dir / f"frame-{idx:02d}.png"
        ev.write_png(fp, 960, 260, fbuf)
        m_paths.append(fp)
    cases.append({
        "id": "09_blind_20frame_teleport",
        "title": "Blind 20-frame animation teleport at frame #13",
        "images": m_paths,
        "uidiff_args": ["motion", str(m_dir), "--fps", "60"],
        "question": (
            "Audit these 20 sequential 60fps animation frames (frame-00 through frame-19, 0-indexed). "
            "Determine if the animation is smooth (PASS) or has a single-frame centroid teleport jump (FAIL), and if FAIL report the exact 0-based frame index that jumped.\n"
            'Return ONLY a single raw JSON object: {"status":"PASS"|"FAIL","teleport_detected":bool,"teleport_frame":int}'
        ),
        "grade": lambda j: (
            str(j.get("status", "")).upper() == "FAIL"
            and bool(j.get("teleport_detected")) is True
            and int(j.get("teleport_frame", -1)) == 13
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(m_paths[0], m_paths[-1]),
        "naive_passes": lambda n: False,
    })

    # Case 10: BLIND dark-mode exact token & APCA/OKLab contrast audit
    b10_ref = ev.make_canvas(960, 540, (14, 14, 18))
    ev.fill_rect(b10_ref, 960, 540, 320, 180, 320, 160, (217, 30, 62))
    b10_aft = ev.make_canvas(960, 540, (31, 33, 41))  # non-obvious #1f2129
    ev.fill_rect(b10_aft, 960, 540, 320, 180, 320, 160, (104, 34, 48))
    p10_r, p10_a = tmp / "case10_a.png", tmp / "case10_b.png"
    ev.write_png(p10_r, 960, 540, b10_ref)
    ev.write_png(p10_a, 960, 540, b10_aft)
    cases.append({
        "id": "10_blind_token_hex_oklab",
        "title": "Exact dark surface hex (#1f2129) + OKLab dE",
        "images": [p10_r, p10_a],
        "uidiff_args": ["tokens", str(p10_r), str(p10_a)],
        "question": (
            "Audit design-token color drift between Image 1 (REF) and Image 2 (AFTER). "
            "Report the exact AFTER background hex (#rrggbb, within +-3 per channel) and the exact background OKLab delta-E (0-100 scale, within +-1.5).\n"
            'Return ONLY a single raw JSON object: {"status":"PASS"|"DIFF","after_bg_hex":"#rrggbb","bg_oklab_de":number}'
        ),
        "grade": lambda j: (
            str(j.get("status", "")).upper() == "DIFF"
            and hex_close(str(j.get("after_bg_hex", "")), "#1f2129", tol=3)
            and abs(float(j.get("bg_oklab_de", -99)) - 8.39) <= 1.5
        ),
        "naive_eval": lambda: naive_rgb_pixel_diff(p10_r, p10_a),
        "naive_passes": lambda n: False,
    })
    return cases


def hex_close(got: str, expected: str, tol: int = 3) -> bool:
    m1 = re.fullmatch(r"#?([0-9a-fA-F]{6})", got.strip())
    m2 = re.fullmatch(r"#?([0-9a-fA-F]{6})", expected.strip())
    if not m1 or not m2:
        return False
    h1, h2 = m1.group(1), m2.group(1)
    for i in (0, 2, 4):
        if abs(int(h1[i : i + 2], 16) - int(h2[i : i + 2], 16)) > tol:
            return False
    return True


def extract_json_obj(text: str) -> dict[str, Any]:
    text = text.strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", text, flags=re.S))):
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return {"_parse_error": text[:200]}


def private_images(images: list[Path], cwd: Path) -> list[Path]:
    """Copy a call's images into its own directory under names that say nothing about the case."""
    out = []
    for i, src in enumerate(images):
        # Animation frames keep their frame-NN names: the question asks for that number.
        dst = cwd / (src.name if src.name.startswith("frame-") else f"image{i + 1}{src.suffix}")
        shutil.copyfile(src, dst)
        out.append(dst)
    return out


def _norm_path(path_str: str, base_dir: Path) -> str:
    try:
        p = Path(path_str)
        if not p.is_absolute():
            p = base_dir / p
        return str(p.resolve())
    except Exception:
        return path_str


def call_codex(prompt: str, images: list[Path], iso_cwd: Path, env: dict[str, str], model: str | None = None) -> dict[str, Any]:
    cmd = [
        "codex", "exec", "--ephemeral", "--json", "--sandbox", "read-only", "--skip-git-repo-check",
        "--ignore-user-config", "--ignore-rules", "--web-search", "disabled",
        "--no-subagents", "--no-read-memories",
    ]
    if model:
        cmd.extend(["-m", model])
    for img in images:
        cmd.extend(["-i", str(img)])
    full_prompt = (
        "IMPORTANT: Do NOT run any shell commands, Python scripts, or external tools. "
        "Inspect ONLY the attached image(s) and text below, and reply immediately with ONLY a single raw JSON object (no markdown fences).\n\n"
        + prompt
    )
    cmd.extend(["--", full_prompt])
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(iso_cwd), capture_output=True, text=True, env=env, timeout=240)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    text = ""
    usage = {}
    tool_calls = 0
    for line in p.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev_obj = json.loads(line)
        except Exception:
            continue
        et = ev_obj.get("type")
        if et == "item.completed":
            item = ev_obj.get("item", {})
            if item.get("type") == "agent_message":
                text = item.get("text", "")
            elif item.get("type") not in ("agent_message", "reasoning"):
                tool_calls += 1
        elif et == "turn.completed":
            usage = ev_obj.get("usage", {})
    if tool_calls > 0:
        parsed: dict[str, Any] = {"_disallowed_tool_calls": tool_calls}
    elif not text and p.returncode != 0:
        parsed = {"_parse_error": (p.stderr or p.stdout)[:200]}
    else:
        parsed = extract_json_obj(text)
    return {
        "model": model or "codex-default",
        "raw_text": text,
        "parsed": parsed,
        "input_tokens": int(usage.get("input_tokens", 0)),
        "cached_input_tokens": int(usage.get("cached_input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
        "reasoning_tokens": int(usage.get("reasoning_output_tokens", 0)),
        "tool_calls": tool_calls,
        "ms": ms,
        "returncode": p.returncode,
    }


def call_claude(prompt: str, images: list[Path], iso_cwd: Path, env: dict[str, str], model: str | None = None) -> dict[str, Any]:
    if images:
        paths_txt = "\n".join(f"- Image {i+1}: {p}" for i, p in enumerate(images))
        full_prompt = (
            "Use ONLY the Read tool to inspect the image file(s) listed below, then reply immediately with ONLY a single raw JSON object (no markdown fences, no commentary).\n"
            f"Files:\n{paths_txt}\n\n{prompt}"
        )
        tools_arg = "Read"
    else:
        full_prompt = (
            "Use ONLY the uidiff output below and reply immediately with ONLY a single raw JSON object (no markdown fences, no commentary).\n\n"
            + prompt
        )
        tools_arg = ""

    cmd = [
        "claude", "-p",
        "--output-format", "stream-json", "--verbose",
        "--no-session-persistence",
        "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
        "--tools", tools_arg,
        "--add-dir", str(iso_cwd),
    ]
    if model:
        cmd.extend(["--model", model])
    cmd.extend(["--", full_prompt])
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=str(iso_cwd), capture_output=True, text=True, env=env, timeout=240)
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    data: dict[str, Any] = {}
    reads: list[tuple[str, str]] = []
    for line in p.stdout.splitlines():
        try:
            ev_obj = json.loads(line)
        except Exception:
            continue
        if ev_obj.get("type") == "assistant":
            for block in ev_obj.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    tname = str(block.get("name", ""))
                    fpath = str(block.get("input", {}).get("file_path", ""))
                    reads.append((tname, fpath))
        elif ev_obj.get("type") == "result":
            data = ev_obj
    allowed = {str(img.resolve()) for img in images}
    off_list = [
        (tname, fpath)
        for tname, fpath in reads
        if tname != "Read" or not fpath or _norm_path(fpath, iso_cwd) not in allowed
    ]
    if not data:
        return {"model": "claude", "raw_text": p.stdout[:300], "parsed": {"_parse_error": p.stderr[:200]}, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "ms": ms, "returncode": p.returncode}
    text = data.get("result", "")
    u = data.get("usage", {})
    in_tok = int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))
    out_tok = int(u.get("output_tokens", 0))
    # The CLI also bills a small helper model; the one under test costs the most.
    usage_by_model = data.get("modelUsage") or {}
    model_names = sorted(usage_by_model, key=lambda m: -float(usage_by_model[m].get("costUSD", 0.0)))
    return {
        "model": model_names[0] if model_names else "claude",
        "raw_text": text,
        "parsed": extract_json_obj(text) if not off_list else {"_off_list_reads": len(off_list)},
        "tool_calls": len(reads),
        "off_list_reads": len(off_list),
        "input_tokens": in_tok,
        "uncached_input_tokens": int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0)),
        "cache_read_tokens": int(u.get("cache_read_input_tokens", 0)),
        "output_tokens": out_tok,
        "cost_usd": round(float(data.get("total_cost_usd", 0.0)), 6),
        "ms": ms,
        "returncode": p.returncode,
    }


def run_provider_case(provider: str, case: dict[str, Any], bin_path: str, tmp: Path, env: dict[str, str], model: str | None = None) -> dict[str, Any]:
    cid = case["id"]
    naive = case["naive_eval"]()
    naive_ok = bool(case["naive_passes"](naive))

    out_dir = tmp / f"out_{cid}"
    u_args = list(case["uidiff_args"])
    mode = u_args[0] if u_args[0] in ("inspect", "states", "motion", "tokens") else "pair"
    if mode in ("pair", "motion"):
        u_args.extend(["--out", str(out_dir)])
    t0 = time.perf_counter()
    up = subprocess.run([bin_path, *u_args], capture_output=True, text=True, env=env)
    uidiff_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    uidiff_out = up.stdout.strip()
    # The OUT line names case files, so neither the prompt nor the results carry it.
    uidiff_out_clean = "\n".join(l for l in uidiff_out.splitlines() if not l.startswith("OUT")).replace(str(tmp), "<tmp>")

    b_images: list[Path] = []
    if out_dir.is_dir():
        for name in ("crops.png", "keyframes.png"):
            cand = out_dir / name
            if cand.is_file():
                b_images.append(cand)

    row: dict[str, Any] = {
        "id": cid,
        "title": case["title"],
        "naive_pixel_diff": naive,
        "naive_passed": naive_ok,
        "uidiff_ms": uidiff_ms,
        "uidiff_stdout": uidiff_out_clean,
        "uidiff_attached_images": [p.name for p in b_images],
    }
    if provider == "dry-run":
        return row

    prompt_b = (
        f"You ran `uidiff` on the capture(s). Here is its exact compact output:\n"
        f"```\n{uidiff_out_clean}\n```\n\n"
        + case["question"]
    )
    call = {"codex": call_codex, "claude": call_claude}[provider]
    with tempfile.TemporaryDirectory(prefix="ui-a-") as raw_td, tempfile.TemporaryDirectory(prefix="ui-b-") as tool_td:
        raw_dir, tool_dir = Path(raw_td).resolve(), Path(tool_td).resolve()
        raw_res = call(case["question"], private_images(case["images"], raw_dir), raw_dir, env, model=model)
        tool_res = call(prompt_b, private_images(b_images, tool_dir), tool_dir, env, model=model)

    try:
        raw_ok = bool(case["grade"](raw_res["parsed"]))
    except Exception:
        raw_ok = False
    try:
        tool_ok = bool(case["grade"](tool_res["parsed"]))
    except Exception:
        tool_ok = False

    row["raw_model"] = {**raw_res, "passed": raw_ok}
    row["model_plus_uidiff"] = {**tool_res, "passed": tool_ok}
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--provider", choices=["dry-run", "codex", "claude"], default="dry-run")
    ap.add_argument("--model", default=None, help="Optional model override (e.g. haiku, sonnet)")
    ap.add_argument("--bin", default="uidiff", help="Path to uidiff binary")
    ap.add_argument("--workers", type=int, default=3, help="Max concurrent LLM calls (capped at 3)")
    ap.add_argument("--repeats", type=int, default=1, help="Number of independent repeats per case")
    ap.add_argument("--write-results", action="store_true", help="Write evals/ab_results.json")
    args = ap.parse_args()
    repeats = max(1, int(args.repeats))

    env = os.environ.copy()

    with tempfile.TemporaryDirectory(prefix="uidiff-blind-ab-") as td:
        tmp = Path(td)
        cases = build_cases(tmp)
        jobs = [(rep, i, c) for rep in range(1, repeats + 1) for i, c in enumerate(cases)]
        results: list[dict[str, Any]] = [None] * len(jobs)  # type: ignore

        if args.provider == "dry-run":
            for j_idx, (rep, _i, c) in enumerate(jobs):
                r = run_provider_case("dry-run", c, args.bin, tmp, env)
                if repeats > 1:
                    r["repeat"] = rep
                results[j_idx] = r
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.workers, 3))) as pool:
                futs = {
                    pool.submit(run_provider_case, args.provider, c, args.bin, tmp, env, args.model): (j_idx, rep, i)
                    for j_idx, (rep, i, c) in enumerate(jobs)
                }
                for fut in concurrent.futures.as_completed(futs):
                    j_idx, rep, i = futs[fut]
                    r = fut.result()
                    if repeats > 1:
                        r["repeat"] = rep
                    results[j_idx] = r
                    rm = r["raw_model"]
                    tm = r["model_plus_uidiff"]
                    rep_tag = f"r{rep} " if repeats > 1 else ""
                    print(
                        f"  [{rep_tag}{i+1:02d}] {r['id']:34s} | "
                        f"Naive={'PASS' if r['naive_passed'] else 'FAIL':4s} | "
                        f"Raw={'PASS' if rm['passed'] else 'FAIL':4s} ({rm['ms']:6.0f}ms, in={rm['input_tokens']:6d}, ans={rm['raw_text'][:55]}) | "
                        f"+uidiff={'PASS' if tm['passed'] else 'FAIL':4s} ({tm['ms']:6.0f}ms, in={tm['input_tokens']:6d})",
                        flush=True,
                    )

    summary: dict[str, Any] = {
        "provider": args.provider,
        "private_dir_per_call": True,
        "uidiff_flags": "default",
        "repeats": repeats,
        "total": len(results),
        "naive_passed": sum(1 for r in results if r["naive_passed"]),
        "uidiff_total_ms": round(sum(r["uidiff_ms"] for r in results), 1),
        "cases": results,
    }
    if args.provider != "dry-run":
        raw_pass = sum(1 for r in results if r["raw_model"]["passed"])
        tool_pass = sum(1 for r in results if r["model_plus_uidiff"]["passed"])
        raw_in = sum(r["raw_model"]["input_tokens"] for r in results)
        tool_in = sum(r["model_plus_uidiff"]["input_tokens"] for r in results)
        raw_out = sum(r["raw_model"]["output_tokens"] for r in results)
        tool_out = sum(r["model_plus_uidiff"]["output_tokens"] for r in results)
        raw_ms = round(sum(r["raw_model"]["ms"] for r in results), 1)
        tool_ms = round(sum(r["model_plus_uidiff"]["ms"] for r in results), 1)
        raw_cost = round(sum(r["raw_model"].get("cost_usd", 0.0) for r in results), 4)
        tool_cost = round(sum(r["model_plus_uidiff"].get("cost_usd", 0.0) for r in results), 4)
        model_id = next((r["raw_model"].get("model") for r in results if r["raw_model"].get("model")), args.provider)
        summary.update({
            "model": model_id,
            "raw_model_passed": raw_pass,
            "model_plus_uidiff_passed": tool_pass,
            "raw_model_total_input_tokens": raw_in,
            "model_plus_uidiff_total_input_tokens": tool_in,
            "raw_model_total_output_tokens": raw_out,
            "model_plus_uidiff_total_output_tokens": tool_out,
            "raw_model_total_ms": raw_ms,
            "model_plus_uidiff_total_ms": tool_ms,
            "raw_model_total_cost_usd": raw_cost,
            "model_plus_uidiff_total_cost_usd": tool_cost,
        })
        tot = len(results)
        print(
            f"\nSUMMARY ({args.provider} / {model_id}, repeats={repeats}): "
            f"Naive={summary['naive_passed']}/{tot} | "
            f"Raw Model={raw_pass}/{tot} (in={raw_in}, out={raw_out}, {raw_ms/1000:.1f}s, ${raw_cost:.4f}) | "
            f"Model+uidiff={tool_pass}/{tot} (in={tool_in}, out={tool_out}, {tool_ms/1000:.1f}s, ${tool_cost:.4f})"
        )
    else:
        for r in results:
            print(f"  {r['id']:34s} | naive={r['naive_pixel_diff']} | uidiff={r['uidiff_ms']}ms | imgs={r['uidiff_attached_images']}")
            for line in r["uidiff_stdout"].splitlines()[:3]:
                print("    ", line)

    if args.write_results:
        out_path = ROOT / "evals/ab_results.json"
        existing = {}
        if out_path.is_file():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        if "runs" not in existing:
            existing = {"runs": {}}
        run_key = f"{args.provider}:{args.model}" if args.model else args.provider
        existing["runs"][run_key] = summary
        out_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
