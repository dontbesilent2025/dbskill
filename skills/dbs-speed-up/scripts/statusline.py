#!/usr/bin/env python3
"""Claude Code 状态栏：有进行中的 dbs-speed-up 任务时，在输入框下方显示总进度条。

Claude Code 通过标准输入传入 JSON（含 session_id）。按 session_id 读取 progress.py 写的进度文件；
没有任务时，转交安装前原有的状态栏命令（如有），否则不输出。
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import progress  # noqa: E402

GREEN, DIM, RESET = "\033[32m", "\033[2m", "\033[0m"
SHOW_FINISHED_SECONDS = 600


def previous_command():
    p = progress.state_dir() / "previous-statusline.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("command")
    except (OSError, ValueError, AttributeError):
        return None


def main():
    raw = sys.stdin.read()
    try:
        info = json.loads(raw) if raw.strip() else {}
    except ValueError:
        info = {}
    state = progress.load(info.get("session_id", ""))
    if state and state.get("finished") and time.time() - state["last_progress"] > SHOW_FINISHED_SECONDS:
        state = None
    if state:
        print(f"{GREEN}{progress.line_for(state)}{RESET}")
        if len(state["tasks"]) > 1:
            parts = [f"{t['name']} {t['pct']:.0f}%" for t in state["tasks"]]
            print(f"{DIM}{'  ·  '.join(parts)}{RESET}")
        return
    cmd = previous_command()
    if cmd:
        try:
            out = subprocess.run(cmd, shell=True, input=raw, capture_output=True, text=True, timeout=5)
            sys.stdout.write(out.stdout)
        except (OSError, subprocess.SubprocessError):
            pass


if __name__ == "__main__":
    main()
