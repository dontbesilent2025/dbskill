#!/usr/bin/env python3
"""飞书拉取：替只用飞书、不用 Agent 的同事，把商量好的飞书内容拉进共享盘。只用标准库。

在当「服务器」的那台电脑上运行，需要飞书官方命令行 lark-cli 已登录（环境变量 LARK_CLI 可指定路径）。
拉什么由使用者和同事商量后登记，登记的内容自动加进收录名单；拉下来的文字照样过屏蔽词和敏感信息检查，
写进「00-收件箱/{同事}/飞书/」。只读飞书，不发消息、不改文档。

用法：
  feishu_pull.py add --person 名字 --type chat --target oc_xxx --label 群名 [--as user|bot]
  feishu_pull.py add --person 名字 --type doc --target 文档链接 --label 文档名 [--as user|bot]
  feishu_pull.py add --person 名字 --type custom --label 名称 --args "calendar +agenda"
                                         其他只读命令（日历、多维表格、妙记等），只接受 list/get/fetch/search 类
  feishu_pull.py list                    查看拉取清单和上次拉到哪
  feishu_pull.py remove 编号             移出拉取清单
  feishu_pull.py run [--only 编号] [--dry-run]
                                         拉一次：群消息只拉上次之后的新消息，文档只在内容变了时收
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drive  # noqa: E402

die = drive.die
TYPES = {"chat": "群消息", "doc": "云文档", "custom": "其他只读命令"}
READ_VERBS = re.compile(r"^\+?[a-z\-]*(list|get|fetch|search|agenda|query|mget|detail|read)[a-z\-]*$")
WRITE_WORDS = re.compile(r"(create|update|delete|send|edit|remove|revert|upload|reply|add|cancel|join|insert|patch|set|apply|write|overwrite)")


def lark() -> str:
    return os.environ.get("LARK_CLI", "lark-cli")


def state_path(root: Path) -> Path:
    return root / ".team-drive" / "飞书拉取记录.json"


def load_state(root: Path) -> dict:
    f = state_path(root)
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}


def check_custom(args_str: str) -> list[str]:
    parts = shlex.split(args_str)
    if len(parts) < 2:
        die("--args 至少写「领域 命令」，例如 calendar +agenda")
    cmd = parts[1]
    if "--yes" in parts or WRITE_WORDS.search(cmd) or not READ_VERBS.match(cmd):
        die(f"「{cmd}」不像只读命令。飞书拉取只接受 list、get、fetch、search 这类只读命令。")
    return parts


def build(src: dict, since: str | None, until: str) -> list[str]:
    ident = ["--as", src.get("as", "user")]
    if src["type"] == "chat":
        cmd = [lark(), "im", "+chat-messages-list", "--chat-id", src["target"], "--order", "asc", "--page-all",
               "--no-reactions", "--format", "json", "--end", until] + ident
        return cmd + (["--start", since] if since else [])
    if src["type"] == "doc":
        return [lark(), "docs", "+fetch", "--doc", src["target"], "--doc-format", "markdown"] + ident
    return [lark()] + check_custom(src["args"]) + ident


def find_list(obj):
    """在 lark-cli 的 JSON 里找消息列表。"""
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
        return obj
    if isinstance(obj, dict):
        for k in ("messages", "items", "data"):
            if k in obj:
                r = find_list(obj[k])
                if r is not None:
                    return r
    return None


def text_of(v) -> str:
    if isinstance(v, str):
        try:
            return text_of(json.loads(v)) if v.strip().startswith(("{", "[")) else v
        except json.JSONDecodeError:
            return v
    if isinstance(v, dict):
        for k in ("text", "content", "title"):
            if k in v:
                return text_of(v[k])
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return " ".join(text_of(x) for x in v)
    return "" if v is None else str(v)


def fmt_time(v) -> str:
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        n = int(v)
        n = n / 1000 if n > 10**11 else n
        return dt.datetime.fromtimestamp(n).strftime("%Y-%m-%d %H:%M")
    return str(v or "")[:16]


def messages_md(raw: str, label: str) -> tuple[str, int]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw, raw.count("\n")
    msgs = find_list(data) or []
    lines = [f"# 飞书群「{label}」", ""]
    for m in msgs:
        snd = m.get("sender")
        who = (snd.get("name") or snd.get("sender_name") or snd.get("id")) if isinstance(snd, dict) else (m.get("sender_name") or snd or "未知")
        when = fmt_time(m.get("create_time") or m.get("time") or m.get("created_at"))
        body = text_of(m.get("content") or m.get("body") or m.get("text") or "")
        lines.append(f"- {when} {who}：{body.strip()}")
    return "\n".join(lines) + "\n", len(msgs)


def doc_md(raw: str) -> str:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    for path in (("data", "markdown"), ("data", "content"), ("markdown",), ("content",)):
        cur = data
        for k in path:
            cur = cur.get(k) if isinstance(cur, dict) else None
        if isinstance(cur, str):
            return cur
    return json.dumps(data, ensure_ascii=False, indent=2)


def cmd_add(args) -> None:
    root = drive.drive_root()
    team = drive.load_team(root)
    p = drive.person(team, args.person)
    if args.type not in TYPES:
        die(f"--type 只能是：{'、'.join(TYPES)}")
    if args.type in ("chat", "doc") and not args.target:
        die("群消息写 --target 群 ID（oc_ 开头），云文档写 --target 文档链接。")
    if args.type == "custom":
        if not args.args:
            die("其他只读命令要写 --args。")
        check_custom(args.args)
    if p["mode"] != "feishu":
        print(f"提示：{p['name']} 自己用 Agent，一般由他自己推。仍然登记。")
    n = max([int(s["id"][1:]) for s in team["feishu_sources"]] + [0]) + 1
    src = {"id": f"F{n:02d}", "person": p["name"], "type": args.type, "label": args.label.strip(), "as": args.as_,
           "target": args.target, "args": args.args, "added_at": drive.now()}
    team["feishu_sources"].append(src)
    allow = team["allow"].setdefault("飞书", [])
    if src["label"] not in allow:
        allow.append(src["label"])
    drive.save_team(root, team)
    drive.log_line(root, f"飞书拉取清单加入 {src['id']}：{p['name']} 的{TYPES[args.type]}「{src['label']}」")
    print(f"已登记 {src['id']}：{p['name']} 的{TYPES[args.type]}「{src['label']}」，已加进飞书收录名单。")


def cmd_list(args) -> None:
    root = drive.drive_root()
    team = drive.load_team(root)
    state = load_state(root)
    if not team["feishu_sources"]:
        print("拉取清单是空的。先和同事商量拉哪些群、哪些文档，再用 add 登记。")
    for s in team["feishu_sources"]:
        st = state.get(s["id"], {})
        print(f"- {s['id']} {s['person']} 的{TYPES[s['type']]}「{s['label']}」｜上次：{st.get('at', '还没拉过')}")


def cmd_remove(args) -> None:
    root = drive.drive_root()
    team = drive.load_team(root)
    keep = [s for s in team["feishu_sources"] if s["id"] != args.id.upper()]
    if len(keep) == len(team["feishu_sources"]):
        die(f"清单里没有 {args.id}")
    team["feishu_sources"] = keep
    drive.save_team(root, team)
    drive.log_line(root, f"飞书拉取清单移出 {args.id.upper()}")
    print(f"已移出 {args.id.upper()}。已经拉进盘的内容不动。")


def cmd_run(args) -> None:
    root = drive.drive_root()
    team = drive.load_team(root)
    who = drive.need_me(team, args.me)
    state = load_state(root)
    srcs = [s for s in team["feishu_sources"] if not args.only or s["id"] == args.only.upper()]
    if not srcs:
        die("没有要拉的内容。先用 add 登记。")
    until = dt.datetime.now().astimezone().replace(microsecond=0).isoformat()
    failed = 0
    for s in srcs:
        st = state.get(s["id"], {})
        cmd = build(s, st.get("until"), until)
        if args.dry_run:
            print(f"（预演）{s['id']}：{' '.join(shlex.quote(c) for c in cmd)}")
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except FileNotFoundError:
            die("找不到 lark-cli。先安装飞书官方命令行并登录，或用环境变量 LARK_CLI 指定路径。")
        except subprocess.TimeoutExpired:
            print(f"{s['id']}「{s['label']}」：超时，下次再拉。")
            failed += 1
            continue
        if r.returncode != 0:
            print(f"{s['id']}「{s['label']}」：lark-cli 报错，这条没拉：{(r.stderr or r.stdout).strip()[:300]}")
            failed += 1
            continue
        if s["type"] == "chat":
            text, n = messages_md(r.stdout, s["label"])
            if n == 0:
                print(f"{s['id']}「{s['label']}」：没有新消息。")
                state[s["id"]] = {"at": drive.now(), "until": until}
                continue
            name = "群消息.md"
        elif s["type"] == "doc":
            text, name = doc_md(r.stdout), "文档.md"
        else:
            text, name = r.stdout, "结果.md"
        digest = hashlib.sha256(text.encode()).hexdigest()
        if s["type"] != "chat" and digest == st.get("sha256"):
            print(f"{s['id']}「{s['label']}」：内容没变，不重复收。")
            state[s["id"]] = {**st, "at": drive.now()}
            continue
        try:
            dest = drive.ingest_text(root, team, who, s["person"], "飞书", s["label"], name, text, do_mask=True)
        except SystemExit as e:
            print(f"{s['id']}「{s['label']}」：{e}")
            failed += 1
            continue
        state[s["id"]] = {"at": drive.now(), "until": until, "sha256": digest}
        print(f"{s['id']}「{s['label']}」：已收入 {dest.relative_to(root)}")
    if not args.dry_run:
        drive.write_atomic(state_path(root), drive.dump(state))
    if failed:
        sys.exit(f"{failed} 条没拉成，见上面的原因。")


def main() -> None:
    ap = argparse.ArgumentParser(description="飞书拉取")
    ap.add_argument("--me", help="临时指定我是谁")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add"); p.add_argument("--person", required=True); p.add_argument("--type", required=True)
    p.add_argument("--target"); p.add_argument("--label", required=True); p.add_argument("--args")
    p.add_argument("--as", dest="as_", choices=["user", "bot"], default="user")
    sub.add_parser("list")
    p = sub.add_parser("remove"); p.add_argument("id")
    p = sub.add_parser("run"); p.add_argument("--only"); p.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    {"add": cmd_add, "list": cmd_list, "remove": cmd_remove, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
