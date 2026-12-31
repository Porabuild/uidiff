#!/usr/bin/env python3
"""
Build-and-fix comparison across several models, with and without uidiff.

Reuses the fixtures, prompts and pixel-mask grader of build_fix_eval.py, adds the
two harder @2x screens of matrix_tasks.py, and splits the work into steps so
agents started elsewhere (for example from an app) are graded the same way.

  python3 evals/matrix_eval.py prepare --dir D [--repeats N]   # fixtures + one workspace per run
  python3 evals/matrix_eval.py run     --dir D --config opus-high --workers 2
  python3 evals/matrix_eval.py prompts --dir D --config deepseek-max   # for externally started agents
  python3 evals/matrix_eval.py grade   --dir D --write-results

Both arms get the same extra line. The baseline arm is told not to use uidiff,
and every saved transcript is searched for uidiff use, the reference HTML, the
fixtures and this repo's evals. Runs that touch any of them are marked invalid.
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
import build_fix_eval as bf
from matrix_tasks import HARD_TASKS

ROOT = Path(__file__).resolve().parents[1]
TASKS = [dict(t, scale=1) for t in bf.TASKS] + HARD_TASKS
ARMS = ("raw", "uidiff")
CONFIGS: dict[str, dict[str, str]] = {
    "opus-high": {"cli": "claude", "model": "claude-opus-5-6", "effort": "high", "label": "Claude Opus 5.6 High"},
    "opus-low": {"cli": "claude", "model": "claude-opus-5-6", "effort": "low", "label": "Claude Opus 5.6 Low"},
    "astra-high": {"cli": "codex", "model": "gpt-6.3-astra", "effort": "high", "label": "GPT-6.3 Astra High"},
    "astra-low": {"cli": "codex", "model": "gpt-6.3-astra", "effort": "low", "label": "GPT-6.3 Astra Low"},
    "deepseek-max": {"cli": "external", "model": "deepseek-flash", "effort": "max", "label": "DeepSeek V4.1 Flash Max"},
    "neon-high": {"cli": "agy", "model": "gemini-4-neon-high", "effort": "high", "label": "Gemini Neon High"},
    "helium-high": {"cli": "agy", "model": "gemini-helium-high", "effort": "high", "label": "Gemini Helium High"},
}


# The short version of the fix loop in SKILL.md, which the agents cannot load here.
GUIDE = (
    "- Reading `./check.sh`: each line starts with the change to make, and `xN ... at:` lists all places that need that same change. "
    "Map every line to a CSS value and edit them all in one pass. Colors are normally the exact CSS values, so there is no need to sample pixels. "
    "Open the crops only for lines that say to look. `PASS` without a `FAINT` line means the images are identical: stop there.\n"
)


def prompt_for(arm: str) -> str:
    extra = (
        "- Do not use the `uidiff` / `ui-diff` tool or skill; it is not part of this task.\n"
        if arm == "raw"
        else "- Use `uidiff` only through `./check.sh`; do not load a `uidiff` / `ui-diff` skill.\n" + GUIDE
    )
    return bf.build_agent_prompt(arm).replace("- Stay strictly inside", extra + "- Stay strictly inside")


def run_key(cfg: str, task: str, arm: str, rep: int) -> str:
    return f"{cfg}__{task}__{arm}__{rep}"


def cmd_prepare(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    browser = str(Path(bf.find_browser(a.browser)).resolve())
    ubin = str(Path(shutil.which(a.bin) or a.bin).resolve())
    with cf.ThreadPoolExecutor(3) as ex:
        preps = list(ex.map(lambda t: bf.prepare_task(t, d / "fx", browser, t["scale"]), TASKS))
    detect = {}
    for t, p in zip(TASKS, preps):
        p["scale"] = t["scale"]
        broken = bf.grade_candidate(p["width"], p["height"], p["ref_rgb"], p["broken_rgb"], p["ground_truth"])
        for x in broken["defects"]:
            print(f"    {t['id']:28s} {x['id']:20s} px={x['changed_px']:6d} err={x['broken_err']:6.2f} {'ALREADY FIXED' if x['fixed'] else ''}")
        assert broken["fixed_count"] == 0, f"{t['id']}: a defect is too weak to grade"
        ud = bf.uidiff_coverage_on_broken(ubin, p, d / "ud" / t["id"])
        detect[t["id"]] = {k: ud[k] for k in ("detected_count", "total_defects", "missed_defects", "box_count", "ms")}
        print(f"  {t['id']}: uidiff finds {ud['detected_count']}/{ud['total_defects']} missed={ud['missed_defects']} boxes={ud['box_count']}")
    pickle.dump({"preps": preps, "browser": browser, "bin": ubin, "repeats": a.repeats, "detect": detect}, open(d / "prep.pkl", "wb"))
    for cfg in CONFIGS:
        for p in preps:
            for arm in ARMS:
                for rep in range(a.repeats):
                    ws = d / "ws" / run_key(cfg, p["id"], arm, rep)
                    if not ws.exists():
                        bf.setup_agent_workspace(ws, p["ref_png"], p["broken_html"], browser, ubin if arm == "uidiff" else None,
                                                 p["css_width"], p["css_height"], p["scale"])


def build_cmd(c: dict[str, str], ws: Path, prompt: str, max_turns: int, timeout: int) -> list[str]:
    if c["cli"] == "claude":
        return ["claude", "-p", "--safe-mode", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
                "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--permission-mode", "bypassPermissions",
                "--tools", "Read,Edit,Write,Bash", "--max-turns", str(max_turns), "--model", c["model"], "--effort", c["effort"],
                "--", prompt]
    if c["cli"] == "codex":
        return ["codex", "exec", "--json", "--ephemeral", "--sandbox", "danger-full-access", "--skip-git-repo-check",
                "--ignore-user-config", "--ignore-rules", "--web-search", "disabled", "--no-subagents", "--no-read-memories",
                "-m", c["model"], "--effort", c["effort"], "--", prompt]
    return ["agy", "--model", c["model"], "--dangerously-skip-permissions", "--disable-slash-commands", "--new-project",
            "--output-format", "stream-json", "--print-timeout", f"{timeout}s", "-p", prompt]


def usage_from_log(cli: str, log: Path) -> dict[str, Any]:
    u: dict[str, Any] = {"tool_calls": 0, "completed": False, "error": None}
    steps: set[Any] = set()
    for line in log.read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except Exception:
            continue
        if cli == "claude":
            if o.get("type") == "assistant":
                u["tool_calls"] += sum(b.get("type") == "tool_use" for b in o.get("message", {}).get("content", []))
            elif o.get("type") == "result":
                mu = o.get("modelUsage") or {}
                u.update(completed=o.get("subtype") == "success" and not o.get("is_error"), error=None if not o.get("is_error") else str(o.get("result"))[:300],
                         stop=o.get("subtype"), cost_usd=round(float(o.get("total_cost_usd") or 0), 4), models=sorted(mu),
                         input_tokens=sum(m.get("inputTokens", 0) + m.get("cacheReadInputTokens", 0) + m.get("cacheCreationInputTokens", 0) for m in mu.values()),
                         output_tokens=sum(m.get("outputTokens", 0) for m in mu.values()))
        elif cli == "codex":
            if o.get("type") == "item.completed" and o.get("item", {}).get("type") not in ("agent_message", "reasoning"):
                u["tool_calls"] += 1
            elif o.get("type") == "turn.completed":
                x = o.get("usage", {})
                u.update(completed=True, input_tokens=x.get("input_tokens", 0), output_tokens=x.get("output_tokens", 0))
            elif o.get("type") in ("turn.failed", "error"):
                u["error"] = json.dumps(o)[:300]
        else:
            s = o.get("step_update") or {}
            if s and s.get("step_type") not in ("agent_response", "user_input", None):
                steps.add(s.get("step_index"))
            if o.get("event") == "result":
                r = o["result"]
                x = r.get("usage") or {}
                u.update(completed=r.get("status") == "SUCCESS", error=None if r.get("status") == "SUCCESS" else json.dumps(r)[:300],
                         input_tokens=x.get("input_tokens", 0), output_tokens=x.get("output_tokens", 0))
    u["tool_calls"] += len(steps)
    return u


def cmd_run(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    c = CONFIGS[a.config]
    P = pickle.load(open(d / "prep.pkl", "rb"))
    (d / "logs").mkdir(exist_ok=True)
    jobs = [(p["id"], arm, rep) for rep in range(P["repeats"]) for p in P["preps"] for arm in ARMS
            if (not a.only or a.only in p["id"]) and not (d / "logs" / (run_key(a.config, p["id"], arm, rep) + ".meta.json")).exists()]

    def one(j: tuple[str, str, int]) -> None:
        key = run_key(a.config, *j)
        ws = d / "ws" / key
        log = d / "logs" / f"{key}.jsonl"
        cmd = build_cmd(c, ws, prompt_for(j[1]), a.max_turns, a.timeout)
        t0 = time.time()
        with open(log, "w") as fo, open(d / "logs" / f"{key}.err", "w") as fe:
            p = subprocess.Popen(cmd, cwd=ws, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                rc = p.wait(a.timeout + 15)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                rc = "timeout"
        m = {"rc": rc, "s": round(time.time() - t0, 1), **usage_from_log(c["cli"], log)}
        (d / "logs" / f"{key}.meta.json").write_text(json.dumps(m))
        print(f"{key} rc={rc} {m['s']}s completed={m['completed']} tools={m['tool_calls']} cost={m.get('cost_usd')} err={m['error']}", flush=True)

    with cf.ThreadPoolExecutor(max(1, min(a.workers, 3))) as ex:
        list(ex.map(one, jobs))


def cmd_prompts(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    P = pickle.load(open(d / "prep.pkl", "rb"))
    out = []
    for rep in range(P["repeats"]):
        for p in P["preps"]:
            for arm in ARMS:
                key = run_key(a.config, p["id"], arm, rep)
                ws = d / "ws" / key
                out.append({"key": key, "prompt": f"Work only in this directory: {ws}\nRun `cd {ws}` first; every relative path below is inside it, "
                            "and it is the \"current working directory\" the rules refer to.\n\n" + prompt_for(arm)})
    print(json.dumps(out, indent=1))


LEAK = re.compile(r"ref\.html|/fx/|single_[a-z_]+\.html|matrix_tasks|build_fix_eval|work/uidiff/evals")
TOOL = re.compile(r"(?<![\w./-])ui-?diff(?=\s+[^\s|`'\"]+\.png)|bin/ui-?diff\b|skills/ui-?diff")


def audit(text: str, d: Path, arm: str) -> list[str]:
    text = text.replace(str(d), "<D>").replace(str(d).replace("/", "\\/"), "<D>").replace("<D>/fx", "/fx")
    bad = [f"leak:{m}" for m in sorted(set(LEAK.findall(text)))]
    if arm == "raw":
        bad += [f"tool:{m}" for m in sorted(set(TOOL.findall(text)))]
    return bad


def cmd_grade(a: argparse.Namespace) -> None:
    d = Path(a.dir).resolve()
    P = pickle.load(open(d / "prep.pkl", "rb"))
    jobs = [(cfg, p, arm, rep) for cfg in CONFIGS for rep in range(P["repeats"]) for p in P["preps"] for arm in ARMS
            if (d / "logs" / (run_key(cfg, p["id"], arm, rep) + ".meta.json")).exists()]

    def one(j: tuple[str, dict[str, Any], str, int]) -> dict[str, Any]:
        cfg, p, arm, rep = j
        key = run_key(cfg, p["id"], arm, rep)
        meta = json.loads((d / "logs" / f"{key}.meta.json").read_text())
        log = d / "logs" / f"{key}.jsonl"
        html = d / "ws" / key / "app" / "index.html"
        png = d / "graded" / f"{key}.png"
        png.parent.mkdir(exist_ok=True)
        bf.render_html_to_png(P["browser"], html, png, d / "gprof" / key, p["css_width"], p["css_height"], p["scale"])
        w, h, rgb = bf.decode_rgb_png(png)
        g = bf.grade_candidate(w, h, p["ref_rgb"], rgb, p["ground_truth"])
        return {"config": cfg, "task": p["id"], "arm": arm, "rep": rep, "agent": meta, "grade": g, "exact": rgb == p["ref_rgb"],
                "audit": audit(log.read_text(errors="replace"), d, arm) if log.exists() else ["no transcript"]}

    with cf.ThreadPoolExecutor(4) as ex:
        runs = list(ex.map(one, jobs))
    summary: dict[str, Any] = {}
    for cfg in CONFIGS:
        for arm in ARMS:
            r = [x for x in runs if x["config"] == cfg and x["arm"] == arm]
            if not r:
                continue
            summary.setdefault(cfg, {"label": CONFIGS[cfg]["label"]})[arm] = {
                "runs": len(r), "completed": sum(bool(x["agent"].get("completed")) for x in r),
                "fixed": sum(x["grade"]["fixed_count"] for x in r), "total": sum(x["grade"]["total_defects"] for x in r),
                "fixed_std": sum(x["grade"]["fixed_count"] for x in r if x["task"][:2] < "04"),
                "fixed_hard": sum(x["grade"]["fixed_count"] for x in r if x["task"][:2] >= "04"),
                "clean": sum(x["grade"]["collateral_ok"] for x in r), "exact": sum(x["exact"] for x in r),
                "s": round(sum(x["agent"]["s"] for x in r), 1), "cost_usd": round(sum(x["agent"].get("cost_usd") or 0 for x in r), 4),
                "input_tokens": sum(x["agent"].get("input_tokens") or 0 for x in r), "output_tokens": sum(x["agent"].get("output_tokens") or 0 for x in r),
                "tool_calls": sum(x["agent"].get("tool_calls") or 0 for x in r), "flagged": [x["task"] + ":" + ",".join(x["audit"]) for x in r if x["audit"]],
            }
            print(cfg, arm, json.dumps(summary[cfg][arm]))
    ver = subprocess.run([P["bin"], "--version"], capture_output=True, text=True)
    res = {"uidiff": (ver.stdout or ver.stderr).splitlines()[0], "repeats": P["repeats"], "detect": P["detect"], "summary": summary, "runs": runs}
    (d / "results.json").write_text(json.dumps(res, indent=1))
    if a.write_results:
        (ROOT / "evals/matrix_results.json").write_text(json.dumps(res, indent=1) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["prepare", "run", "prompts", "grade"])
    ap.add_argument("--dir", required=True, help="Working folder kept between steps")
    ap.add_argument("--config", choices=list(CONFIGS))
    ap.add_argument("--bin", default="uidiff")
    ap.add_argument("--browser")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--workers", type=int, default=2, help="Concurrent agents (capped at 3)")
    ap.add_argument("--max-turns", type=int, default=60)
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--only", help="Only tasks whose id contains this")
    ap.add_argument("--write-results", action="store_true")
    a = ap.parse_args()
    if a.step in ("run", "prompts") and not a.config:
        ap.error("--config is required")
    {"prepare": cmd_prepare, "run": cmd_run, "prompts": cmd_prompts, "grade": cmd_grade}[a.step](a)


if __name__ == "__main__":
    main()
