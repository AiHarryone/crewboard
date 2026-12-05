#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dash_server.py — 工作任务看板的本地服务（打开对话 / 换 AGENT / 归类 / 新建 / 删除）。

只监听 127.0.0.1，不对外；所有写操作都在锁里做原子替换，避免半截 JSON。

    python dash_server.py
浏览器打开 http://127.0.0.1:<port>/
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_config as cfg  # noqa: E402
import dash  # noqa: E402

PORT = cfg.PORT
TASKS = cfg.TASKS
TMP = cfg.TMP
MAX_TEXT = 80

_LOCK = threading.Lock()

# 这些字符会进 .cmd 脚本，必须挡掉，否则等于任意命令执行
_CMD_BAD = set('&|<>^%"`\r\n\t')


def clean_cmd_text(v: str, limit: int = 400) -> str:
    s = "".join(ch for ch in str(v or "") if ch not in _CMD_BAD)
    return s.strip()[:limit]


def clean_label(v: str, limit: int = MAX_TEXT) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def load_tasks() -> dict:
    try:
        d = json.loads(TASKS.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("tasks.json 不是对象")
        d.setdefault("tasks", [])
        return d
    except FileNotFoundError:
        return {"updated": "", "tasks": []}
    except Exception:
        # 文件坏了也别把服务弄崩：留个备份，用空台账继续
        try:
            TASKS.replace(TASKS.with_suffix(".broken.json"))
        except Exception:
            pass
        return {"updated": "", "tasks": []}


def save_tasks(d: dict) -> None:
    d["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    tmp = TASKS.with_suffix(".writing")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(TASKS)          # 原子替换


def deepseek_key() -> str:
    """从 pi 的 auth.json 取 deepseek key，只放进程环境里，不写盘。"""
    try:
        a = json.loads((Path.home() / ".pi/agent/auth.json").read_text(encoding="utf-8"))
        k = (a.get("deepseek") or {}).get("key") or ""
        return k if k.startswith("sk-") else ""
    except Exception:
        return ""


def pick_workdir(t: dict) -> str:
    raw = (t.get("files") or "").replace("、", ",")
    for part in raw.split(","):
        p = part.strip()
        if not p:
            continue
        path = Path(os.path.expandvars(os.path.expanduser(p)))
        if path.is_dir():
            return str(path)
        if path.parent.is_dir():
            return str(path.parent)
    return str(Path.home())


def open_task(t: dict, extra_prompt: str | None = None) -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    task_id = re.sub(r"[^A-Za-z0-9_-]", "", t.get("id") or "task") or "task"
    note = TMP / f"open-{task_id}.txt"
    note.write_text(
        f"接续任务：{t.get('title','')}（id={task_id}）\n\n"
        f"当前进度：{t.get('progress','')}\n"
        f"最近一次：{t.get('today','')}\n"
        f"下一步：{t.get('next','')}\n"
        f"相关文件：{t.get('files','')}\n"
        f"日志：{t.get('log','')}\n\n"
        "先读这份说明和相关文件，确认状态，然后继续推进。\n"
        "做完后更新任务看板里这条的 进度 / 今天 / 下一步 / 状态。\n",
        encoding="utf-8",
    )

    workdir = pick_workdir(t)
    agent = (t.get("agent") or "pi").lower()
    kind = dash.agent_kind(agent)
    if not kind:
        raise RuntimeError(f"不认识这个 agent（{agent}）")
    if not dash.agent_available(agent):
        raise RuntimeError(f"{agent} 没找到（命令行没装或应用路径不存在）")

    spec = dash.agent_spec(agent)
    if kind == "cli":
        if extra_prompt:
            launch = spec["launch"].format(p=clean_cmd_text(extra_prompt, 600), bin=cfg.DSH_BIN)
        else:
            bare = (spec.get("bare") or spec["launch"]).format(bin=cfg.DSH_BIN)
            launch = bare.replace(' "{p}"', "").replace("{p}", "")
    else:
        launch = f'start "" "{spec["exe"]}"'
        try:  # GUI 应用里 Ctrl+V 就能贴上任务说明
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            f'Set-Clipboard -Value (Get-Content -Raw -Encoding UTF8 "{note}")'],
                           capture_output=True, timeout=15)
        except Exception:
            pass

    title = clean_cmd_text(t.get("title") or "", 60)
    script = TMP / f"open-{task_id}.cmd"
    script.write_text(
        "@echo off\n"
        "chcp 65001 >nul\n"
        f'cd /d "{workdir}"\n'
        f"title {clean_cmd_text(agent, 20)} - {title}\n"
        f"echo 任务：{title}\n"
        f"echo 详情文件：{note}\n"
        "echo （要接着做，就让 agent 读上面这个文件）\n"
        "echo.\n"
        f"{launch}\n",
        encoding="utf-8", newline="\r\n",
    )

    env = None
    if agent == "dsh":
        key = deepseek_key()
        if key:
            env = os.environ.copy()
            env["DEEPSEEK_API_KEY"] = key
    subprocess.Popen(["cmd", "/c", "start", "", "cmd", "/k", str(script)], close_fds=True, env=env)


class Handler(BaseHTTPRequestHandler):
    server_version = "taskboard/1.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- 安全 ----------
    def _origin_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip()
        if host not in ("127.0.0.1", "localhost", ""):
            return False
        org = self.headers.get("Origin")
        if not org or org == "null":
            return org is None
        return org.startswith("http://127.0.0.1") or org.startswith("http://localhost")

    def _send(self, code: int, body: str, ctype: str = "application/json") -> None:
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", ctype + "; charset=utf-8")
        self.send_header("content-length", str(len(b)))
        self.send_header("cache-control", "no-store")
        self.send_header("x-content-type-options", "nosniff")
        self.end_headers()
        self.wfile.write(b)

    # ---------- GET ----------
    def do_GET(self):
        if not self._origin_ok():
            self._send(403, '{"ok":false,"error":"forbidden"}')
            return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            try:
                html = dash.render_task_html({"bg": [], "soon": [], "later": []}, interactive=True)
            except Exception as e:
                self._send(500, f"<pre>渲染失败：{dash.esc(e)}</pre>", "text/html")
                return
            self._send(200, html, "text/html")
        elif path == "/api/agents":
            try:
                raw = dash.agent_choices_json()
                if dash.ui_lang() == "en":
                    raw = dash.localize(raw, "en")
                rows = json.loads(raw)
                self._send(200, json.dumps({"agents": rows, "scanned": dash.agents_scanned_at()},
                                           ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"agents": [], "error": str(e)}, ensure_ascii=False))
        elif path == "/api/procs":
            try:
                d = dash.collect()
                rows = [[j["cmd"] or j["name"], f'{j["state"]} · {j["since"]}'] for j in d["bg"][:12]]
                rows += [[x["name"], f'{x["next"]:%m-%d %H:%M}'] for x in d["soon"] + d["later"][:8]]
                self._send(200, json.dumps({"rows": rows}, ensure_ascii=False))
            except Exception as e:
                self._send(500, json.dumps({"rows": [], "error": str(e)}, ensure_ascii=False))
        elif path == "/favicon.ico":
            self._send(204, "")
        else:
            self._send(404, '{"ok":false,"error":"not found"}')

    # ---------- POST ----------
    def do_POST(self):
        if not self._origin_ok():
            self._send(403, json.dumps({"ok": False, "error": "只接受本机页面发来的请求"}, ensure_ascii=False))
            return
        n = int(self.headers.get("content-length") or 0)
        if n > 64 * 1024:
            self._send(413, json.dumps({"ok": False, "error": "请求太大"}, ensure_ascii=False))
            return
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            body = {}
        tid = str(body.get("id") or "").strip()[:64]
        path = self.path

        try:
            if path == "/api/new":
                self._new(body)
            elif path == "/api/open":
                self._with_task(tid, lambda t, d: open_task(t, None))
            elif path == "/api/delete":
                self._delete(tid)
            elif path == "/api/star":
                self._star(tid)
            elif path == "/api/agent":
                self._agent(tid, body)
            elif path == "/api/setstatus":
                self._set_status(tid, body)
            elif path == "/api/newcategory":
                self._new_category(tid, body)
            elif path == "/api/classify":
                self._classify(tid)
            else:
                self._send(404, '{"ok":false,"error":"not found"}')
        except RuntimeError as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        except Exception as e:
            self._send(500, json.dumps({"ok": False, "error": f"服务出错：{e}"}, ensure_ascii=False))

    # ---------- 具体动作 ----------
    def _with_task(self, tid: str, fn):
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            fn(hit[0], d)
        self._send(200, '{"ok":true}')

    def _new(self, body: dict):
        title = clean_label(body.get("title"), 60)
        if not title:
            self._send(400, json.dumps({"ok": False, "error": "任务名不能为空"}, ensure_ascii=False))
            return
        agent = str(body.get("agent") or "pi").strip().lower()
        if not dash.agent_kind(agent):
            agent = "pi"
        with _LOCK:
            d = load_tasks()
            n = 1
            while any(x.get("id") == f"task-{n:03d}" for x in d["tasks"]):
                n += 1
            task = {
                "id": f"task-{n:03d}",
                "title": title,
                "platform": clean_label(body.get("platform"), 40),
                "status": "新建",
                "progress": "刚建，还没开始",
                "today": "—",
                "next": clean_label(body.get("note"), 200) or "等你安排下一步",
                "deadline": "",
                "files": "",
                "log": "",
                "agent": agent,
                "star": False,
            }
            d["tasks"].append(task)
            save_tasks(d)
        try:
            open_task(task, body.get("note") or None)
        except Exception as e:
            self._send(500, json.dumps({"ok": False, "error": f"任务已建，但打开对话失败：{e}"},
                                       ensure_ascii=False))
            return
        self._send(200, json.dumps({"ok": True, "id": task["id"]}, ensure_ascii=False))

    def _delete(self, tid: str):
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            if hit[0].get("star"):
                self._send(400, json.dumps({"ok": False,
                                            "error": "这是星标任务（同类里排第一），不能删除。先点星标取消再删。"},
                                           ensure_ascii=False))
                return
            d["tasks"] = [x for x in d["tasks"] if x.get("id") != tid]
            t = hit[0]
            t["archived_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            d.setdefault("archived", []).append(t)
            save_tasks(d)
        self._send(200, '{"ok":true}')

    def _star(self, tid: str):
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            hit[0]["star"] = not hit[0].get("star", False)
            save_tasks(d)
            star = hit[0]["star"]
        self._send(200, json.dumps({"ok": True, "star": star}))

    def _agent(self, tid: str, body: dict):
        agent = str(body.get("agent") or "").strip().lower()
        if not dash.agent_kind(agent):
            self._send(400, json.dumps({"ok": False, "error": "不支持这个 agent"}, ensure_ascii=False))
            return
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            hit[0]["agent"] = agent
            save_tasks(d)
        self._send(200, '{"ok":true}')

    def _set_status(self, tid: str, body: dict):
        st = clean_label(body.get("status"), 24)
        if not st:
            self._send(400, json.dumps({"ok": False, "error": "类别不能为空"}, ensure_ascii=False))
            return
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            hit[0]["status"] = st
            save_tasks(d)
        self._send(200, json.dumps({"ok": True, "status": st}, ensure_ascii=False))

    def _new_category(self, tid: str, body: dict):
        st = clean_label(body.get("status"), 24)
        if not st:
            self._send(400, json.dumps({"ok": False, "error": "类别名不能为空"}, ensure_ascii=False))
            return
        with _LOCK:
            d = load_tasks()
            cats = d.setdefault("categories", [])
            if st not in cats and st not in dash.ORDER:
                cats.append(st)
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if hit:
                hit[0]["status"] = st
            save_tasks(d)
        self._send(200, json.dumps({"ok": True, "status": st}, ensure_ascii=False))

    def _classify(self, tid: str):
        with _LOCK:
            d = load_tasks()
            hit = [x for x in d["tasks"] if x.get("id") == tid]
            if not hit:
                self._send(404, json.dumps({"ok": False, "error": "没有这个任务"}, ensure_ascii=False))
                return
            st = dash.classify_task(hit[0])
            if not st:
                self._send(200, json.dumps({"ok": False, "error": "任务还没有进展描述，判断不出该归哪一类"},
                                           ensure_ascii=False))
                return
            hit[0]["status"] = st
            save_tasks(d)
        self._send(200, json.dumps({"ok": True, "status": st}, ensure_ascii=False))


def background_agent_scan() -> None:
    """服务起来后在后台把本机 agent 扫一遍，换 AGENT 对话框随即更新。"""
    try:
        import agent_scan
        d = agent_scan.scan()
        TASKS.parent.mkdir(parents=True, exist_ok=True)
        cfg.AGENTS_JSON.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        dash._cat_cache.update({"t": 0.0, "v": []})   # 让下一次读重新算
        print(f"后台扫描完成：本机装了 {d['installed']} / 共 {d['total']} 个 agent")
    except Exception as e:
        print(f"后台扫描失败（不影响看板）：{e}")


def classify_new_tasks() -> int:
    d = load_tasks()
    changed = 0
    for x in d.get("tasks", []):
        if x.get("status") != "新建":
            continue
        st = dash.classify_task(x)
        if st:
            x["status"] = st
            changed += 1
    if changed:
        save_tasks(d)
    return changed


def main() -> int:
    class Srv(ThreadingHTTPServer):
        allow_reuse_address = False   # Windows 上否则两个进程能同时绑同一端口
        daemon_threads = True

    try:
        srv = Srv(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"端口 {PORT} 已被占用，服务应该已经在跑了")
        return 0
    threading.Thread(target=background_agent_scan, daemon=True).start()
    n = classify_new_tasks()
    if n:
        print(f"自动归类：{n} 个新任务已归入对应分类")
    print(f"看板服务已启动： http://127.0.0.1:{PORT}/")
    print(f"数据目录：{cfg.DATA}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
