#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dash.py — AI 工作看板：一眼看清「正在跑的 / 24 小时内要跑的 / 更远的 / 后台任务 / 待办」。

用法：
    py -X utf8 D:/PI/scripts/dash.py            # 终端看
    py -X utf8 D:/PI/scripts/dash.py --html     # 同时写 D:\\PI\\output\\dashboard.html（自动刷新）
    py -X utf8 D:/PI/scripts/dash.py --json     # 机器可读

数据源（都是本机现成的，无需额外服务）：
  1. D:\\PI\\tmp\\jobs\\*        bg.py 后台任务（pid.txt / exit.txt）
  2. schtasks                   Windows 计划任务（下次运行时间）
  3. node.exe / pi 进程         正在跑的 agent
  4. D:\\PI\\output\\*.md        里没勾掉的「- [ ]」待办
"""
from __future__ import annotations

import html as _html
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_config as _cfg  # noqa: E402

OUT = _cfg.DATA
HTML = _cfg.HTML
JOBS = _cfg.TMP / "jobs"

# 任务字段会进 HTML，一律先转义，防止标题/进展里带 <script> 被执行
def esc(v) -> str:
    return _html.escape(str(v if v is not None else ""), quote=True)

SKIP_TASK = re.compile(r"\\(Microsoft|SoftLanding|Mozilla|Adobe|Nahimic|AMD|OneDrive|Google|NVIDIA|Intel|Optimize|Wps|Update|Backup)",
                       re.I)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, timeout=15).stdout
        return str(pid) in out.decode("gbk", "replace")
    except Exception:
        return False


def bg_jobs() -> list[dict]:
    rows = []
    if not JOBS.exists():
        return rows
    for d in sorted(JOBS.iterdir()):
        if not d.is_dir():
            continue
        exit_f, pid_f = d / "exit.txt", d / "pid.txt"
        pid = int(pid_f.read_text().strip() or 0) if pid_f.exists() else 0
        mtime = datetime.fromtimestamp(d.stat().st_mtime)
        if exit_f.exists():
            code = exit_f.read_text(errors="replace").strip()
            state = "done" if code in ("0", "") else f"failed({code})"
        elif pid and pid_alive(pid):
            state = "running"
        else:
            state = "stale"
        cmd = (d / "cmd.txt").read_text(encoding="utf-8", errors="replace").strip() if (d / "cmd.txt").exists() else ""
        rows.append({"name": d.name, "state": state, "pid": pid, "cmd": cmd[:160],
                     "since": mtime.strftime("%m-%d %H:%M"), "age_h": round((datetime.now() - mtime).total_seconds() / 3600, 1)})
    return rows


def scheduled() -> list[dict]:
    try:
        raw = subprocess.run(["schtasks", "/query", "/fo", "csv", "/v"], capture_output=True, timeout=40).stdout
    except Exception:
        return []
    text = raw.decode("gbk", "replace")
    rows = []
    for line in text.splitlines():
        if not line.startswith('"'):
            continue
        f = [x.strip('"') for x in re.split(r'","', line.strip().strip('"'))]
        if len(f) < 9:
            continue
        name, nxt, status, last, result, torun = f[1], f[2], f[3], f[5], f[6], f[8]
        if SKIP_TASK.search(name):
            continue
        if status in ("已禁用", "Disabled"):
            continue
        when = None
        for fmt in ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%m/%d/%Y %I:%M:%S %p"):
            try:
                when = datetime.strptime(nxt, fmt)
                break
            except Exception:
                continue
        rows.append({"name": name.lstrip("\\"), "next": when, "next_raw": nxt, "status": status,
                     "last": last, "result": result, "run": torun[:150]})
    rows.sort(key=lambda r: (r["next"] or datetime(2099, 1, 1)))
    return rows


def agents() -> list[dict]:
    ps = ("Get-CimInstance Win32_Process -Filter \"name='node.exe'\" | "
          "Select-Object ProcessId,CreationDate,CommandLine | ConvertTo-Json -Compress")
    try:
        raw = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, timeout=40).stdout
        txt = raw.decode("utf-8", "replace").strip() or raw.decode("gbk", "replace").strip()
        data = json.loads(txt) if txt else []
        if isinstance(data, dict):
            data = [data]
    except Exception:
        return []
    out = []
    for p in data:
        cl = (p.get("CommandLine") or "")
        kind = "pi" if "pi-coding-agent" in cl else ("mcp" if "mcp" in cl.lower() else "node")
        cd = str(p.get("CreationDate") or "")
        since = ""
        m = re.search(r"/Date\((\d+)\)/", cd) or re.search(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", cd)
        if m and m.re.groups == 1 and m.group(1).isdigit() and len(m.group(1)) >= 12:
            since = datetime.fromtimestamp(int(m.group(1)) / 1000).strftime("%m-%d %H:%M")
        elif m:
            since = "%s-%s %s:%s" % (m.group(2), m.group(3), m.group(4), m.group(5))
        out.append({"pid": p.get("ProcessId"), "kind": kind, "since": since, "cmd": cl[:110]})
    return out


def todos() -> list[dict]:
    rows = []
    if not OUT.exists():
        return rows
    for p in sorted(OUT.glob("*.md"), key=lambda x: -x.stat().st_mtime)[:12]:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith("- [ ]"):
                rows.append({"file": p.name, "text": s[5:].strip()[:120]})
            elif "待提交" in s and len(s) < 140:
                rows.append({"file": p.name, "text": s[:120]})
    return rows[:30]


def collect() -> dict:
    now = datetime.now()
    jobs, tasks, procs, todo = bg_jobs(), scheduled(), agents(), todos()
    soon = [t for t in tasks if t["next"] and now <= t["next"] <= now + timedelta(hours=24)]
    later = [t for t in tasks if t["next"] and t["next"] > now + timedelta(hours=24)]
    return {"now": now.strftime("%Y-%m-%d %H:%M"), "running": [j for j in jobs if j["state"] == "running"],
            "failed": [j for j in jobs if j["state"].startswith("failed") and j.get("age_h", 99) <= 48][:8],
            "bg": jobs, "soon": soon, "later": later, "procs": procs, "todos": todo}


def render_text(d: dict) -> str:
    L = [f"AI 工作看板  {d['now']}", ""]
    L.append(f"正在跑（后台 ${len(d['running'])} 个 / agent 进程 {len(d['procs'])} 个）")
    for j in d["running"]:
        L.append(f"  ▶ {j['name']:<16} pid {j['pid']:<7} 起于 {j['since']}  {j['cmd'][:70]}")
    for p in d["procs"]:
        L.append(f"  ● {p['kind']:<5} pid {p['pid']:<7} 起于 {p['since']}")
    if d["failed"]:
        L.append("")
        L.append("失败待看")
        for j in d["failed"]:
            L.append(f"  ✗ {j['name']:<16} {j['state']}  {j['cmd'][:60]}")
    L.append("")
    L.append("24 小时内会自动跑")
    for t in d["soon"]:
        L.append(f"  ⏰ {t['next']:%m-%d %H:%M}  {t['name']}")
    if not d["soon"]:
        L.append("  （无）")
    L.append("")
    L.append("更远")
    for t in d["later"][:10]:
        L.append(f"  · {t['next']:%m-%d %H:%M}  {t['name']}")
    if not d["later"]:
        L.append("  （无）")
    if d["todos"]:
        L.append("")
        L.append(f"待办（从 output/*.md 扫到 {len(d['todos'])} 条）")
        for t in d["todos"][:12]:
            L.append(f"  □ [{t['file']}] {t['text']}")
    return "\n".join(L)


def render_html(d: dict) -> str:
    def card(title, rows, cls=""):
        body = "".join(rows) or '<div class="empty">没有</div>'
        return f'<section class="{cls}"><h2>{title}</h2>{body}</section>'

    def row(main, sub="", tag=""):
        return (f'<div class="row">{f"<span class=tag>{tag}</span>" if tag else ""}'
                f'<span class="main">{main}</span><span class="sub">{sub}</span></div>')

    run = [row(j["cmd"] or j["name"], f'pid {j["pid"]} · 起于 {j["since"]}', j["name"]) for j in d["running"]]
    run += [row(p["cmd"] or p["kind"], f'pid {p["pid"]} · 起于 {p["since"]}', p["kind"]) for p in d["procs"]]
    soon = [row(t["name"], f'{t["next"]:%m-%d %H:%M}', "定时") for t in d["soon"]]
    later = [row(t["name"], f'{t["next"]:%m-%d %H:%M}', "定时") for t in d["later"][:12]]
    failed = [row(j["cmd"] or j["name"], j["state"], "失败") for j in d["failed"]]
    todo = [row(t["text"], t["file"], "待办") for t in d["todos"][:14]]
    return f"""<!doctype html><html lang="zh-CN" translate="yes"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="20"><title>AI 工作看板</title>
<style>
:root{{color-scheme:dark}}
body{{background:#0f1216;color:#e6edf3;font:14px/1.5 -apple-system,"Segoe UI",system-ui,sans-serif;margin:0;padding:24px}}
h1{{font-size:18px;margin:0 0 4px}} .ts{{color:#7d8590;font-size:12px;margin-bottom:18px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}}
section{{background:#161b22;border:1px solid #21262d;border-radius:10px;padding:14px}}
section h2{{font-size:13px;margin:0 0 10px;color:#9aa4b2;font-weight:600;letter-spacing:.4px}}
.row{{display:flex;gap:8px;align-items:baseline;padding:6px 0;border-top:1px solid #21262d}}
.row:first-of-type{{border-top:none}} .main{{flex:1;word-break:break-word}}
.sub{{color:#7d8590;font-size:12px;white-space:nowrap}}
.tag{{font-size:11px;background:#21262d;color:#9aa4b2;border-radius:4px;padding:1px 6px;white-space:nowrap}}
.empty{{color:#5c6672;font-size:12px}} .warn h2{{color:#f0883e}}

.newbtn{{display:flex;align-items:center;gap:10px;background:#fff;border:1px dashed #8b949e;border-radius:10px;
  padding:14px 18px;margin:0 0 18px;cursor:pointer;font-size:15px;color:#1f2328}}
.newbtn:hover{{border-color:#0969da;background:#f6faff}}
.newbtn .plus{{width:26px;height:26px;border-radius:50%;background:#0969da;color:#fff;display:flex;
  align-items:center;justify-content:center;font-size:18px;line-height:1}}
.newbtn small{{color:#8b949e;font-size:12px;margin-left:auto}}
dialog{{border:1px solid #d1d9e0;border-radius:12px;padding:0;width:min(460px,92vw)}}
dialog::backdrop{{background:rgba(31,35,40,.35)}}
.dlg{{padding:20px 22px}}
.dlg h3{{margin:0 0 14px;font-size:17px}}
.dlg label{{display:block;font-size:13px;color:#59636e;margin:12px 0 4px}}
.dlg input,.dlg select,.dlg textarea{{width:100%;box-sizing:border-box;font:14px inherit;padding:7px 10px;
  border:1px solid #d1d9e0;border-radius:6px;background:#fff}}
.dlg textarea{{resize:vertical}}
.dlgops{{display:flex;gap:10px;justify-content:flex-end;margin-top:18px}}
.dlgops button{{margin:0}}
.dlgops .primary{{background:#1f883d;color:#fff;border-color:#1a7f37}}
.dlgops .primary:hover{{background:#1a7f37}}
.alist{{max-height:50vh;overflow-y:auto;margin:6px 0 4px;border:1px solid #eef1f4;border-radius:8px;padding:6px}}
.ghead{{font-size:12px;color:#8b949e;margin:8px 0 4px;padding-left:4px}}
.arow2{{display:block;padding:6px 8px;border-radius:6px;font-size:14px;cursor:pointer;line-height:1.5}}
.arow2:hover{{background:#f6f8fa}}
.arow2:has(input:checked){{background:#eef6ff;font-weight:600}}
.arow2 input{{width:auto;margin:0 8px 0 0;vertical-align:middle}}
.arow2.off{{color:#8b949e;cursor:not-allowed}}
.arow2 em{{color:#8b949e;font-style:normal;font-size:11px;margin-left:6px}}
.scanhint{{margin:-6px 0 10px;font-size:12px;color:#8b949e}}
.alist{{max-height:56vh;overflow-y:auto}}
</style></head><body>
<h1>AI 工作看板</h1><div class="ts">更新于 {d['now']} · 每 20 秒自动刷新</div>
<div class="grid">
{card('正在跑', run)}
{card('24 小时内会自动跑', soon)}
{card('失败待看', failed, 'warn')}
{card('更远', later)}
{card('待办', todo)}
</div></body></html>"""


# ---------------- 工作任务看板（人类视角） ----------------
TASKS = OUT / "tasks.json"
ORDER = ["新建", "每天更新中", "定时执行中", "进行中", "等待外部", "卡住", "无法完成", "未开始", "已完成"]
COLOR = {"新建": "#0969da", "每天更新中": "#2ea043", "定时执行中": "#1f6feb", "进行中": "#d29922",
         "等待外部": "#8b949e", "卡住": "#f85149", "无法完成": "#6e7681",
         "未开始": "#484f58", "已完成": "#3fb950"}


def load_tasks() -> dict:
    if not TASKS.exists():
        return {"updated": "", "tasks": []}
    return json.loads(TASKS.read_text(encoding="utf-8"))


# 能接活的主流 agent：CLI 型能直接进对话，GUI 型只能打开应用
CLI_AGENTS = {
    "pi":       {"cmd": "pi",       "prompt": 'pi "{p}"'},
    "claude":   {"cmd": "claude",   "prompt": 'claude "{p}"'},
    "codex":    {"cmd": "codex",    "prompt": 'codex "{p}"'},
    "gemini":   {"cmd": "gemini",   "prompt": 'gemini -i "{p}"'},
    "qwen":     {"cmd": "qwen",     "prompt": 'qwen -i "{p}"'},
    "opencode": {"cmd": "opencode", "prompt": 'opencode --prompt "{p}"'},
    # DeepSeek Harness：路径不存在时这行会被忽略（agent_available 返回 False）
    "dsh":      {"cmd": "", "check": _cfg.DSH_BIN,
                 "bin": _cfg.DSH_BIN,
                 "bare": 'node "{bin}" web', "prompt": 'node "{bin}" headless "{p}"'},
    "aider":    {"cmd": "aider",    "prompt": 'aider --message "{p}"'},
    # amp: 装上但被 Windows 应用程序控制策略拦住（ERR_DLOPEN_FAILED），暂不可用
    # "amp":    {"cmd": "amp",      "prompt": 'amp "{p}"'},
}

APP_AGENTS = {
    k: {"label": v.get("label") or k, "exe": v.get("exe") or ""}
    for k, v in (_cfg.APPS or {}).items() if v.get("exe")
}


def _probe(spec: dict) -> bool:
    import shutil as _sh
    if spec.get("check"):
        return Path(spec["check"]).exists()
    if spec.get("cmd"):
        return bool(_sh.which(spec["cmd"]))
    return False


AGENTS_JSON = _cfg.AGENTS_JSON


def load_agents() -> dict:
    if not AGENTS_JSON.exists():
        return {"updated": "", "agents": []}
    try:
        d = json.loads(AGENTS_JSON.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {"updated": "", "agents": []}
    except Exception:
        return {"updated": "", "agents": []}

_cat_cache: dict = {"t": 0.0, "v": []}


def agent_catalog() -> list[dict]:
    """换 AGENT 用的列表 = 本机扫描结果 + 内置启动模板 + 你配置的应用。

    每次双击快捷方式会先跑 agent_scan.py，所以这里拿到的永远是机器现状：
    新装的命令行工具会自动出现，卸掉的会变灰。
    """
    import time as _time
    now = _time.time()
    if _cat_cache["v"] and now - _cat_cache["t"] < 3:
        return _cat_cache["v"]
    scan = {r.get("key"): r for r in load_agents().get("agents", []) if r.get("key")}
    out: list[dict] = []
    seen: set = set()

    for k, spec in CLI_AGENTS.items():
        st = scan.get(k) or {}
        ok = bool(st.get("installed")) or _probe(spec)
        out.append({"k": k, "label": st.get("name") or k, "g": "能直接进对话", "ok": ok,
                    "kind": "cli", "launch": spec.get("prompt", ""), "bare": spec.get("bare", ""),
                    "ver": st.get("version", "")})
        seen.add(k)

    for k, v in APP_AGENTS.items():
        out.append({"k": k, "label": v["label"], "g": "只能打开应用", "ok": Path(v["exe"]).exists(),
                    "kind": "app", "exe": v["exe"], "launch": "", "bare": "", "ver": ""})
        seen.add(k)

    for k, r in scan.items():
        if k in seen or not r.get("installed"):
            continue
        if r.get("launch"):
            out.append({"k": k, "label": r["name"], "g": "能直接进对话", "ok": True, "kind": "cli",
                        "launch": r["launch"], "bare": r.get("bare", ""), "ver": r.get("version", "")})
        else:
            out.append({"k": k, "label": r["name"], "g": "检测到了，但没配启动方式", "ok": False,
                        "kind": "detect", "launch": "", "bare": "", "ver": r.get("version", "")})
        seen.add(k)

    _cat_cache.update({"t": now, "v": out})
    return out


def agent_spec(name: str) -> dict:
    for a in agent_catalog():
        if a["k"] == name:
            return a
    return {}


def agent_kind(name: str) -> str | None:
    kind = agent_spec(name).get("kind")
    return kind if kind in ("cli", "app") else None


def agent_available(name: str) -> bool:
    return bool(agent_spec(name).get("ok"))


def agent_options() -> str:
    cli = [f'<option value="{a["k"]}"{" disabled" if not a["ok"] else ""}>{esc(a["label"])}'
           f'{"（未安装）" if not a["ok"] else ""}</option>'
           for a in agent_catalog() if a["kind"] == "cli"]
    app = [f'<option value="{a["k"]}"{" disabled" if not a["ok"] else ""}>{esc(a["label"])}'
           f'{"（未找到）" if not a["ok"] else ""}</option>'
           for a in agent_catalog() if a["kind"] == "app"]
    return ('<optgroup label="能直接进对话">' + "".join(cli) + '</optgroup>'
            '<optgroup label="只能打开应用（任务说明会复制到剪贴板）">' + "".join(app) + '</optgroup>')


def agent_choices_json() -> str:
    out = []
    for a in agent_catalog():
        out.append({"v": a["k"], "label": a["label"], "g": a["g"], "ok": a["ok"],
                    "kind": a["kind"], "ver": a.get("ver", "")})
    return json.dumps(out, ensure_ascii=False)


def agents_scanned_at() -> str:
    return str(load_agents().get("updated") or "")


def categories() -> list[str]:
    """默认类别 + 用户自建的（存在 tasks.json 的 categories 里）。"""
    d = load_tasks()
    extra = [c for c in (d.get("categories") or []) if c and c not in ORDER]
    return ORDER + extra


def cat_color(name: str) -> str:
    return COLOR.get(name, "#6e7681")


def classify_task(t: dict) -> str | None:
    """按任务当前文字判断该归哪一类；判断不出来返回 None（保持"新建"）。"""
    import re as _re
    parts = [str(t.get(k) or "").strip() for k in ("progress", "today", "next")]
    parts = [x for x in parts if x and x not in ("—", "刚建，还没开始", "等你安排下一步")]
    blob = " ".join(parts)
    if not blob:
        return None
    if _re.search(r"已完成|已发布|已上线|做完了|搞定了|已交付|已提交成功", blob):
        return "已完成"
    if _re.search(r"被封|卡住|阻塞|走不通|跑不通|失败|报错|弃号", blob):
        return "卡住"
    if _re.search(r"等(待|审核|通知|回复|结果)|审核中|验证码|排队|等待外部|等平台", blob):
        return "等待外部"
    if _re.search(r"每天更新|每日更新|日更|连载|每天发", blob):
        return "每天更新中"
    if _re.search(r"定时|自动跑|计划任务|每 ?\d+ ?小时", blob):
        return "定时执行中"
    return "进行中"


def render_agents() -> str:
    a = load_agents()
    rows = a.get("agents", [])
    if not rows:
        return ""
    on = [r for r in rows if r.get("installed")]
    off = [r for r in rows if not r.get("installed")]
    lines = []
    for r in on:
        last = r.get("last_active") or "无活动记录"
        ver = r.get("version") or ""
        lines.append(f'<div class="arow"><b>{r["name"]}</b><span class="ver">{ver}</span>'
                     f'<em>最近 {last} · 7 天 {r.get("files_7d",0)} 个文件</em></div>')
    offnames = "、".join(r["name"] for r in off) or "无"
    return (f'<h2 class="grp" style="border-color:#0969da">AI 助手（每天扫一遍） <span>{len(on)} / {len(rows)}</span></h2>'
            f'<div class="agents">{"".join(lines)}</div>'
            f'<details class="offbox"><summary>没装的 {len(off)} 个：{offnames}</summary>'
            f'<div class="offnote">想装哪个说一声，我装好会进这个列表。扫描时间 {a.get("updated","—")}</div></details>')


# ---------- 英文界面（截图 / 英文环境用） ----------
EN_MAP = {'我的工作任务看板': 'AI Task Board', '要英文？右键页面选「翻译成 English」（Chrome / Edge 都支持）': 'English UI', '最后更新': 'Updated', '刷新': 'Refresh', '还没有任务': 'No tasks yet', '新建任务': 'New task', '选好 AGENT，建完直接进对话': 'pick an agent, jump straight into its window', '这个任务放到哪一类': 'Move task to category', '新建一个类别': 'New category', '例：每周更新 / 等资金到账': 'e.g. Weekly update', '按内容自动判断': 'Auto-detect', '新建并放入': 'Create & move', '确定': 'OK', '本机扫描于': 'Agents scanned at', '还没扫过': 'never', '双击桌面快捷方式会重新扫一遍': 'double-click the shortcut to rescan', '任务名（必填）': 'Task name (required)', '例：写 Letterlux 第 20 章': 'e.g. Draft chapter 20', '属于哪个平台（可留空）': 'Platform (optional)', '例：Letterlux / make.fun': 'e.g. make.fun', '交给哪个 AGENT': 'Assign to', '想让它先做什么（选填，填了会作为第一句话发给它）': 'First instruction (optional)', '例：读 D:\\PI\\output\\worklog-2026-11-17.md': 'e.g. read the spec, then start', '写第 20 章存起来先不要发': '', '创建并进入对话': 'Create & open', '机器细节（后台进程 / 定时任务）': 'Machine details (background jobs / scheduled tasks)', '点开才加载…': 'Click to load…', '加载中…（约 7 秒）': 'Loading…', '加载失败：': 'Load failed: ', '正在打开…': 'Opening…', '打开失败': 'Failed to open', '已打开': 'Opened', '服务没在跑：': 'Server not running: ', '先填任务名': 'Enter a task name first', '创建中…': 'Creating…', '创建失败': 'Create failed', '归类失败': 'Classify failed', '删除失败': 'Delete failed', '修改失败': 'Update failed', '切换失败': 'Switch failed', '新建类别失败': 'Create category failed', '先写个类别名': 'Type a category name first', '先选一个类别': 'Pick a category first', '先选一个 AGENT': 'Pick an agent first', '从看板删除「': 'Delete "', '会归档到 tasks.json 的 archived 里，不会丢数据。': '"? It is archived, not destroyed.', '操作失败': 'Action failed', '判断不出来': 'Cannot tell', '无活动记录': 'no activity', '未找到）': ' not found)', '未安装）': ' not installed)', '暂不可用': 'unavailable',
 '不可用': ' unavailable', '检测到了，但没配启动方式': 'detected, no launch command', '能直接进对话': 'Can open a chat', '只能打开应用（任务说明会复制到剪贴板）': 'GUI apps (instructions to clipboard)', '只能打开应用': 'GUI apps only', '改到别的类别': 'Change category', '取消星标': 'Unstar', '设为星标（同类排第一，不能删除）': 'Star (pinned first, cannot delete)', '打开对话': 'Open', '换 AGENT': 'Switch agent', '归类': 'Category', '删除': 'Delete', '今天到期': 'Due today', '已过期': 'Overdue', '截止': 'Due', '每天更新中': 'Daily update', '定时执行中': 'Scheduled', '进行中': 'In progress', '等待外部': 'Waiting on others', '无法完成': 'Cannot finish', '未开始': 'Not started', '已完成': 'Done', '卡住': 'Blocked', '进度': 'Progress', '下一步': 'Next', '新建': 'New', '取消': 'Cancel', '还剩': '', ' 上做': '', '在 ': 'on ', '今天': 'Today', '天': 'd'}
_EN_ORDER = sorted(EN_MAP, key=len, reverse=True)


def localize(html: str, lang: str) -> str:
    if lang != "en":
        return html
    for zh in _EN_ORDER:
        if zh in html:
            html = html.replace(zh, EN_MAP[zh])
    html = html.replace("（", " (").replace("）", ")")
    return html


def ui_lang() -> str:
    return str(_cfg.CFG.get("lang") or os.environ.get("TASKBOARD_LANG") or "zh").lower()


def render_task_html(d: dict, interactive: bool = False) -> str:
    t = load_tasks()
    tasks = t.get("tasks", [])
    counts = {}
    for x in tasks:
        counts[x.get("status", "未开始")] = counts.get(x.get("status", "未开始"), 0) + 1
    stat = " · ".join(f"{k} {counts[k]}" for k in ORDER if counts.get(k))

    groups = []
    def ops(x: dict) -> str:
        tid = x.get("id", "")
        title = (x.get("title") or "").replace("'", "").replace('"', "")
        ag = x.get("agent", "pi")
        star = "★" if x.get("star") else "☆"
        st_now = (x.get("status") or "新建").replace("'", "")
        cls_btn = (f'<button class="cl" title="改到别的类别" '
                   f'onclick="pickClass(\'{tid}\',\'{st_now}\')">归类</button>')
        tip = "取消星标" if x.get("star") else "设为星标（同类排第一，不能删除）"
        return (f'<div class="ops">'
                f'<button class="st" title="{tip}" onclick="toggleStar(\'{tid}\')">{star}</button>'
                f'{cls_btn}'
                f'<button class="go" onclick="openTask(\'{tid}\')">打开对话</button>'
                f'<button class="ag" onclick="pickAgent(\'{tid}\',\'{ag}\')">换 AGENT</button>'
                f'<button class="rm" onclick="delTask(\'{tid}\',\'{title}\')">删除</button></div>')
    for st in categories():
        items = sorted([x for x in tasks if x.get("status") == st],
                       key=lambda t: (not t.get("star"), t.get("title", "")))
        if not items:
            continue
        cards = []
        for x in items:
            due = ""
            dl = x.get("deadline") or ""
            if dl:
                try:
                    days = (datetime.strptime(dl, "%Y-%m-%d").date() - datetime.now().date()).days
                    tag = "今天到期" if days == 0 else (f"还剩 {days} 天" if days > 0 else f"已过期 {-days} 天")
                    due = f'<div class="line"><b>截止</b> <span class="{"urgent" if days <= 2 else ""}">{esc(dl)}（{tag}）</span></div>'
                except Exception:
                    due = f'<div class="line"><b>截止</b> {esc(dl)}</div>'
        # 上面的 due 用到了 x，得逐条构造
            star_cls = " card-star" if x.get("star") else ""
            cards.append(f"""<article class="card{star_cls}">
  <div class="chead"><h3>{esc(x.get('title',''))}</h3><span class="badge" style="background:{cat_color(st)}">{esc(st)}</span></div>
  <div class="plat">{esc(x.get('platform',''))} · <span class="agenttag">在 {esc(x.get('agent','pi'))} 上做</span></div>
  <div class="line"><b>进度</b> {esc(x.get('progress',''))}</div>
  <div class="line"><b>今天</b> {esc(x.get('today',''))}</div>
  <div class="line"><b>下一步</b> {esc(x.get('next',''))}</div>
  {due}
  <div class="files">{esc(x.get('files',''))}</div>
  {ops(x) if interactive else ''}
</article>""")
        groups.append(f'<h2 class="grp" style="border-color:{cat_color(st)}">{esc(st)} <span>{len(items)}</span></h2><div class="cards">{"".join(cards)}</div>')

    proc_rows = "".join(f'<div class="prow"><span>{j["cmd"] or j["name"]}</span><em>{j["state"]} · {j["since"]}</em></div>' for j in d["bg"][:12])
    soon_rows = "".join(f'<div class="prow"><span>{x["name"]}</span><em>{x["next"]:%m-%d %H:%M}</em></div>' for x in d["soon"] + d["later"][:8])

    html = f"""<!doctype html><html lang="zh-CN" translate="yes"><head><meta charset="utf-8"><title>我的工作任务看板</title>
<style>
:root{{color-scheme:light}}
body{{background:#f6f7f9;color:#1f2328;font:15px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",system-ui,sans-serif;margin:0;padding:28px 32px 60px}}
header{{display:flex;align-items:baseline;gap:16px;flex-wrap:wrap;margin-bottom:6px}}
h1{{font-size:22px;margin:0}}
.ts{{color:#59636e;font-size:13px}}
.hint{{color:#8b949e;font-size:12px}}
button{{margin-left:auto;font:13px inherit;padding:5px 12px;border:1px solid #d1d9e0;background:#fff;border-radius:6px;cursor:pointer}}
button:hover{{background:#eef1f4}}
.stat{{color:#1f2328;font-size:13px;margin:2px 0 22px;padding:8px 12px;background:#fff;border:1px solid #d1d9e0;border-radius:8px;display:inline-block}}
h2.grp{{font-size:15px;margin:26px 0 10px;padding-left:10px;border-left:4px solid #ccc}}
h2.grp span{{color:#59636e;font-weight:400;font-size:13px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,430px));gap:12px;justify-content:start}}
.card{{background:#fff;border:1px solid #d1d9e0;border-radius:10px;padding:14px 16px}}
.chead{{display:flex;justify-content:space-between;align-items:center;gap:10px}}
.chead h3{{font-size:15px;margin:0}}
.badge{{color:#fff;font-size:11px;padding:2px 8px;border-radius:999px;white-space:nowrap}}
.plat{{color:#59636e;font-size:12px;margin:2px 0 8px}}
.line{{font-size:13px;margin:3px 0}} .line b{{color:#59636e;font-weight:600;margin-right:6px}}
.urgent{{color:#cf222e;font-weight:600}}
.files{{margin-top:8px;color:#8b949e;font-size:11px;word-break:break-all}}
.agents{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:8px}}
.arow{{background:#fff;border:1px solid #d1d9e0;border-radius:8px;padding:8px 12px;font-size:13px;display:flex;gap:8px;align-items:baseline}}
.arow b{{min-width:96px}} .arow .ver{{color:#8250df;font-size:12px}}
.arow em{{color:#8b949e;font-style:normal;font-size:11px;margin-left:auto;text-align:right}}
.offbox{{margin-top:10px;font-size:12px;color:#59636e}}
.offnote{{color:#8b949e;margin-top:4px}}
.ops{{display:flex;gap:8px;margin-top:10px;border-top:1px solid #eef1f4;padding-top:10px}}
.ops button{{margin:0;font-size:12px;padding:4px 12px}}
.ops .go{{color:#0969da;border-color:#b6d4f5}}
.ops .go:hover{{background:#eef6ff}}
.ops .st{{color:#bf8700;border-color:#f0d9a8;font-size:15px;padding:2px 9px;line-height:1}}
.ops .st:hover{{background:#fff8e5}}
.card-star{{border-color:#f0d9a8;box-shadow:inset 3px 0 0 #e3b341}}
.ops .cl{{color:#0969da;border-color:#b6d4f5}}
.ops .cl:hover{{background:#eef6ff}}
.ops .ag{{color:#8250df;border-color:#e2d4ff}}
.ops .ag:hover{{background:#f6f0ff}}
.agenttag{{color:#8250df;background:#f6f0ff;border-radius:4px;padding:0 6px;font-size:11px}}
.ops .rm{{color:#cf222e;border-color:#ffd7d5}}
.ops .rm:hover{{background:#fff0ee}}
details{{margin-top:34px}} summary{{cursor:pointer;color:#59636e;font-size:13px}}
.prow{{display:flex;justify-content:space-between;gap:12px;font-size:12px;padding:4px 0;border-top:1px solid #e6e9ec;color:#424a53}}
.prow em{{color:#8b949e;font-style:normal;white-space:nowrap}}

.newbtn{{display:flex;align-items:center;gap:10px;background:#fff;border:1px dashed #8b949e;border-radius:10px;
  padding:14px 18px;margin:0 0 18px;cursor:pointer;font-size:15px;color:#1f2328}}
.newbtn:hover{{border-color:#0969da;background:#f6faff}}
.newbtn .plus{{width:26px;height:26px;border-radius:50%;background:#0969da;color:#fff;display:flex;
  align-items:center;justify-content:center;font-size:18px;line-height:1}}
.newbtn small{{color:#8b949e;font-size:12px;margin-left:auto}}
dialog{{border:1px solid #d1d9e0;border-radius:12px;padding:0;width:min(460px,92vw)}}
dialog::backdrop{{background:rgba(31,35,40,.35)}}
.dlg{{padding:20px 22px}}
.dlg h3{{margin:0 0 14px;font-size:17px}}
.dlg label{{display:block;font-size:13px;color:#59636e;margin:12px 0 4px}}
.dlg input,.dlg select,.dlg textarea{{width:100%;box-sizing:border-box;font:14px inherit;padding:7px 10px;
  border:1px solid #d1d9e0;border-radius:6px;background:#fff}}
.dlg textarea{{resize:vertical}}
.dlgops{{display:flex;gap:10px;justify-content:flex-end;margin-top:18px}}
.dlgops button{{margin:0}}
.dlgops .primary{{background:#1f883d;color:#fff;border-color:#1a7f37}}
.dlgops .primary:hover{{background:#1a7f37}}
.alist{{max-height:50vh;overflow-y:auto;margin:6px 0 4px;border:1px solid #eef1f4;border-radius:8px;padding:6px}}
.ghead{{font-size:12px;color:#8b949e;margin:8px 0 4px;padding-left:4px}}
.arow2{{display:block;padding:6px 8px;border-radius:6px;font-size:14px;cursor:pointer;line-height:1.5}}
.arow2:hover{{background:#f6f8fa}}
.arow2:has(input:checked){{background:#eef6ff;font-weight:600}}
.arow2 input{{width:auto;margin:0 8px 0 0;vertical-align:middle}}
.arow2.off{{color:#8b949e;cursor:not-allowed}}
.arow2 em{{color:#8b949e;font-style:normal;font-size:11px;margin-left:6px}}
</style></head><body>
<header><h1>我的工作任务看板</h1><span class="ts">最后更新 {esc(t.get('updated','—'))}</span>
<span class="ts hint">要英文？右键页面选「翻译成 English」（Chrome / Edge 都支持）</span>
<button onclick="location.reload()">刷新</button></header>
<div class="stat">{esc(stat) or '还没有任务'}</div>
<button class="newbtn" onclick="document.getElementById('newDlg').showModal()">
  <span class="plus">+</span><b>新建任务</b><small>选好 AGENT，建完直接进对话</small>
</button>
<dialog id="clsDlg"><div class="dlg">
  <h3>这个任务放到哪一类</h3>
  <div id="clsList" class="alist"></div>
  <label>新建一个类别</label>
  <input id="newCat" placeholder="例：每周更新 / 等资金到账" autocomplete="off" onkeydown="if(event.key==='Enter')addCategory()">
  <div class="dlgops">
    <button onclick="document.getElementById('clsDlg').close()">取消</button>
    <button onclick="classifyAuto()">按内容自动判断</button>
    <button onclick="addCategory()">新建并放入</button>
    <button class="primary" onclick="applyStatus()">确定</button>
  </div>
</div></dialog>
<dialog id="agentDlg"><div class="dlg">
  <h3 id="agentTitle">换 AGENT</h3>
  <p class="scanhint">本机扫描于 {esc(agents_scanned_at()) or '还没扫过'}，双击桌面快捷方式会重新扫一遍</p>
  <div id="agentList" class="alist"></div>
  <div class="dlgops"><button onclick="document.getElementById('agentDlg').close()">取消</button>
  <button class="primary" onclick="applyAgent()">确定</button></div>
</div></dialog>
<dialog id="newDlg"><div class="dlg">
  <h3>新建任务</h3>
  <label>任务名（必填）</label><input id="nt" placeholder="例：写 Letterlux 第 20 章" autocomplete="off">
  <label>属于哪个平台（可留空）</label><input id="np" placeholder="例：Letterlux / make.fun" autocomplete="off">
  <label>交给哪个 AGENT</label>
  <select id="na">{agent_options()}</select>
  <label>想让它先做什么（选填，填了会作为第一句话发给它）</label>
  <textarea id="nn" rows="3" placeholder="例：读 D:\\PI\\output\\worklog-2026-12-05.md，写第 20 章存起来先不要发"></textarea>
  <div class="dlgops"><button onclick="document.getElementById('newDlg').close()">取消</button>
  <button class="primary" onclick="createTask()">创建并进入对话</button></div>
</div></dialog>
{''.join(groups)}
<details id="procsBox"><summary>机器细节（后台进程 / 定时任务）</summary><div id="procs">点开才加载…</div></details>
<script>
const AGENTS = {agent_choices_json()};
const _box = document.getElementById('procsBox');
if (_box) _box.addEventListener('toggle', async () => {{
  if (!_box.open || _box.dataset.loaded) return;
  _box.dataset.loaded = '1';
  const el = document.getElementById('procs'); el.textContent = '加载中…（约 7 秒）';
  try {{
    const r = await fetch('/api/procs'); const j = await r.json();
    el.innerHTML = (j.rows || []).map(x => `<div class="prow"><span>${{x[0]}}</span><em>${{x[1]}}</em></div>`).join('') || '没有';
  }} catch (e) {{ el.textContent = '加载失败：' + e.message; }}
}});
async function openTask(id){{
  const btn=event.target; btn.disabled=true; btn.textContent='正在打开…';
  try{{const r=await fetch('/api/open',{{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{id}})}});
    const j=await r.json(); if(!j.ok) alert(j.error||'打开失败'); else btn.textContent='已打开';
  }}catch(e){{alert('服务没在跑：'+e.message);}}
  setTimeout(()=>{{btn.disabled=false;btn.textContent='打开对话';}},2500);
}}
async function createTask() {{
  const title = document.getElementById('nt').value.trim();
  const platform = document.getElementById('np').value.trim();
  const agent = document.getElementById('na').value;
  const note = document.getElementById('nn').value.trim();
  if (!title) {{ alert('先填任务名'); return; }}
  const btn = event.target; btn.disabled = true; btn.textContent = '创建中…';
  try {{
    const r = await fetch('/api/new', {{method:'POST',headers:{{'content-type':'application/json'}},
      body:JSON.stringify({{title:title, platform:platform, agent:agent, note:note}})}});
    const j = await r.json();
    if (j.ok) {{ document.getElementById('newDlg').close(); location.reload(); }}
    else alert(j.error || '创建失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
  finally {{ btn.disabled = false; btn.textContent = '创建并进入对话'; }}
}}
const AGENT_LIST = ['pi', 'claude', 'opencode'];
const CATS = {json.dumps(categories(), ensure_ascii=False)};
async function classifyTask(id) {{
  try {{
    const r = await fetch('/api/classify', {{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{id: id}})}});
    const j = await r.json();
    if (j.ok) {{ location.reload(); }} else alert(j.error || '归类失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function toggleStar(id) {{
  try {{
    const r = await fetch('/api/star', {{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{id}})}});
    const j = await r.json(); if (j.ok) location.reload(); else alert(j.error || '操作失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function refreshAgents() {{
  try {{
    const r = await fetch('/api/agents?_=' + Date.now());
    const j = await r.json();
    if (Array.isArray(j.agents) && j.agents.length) {{
      AGENTS.length = 0; j.agents.forEach(a => AGENTS.push(a));
      const h = document.querySelector('.scanhint');
      if (h && j.scanned) h.textContent = '本机扫描于 ' + j.scanned + '，双击桌面快捷方式会重新扫一遍';
    }}
  }} catch (e) {{ /* 拿不到就用页面里那份 */ }}
}}

async function pickAgent(id, cur) {{
  const dlg = document.getElementById('agentDlg');
  await refreshAgents();
  const box = document.getElementById('agentList');
  box.innerHTML = '';
  let last = '';
  AGENTS.forEach(a => {{
    if (a.g !== last) {{
      const h = document.createElement('div'); h.className = 'ghead'; h.textContent = a.g; box.appendChild(h); last = a.g;
    }}
    const lab = document.createElement('label');
    lab.className = 'arow2' + (a.ok ? '' : ' off');
    lab.innerHTML = '<input type="radio" name="ag" value="' + a.v + '"'
      + (a.v === cur ? ' checked' : '') + (a.ok ? '' : ' disabled')
      + (a.ok ? ' onchange="applyAgent()"' : '') + '> <span>' + a.label + '</span>'
      + (a.ok ? '' : '<em>不可用</em>');
    box.appendChild(lab);
  }});
  dlg.dataset.id = id;
  dlg.showModal();
}}
async function pickClass(id, cur) {{
  const dlg = document.getElementById('clsDlg');
  const box = document.getElementById('clsList');
  box.innerHTML = '';
  CATS.forEach(c => {{
    const lab = document.createElement('label');
    lab.className = 'arow2';
    lab.innerHTML = '<input type="radio" name="cl" value="' + c + '"'
      + (c === cur ? ' checked' : '') + ' onchange="applyStatus()"> <span>' + c + '</span>';
    box.appendChild(lab);
  }});
  dlg.dataset.id = id;
  document.getElementById('newCat').value = '';
  dlg.showModal();
}}
async function applyStatus() {{
  const dlg = document.getElementById('clsDlg');
  const sel = dlg.querySelector('input[name=cl]:checked');
  if (!sel) {{ alert('先选一个类别'); return; }}
  try {{
    const r = await fetch('/api/setstatus', {{method:'POST',headers:{{'content-type':'application/json'}},
      body:JSON.stringify({{id: dlg.dataset.id, status: sel.value}})}});
    const j = await r.json();
    if (j.ok) {{ dlg.close(); location.reload(); }} else alert(j.error || '修改失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function addCategory() {{
  const name = (document.getElementById('newCat').value || '').trim();
  if (!name) {{ alert('先写个类别名'); return; }}
  const dlg = document.getElementById('clsDlg');
  try {{
    const r = await fetch('/api/newcategory', {{method:'POST',headers:{{'content-type':'application/json'}},
      body:JSON.stringify({{id: dlg.dataset.id, status: name}})}});
    const j = await r.json();
    if (j.ok) {{ dlg.close(); location.reload(); }} else alert(j.error || '新建类别失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function classifyAuto() {{
  const dlg = document.getElementById('clsDlg');
  try {{
    const r = await fetch('/api/classify', {{method:'POST',headers:{{'content-type':'application/json'}},
      body:JSON.stringify({{id: dlg.dataset.id}})}});
    const j = await r.json();
    if (j.ok) {{ dlg.close(); location.reload(); }} else alert(j.error || '判断不出来');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function applyAgent() {{
  const dlg = document.getElementById('agentDlg');
  const sel = dlg.querySelector('input[name=ag]:checked');
  if (!sel) {{ alert('先选一个 AGENT'); return; }}
  try {{
    const r = await fetch('/api/agent', {{method:'POST',headers:{{'content-type':'application/json'}},
      body:JSON.stringify({{id: dlg.dataset.id, agent: sel.value}})}});
    const j = await r.json();
    if (j.ok) {{ dlg.close(); location.reload(); }} else alert(j.error || '切换失败');
  }} catch (e) {{ alert('服务没在跑：' + e.message); }}
}}
async function delTask(id,title){{
  if(!confirm('从看板删除「'+title+'」？会归档到 tasks.json 的 archived 里，不会丢数据。')) return;
  try{{const r=await fetch('/api/delete',{{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{id}})}});
    const j=await r.json(); if(j.ok) location.reload(); else alert(j.error||'删除失败');
  }}catch(e){{alert('服务没在跑：'+e.message);}}
}}
</script>
</body></html>"""
    lang = ui_lang()
    if lang == "en":
        html = html.replace('<html lang="zh-CN"', '<html lang="en"')
    return localize(html, lang)


def main() -> int:
    d = collect()
    if "--json" in sys.argv:
        print(json.dumps(d, ensure_ascii=False, indent=1, default=str))
        return 0
    if "--tasks" in sys.argv or "--html" in sys.argv:
        for x in load_tasks().get("tasks", []):
            print(f"  [{x.get('status','?'):<6}] {x.get('title','')} — {x.get('next','')[:70]}")
    if "--html" not in sys.argv:
        print(render_text(d))
    if "--html" in sys.argv:
        HTML.write_text(render_task_html(d), encoding="utf-8")
        print(f"HTML → {HTML}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
