#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent_scan.py — 扫本机所有 AI agent（不只 pi），并列出主流但没装的。

用法：
    py -X utf8 D:\\PI\\scripts\\agent_scan.py           # 扫一遍，终端出表
    py -X utf8 D:\\PI\\scripts\\agent_scan.py --json    # 只出 JSON

输出：D:\\PI\\output\\agents.json（看板会读它）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_config as _cfg  # noqa: E402

HOME = Path.home()
OUT = _cfg.AGENTS_JSON

# name, 命令行名, 版本参数, 会话/数据目录（可多个）
REGISTRY = [
    # key 是看板里用的名字（唯一）；launch 里 {p} 会被替换成任务说明；
    # 没有 launch 的只能在看板里显示"已检测到"，点不进去。
    {"key": "pi", "name": "pi", "cmd": "pi", "ver": ["--version"],
     "dirs": [HOME / ".pi/agent/sessions"], "launch": 'pi "{p}"', "bare": "pi"},
    {"key": "claude", "name": "Claude Code", "cmd": "claude", "ver": ["--version"],
     "dirs": [HOME / ".claude/projects"], "launch": 'claude "{p}"', "bare": "claude"},
    {"key": "codex", "name": "Codex", "cmd": "codex", "ver": ["--version"],
     "dirs": [HOME / ".codex/sessions", HOME / ".codex/archived_sessions"], "launch": 'codex "{p}"', "bare": "codex"},
    {"key": "gemini", "name": "Gemini CLI", "cmd": "gemini", "ver": ["--version"],
     "dirs": [HOME / ".gemini"], "launch": 'gemini -i "{p}"', "bare": "gemini"},
    {"key": "qwen", "name": "Qwen Code", "cmd": "qwen", "ver": ["--version"],
     "dirs": [HOME / ".qwen"], "launch": 'qwen -i "{p}"', "bare": "qwen"},
    {"key": "opencode", "name": "OpenCode", "cmd": "opencode", "ver": ["--version"],
     "dirs": [HOME / ".local/share/opencode", HOME / ".config/opencode"], "launch": 'opencode --prompt "{p}"', "bare": "opencode"},
    {"key": "aider", "name": "Aider", "cmd": "aider", "ver": ["--version"],
     "dirs": [HOME / ".aider"], "launch": 'aider --message "{p}"', "bare": "aider"},
    {"key": "dsh", "name": "DeepSeek Harness", "cmd": None, "ver": [],
     "dirs": [HOME / ".dsh"], "check": _cfg.DSH_BIN,
     "launch": 'node "{}" headless "{{p}}"'.format(_cfg.DSH_BIN),
     "bare": 'node "{}" web'.format(_cfg.DSH_BIN)},
    {"key": "copilot", "name": "GitHub Copilot CLI", "cmd": "copilot", "ver": ["--version"],
     "dirs": [HOME / ".copilot"], "launch": "copilot", "bare": "copilot"},
    {"key": "cursor", "name": "Cursor", "cmd": "cursor", "ver": ["--version"],
     "dirs": [HOME / "AppData/Roaming/Cursor"], "launch": 'cursor "{p}"', "bare": "cursor"},
    {"key": "windsurf", "name": "Windsurf", "cmd": "windsurf", "ver": ["--version"],
     "dirs": [HOME / "AppData/Roaming/Windsurf"], "launch": 'windsurf "{p}"', "bare": "windsurf"},
    {"key": "cline", "name": "Cline", "cmd": "cline", "ver": ["--version"],
     "dirs": [HOME / ".cline"], "launch": 'cline "{p}"', "bare": "cline"},
    {"key": "goose", "name": "Goose", "cmd": "goose", "ver": ["--version"],
     "dirs": [HOME / ".config/goose"], "launch": 'goose run -t "{p}"', "bare": "goose"},
    {"key": "crush", "name": "Crush", "cmd": "crush", "ver": ["--version"],
     "dirs": [HOME / ".config/crush"], "launch": 'crush run "{p}"', "bare": "crush"},
    {"key": "droid", "name": "Droid", "cmd": "droid", "ver": ["--version"],
     "dirs": [HOME / ".factory"], "launch": 'droid "{p}"', "bare": "droid"},
    {"key": "openhands", "name": "OpenHands", "cmd": "openhands", "ver": ["--version"],
     "dirs": [HOME / ".openhands"], "launch": "openhands", "bare": "openhands"},
    {"key": "trae", "name": "Trae CN", "cmd": None, "ver": [],
     "dirs": [HOME / "AppData/Roaming/Trae CN", HOME / "AppData/Programs/Trae CN"], "launch": "", "bare": ""},
    {"key": "trae-solo", "name": "TRAE SOLO CN", "cmd": None, "ver": [],
     "dirs": [HOME / "AppData/Roaming/TRAE SOLO CN"], "launch": "", "bare": ""},
]

SKIP_DIRS = {"node_modules", "cache", "Cache", "logs", "tmp", "backups"}


def newest(root: Path, max_files: int = 400) -> tuple[datetime | None, int]:
    """返回（最近修改时间, 最近 7 天文件数）。只走最近改动的目录，扫到 max_files 就停。"""
    if not root.exists():
        return None, 0
    cutoff = datetime.now() - timedelta(days=7)
    latest, recent, seen = None, 0, 0
    try:
        stack = [root]
        while stack and seen < max_files:
            cur = stack.pop()
            try:
                entries = list(os.scandir(cur))
            except OSError:
                continue
            for e in entries:
                seen += 1
                if seen > max_files:
                    break
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in SKIP_DIRS:
                            stack.append(Path(e.path))
                        continue
                    m = datetime.fromtimestamp(e.stat().st_mtime)
                except OSError:
                    continue
                if latest is None or m > latest:
                    latest = m
                if m > cutoff:
                    recent += 1
    except Exception:
        pass
    return latest, recent


def version(cmd: str, args: list[str]) -> str:
    exe = shutil.which(cmd)
    if not exe:
        return ""
    try:
        if exe.lower().endswith((".cmd", ".bat")):
            r = subprocess.run(' '.join([f'"{exe}"'] + args), shell=True, capture_output=True, timeout=8)
        else:
            r = subprocess.run([exe] + args, capture_output=True, timeout=8)
        txt = (r.stdout or r.stderr).decode("utf-8", "replace").strip().splitlines()
        return txt[0][:44] if txt else ""
    except Exception:
        return ""


def scan() -> dict:
    rows = []
    for item in REGISTRY:
        name, cmd, vargs, dirs = item["name"], item.get("cmd"), item.get("ver") or [], item.get("dirs") or []
        path = shutil.which(cmd) if cmd else None
        check = item.get("check")
        if check and Path(os.path.expanduser(check)).exists():
            path = path or check
        dirs_found = [str(d) for d in dirs if d.exists()]
        installed = bool(path) or bool(dirs_found)
        ver = version(cmd, vargs) if path and vargs else ""
        latest, recent = None, 0
        for d in dirs:
            m, n = newest(d)
            recent += n
            if m and (latest is None or m > latest):
                latest = m
        rows.append({
            "key": item["key"],
            "name": name,
            "launch": item.get("launch", ""),
            "bare": item.get("bare", ""),
            "kind": "cli" if item.get("launch") else "detect",
            "installed": installed,
            "path": path or "",
            "version": ver,
            "data_dirs": dirs_found,
            "last_active": latest.strftime("%Y-%m-%d %H:%M") if latest else "",
            "files_7d": recent,
        })
    rows.sort(key=lambda r: (not r["installed"], r["last_active"] or "", r["name"]))
    return {"updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "installed": sum(1 for r in rows if r["installed"]), "total": len(rows), "agents": rows}


def main() -> int:
    d = scan()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    if "--json" in sys.argv:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0
    print(f"本机 AI agent 扫描 {d['updated']}：装了 {d['installed']} / 共 {d['total']}")
    print(f"{'状态':<4} {'名字':<20} {'最近活动':<17} {'7天文件':>6}  版本")
    for r in d["agents"]:
        flag = "✅" if r["installed"] else "—"
        print(f"{flag:<4} {r['name']:<20} {(r['last_active'] or '-'):<17} {r['files_7d']:>6}  {r['version'][:30]}")
    print(f"\nJSON → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
