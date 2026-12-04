#!/usr/bin/env python3
"""团队待办：共享盘里全队共用的一份待办。只用标准库。

数据在共享盘的「团队待办/待办.json」，每次写入后在同目录生成只读的「待办.md」。
成员来自共享盘的 团队盘.json；共享盘位置和「我是谁」与 drive.py 共用同一份本机设置。

规则：
- 谁都能给谁派活，包括员工派给老板；
- 状态只有负责人能改。负责人只用飞书（团队盘.json 里 mode=feishu）时，替他跑 Agent 的人可以用
  --for 名字 --evidence 依据 代改，依据写他在飞书里怎么说的，记进历史；
- 不想接的活可以退回给派出人；
- 完成超过 7 天的条目归档到「团队待办/已完成/YYYY-MM.json」。

用法：
  todo.py init                                   第一次用时新建待办数据
  todo.py show [--peek]                          按「我」的视角列出全部；默认把派给我的新委派移到待做
  todo.py add 标题 [--owner 名字] [--due YYYY-MM-DD] [--note 说明]
  todo.py update 编号 [--status 待做|在做|卡住] [--note 说明] [--due 日期|无] [--title 新标题] [--for 名字 --evidence 依据]
  todo.py done 编号 [--note 说明] [--drop] [--for 名字 --evidence 依据]
  todo.py return 编号 --note 原因 [--for 名字 --evidence 依据]
  todo.py history [--days 3]                     最近几天谁改了什么
  todo.py archive [--days 7]
  todo.py render                                 只重新生成 待办.md
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drive  # noqa: E402

VERSION = 1
STATUS = {"new": "新委派", "todo": "待做", "doing": "在做", "blocked": "卡住", "done": "完成"}
CN2STATUS = {v: k for k, v in STATUS.items()}
OPEN = ["new", "doing", "todo", "blocked"]
die, now, today, dump, write_atomic = drive.die, drive.now, drive.today, drive.dump, drive.write_atomic


def data_path(root: Path) -> Path:
    return root / "团队待办" / "待办.json"


class Board:
    def __init__(self, root: Path):
        self.root = root
        self.path = data_path(root)
        self.team = drive.load_team(root)
        self.data: dict = {}

    @property
    def people(self) -> list[str]:
        return drive.names(self.team)

    @property
    def items(self) -> list[dict]:
        return self.data["items"]

    def load(self) -> "Board":
        clash = drive.conflict_copies(self.path)
        if clash:
            die(f"发现同步冲突副本：{'、'.join(clash)}。两边同时改过待办，先停下，请使用者合并。")
        if not self.path.is_file():
            die("还没有待办数据。第一次用先运行：todo.py init")
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            die(f"待办.json 不是合法的 JSON（第 {e.lineno} 行），脚本不自己修。")
        if self.data.get("version") != VERSION or not isinstance(self.data.get("items"), list):
            die("待办.json 格式不对，脚本不自己修。")
        return self

    def save(self, who: str) -> None:
        if self.path.is_file():
            disk = json.loads(self.path.read_text(encoding="utf-8")).get("rev")
            if disk != self.data["rev"]:
                die("刚才这一会儿别人改过待办，这次没写入。重新运行同一条命令即可。")
        self.data["rev"] += 1
        self.data["updated_at"], self.data["updated_by"] = now(), who
        write_atomic(self.path, dump(self.data))
        write_atomic(self.path.with_suffix(".md"), render_md(self.data, self.people))

    def get(self, tid: str) -> dict:
        t = tid.upper().lstrip("T")
        if not t.isdigit():
            die(f"编号写成 T001 这样：{tid}")
        tid = f"T{int(t):03d}"
        for it in self.items:
            if it["id"] == tid:
                return it
        die(f"找不到 {tid}。先运行 show 看现有编号。")

    def person(self, name: str) -> str:
        return drive.person(self.team, name)["name"]

    def mode(self, name: str) -> str:
        return drive.person(self.team, name)["mode"]


def log(it: dict, who: str, action: str) -> None:
    it["updated_at"] = now()
    it["history"].append({"at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "by": who, "action": action})


def note(it: dict, who: str, text: str) -> None:
    it["notes"].append({"at": now(), "by": who, "text": text.strip()})


def check_date(s: str) -> str:
    try:
        return dt.date.fromisoformat(s).isoformat()
    except ValueError:
        die(f"日期写成 YYYY-MM-DD：{s}")


def acting(board: Board, args) -> tuple[str, str]:
    """返回 (以谁的身份改, 历史里记谁)。--for 只能代只用飞书的成员，必须写依据。"""
    me = drive.need_me(board.team, args.me)
    if not getattr(args, "for_", None):
        return me, me
    target = board.person(args.for_)
    if board.mode(target) != "feishu":
        die(f"{target} 自己用 Agent，状态由他自己改，不能代改。")
    if not args.evidence:
        die("代改要写 --evidence：他在飞书里怎么说的、哪天说的。")
    return target, f"{me}（代 {target}，依据：{args.evidence.strip()}）"


def source(it: dict, who: str | None) -> str:
    if it["created_by"] == it["owner"]:
        return "自己记的"
    return "我派的" if it["created_by"] == who else f"派自 {it['created_by']}"


def render_md(data: dict, people: list[str]) -> str:
    out = [f"# 团队待办", "",
           "> 本文件由 todo.py 根据同目录的 `待办.json` 自动生成，只供阅读，手改会被覆盖。",
           f"> 最后更新：{data.get('updated_at', '')} · {data.get('updated_by', '')}", ""]

    def line(it):
        bits = [f"**{it['id']}** {it['title']}", source(it, None), f"{it['created_at'][:10]} 记"]
        if it["due"]:
            bits.append(f"截止 {it['due']}")
        if it["status"] == "done":
            bits.insert(1, f"负责 {it['owner']}")
            bits.append(("不做了 " if it["dropped"] else "完成 ") + (it["done_at"] or ""))
        rows = [f"- [{'x' if it['status'] == 'done' else ' '}] " + " ｜ ".join(bits)]
        return rows + [f"  - {n['at'][:10]} {n['by']}：{n['text']}" for n in it["notes"]]

    for p in people:
        out += [f"## {p}", ""]
        for st in OPEN:
            rows = sorted((i for i in data["items"] if i["owner"] == p and i["status"] == st), key=lambda i: (i["due"] or "9999", i["id"]))
            out += [f"### {STATUS[st]}（{len(rows)}）", ""]
            for i in rows:
                out += line(i)
            if rows:
                out.append("")
    out += ["## 最近完成", ""]
    for i in sorted((i for i in data["items"] if i["status"] == "done"), key=lambda i: (i["done_at"] or "", i["id"]), reverse=True):
        out += line(i)
    return "\n".join(out).rstrip() + "\n"


def fmt(it: dict, who: str, show_owner=False) -> str:
    bits = [f"{it['id']} {it['title']}"]
    bits.append(f"在 {it['owner']} 那里：{STATUS[it['status']]}" + ("（不做了）" if it["dropped"] else "") if show_owner else source(it, who))
    if it["due"]:
        bits.append(f"截止 {it['due']}" + ("（已过期）" if it["due"] < today() and it["status"] != "done" else ""))
    s = "- " + " ｜ ".join(bits)
    if it["notes"]:
        n = it["notes"][-1]
        s += f"\n    最新说明：{n['at']} {n['by']}：{n['text']}"
    return s


def cmd_init(root: Path, args) -> None:
    path = data_path(root)
    drive.load_team(root)
    if path.exists():
        die(f"待办数据已存在：{path}，不覆盖。")
    who = drive.need_me(drive.load_team(root), args.me)
    data = {"version": VERSION, "next_id": 1, "rev": 1, "updated_at": now(), "updated_by": who, "items": []}
    write_atomic(path, dump(data))
    write_atomic(path.with_suffix(".md"), render_md(data, drive.names(drive.load_team(root))))
    print(f"已新建：{path}")


def cmd_show(board: Board, args) -> None:
    who = drive.need_me(board.team, args.me)
    print(f"待办数据：{board.path}；我是 {who}\n")

    def block(title, rows, **kw):
        print(f"## {title}（{len(rows)}）")
        for r in sorted(rows, key=lambda i: (i["due"] or "9999", i["id"])):
            print(fmt(r, who, **kw))
        print("- 无\n" if not rows else "")

    def of(p, st):
        return [i for i in board.items if i["owner"] == p and i["status"] == st]

    new = of(who, "new")
    block("新派给我的", new)
    for st, t in (("doing", "我在做"), ("todo", "我待做"), ("blocked", "我卡住的")):
        block(t, of(who, st))
    for o in (p for p in board.people if p != who):
        for st in OPEN:
            if of(o, st):
                block(f"{o} {STATUS[st]}", of(o, st))
    block("我派出去、还没完成的", [i for i in board.items if i["created_by"] == who and i["owner"] != who and i["status"] != "done"], show_owner=True)
    week = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    block("最近 7 天完成", [i for i in board.items if i["status"] == "done" and (i["done_at"] or "") >= week], show_owner=True)
    if new and not args.peek:
        for i in new:
            i["status"] = "todo"
            log(i, who, "看到新委派，移到待做")
        board.save(who)
        print(f"已把 {len(new)} 件新委派移到「我待做」。")


def cmd_add(board: Board, args) -> None:
    who = drive.need_me(board.team, args.me)
    owner = board.person(args.owner) if args.owner else who
    tid = f"T{board.data['next_id']:03d}"
    board.data["next_id"] += 1
    st = "todo" if owner == who else "new"
    it = {"id": tid, "title": args.title.strip(), "owner": owner, "created_by": who, "status": st,
          "due": check_date(args.due) if args.due else None, "created_at": now(), "updated_at": now(),
          "done_at": None, "dropped": False, "notes": [], "history": []}
    log(it, who, f"派给 {owner}" if owner != who else "新建")
    if args.note:
        note(it, who, args.note)
    board.items.append(it)
    board.save(who)
    tip = "（他只用飞书：把这件事转告他，或等飞书拉取时他会看到阅读版）" if owner != who and board.mode(owner) == "feishu" else ""
    print(f"已加 {tid}「{it['title']}」到 {owner} 的「{STATUS[st]}」。{tip}")


def cmd_update(board: Board, args) -> None:
    owner_as, by = acting(board, args)
    it = board.get(args.id)
    if it["status"] == "done":
        die(f"{it['id']} 已完成。要重新打开，新建一条。")
    changes = []
    if args.status:
        if it["owner"] != owner_as:
            die(f"{it['id']} 由 {it['owner']} 负责，状态只能由 {it['owner']} 改；你可以只写 --note。")
        it["status"] = CN2STATUS.get(args.status, args.status)
        changes.append(f"改为{STATUS[it['status']]}")
    if args.title:
        it["title"] = args.title.strip(); changes.append("改了标题")
    if args.due:
        it["due"] = None if args.due == "无" else check_date(args.due); changes.append(f"截止改为 {args.due}")
    if args.note:
        note(it, by, args.note); changes.append("加了说明")
    if not changes:
        die("没有要改的内容。")
    log(it, by, "，".join(changes))
    board.save(by)
    print(f"{it['id']}「{it['title']}」：{'，'.join(changes)}。")


def cmd_done(board: Board, args) -> None:
    owner_as, by = acting(board, args)
    it = board.get(args.id)
    if it["status"] == "done":
        die(f"{it['id']} 已经完成。")
    if owner_as not in (it["owner"], it["created_by"]):
        die(f"{it['id']} 由 {it['owner']} 负责，只有 {it['owner']} 或派出人能标完成。")
    it["status"], it["done_at"], it["dropped"] = "done", today(), bool(args.drop)
    if args.note:
        note(it, by, args.note)
    log(it, by, "标为不做了" if args.drop else "标为完成")
    board.save(by)
    print(f"{it['id']}「{it['title']}」已{'标为不做了' if args.drop else '完成'}。")


def cmd_return(board: Board, args) -> None:
    owner_as, by = acting(board, args)
    it = board.get(args.id)
    frm = it["created_by"]
    if it["owner"] != owner_as or frm == owner_as or it["status"] == "done":
        die(f"{it['id']} 不是别人派给 {owner_as}、还没完成的事，不能退回。")
    it["owner"], it["status"] = frm, "todo"
    note(it, by, "退回：" + args.note)
    log(it, by, f"退回给 {frm}")
    board.save(by)
    print(f"{it['id']}「{it['title']}」已退回给 {frm}。")


def cmd_history(board: Board, args) -> None:
    since = (dt.datetime.now() - dt.timedelta(days=args.days)).strftime("%Y-%m-%d %H:%M")
    rows = sorted(((h["at"], h["by"], it["id"], it["title"], h["action"]) for it in board.items for h in it["history"] if h["at"] >= since), reverse=True)
    print(f"最近 {args.days} 天的改动（{len(rows)} 条）：")
    for at, by, tid, title, action in rows:
        print(f"- {at} {by}：{tid}「{title}」{action}")


def cmd_archive(board: Board, args) -> None:
    who = drive.need_me(board.team, args.me)
    cut = (dt.date.today() - dt.timedelta(days=args.days)).isoformat()
    old = [i for i in board.items if i["status"] == "done" and (i["done_at"] or "9999") < cut]
    if not old:
        print(f"没有完成超过 {args.days} 天的条目。")
        return
    arch = board.path.parent / "已完成"
    by_month: dict[str, list] = {}
    for i in old:
        by_month.setdefault(i["done_at"][:7], []).append(i)
    for month, rows in by_month.items():
        f = arch / f"{month}.json"
        doc = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {"version": VERSION, "month": month, "items": []}
        doc["items"] += rows
        write_atomic(f, dump(doc))
    board.data["items"] = [i for i in board.items if i not in old]
    board.save(who)
    print(f"已归档 {len(old)} 条到 {arch}")


def main() -> None:
    ap = argparse.ArgumentParser(description="团队待办")
    ap.add_argument("--me", help="临时指定我是谁")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init"); sub.add_parser("render")
    p = sub.add_parser("show"); p.add_argument("--peek", action="store_true")
    p = sub.add_parser("add"); p.add_argument("title"); p.add_argument("--owner"); p.add_argument("--due"); p.add_argument("--note")

    def proxy(p):
        p.add_argument("--for", dest="for_"); p.add_argument("--evidence")
    p = sub.add_parser("update"); p.add_argument("id"); p.add_argument("--status", choices=["待做", "在做", "卡住", "todo", "doing", "blocked"])
    p.add_argument("--note"); p.add_argument("--title"); p.add_argument("--due"); proxy(p)
    p = sub.add_parser("done"); p.add_argument("id"); p.add_argument("--note"); p.add_argument("--drop", action="store_true"); proxy(p)
    p = sub.add_parser("return"); p.add_argument("id"); p.add_argument("--note", required=True); proxy(p)
    p = sub.add_parser("history"); p.add_argument("--days", type=int, default=3)
    p = sub.add_parser("archive"); p.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    root = drive.drive_root()
    if args.cmd == "init":
        return cmd_init(root, args)
    board = Board(root).load()
    if args.cmd == "render":
        write_atomic(board.path.with_suffix(".md"), render_md(board.data, board.people))
        print("已重新生成 待办.md")
        return
    {"show": cmd_show, "add": cmd_add, "update": cmd_update, "done": cmd_done, "return": cmd_return,
     "history": cmd_history, "archive": cmd_archive}[args.cmd](board, args)


if __name__ == "__main__":
    main()
