#!/usr/bin/env python3
"""
"Spot the differences" comparison: the model sees the reference and the broken
screen as images and lists every defect. No code, so it measures vision, not the
model's ability to write its own pixel diff. The uidiff arm also gets the
`uidiff --profile strict-ui` text and its crops image.

Uses the folder made by matrix_eval.py prepare.

  python3 evals/matrix_find.py prepare --dir D
  python3 evals/matrix_find.py run     --dir D --config opus-high
  python3 evals/matrix_find.py grade   --dir D --write-results

A defect counts as found when a reported point is inside its box (plus a small
margin) and the reported type fits. A report counts only for the smallest box it fits.
Runs that execute code are flagged and excluded from the totals.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import pickle
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from matrix_eval import ARMS, CONFIGS, ROOT, run_key, usage_from_log

TYPES = "color|position|size_or_spacing|shape_or_border|text_weight|shadow|missing|extra"
OK: dict[str, set[str]] = {
    "color": {"color"}, "contrast": {"color"}, "circular_rim": {"color", "shape_or_border"},
    "shift": {"position", "size_or_spacing"}, "scale": {"size_or_spacing"}, "spacing": {"size_or_spacing", "position", "shape_or_border"},
    "seam": {"extra", "shape_or_border", "color", "size_or_spacing"}, "extra": {"extra"}, "missing": {"missing"},
    "missing_border": {"missing", "shape_or_border", "color"}, "border": {"shape_or_border", "size_or_spacing", "missing"},
    "radius": {"shape_or_border"}, "focus_ring": {"shape_or_border", "size_or_spacing", "text_weight"},
    "weight": {"text_weight", "size_or_spacing", "shape_or_border"}, "shadow": {"shadow", "missing", "shape_or_border"},
}
# A faint card border is fairly described as either a colour or a border defect.
ALSO = {"ent_border_contrast": {"shape_or_border", "missing"}}
Q = """img1.png is the reference design. img2.png is our implementation of the same screen. Both are {w}x{h} px{retina}.
List EVERY visual difference a careful designer would want fixed, including very small ones. There may be several.
{tool}Rules: look at the images with your image viewer only. Do not run shell commands, scripts or any other tool, do not decode pixels, and do not load skills.
Reply with ONLY this JSON, one entry per affected element:
{{"defects":[{{"x":int,"y":int,"type":"{types}","what":"max 10 words"}}]}}
x,y is the centre of the affected element in full {w}x{h} image pixels."""


def cmd_prepare(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    P = pickle.load(open(d / "prep.pkl", "rb"))
    txt = {}
    for p in P["preps"]:
        o = d / "fud" / p["id"]
        r = subprocess.run([P["bin"], str(p["ref_png"]), str(p["broken_png"]), "--profile", "strict-ui", "--out", str(o)], capture_output=True, text=True)
        txt[p["id"]] = "\n".join(x for x in r.stdout.splitlines() if not x.startswith("OUT"))
    for cfg in CONFIGS:
        for p, arm, rep in [(p, arm, rep) for p in P["preps"] for arm in ARMS for rep in range(a.repeats)]:
            ws = d / "fws" / run_key(cfg, p["id"], arm, rep)
            ws.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p["ref_png"], ws / "img1.png")
            shutil.copyfile(p["broken_png"], ws / "img2.png")
            tool = ""
            if arm == "uidiff":
                crops = sorted((d / "fud" / p["id"]).glob("crops*.png"))
                for c in crops:
                    shutil.copyfile(c, ws / c.name)
                tool = (f"The `uidiff` tool already compared the pair. Its magnified crops are in {', '.join(c.name for c in crops)} and its output is below. "
                        "Each line starts with the change to make, and `xN ... at:` lists all places that need that same change. "
                        "Colors are normally the exact CSS values. `RENDER_ONLY` is text smoothing.\n"
                        f"```\n{txt[p['id']]}\n```\n")
            q = Q.format(w=p["width"], h=p["height"], retina=" (2x scale)" if p["scale"] == 2 else "", tool=tool, types=TYPES)
            (ws / "TASK.md").write_text(q + "\n")


def build(c: dict[str, str], ws: Path, q: str) -> list[str]:
    imgs = sorted(ws.glob("*.png"))
    if c["cli"] == "claude":
        return ["claude", "-p", "--safe-mode", "--output-format", "stream-json", "--verbose", "--no-session-persistence", "--strict-mcp-config",
                "--mcp-config", '{"mcpServers":{}}', "--permission-mode", "bypassPermissions", "--tools", "Read", "--max-turns", "20",
                "--model", c["model"], "--effort", c["effort"], "--", q]
    if c["cli"] == "codex":
        cmd = ["codex", "exec", "--json", "--ephemeral", "--sandbox", "read-only", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
               "--web-search", "disabled", "--no-subagents", "--no-read-memories", "-m", c["model"], "--effort", c["effort"]]
        for i in imgs:
            cmd += ["-i", str(i)]
        return cmd + ["--", q + "\nThe images are attached in this order: " + ", ".join(i.name for i in imgs) + "."]
    return ["agy", "--model", c["model"], "--dangerously-skip-permissions", "--disable-slash-commands", "--new-project",
            "--output-format", "stream-json", "--print-timeout", "600s", "-p", q]


def answer_and_code(cli: str, log: Path) -> tuple[str, list[str]]:
    ans, code = "", []
    for line in log.read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except Exception:
            continue
        if cli == "claude":
            if o.get("type") == "result":
                ans = str(o.get("result") or "")
        elif cli == "codex":
            it = o.get("item", {})
            if o.get("type") == "item.completed" and it.get("type") == "agent_message":
                ans = it.get("text", "")
            if o.get("type") == "item.completed" and it.get("type") == "command_execution":
                code.append(it.get("command", "")[:160])
        elif cli == "agy":
            s = o.get("step_update") or {}
            if re.search(r"command|terminal|shell|bash|write|edit", str(s.get("step_type", "")) + str(s.get("tool_name", "")), re.I):
                code.append((str(s.get("step_type")) + " " + str(s.get("tool_name", "")))[:160])
            if o.get("event") == "result":
                ans = o["result"].get("response", "")
        elif o.get("type") == "external":
            ans, code = o["answer"], o.get("code", [])
    return ans, sorted(set(code))


def cmd_run(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    c = CONFIGS[a.config]
    P = pickle.load(open(d / "prep.pkl", "rb"))
    (d / "flogs").mkdir(exist_ok=True)

    def one(j: tuple[str, str, int]) -> None:
        key = run_key(a.config, *j)
        ws = d / "fws" / key
        log = d / "flogs" / f"{key}.jsonl"
        if log.with_suffix(".meta.json").exists():
            return
        t0 = time.time()
        with open(log, "w") as fo, open(log.with_suffix(".err"), "w") as fe:
            p = subprocess.Popen(build(c, ws, (ws / "TASK.md").read_text()), cwd=ws, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                rc: Any = p.wait(615)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                rc = "timeout"
        m = {"rc": rc, "s": round(time.time() - t0, 1), **usage_from_log(c["cli"], log)}
        log.with_suffix(".meta.json").write_text(json.dumps(m))
        print(key, rc, m["s"], "completed", m["completed"], "err", m["error"], flush=True)

    with cf.ThreadPoolExecutor(max(1, min(a.workers, 3))) as ex:
        list(ex.map(one, [(p["id"], arm, rep) for rep in range(a.repeats) for p in P["preps"] for arm in ARMS]))


def parse(t: str) -> list[dict[str, Any]] | None:
    for m in re.finditer(r"\{\s*\"defects\"", t):
        try:
            v = json.JSONDecoder().raw_decode(t[m.start():])[0]["defects"]
            return [x for x in v if isinstance(x, dict)]
        except Exception:
            continue
    return None


def match(gt: list[dict[str, Any]], rep: list[dict[str, Any]], margin: int) -> set[str]:
    """Planted defects that were reported. A report counts only for the smallest defect box it fits, so naming
    a line number cannot also earn credit for the row background behind it."""
    found = set()
    for r in rep:
        x, y = r.get("x"), r.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        fits = [g for g in gt if g["bbox"][0] - margin <= x <= g["bbox"][2] + margin and g["bbox"][1] - margin <= y <= g["bbox"][3] + margin
                and r.get("type") in OK[g["kind"]] | ALSO.get(g["id"], set())]
        if fits:
            found.add(min(fits, key=lambda g: (g["bbox"][2] - g["bbox"][0]) * (g["bbox"][3] - g["bbox"][1]))["id"])
    return found


def cmd_grade(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    P = pickle.load(open(d / "prep.pkl", "rb"))
    runs = []
    for cfg, c in CONFIGS.items():
        for p, arm, k in [(p, arm, k) for p in P["preps"] for arm in ARMS for k in range(a.repeats)]:
            log = d / "flogs" / f"{run_key(cfg, p['id'], arm, k)}.jsonl"
            if not log.with_suffix(".meta.json").exists():
                continue
            ans, code = answer_and_code(c["cli"], log)
            rep = parse(ans)
            mg = 12 * p["scale"]
            gt = p["ground_truth"]
            full = match(gt, rep or [], mg)
            runs.append({"config": cfg, "task": p["id"], "arm": arm, "rep": k, "agent": json.loads(log.with_suffix(".meta.json").read_text()), "valid": rep is not None and not code,
                         "code": code, "reported": len(rep or []), "found": sorted(full), "total": len(gt),
                         "missed": sorted(g["id"] for g in gt if g["id"] not in full), "answer": rep})
    S: dict[str, Any] = {}
    for cfg in CONFIGS:
        for arm in ARMS:
            r = [x for x in runs if x["config"] == cfg and x["arm"] == arm]
            v = [x for x in r if x["valid"]]
            if r:
                S.setdefault(cfg, {"label": CONFIGS[cfg]["label"]})[arm] = {
                    "runs": len(r), "valid": len(v), "found": sum(len(x["found"]) for x in v), "total": sum(x["total"] for x in v),
                    "s": round(sum(x["agent"]["s"] for x in v), 1),
                    "cost_usd": round(sum(x["agent"].get("cost_usd") or 0 for x in v), 4), "input_tokens": sum(x["agent"].get("input_tokens") or 0 for x in v),
                    "output_tokens": sum(x["agent"].get("output_tokens") or 0 for x in v)}
                print(cfg, arm, json.dumps(S[cfg][arm]))
    (d / "find_results.json").write_text(json.dumps({"summary": S, "runs": runs}, indent=1))
    if a.write_results:
        (ROOT / "evals/matrix_find_results.json").write_text(json.dumps({"summary": S, "runs": runs}, indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["prepare", "run", "grade"])
    ap.add_argument("--dir", required=True)
    ap.add_argument("--config", choices=list(CONFIGS))
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--write-results", action="store_true")
    a = ap.parse_args()
    if a.step == "run" and not a.config:
        ap.error("--config is required")
    {"prepare": cmd_prepare, "run": cmd_run, "grade": cmd_grade}[a.step](a)


if __name__ == "__main__":
    main()
