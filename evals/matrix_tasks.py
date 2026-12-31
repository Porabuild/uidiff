"""Two harder retina (1440x900 @2x) build-and-fix screens for matrix_eval.py.

Defects were chosen by UI category before measuring what uidiff detects, and none
were dropped or changed because uidiff missed them. Categories follow the uidiff
v1.1.0 work: inset focus rings, circular rims, neighbouring controls, swatches,
contrast, plus 1-2px geometry, weight, tracking, radius and shadow drift.
"""

from __future__ import annotations

_NAV = "".join(
    f'<div class="nav{" on" if i == 1 else ""}"><i></i><span>{t}</span></div>'
    for i, t in enumerate(["Threads", "Pull requests", "Branches", "Terminal", "Automations", "Devices", "Settings"])
)
_FILES = "".join(
    f'<div class="file"><i></i><span>{n}</span><b>+{a}</b><u>-{d}</u></div>'
    for n, a, d in [("session_store.ts", 42, 8), ("session_store.test.ts", 96, 0), ("retry_policy.ts", 17, 21),
                    ("useThreadList.tsx", 9, 4), ("protocol.md", 12, 3), ("index.ts", 2, 1)]
)
_CODE = [
    (" ", "export async function openSession(id: string) {"),
    (" ", "  const cached = store.get(id);"),
    ("-", "  if (cached) return cached;"),
    ("+", "  if (cached && !cached.expired) {"),
    ("+", "    return cached;"),
    ("+", "  }"),
    (" ", "  const next = await fetchSession(id);"),
    ("-", "  store.set(id, next);"),
    ("+", "  store.set(id, next, { ttl: policy.ttl });"),
    (" ", "  return next;"),
    (" ", "}"),
]
_DIFF = "".join(
    f'<div class="ln {"add" if s == "+" else "del" if s == "-" else ""}"><em>{118 + i}</em><s>{s}</s><code>{c}</code></div>'
    for i, (s, c) in enumerate(_CODE)
)
_CHECKS = "".join(
    f'<div class="chk c{i}"><svg width="16" height="16" viewBox="0 0 16 16"><circle cx="8" cy="8" r="7" fill="#238636"/>'
    f'<path d="M5 8.2l2 2 4-4.2" stroke="#fff" stroke-width="1.6" fill="none"/></svg><span>{n}</span><b>{t}</b></div>'
    for i, (n, t) in enumerate([("lint", "41s"), ("unit (macos)", "3m 12s"), ("unit (linux)", "2m 48s"), ("visual kit", "9m 05s")])
)

TASK_04_REF = """<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><style>
  :root {
    --sep: #2a303a;
    --title-weight: 600;
    --line: #222832;
    --state-radius: 999px;
    --rim: #2f81f7;
    --add-bg: #12261e;
    --del-bg: #2a1719;
    --gutter-fg: #6e7681;
    --check-dy: 0px;
    --count-vis: visible;
    --btn-radius: 8px;
    --ring: inset 0 0 0 2px #4c8dff;
    --merge-bg: #238636;
    --panel: #10151d;
    --nav-on: #1c2430;
    --open-bg: #1f6f3a;
    --meta-fg: #8b95a3;
    --file-h: 34px;
    --badge-bg: #2d3643;
    --ta-pad: 12px 14px;
  }
  * { box-sizing: border-box; margin: 0; }
  body { width: 1440px; height: 900px; overflow: hidden; background: #0d1117; color: #e6edf3; font: 13px/20px -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; display: flex; }
  .side { width: 220px; background: var(--panel); border-right: 1px solid var(--line); padding: 16px 10px; }
  .nav { height: 34px; display: flex; align-items: center; gap: 10px; padding: 0 10px; border-radius: 7px; color: #9aa4b2; }
  .nav i { width: 14px; height: 14px; border: 1.5px solid currentColor; border-radius: 4px; }
  .nav.on { background: var(--nav-on); color: #e6edf3; }
  .main { flex: 1; padding: 22px 26px; }
  .head { display: flex; align-items: center; height: 40px; gap: 12px; }
  .state { width: 66px; height: 24px; line-height: 24px; text-align: center; background: var(--open-bg); color: #fff; font-size: 12px; border-radius: var(--state-radius); }
  .title { width: 520px; font-size: 20px; line-height: 28px; font-weight: var(--title-weight); white-space: nowrap; }
  .avs { margin-left: auto; display: flex; gap: 8px; }
  .av { width: 30px; height: 30px; border-radius: 50%; background: #39424f; border: 2px solid #39424f; text-align: center; font-size: 11px; line-height: 26px; }
  .av.me { border-color: var(--rim); }
  .meta { color: var(--meta-fg); height: 32px; }
  .cols { display: flex; gap: 20px; }
  .files { width: 270px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; height: 330px; }
  .files h3, .checks h3 { font-size: 12px; color: #9aa4b2; height: 30px; line-height: 28px; font-weight: 600; }
  .n { visibility: var(--count-vis); display: inline-block; margin-left: 6px; min-width: 18px; height: 16px; line-height: 16px; border-radius: 8px; background: var(--badge-bg); color: #d5dce5; text-align: center; font-size: 11px; }
  .file { height: var(--file-h); display: flex; align-items: center; gap: 8px; font-size: 12px; }
  .file i { width: 12px; height: 14px; border: 1px solid #6e7681; border-radius: 2px; }
  .file span { flex: 1; } .file b { color: #3fb950; font-weight: 500; } .file u { color: #f85149; text-decoration: none; }
  .diff { width: 580px; height: 330px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  .dh { height: 36px; line-height: 35px; padding: 0 14px; border-bottom: 1px solid var(--sep); font-size: 12px; }
  .ln { height: 25px; line-height: 25px; display: flex; font: 12px/25px Menlo, monospace; }
  .ln em { width: 48px; text-align: right; padding-right: 12px; font-style: normal; color: var(--gutter-fg); }
  .ln s { width: 18px; text-decoration: none; color: #9aa4b2; } .ln code { font: inherit; white-space: pre; }
  .add { background: var(--add-bg); } .del { background: var(--del-bg); }
  .checks { flex: 1; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; height: 330px; }
  .chk { height: 38px; display: flex; align-items: center; gap: 10px; } .chk span { flex: 1; } .chk b { color: var(--meta-fg); font-weight: 400; font-size: 12px; }
  .c2 svg { position: relative; top: var(--check-dy); }
  .reply { margin-top: 20px; width: 870px; height: 190px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 16px; }
  .ta { height: 96px; border-radius: 8px; background: #0d1117; box-shadow: var(--ring); padding: var(--ta-pad); color: #c5ced9; }
  .btns { display: flex; gap: 10px; justify-content: flex-end; margin-top: 16px; }
  .btn { height: 34px; line-height: 34px; padding: 0 16px; border-radius: var(--btn-radius); background: #212834; font-weight: 500; }
  .btn.go { background: var(--merge-bg); color: #fff; }
</style></head><body>
<div class="side">__NAV__</div>
<div class="main">
  <div class="head"><div class="state">Open</div><div class="title">Expire cached sessions after policy TTL</div>
    <div class="avs"><div class="av">AK</div><div class="av me">JD</div><div class="av">MR</div></div></div>
  <div class="meta">#482 opened 3 hours ago, 6 files changed</div>
  <div class="cols">
    <div class="files"><h3>Files<span class="n">6</span></h3>__FILES__</div>
    <div class="diff"><div class="dh">src/session_store.ts</div>__DIFF__</div>
    <div class="checks"><h3>Checks</h3>__CHECKS__</div>
  </div>
  <div class="reply"><div class="ta">Looks good. One question about how the TTL is read on resume.</div>
    <div class="btns"><div class="btn">Comment</div><div class="btn">Request changes</div><div class="btn go">Approve</div></div></div>
</div></body></html>
""".replace("__NAV__", _NAV).replace("__FILES__", _FILES).replace("__DIFF__", _DIFF).replace("__CHECKS__", _CHECKS)

TASK_04_DEFECTS = [
    ("diff_header_seam", "missing_border", "--sep: #2a303a;", "--sep: transparent;"),
    ("title_weight", "weight", "--title-weight: 600;", "--title-weight: 500;"),
    ("state_radius", "radius", "--state-radius: 999px;", "--state-radius: 8px;"),
    ("avatar_rim", "circular_rim", "--rim: #2f81f7;", "--rim: #4a78b8;"),
    ("added_line_bg", "color", "--add-bg: #12261e;", "--add-bg: #15301f;"),
    ("gutter_contrast", "contrast", "--gutter-fg: #6e7681;", "--gutter-fg: #59606b;"),
    ("check_icon_shift", "shift", "--check-dy: 0px;", "--check-dy: 1px;"),
    ("files_count", "missing", "--count-vis: visible;", "--count-vis: hidden;"),
    ("focus_ring", "focus_ring", "--ring: inset 0 0 0 2px #4c8dff;", "--ring: inset 0 0 0 1px #4c8dff;"),
    ("approve_color", "color", "--merge-bg: #238636;", "--merge-bg: #2a7f42;"),
]

_SW = "".join(
    f'<div class="sw s{i}" style="background:{c}"></div>'
    for i, c in enumerate(["#ef4444", "#f97316", "#eab308", "#22c55e", "#0ea5e9", "var(--violet)", "#ec4899", "#64748b"])
)
_KEYS = "".join(
    f'<div class="row"><span>{n}</span><div class="kb k{i}">{k}</div></div>'
    for i, (n, k) in enumerate([("New thread", "\u2318 N"), ("Search", "\u2318 K"), ("Toggle sidebar", "\u2318 B"), ("Open terminal", "\u2318 J")])
)

TASK_05_REF = """<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><style>
  :root {
    --violet: #7c3aed;
    --ring-gap: 3px;
    --track: #dfe4eb;
    --thumb-x: 62%;
    --card-radius: 12px;
    --card-shadow: 0 2px 8px rgba(15, 23, 42, 0.14);
    --sw-gap: 18px;
    --label-tracking: 0em;
    --key-edge: 2px;
    --knob: 16px;
    --key-bg: #f6f7f9;
    --icon-stroke: 2;
    --help-size: 13px;
    --accent: #2563eb;
    --seg-radius: 9px;
    --sw-size: 34px;
    --side-bg: #eef0f4;
    --seg-bg: #eceff4;
    --card-line: #e3e7ed;
    --row-fg: #3b4656;
  }
  * { box-sizing: border-box; margin: 0; }
  body { width: 1440px; height: 900px; overflow: hidden; background: #f6f7f9; color: #17202e; font: 14px/20px -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; display: flex; }
  .side { width: 240px; background: var(--side-bg); border-right: 1px solid #dde1e8; padding: 20px 12px; }
  .side div { height: 34px; line-height: 34px; padding: 0 12px; border-radius: 8px; color: #56606f; }
  .side .on { background: #fff; color: #17202e; }
  .main { flex: 1; padding: 28px 40px; }
  h1 { font-size: 22px; line-height: 30px; height: 36px; }
  .help { height: 34px; color: #64707f; font-size: var(--help-size); }
  .grid { display: grid; grid-template-columns: 540px 540px; gap: 24px; }
  .card { height: 200px; background: #fff; border: 1px solid var(--card-line); border-radius: 12px; padding: 18px 20px; }
  .card.hero { border-radius: var(--card-radius); }
  .card.lift { box-shadow: var(--card-shadow); }
  h2 { font-size: 15px; height: 34px; line-height: 22px; font-weight: 600; }
  .h2t { letter-spacing: var(--label-tracking); }
  .sws { display: flex; gap: var(--sw-gap); padding: 10px 6px; }
  .sw { width: var(--sw-size); height: var(--sw-size); border-radius: 50%; }
  .s2 { box-shadow: 0 0 0 var(--ring-gap) #fff, 0 0 0 calc(var(--ring-gap) + 2px) #17202e; }
  .track { position: relative; height: 6px; border-radius: 3px; background: var(--track); margin: 26px 6px; }
  .fill { position: absolute; left: 0; top: 0; height: 6px; width: 60%; border-radius: 3px; background: var(--accent); }
  .th { position: absolute; left: var(--thumb-x); top: -7px; width: 20px; height: 20px; margin-left: -10px; border-radius: 50%; background: #fff; border: 2px solid var(--accent); }
  .row { height: 32px; display: flex; align-items: center; justify-content: space-between; color: var(--row-fg); }
  .kb { width: 52px; height: 24px; line-height: 20px; text-align: center; font-size: 12px; background: var(--key-bg); border: 1px solid #cfd5de; border-bottom-width: 2px; border-radius: 6px; }
  .k1 { border-bottom-width: var(--key-edge); }
  .tg { width: 38px; height: 22px; border-radius: 11px; background: var(--accent); position: relative; }
  .tg i { position: absolute; right: 3px; top: calc(11px - var(--knob) / 2); width: var(--knob); height: var(--knob); border-radius: 50%; background: #fff; }
  .tg.a i { width: 16px; height: 16px; top: 3px; }
  .seg { display: flex; width: 300px; height: 34px; background: var(--seg-bg); border-radius: var(--seg-radius); padding: 3px; margin-top: 10px; }
  .seg div { flex: 1; text-align: center; line-height: 28px; border-radius: 7px; } .seg .on { background: #fff; }
  .ic { display: flex; gap: 26px; margin-top: 26px; } .ic svg { fill: none; stroke: #3b4656; stroke-width: 2; } .ic .v { stroke-width: var(--icon-stroke); }
</style></head><body>
<div class="side"><div>General</div><div class="on">Appearance</div><div>Shortcuts</div><div>Agents</div><div>Usage</div></div>
<div class="main"><h1>Appearance</h1><div class="help">Choose how the app looks. Changes apply to every window right away.</div>
 <div class="grid">
  <div class="card"><h2>Accent color</h2><div class="sws">__SW__</div></div>
  <div class="card hero"><h2>Interface density</h2><div class="track"><div class="fill"></div><div class="th"></div></div><div class="row"><span>Compact</span><span>Roomy</span></div></div>
  <div class="card lift"><h2><span class="h2t">Window transparency</span></h2><div class="row"><span>Blur the sidebar</span><div class="tg a"><i></i></div></div><div class="row"><span>Blur popovers</span><div class="tg"><i></i></div></div><div class="row"><span>Reduce motion</span><div class="tg a"><i></i></div></div></div>
  <div class="card"><h2>Keyboard</h2>__KEYS__</div>
  <div class="card"><h2>Theme</h2><div class="seg"><div class="on">Light</div><div>Dark</div><div>System</div></div></div>
  <div class="card"><h2>Icon style</h2><div class="ic">
    <svg width="28" height="28" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3"/></svg>
    <svg class="v" width="28" height="28" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/></svg>
    <svg width="28" height="28" viewBox="0 0 24 24"><path d="M4 12h16M12 4v16"/></svg></div></div>
 </div></div></body></html>
""".replace("__SW__", _SW).replace("__KEYS__", _KEYS)

TASK_05_DEFECTS = [
    ("violet_swatch", "color", "--violet: #7c3aed;", "--violet: #8a48ea;"),
    ("swatch_ring_gap", "spacing", "--ring-gap: 3px;", "--ring-gap: 2px;"),
    ("slider_thumb", "shift", "--thumb-x: 62%;", "--thumb-x: 61.4%;"),
    ("card_radius", "radius", "--card-radius: 12px;", "--card-radius: 8px;"),
    ("card_shadow", "shadow", "--card-shadow: 0 2px 8px rgba(15, 23, 42, 0.14);", "--card-shadow: none;"),
    ("label_tracking", "spacing", "--label-tracking: 0em;", "--label-tracking: 0.01em;"),
    ("key_edge", "border", "--key-edge: 2px;", "--key-edge: 1px;"),
    ("switch_knob", "scale", "--knob: 16px;", "--knob: 14px;"),
    ("icon_stroke", "weight", "--icon-stroke: 2;", "--icon-stroke: 1.6;"),
    ("help_size", "scale", "--help-size: 13px;", "--help-size: 12.75px;"),
]

HARD_TASKS = [
    {"id": "04_pr_review_dark_2x", "width": 1440, "height": 900, "scale": 2, "ref_html": TASK_04_REF, "defects": TASK_04_DEFECTS},
    {"id": "05_appearance_light_2x", "width": 1440, "height": 900, "scale": 2, "ref_html": TASK_05_REF, "defects": TASK_05_DEFECTS},
]
