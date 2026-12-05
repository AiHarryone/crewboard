#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""board_config.py — 看板的所有可配置项集中在这里。

配置文件（按优先级）：
    %TASKBOARD_CONFIG%
    ~/.taskboard/config.json

缺省值见 DEFAULTS；第一次运行会自动写出一份 config.json 方便改。

config.json 结构：
{
  "data_dir": "~/.taskboard/data",       # tasks.json / agents.json / dashboard.html 放这里
  "tmp_dir": "~/.taskboard/tmp",         # 打开对话时生成的说明文件/.cmd
  "port": 8765,
  "apps": {                              # 只能"打开应用"的 GUI agent，按需自己加
     "doubao": {"label": "豆包工作", "exe": "C:/path/to/DoubaoWork.exe"}
  }
}
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BASE = Path.home() / ".taskboard"
CONFIG_PATH = Path(os.environ.get("TASKBOARD_CONFIG") or (BASE / "config.json"))

DEFAULTS: dict = {
    "data_dir": str(BASE / "data"),
    "tmp_dir": str(BASE / "tmp"),
    "port": 8765,
    "apps": {},
}


def _expand(p: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(p)))


def load() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    else:
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            CONFIG_PATH.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    # 环境变量覆盖，方便临时换数据集
    if os.environ.get("TASKBOARD_DATA"):
        cfg["data_dir"] = os.environ["TASKBOARD_DATA"]
    return cfg


CFG = load()
DATA = _expand(CFG["data_dir"])
TMP = _expand(CFG["tmp_dir"])
PORT = int(CFG.get("port") or 8765)
APPS: dict = CFG.get("apps") or {}

DATA.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)

TASKS = DATA / "tasks.json"
AGENTS_JSON = DATA / "agents.json"

# DeepSeek Harness 的 dsh 入口（可选；不存在就不出现在看板里）
DSH_BIN = str(_expand(CFG.get("dsh_bin") or (Path.home() / ".dsh/app/node_modules/@deepseek-ai/dsh/lib/bin.js")))
HTML = DATA / "dashboard.html"
