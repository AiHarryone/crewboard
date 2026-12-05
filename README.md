# CrewBoard · one board for all your AI agents

[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4)](#)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)](#)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![No Cloud](https://img.shields.io/badge/cloud-none-brightgreen)](#)
[![Local Only](https://img.shields.io/badge/runs%20on-127.0.0.1-blueviolet)](#)

**A local task board for people who run several coding agents at once.**

You have Claude Code in one window, Codex in another, Gemini CLI in a third, and something running in the background. Three days later you cannot remember which task is where, or how far it got. CrewBoard turns your tasks into cards on one page — each card says what it is, how far it got, and **which agent is working on it**. One click opens that agent's window.

No account. No cloud. It listens on `127.0.0.1` and nothing else.

![CrewBoard](docs/screenshot.png)

---

## The problem it solves

| Question | Without CrewBoard | With CrewBoard |
|---|---|---|
| Where did I stop on this task? | Scroll back through old chats | Card says `Progress / Today / Next` |
| Which agent was doing this? | Guess by window title | Card says `on Claude Code` |
| Can another agent take over? | Start over, lose context | Handoff file, new agent reads it |
| What is running in the background? | `schtasks` and vibes | Grouped by status, at a glance |

## Features

| | |
|---|---|
| 🗂 **Card wall** | Grouped by status: In progress, Waiting on others, Blocked, Done… |
| 🎯 **Agent per task** | Every card shows which agent owns it; `Open` jumps into its window |
| 🔄 **Context handoff** | Progress lives in the card, so switching agents keeps the thread |
| ⭐ **Star & pin** | Pinned to the top of its group, and protected from accidental deletion |
| 🏷 **Categories** | Move a task, create a category on the spot, or let it auto-classify |
| ➕ **New task → chat** | Pick an agent, the window opens with the task loaded |
| 🔍 **Auto-discovery** | Rescans your machine on every launch; new tools appear, removed ones grey out |
| 🔒 **Local only** | `127.0.0.1`, no telemetry, works with the network cable unplugged |

## Supported agents

**Can open a chat directly (CLI)**
`pi` · `Claude Code` · `Codex` · `Gemini CLI` · `Qwen Code` · `OpenCode` · `Aider` · `DeepSeek Harness`

**GUI apps only** — the board launches the app and puts the task brief on your clipboard, so `Ctrl+V` drops it in.
`Doubao Work` · `WorkBuddy` · `Trae CN` · `TRAE SOLO` · anything you add to the config

Anything not installed is greyed out instead of failing after you click it.

![Switch agent](docs/screenshot-agents.png)

## Quick start

Windows 10/11 + Python 3.10+ (the `py` launcher). Node.js only if you use Codex / Gemini CLI.

```bash
git clone https://github.com/AiHarryone/crewboard
cd crewboard
```

**Double-click `dash-open.cmd`.** It starts the server, rescans your agents in the background, and opens <http://127.0.0.1:8765/>.

Want a desktop icon? Right-click `dash-open.cmd` → Send to → Desktop (create shortcut).

Or run it by hand:

```bash
py -X utf8 dash_server.py     # start the board
py -X utf8 agent_scan.py      # just scan agents, print a table
```

## English UI

The interface ships in Chinese and can render in English (handy for screenshots and non-Chinese teams). Add this to the config:

```json
{ "lang": "en" }
```

The screenshots above were taken with `"lang": "en"`.

## Configuration

`~/.taskboard/config.json` is created on first run:

```json
{
  "data_dir": "~/.taskboard/data",
  "tmp_dir": "~/.taskboard/tmp",
  "port": 8765,
  "lang": "zh",
  "dsh_bin": "~/.dsh/app/node_modules/@deepseek-ai/dsh/lib/bin.js",
  "apps": {
    "doubao": { "label": "Doubao Work", "exe": "C:/path/to/DoubaoWork.exe" }
  }
}
```

- `data_dir` — where `tasks.json` (the board) and `agents.json` (last scan) live
- `tmp_dir` — where handoff files (`open-<id>.txt`) and launchers (`open-<id>.cmd`) are written
- `apps` — your own GUI agents; anything whose `exe` is missing is hidden
- `dsh_bin` — DeepSeek Harness entry point; omit it if you do not use that

Restart by double-clicking the shortcut.

## Switching agents without losing the thread

You get **file handoff**, not shared memory — no two agents share context, and no tool can fake that.

1. `Progress / Today / Next / Files / Log` on the card is the handoff note, stored in `tasks.json`
2. `Open` writes `tmp_dir/open-<id>.txt`: the note plus "read this first, then continue"
3. The new agent sees that path in its window and picks up exactly where the last one stopped
4. When it is done it writes `progress/today/next/status` back; refresh the board and it is in sync

To make handoff reliable, write the next action concretely — `"write chapter 20 to ch020.md, do not publish yet"` beats `"keep going"`.

## The data file

`tasks.json` is the single source of truth. Plain JSON, edit it by hand if you like:

```json
{
  "updated": "2026-12-05 17:40",
  "categories": ["Weekly update"],
  "tasks": [
    {
      "id": "novel",
      "title": "Daily novel chapter",
      "platform": "Writing platform",
      "status": "In progress",
      "progress": "17 chapters / 35k words shipped",
      "today": "Chapter 17 published",
      "next": "Publish chapter 18 tomorrow",
      "deadline": "2026-12-07",
      "files": "D:/work/novel",
      "agent": "pi",
      "star": true
    }
  ],
  "archived": []
}
```

If the file gets corrupted the server renames it to `.broken.json` and keeps running with an empty board — you never lose the ability to open it.

## Security

- Binds `127.0.0.1` only; nothing on your LAN can reach it
- Every write checks `Host` and `Origin`, so other websites cannot drive your board
- Task text is HTML-escaped before rendering (no XSS through task titles)
- Text going into `.cmd` launchers has `& | < > ^ % " \`` stripped (no command injection)
- `tasks.json` is written atomically under a lock — concurrent requests cannot corrupt it
- Deleted tasks move to `archived`; starred tasks cannot be deleted at all

## FAQ

**Does it work on macOS / Linux?**
Not yet — the launcher uses cmd/PowerShell/schtasks. The Python core is standard-library only, so a port is very doable.

**Can I sync across machines?**
Point `data_dir` at a cloud-synced folder. There is no other sync mechanism.

**Does it send anything to the internet?**
No. There are no outbound requests in the codebase.

**Why not Notion / Todoist?**
They do not know what "pi" or "Claude Code" is, and they cannot open the right window for you. That bridge is the whole point.

## Roadmap

- [ ] macOS / Linux support
- [ ] Drag and drop between groups
- [ ] Per-task log sidebar
- [ ] Import Claude Code / Codex session history into cards

## 中文说明

这是个只在本机跑的任务看板：把散落在 pi / Claude Code / Codex / Gemini CLI 等 agent 里的任务收成一张卡片墙，每张卡写着进度、今天做了什么、下一步，点「打开对话」直接进对应 agent 的窗口。换 agent 时用文件交接，进度不丢。只监听 `127.0.0.1`，不联网、不要账号。装法：Windows + Python 3.10+，双击 `dash-open.cmd`。

## Contributing

Issues, PRs and "this felt awkward when I used it" notes are all welcome. This started as a tool I wanted for myself, so real usage feedback is the most useful thing you can give.

## License

MIT © crewboard contributors
