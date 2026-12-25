#!/usr/bin/env python3
"""dbs-speed-up 进度记录与绘制。

进度存在 ~/.cache/dbs-speed-up/<会话编号>.json，会话编号取环境变量
CLAUDE_CODE_SESSION_ID，取不到时用 default。状态栏脚本按同一个编号读取。

用法：
  progress.py start "<任务名>" "子任务A:权重" "子任务B:权重" ...   # 串行时一个步骤一条；权重可省略，默认平均
  progress.py update "<子任务>" <百分比> ["一句话说明"]
  progress.py render [--heartbeat]      # 输出代码块进度条正文（不含 ``` 围栏）
  progress.py plan                      # 输出桌面版任务清单用的条目（JSON）
  progress.py line                      # 输出一行进度，给状态栏用
  progress.py finish                    # 标记全部结束
  progress.py clear                     # 删除进度文件
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

WIDTH = 20
BEIJING = timezone(timedelta(hours=8))


def state_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "dbs-speed-up"


def session_id() -> str:
    return os.environ.get("DBS_SPEED_UP_SESSION") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "default"


def state_path(sid: str = "") -> Path:
    return state_dir() / f"{sid or session_id()}.json"


def load(sid: str = ""):
    p = state_path(sid)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(state) -> None:
    p = state_path(state.get("session", ""))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def hm(ts: float) -> str:
    return datetime.fromtimestamp(ts, BEIJING).strftime("%H:%M")


def bar(pct: float, width: int = WIDTH) -> str:
    filled = int(round(max(0.0, min(100.0, pct)) / 100 * width))
    return "█" * filled + "░" * (width - filled)


def total(state) -> float:
    tasks = state["tasks"]
    weight_sum = sum(t["weight"] for t in tasks) or 1
    return sum(t["pct"] * t["weight"] for t in tasks) / weight_sum


def display_width(text: str) -> int:
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)


def pad(text: str, width: int) -> str:
    return text + " " * max(0, width - display_width(text))


def cmd_start(args):
    if not args:
        sys.exit("用法：progress.py start \"<任务名>\" \"子任务:权重\" ...")
    name, specs = args[0], args[1:] or [args[0]]
    tasks = []
    for spec in specs:
        label, _, w = spec.rpartition(":") if ":" in spec else (spec, "", "")
        try:
            weight = float(w) if w else 1.0
        except ValueError:
            label, weight = spec, 1.0
        tasks.append({"name": label or spec, "weight": weight, "pct": 0.0, "stage": "等待开始"})
    now = time.time()
    state = {"session": session_id(), "name": name, "tasks": tasks, "started": now,
             "last_progress": now, "last_note": "已开始", "last_task": "", "last_render": 0,
             "finished": False}
    save(state)
    print(state_path())


def cmd_update(args):
    state = load()
    if not state or len(args) < 2:
        sys.exit("用法：progress.py update \"<子任务>\" <百分比> [\"说明\"]（先运行 start）")
    label, note = args[0], " ".join(args[2:])
    try:
        pct = float(args[1].strip().rstrip("%％"))
    except ValueError:
        sys.exit(f"百分比要是数字，例如 60 或 60%，收到的是：{args[1]}")
    task = next((t for t in state["tasks"] if t["name"] == label), None)
    if task is None:
        names = "、".join(t["name"] for t in state["tasks"])
        sys.exit(f"没有叫「{label}」的子任务。现有子任务：{names}。子任务名要和 start 时完全一致")
    task["pct"] = max(0.0, min(100.0, pct))
    task["stage"] = "已完成" if task["pct"] >= 100 else (note or task["stage"])
    state.update(last_progress=time.time(), last_note=note or task["stage"], last_task=label)
    save(state)


def cmd_render(args):
    state = load()
    if not state:
        sys.exit("没有进行中的任务（先运行 start）")
    now = time.time()
    lines = []
    if "--heartbeat" in args and state["last_progress"] <= state.get("last_render", 0):
        minutes = int((now - state["started"]) // 60)
        lines.append(f"{hm(now)} 无新进展，任务仍在运行，已运行 {minutes} 分钟")
        lines.append("")
    tasks = state["tasks"]
    if len(tasks) == 1:
        t = tasks[0]
        lines.append(f"{state['name']}  {bar(t['pct'])} {t['pct']:3.0f}%")
        lines.append(f"当前：{t['stage']}")
    else:
        label_w = max(display_width("总进度"), *(display_width(t["name"]) for t in tasks)) + 2
        lines.append(f"{pad('总进度', label_w)}{bar(total(state))} {total(state):3.0f}%")
        lines.append("")
        for t in tasks:
            lines.append(f"{pad(t['name'], label_w)}{bar(t['pct'])} {t['pct']:3.0f}%  {t['stage']}")
    who = f"{state['last_task']} " if state.get("last_task") else ""
    lines.append("")
    lines.append(f"最近进展：{hm(state['last_progress'])} {who}{state['last_note']}".rstrip())
    state["last_render"] = now
    save(state)
    print("\n".join(lines))


def cmd_plan(_args):
    state = load()
    if not state:
        sys.exit("没有进行中的任务（先运行 start）")
    items, active = [], None
    for t in state["tasks"]:
        status = "completed" if t["pct"] >= 100 else "pending"
        items.append({"content": f"{t['name']}｜{t['pct']:.0f}%｜{t['stage']}", "status": status})
    pending = [i for i, it in enumerate(items) if it["status"] == "pending"]
    if pending:
        latest = next((i for i, t in enumerate(state["tasks"]) if t["name"] == state.get("last_task") and i in pending), pending[0])
        items[latest]["status"] = "in_progress"
    print(json.dumps(items, ensure_ascii=False))


def line_for(state) -> str:
    if not state:
        return ""
    pct = total(state)
    done = sum(1 for t in state["tasks"] if t["pct"] >= 100)
    head = "✓" if state.get("finished") or done == len(state["tasks"]) else "⏳"
    return (f"{head} {state['name']} {bar(pct, 16)} {pct:.0f}%"
            f" │ {done}/{len(state['tasks'])} 完成 │ 最近 {hm(state['last_progress'])} {state['last_note']}")[:160]


def cmd_line(_args):
    print(line_for(load()))


def cmd_finish(_args):
    state = load()
    if state:
        for t in state["tasks"]:
            t["pct"], t["stage"] = 100.0, "已完成"
        state.update(finished=True, last_progress=time.time(), last_note="全部完成")
        save(state)


def cmd_clear(_args):
    p = state_path()
    if p.exists():
        p.unlink()


COMMANDS = {"start": cmd_start, "update": cmd_update, "render": cmd_render, "plan": cmd_plan,
            "line": cmd_line, "finish": cmd_finish, "clear": cmd_clear}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
