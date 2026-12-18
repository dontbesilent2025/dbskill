#!/usr/bin/env python3
"""安装、检查或卸载 dbs-speed-up 的 Claude Code 状态栏。

  install_statusline.py check                 # 是否已安装
  install_statusline.py install [settings路径] # 默认 ~/.claude/settings.json；会改用户配置，先征得用户同意
  install_statusline.py uninstall [settings路径]

安装时备份原配置为 settings.json.bak-dbs-speed-up，原有状态栏命令记入
~/.cache/dbs-speed-up/previous-statusline.json，没有任务时照常显示原状态栏；卸载时恢复。
"""
import json
import shlex
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import progress  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "statusline.py"
MARK = "dbs-speed-up"
REFRESH_SECONDS = 5


def settings_path(args):
    return Path(args[0]).expanduser() if args else Path.home() / ".claude" / "settings.json"


def read(p: Path):
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8") or "{}")


def write(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def installed(data) -> bool:
    return MARK in str((data.get("statusLine") or {}).get("command", ""))


def current(data) -> bool:
    return str(SCRIPT) in str((data.get("statusLine") or {}).get("command", ""))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in {"check", "install", "uninstall"}:
        sys.exit(__doc__)
    action, p = sys.argv[1], settings_path(sys.argv[2:])
    data = read(p)
    prev_file = progress.state_dir() / "previous-statusline.json"
    if action == "check":
        print("已安装" if installed(data) else "未安装", p)
        return
    if action == "install":
        if installed(data) and current(data):
            print("已安装，无需重复", p)
            return
        if installed(data):
            old = {}
            print("Skill 位置变了，更新状态栏脚本路径", p)
        else:
            if p.exists():
                shutil.copy2(p, p.with_name(p.name + ".bak-dbs-speed-up"))
            old = data.get("statusLine") or {}
            prev_file.parent.mkdir(parents=True, exist_ok=True)
            prev_file.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        python = shutil.which("python3") or shutil.which("python") or "python3"
        data["statusLine"] = {"type": "command",
                              "command": f"{shlex.quote(python)} {shlex.quote(str(SCRIPT))}",
                              "padding": old.get("padding", 0),
                              "refreshInterval": REFRESH_SECONDS}
        write(p, data)
        print("已安装", p)
        return
    if not installed(data):
        print("未安装，无需卸载", p)
        return
    try:
        old = json.loads(prev_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    if old:
        data["statusLine"] = old
    else:
        data.pop("statusLine", None)
    write(p, data)
    print("已卸载并恢复原状态栏" if old else "已卸载", p)


if __name__ == "__main__":
    main()
