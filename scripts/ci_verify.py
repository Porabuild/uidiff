#!/usr/bin/env python3
"""Cross-platform CI gate: check, lint (0/0/0), guard tests, release build, CLI + MCP + npm smoke."""

import argparse
import json
import os
import subprocess as sp
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, env=None, input_text=None):
    print("+", " ".join(map(str, cmd)), flush=True)
    res = sp.run(cmd, cwd=ROOT, env=env, input=input_text, capture_output=True, text=True)
    if res.returncode != 0:
        if res.stdout:
            print(res.stdout, flush=True)
        if res.stderr:
            print(res.stderr, file=sys.stderr, flush=True)
        raise sp.CalledProcessError(res.returncode, cmd, res.stdout, res.stderr)
    return res


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin-name", required=True, help="Output binary filename inside dist/")
    args = parser.parse_args()

    run(["blood", "--version"])
    run(["blood", "pkg", "fetch"])
    run(["blood", "load", "."])
    run(["blood", "check"])
    lint = json.loads(run(["blood", "--json", "lint"]).stdout)
    if lint["count"] != 0:
        raise RuntimeError(f"blood lint reported {lint['count']} findings: {lint}")
    test_res = run(["blood", "test", "--guard"])
    print(test_res.stdout.strip())
    run([sys.executable, str(ROOT / "scripts/pack_npm.py"), "--check"])

    out_bin = (ROOT / "dist" / args.bin_name).resolve()
    out_bin.parent.mkdir(parents=True, exist_ok=True)
    run(["blood", "build", "uidiff.main", "--release", "-o", str(out_bin)])

    # Smoke-test both the native binary directly AND the cross-platform Node ESM npm shim
    env = dict(os.environ)
    env["UIDIFF_BIN"] = str(out_bin)
    h1 = run([str(out_bin), "--help"])
    assert "uidiff" in h1.stdout, h1.stdout
    h2 = run(["node", str(ROOT / "npm/uidiff/bin/uidiff.mjs"), "--help"], env=env)
    assert "uidiff" in h2.stdout, h2.stdout

    mcp_in = (
        '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
        '{"jsonrpc":"2.0","id":"req-2","method":"tools/list","params":{}}\n'
        '{"jsonrpc":"2.0","id":null,"method":"ping","params":{}}\n'
    )
    mcp_res = run(["node", str(ROOT / "npm/uidiff/bin/uidiff.mjs"), "mcp"], env=env, input_text=mcp_in)
    lines = [l for l in mcp_res.stdout.splitlines() if l.strip()]
    assert len(lines) == 3, f"Expected 3 MCP lines, got {lines}"
    m0, m1, m2 = json.loads(lines[0]), json.loads(lines[1]), json.loads(lines[2])
    assert m0["id"] == 1 and m0["result"]["protocolVersion"] == "2025-03-26", lines[0]
    assert m1["id"] == "req-2" and "uidiff_compare" in lines[1] and "uidiff_inspect" in lines[1], lines[1]
    assert m2["id"] is None and m2["result"] == {}, lines[2]
    ev_res = run([sys.executable, str(ROOT / "evals/run_evals.py"), "--bin", str(out_bin)])
    ev_first = ev_res.stdout.splitlines()[0].strip() if ev_res.stdout.strip() else "evals"
    print(ev_res.stdout.strip())
    print(f"Verified {out_bin.name} (CLI + npm shim + MCP stdio + {ev_first})")


if __name__ == "__main__":
    main()
