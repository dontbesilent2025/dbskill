#!/usr/bin/env python3
"""团队共享盘：搭建目录、登记成员和收录名单、把过滤后的工作内容收进共享盘。只用标准库。

共享盘是任何能在几台电脑之间同步的文件夹（iCloud、坚果云、Dropbox、OneDrive、NAS 都行）。
这台电脑上的设置存在 ~/.config/team-drive/config.json：{"drive": 共享盘路径, "me": 我的名字}；
环境变量 TEAM_DRIVE、TEAM_DRIVE_ME 可以临时覆盖。

用法：
  drive.py setup --drive 路径 --me 名字          记下这台电脑用哪个共享盘、我是谁
  drive.py where                                 显示共享盘位置、我是谁
  drive.py init --team 团队名 --person 名字:agent --person 名字:feishu ...
                                                 在共享盘里建目录、规则文件和成员表（已有就不覆盖）
  drive.py people [--add 名字 --mode agent|feishu]
                                                 查看或加成员；agent=自己用 Agent 推，feishu=只用飞书、由别人拉
  drive.py allow 来源 名称 [--remove]            把一个群、一个人、一个文件夹加进（或移出）收录名单
  drive.py allow --show                          查看收录名单和屏蔽词
  drive.py block 词 [--remove]                   加（或删）屏蔽词：内容里出现就不收
  drive.py ingest 文件或文件夹... --source 来源 --label 名称 [--from 名字] [--mask] [--dry-run]
                                                 过滤后收进「00-收件箱/{名字}/{来源}/」
  drive.py inbox                                 列出收件箱里还没归位的文件
  drive.py file 收件箱里的文件 --to 目标目录 [--note 说明]
                                                 把收件箱里的文件归到项目目录，记进整理记录
  drive.py check                                 检查目录、冲突副本、收件箱积压
来源只能是：微信、企业微信、飞书、录音、AI对话、社交媒体、文件、其他。
"""

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from pathlib import Path

VERSION = 1
TEAM_FILE = "团队盘.json"
SOURCES = ["微信", "企业微信", "飞书", "录音", "AI对话", "社交媒体", "文件", "其他"]
MODES = {"agent": "自己用 Agent 推", "feishu": "只用飞书，由别人拉"}
INBOX = "00-收件箱"
LAYOUT = [INBOX, "项目", "团队资料", "团队待办", "整理记录", ".team-drive"]
TEXT_EXT = {".txt", ".md", ".json", ".jsonl", ".csv", ".srt", ".vtt", ".html", ".htm", ".log", ".xml", ".yaml", ".yml"}
PROTECTED = {"团队待办", ".team-drive", "整理记录"}


def die(msg: str) -> None:
    sys.exit(msg)


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def today() -> str:
    return dt.date.today().isoformat()


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


# ---------- 这台电脑的设置 ----------

def config_file() -> Path:
    return Path(os.environ.get("TEAM_DRIVE_CONFIG", Path.home() / ".config" / "team-drive" / "config.json"))


def machine_config() -> dict:
    f = config_file()
    if f.is_file():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            die(f"{f} 不是合法的 JSON。删掉后重新运行 setup。")
    return {}


def drive_root(required: bool = True) -> Path | None:
    p = os.environ.get("TEAM_DRIVE") or machine_config().get("drive")
    if not p:
        if required:
            die("还不知道共享盘在哪。问使用者后运行：drive.py setup --drive 共享盘路径 --me 名字")
        return None
    root = Path(p).expanduser()
    if required and not root.is_dir():
        die(f"共享盘文件夹不存在或还没同步到本机：{root}")
    return root


def whoami() -> str | None:
    return (os.environ.get("TEAM_DRIVE_ME") or machine_config().get("me") or "").strip() or None


# ---------- 团队盘.json ----------

def team_path(root: Path) -> Path:
    return root / TEAM_FILE


def conflict_copies(path: Path) -> list[str]:
    d, stem, suf = path.parent, path.stem, path.suffix
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if re.fullmatch(rf"{re.escape(stem)} \d+{re.escape(suf)}", p.name))


def load_team(root: Path) -> dict:
    f = team_path(root)
    clash = conflict_copies(f)
    if clash:
        die(f"发现同步冲突副本：{'、'.join(clash)}。两台电脑同时改过成员表，先停下，请使用者合并，不要自己删。")
    if not f.is_file():
        die(f"共享盘里还没有 {TEAM_FILE}。第一次用先运行 init。")
    try:
        team = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"{TEAM_FILE} 不是合法的 JSON（第 {e.lineno} 行），脚本不自己修。")
    if team.get("version") != VERSION or not isinstance(team.get("people"), list):
        die(f"{TEAM_FILE} 格式不对（version 或 people），脚本不自己修。")
    team.setdefault("allow", {})
    team.setdefault("block_words", [])
    team.setdefault("feishu_sources", [])
    return team


def save_team(root: Path, team: dict) -> None:
    team["updated_at"] = now()
    write_atomic(team_path(root), dump(team))


def names(team: dict) -> list[str]:
    return [p["name"] for p in team["people"]]


def person(team: dict, name: str) -> dict:
    for p in team["people"]:
        if p["name"].lower() == name.strip().lower():
            return p
    die(f"「{name}」不是共享盘的成员（现有：{'、'.join(names(team))}）。先运行 people --add。")


def need_me(team: dict, override: str | None = None) -> str:
    who = override or whoami()
    if not who:
        die(f"还不知道你是谁（{'、'.join(names(team))}）。问使用者后运行：drive.py setup --me 名字")
    return person(team, who)["name"]


def safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', "_", s.strip())
    return s[:60] or "未命名"


def log_line(root: Path, text: str) -> None:
    f = root / "整理记录" / f"{today()[:7]}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(f"# 整理记录 {today()[:7]}\n\n> 由脚本追加，记录谁在什么时候收进或归位了什么。\n\n", encoding="utf-8")
    with f.open("a", encoding="utf-8") as fh:
        fh.write(f"- {now()} {text}\n")


# ---------- 过滤 ----------

SECRET_PATTERNS = [
    ("API 密钥", re.compile(r"\b(sk|rk|pk)-[A-Za-z0-9_\-]{20,}")),
    ("云服务密钥", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("代码平台令牌", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("Slack 令牌", re.compile(r"\bxox[abp]-[A-Za-z0-9\-]{10,}")),
    ("密码或令牌", re.compile(r"(?i)(api[_\- ]?key|secret|token|password|passwd|密码|口令|验证码)\s*[:：=]\s*[^\s，。,;；]{4,}")),
    ("身份证号", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
]
CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")


def luhn(num: str) -> bool:
    total, alt = 0, False
    for ch in reversed(num):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def find_secrets(text: str) -> list[tuple[str, str]]:
    hits = []
    for label, pat in SECRET_PATTERNS:
        hits += [(label, m.group(0)) for m in pat.finditer(text)]
    hits += [("银行卡号", m.group(0)) for m in CARD.finditer(text) if luhn(m.group(0))]
    return hits


def mask(text: str) -> str:
    for _, pat in SECRET_PATTERNS:
        text = pat.sub(lambda m: m.group(0)[:3] + "***", text)
    return CARD.sub(lambda m: m.group(0)[:4] + "***" if luhn(m.group(0)) else m.group(0), text)


def allowed(team: dict, source: str, label: str) -> bool:
    lst = team["allow"].get(source, [])
    return "*" in lst or any(x.lower() == label.strip().lower() for x in lst)


def ingest_text(root: Path, team: dict, who: str, frm: str, source: str, label: str, name: str,
                text: str, do_mask: bool = False, dry: bool = False) -> Path:
    """过滤一段文字并写进收件箱。飞书拉取也走这里。返回写入的位置；不通过时 die。"""
    hit_words = [w for w in team["block_words"] if w and w in text]
    if hit_words:
        die(f"「{label}」的内容里有屏蔽词：{'、'.join(hit_words)}。这部分不是工作内容：删掉这些段落另存后再收，或问使用者要不要改屏蔽词。没有收入。")
    secrets = find_secrets(text)
    if secrets and not do_mask:
        kinds = sorted({k for k, _ in secrets})
        die(f"「{label}」里有疑似敏感信息：{'、'.join(kinds)}（{len(secrets)} 处）。加 --mask 打码后再收，或先删掉。没有收入。")
    if secrets:
        text = mask(text)
    dest = root / INBOX / safe_name(frm) / source / f"{today()}_{safe_name(label)}_{safe_name(name)}"
    if dry:
        print(f"（预演）会收入：{dest.relative_to(root)}" + (f"，打码 {len(secrets)} 处" if secrets else ""))
        return dest
    if dest.exists():
        dest = dest.with_name(f"{dest.stem}_{dt.datetime.now():%H%M%S}{dest.suffix}")
    write_atomic(dest, text)
    log_line(root, f"{who} 收入 {frm} 的{source}「{label}」→ `{dest.relative_to(root)}`" + (f"（打码 {len(secrets)} 处）" if secrets else ""))
    return dest


# ---------- 命令 ----------

def cmd_setup(args) -> None:
    cfg = machine_config()
    if args.drive:
        p = Path(args.drive).expanduser().resolve()
        if not p.is_dir():
            die(f"文件夹不存在：{p}。先在网盘里建好这个文件夹，确认它会在几台电脑之间同步。")
        cfg["drive"] = str(p)
    if args.me:
        cfg["me"] = args.me.strip()
    if not cfg:
        die("至少给 --drive 或 --me。")
    write_atomic(config_file(), dump(cfg))
    print(f"已记下：共享盘 {cfg.get('drive', '未设置')}；这台电脑的使用者 {cfg.get('me', '未设置')}")


def cmd_where(args) -> None:
    root = drive_root(required=False)
    print(f"共享盘：{root or '未设置'}" + ("" if not root else ("（存在）" if root.is_dir() else "（找不到）")))
    print(f"我是：{whoami() or '未设置'}")
    print(f"本机设置：{config_file()}")


AGENTS_MD = """# {team} 共享盘规则

> 本文件写给团队里每个人的 Agent。每个 Agent 读写这个共享盘前先读完本文件。

## 这个盘是做什么的

团队每个人的工作信息（聊天、录音、AI 对话、飞书文档、社交媒体内容、文件）过滤后汇到这里，谁的 Agent 都能查到同一份。

## 目录

| 目录 | 放什么 | 谁写 |
|---|---|---|
| `00-收件箱/{{名字}}/{{来源}}/` | 刚收进来、还没归位的内容 | 只经 `drive.py ingest` 或飞书拉取写入 |
| `项目/{{客户或项目名}}/` | 归好位的资料、聊天记录、要点 | 整理的 Agent 用 `drive.py file` 移入 |
| `团队资料/` | 产品、价格、流程这类全队共用的资料 | 资料负责人 |
| `团队待办/` | 待办数据 `待办.json` 和阅读版 `待办.md` | 只经 `todo.py` 写入 |
| `整理记录/` | 每月一份，记谁收进、归位了什么 | 脚本追加 |
| `团队盘.json` | 成员、收录名单、屏蔽词、飞书拉取清单 | 只经 `drive.py` 和 `feishu_pull.py` 改 |

## 收录规则

1. 只收收录名单里的群、人、文件夹；名单外的，先问内容的主人是不是工作内容，是才加名单。
2. 私聊、家人朋友、身体、财务等私人内容不收，内容里有屏蔽词就不收。
3. 密钥、密码、身份证号、银行卡号不进盘：脚本发现会拒收，打码后才能收。
4. 收件箱里的东西由整理的 Agent 归位到 `项目/`，归位时在该项目的 `要点.md` 追加新信息（日期、谁说的、说了什么）。
5. 不改别人收进来的原文；有意见另写一份 `{{名字}}-反馈-YYYY-MM-DD.md` 放在同目录。
6. 看到「文件名 2.md」这类同步冲突副本，停下告诉使用者，不自己合并或删除。
7. 要别人做的事，写进团队待办，不在盘里另建任务文件。
"""


def cmd_init(args) -> None:
    root = Path(args.drive).expanduser().resolve() if args.drive else drive_root()
    if not root.is_dir():
        die(f"文件夹不存在：{root}")
    if team_path(root).exists():
        die(f"{root} 已经有 {TEAM_FILE}，不重复搭建。要加人用 people --add。")
    people = []
    for raw in args.person:
        if ":" not in raw:
            die(f"成员写成 名字:agent 或 名字:feishu：{raw}")
        n, m = raw.rsplit(":", 1)
        if m not in MODES:
            die(f"{n} 的方式只能是 agent 或 feishu：{m}")
        if any(p["name"] == n.strip() for p in people):
            die(f"成员重名：{n}")
        people.append({"name": n.strip(), "mode": m})
    if len(people) < 2:
        die("至少写两位成员。")
    for d in LAYOUT:
        (root / d).mkdir(exist_ok=True)
    for p in people:
        (root / INBOX / safe_name(p["name"])).mkdir(exist_ok=True)
    team = {"version": VERSION, "team": args.team, "created_at": now(), "people": people,
            "allow": {}, "block_words": [], "feishu_sources": []}
    save_team(root, team)
    agents = root / "AGENTS.md"
    if not agents.exists():
        agents.write_text(AGENTS_MD.format(team=args.team), encoding="utf-8")
    names_md = root / "人名对照.md"
    if not names_md.exists():
        names_md.write_text("# 人名对照\n\n> 聊天和录音里同一个人常有几种叫法，在这里写清：常用称呼 → 正式名字、身份。\n\n| 称呼 | 正式名字 | 身份 |\n|---|---|---|\n", encoding="utf-8")
    log_line(root, f"搭建共享盘「{args.team}」，成员：" + "、".join(f"{p['name']}（{MODES[p['mode']]}）" for p in people))
    print(f"已在 {root} 搭好共享盘：{'、'.join(LAYOUT[:-1])}、AGENTS.md、人名对照.md、{TEAM_FILE}")


def cmd_people(args) -> None:
    root = drive_root()
    team = load_team(root)
    if not args.add:
        for p in team["people"]:
            print(f"- {p['name']}：{MODES.get(p['mode'], p['mode'])}")
        return
    if args.mode not in MODES:
        die("加成员要写 --mode agent 或 --mode feishu。")
    if any(p["name"].lower() == args.add.strip().lower() for p in team["people"]):
        die(f"{args.add} 已经是成员。")
    team["people"].append({"name": args.add.strip(), "mode": args.mode})
    (root / INBOX / safe_name(args.add)).mkdir(parents=True, exist_ok=True)
    save_team(root, team)
    log_line(root, f"加成员 {args.add}（{MODES[args.mode]}）")
    print(f"已加成员 {args.add}（{MODES[args.mode]}）。")


def cmd_allow(args) -> None:
    root = drive_root()
    team = load_team(root)
    if args.show or not args.source:
        print("收录名单：")
        for s in SOURCES:
            if team["allow"].get(s):
                print(f"- {s}：{'、'.join(team['allow'][s])}")
        print("屏蔽词：" + ("、".join(team["block_words"]) or "无"))
        return
    if args.source not in SOURCES:
        die(f"来源只能是：{'、'.join(SOURCES)}")
    if not args.label:
        die("写上名称，例如群名、联系人、文件夹名；全部都收写 *。")
    lst = team["allow"].setdefault(args.source, [])
    if args.remove:
        team["allow"][args.source] = [x for x in lst if x != args.label]
        act = "移出"
    else:
        if args.label not in lst:
            lst.append(args.label)
        act = "加入"
    save_team(root, team)
    log_line(root, f"收录名单{act}：{args.source}「{args.label}」")
    print(f"已{act}收录名单：{args.source}「{args.label}」")


def cmd_block(args) -> None:
    root = drive_root()
    team = load_team(root)
    w = args.word.strip()
    if args.remove:
        team["block_words"] = [x for x in team["block_words"] if x != w]
    elif w not in team["block_words"]:
        team["block_words"].append(w)
    save_team(root, team)
    print(f"屏蔽词：{'、'.join(team['block_words']) or '无'}")


def cmd_ingest(args) -> None:
    root = drive_root()
    team = load_team(root)
    who = need_me(team, args.me)
    frm = person(team, args.frm)["name"] if args.frm else who
    if args.source not in SOURCES:
        die(f"来源只能是：{'、'.join(SOURCES)}")
    if not allowed(team, args.source, args.label):
        die(f"{args.source}「{args.label}」不在收录名单里，没有收入。先问内容的主人这是不是工作内容；是的话运行：drive.py allow {args.source} {args.label}")
    files = []
    for raw in args.paths:
        p = Path(raw).expanduser()
        if p.is_dir():
            files += sorted(x for x in p.rglob("*") if x.is_file() and not x.name.startswith("."))
        elif p.is_file():
            files.append(p)
        else:
            die(f"找不到：{p}")
    try:
        root_r = root.resolve()
        if any(root_r in f.resolve().parents for f in files):
            die("要收的文件已经在共享盘里了，用 file 归位，不用 ingest。")
    except OSError:
        pass
    done = 0
    for f in files:
        if f.suffix.lower() in TEXT_EXT:
            text = f.read_text(encoding="utf-8", errors="replace")
            dest = ingest_text(root, team, who, frm, args.source, args.label, f.name, text, args.mask, args.dry_run)
        else:
            dest = root / INBOX / safe_name(frm) / args.source / f"{today()}_{safe_name(args.label)}_{safe_name(f.name)}"
            if args.dry_run:
                print(f"（预演）会收入：{dest.relative_to(root)}（非文字文件，只按收录名单过滤）")
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
                log_line(root, f"{who} 收入 {frm} 的{args.source}「{args.label}」→ `{dest.relative_to(root)}`")
        done += 1
        if not args.dry_run:
            print(f"已收入：{dest.relative_to(root)}")
    print(f"共 {done} 个文件{'（预演，没写入）' if args.dry_run else ''}。")


def cmd_inbox(args) -> None:
    root = drive_root()
    rows = sorted(p for p in (root / INBOX).rglob("*") if p.is_file() and not p.name.startswith("."))
    print(f"收件箱里还没归位的文件：{len(rows)} 个")
    for p in rows:
        print(f"- {p.relative_to(root)}")


def cmd_file(args) -> None:
    root = drive_root()
    team = load_team(root)
    who = need_me(team, args.me)
    src = (root / args.src).resolve() if not Path(args.src).is_absolute() else Path(args.src).resolve()
    inbox = (root / INBOX).resolve()
    if inbox not in src.parents or not src.is_file():
        die(f"只能归位收件箱里的文件：{args.src}")
    to = Path(args.to)
    if to.is_absolute() or ".." in to.parts or not to.parts or to.parts[0] in PROTECTED or to.parts[0] == INBOX:
        die(f"目标要写成共享盘里的相对目录，例如 项目/客户A/聊天记录；不能放进 {'、'.join(sorted(PROTECTED))} 或收件箱。")
    dest_dir = root / to
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        die(f"目标已有同名文件：{dest.relative_to(root)}，不覆盖。")
    shutil.move(str(src), dest)
    log_line(root, f"{who} 归位 `{src.relative_to(root.resolve())}` → `{dest.relative_to(root)}`" + (f"：{args.note}" if args.note else ""))
    print(f"已归位：{dest.relative_to(root)}")


def cmd_check(args) -> None:
    root = drive_root()
    problems = []
    for d in LAYOUT:
        if not (root / d).is_dir():
            problems.append(f"缺目录：{d}")
    if not team_path(root).is_file():
        problems.append(f"缺 {TEAM_FILE}")
    clashes = [p for p in root.rglob("*") if re.fullmatch(r".+ \d+(\.[^.]+)?", p.name) and p.with_name(re.sub(r" \d+(?=(\.[^.]+)?$)", "", p.name)).exists()]
    problems += [f"同步冲突副本：{p.relative_to(root)}" for p in clashes]
    inbox_n = sum(1 for p in (root / INBOX).rglob("*") if p.is_file() and not p.name.startswith(".")) if (root / INBOX).is_dir() else 0
    print(f"共享盘：{root}")
    print(f"收件箱待归位：{inbox_n} 个")
    if problems:
        print("发现问题：\n- " + "\n- ".join(problems))
        sys.exit(1)
    print("目录完整，没有冲突副本。")


def main() -> None:
    ap = argparse.ArgumentParser(description="团队共享盘")
    ap.add_argument("--me", help="临时指定我是谁")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("setup"); p.add_argument("--drive"); p.add_argument("--me", dest="set_me")
    sub.add_parser("where")
    p = sub.add_parser("init"); p.add_argument("--team", required=True); p.add_argument("--person", action="append", default=[]); p.add_argument("--drive")
    p = sub.add_parser("people"); p.add_argument("--add"); p.add_argument("--mode")
    p = sub.add_parser("allow"); p.add_argument("source", nargs="?"); p.add_argument("label", nargs="?")
    p.add_argument("--remove", action="store_true"); p.add_argument("--show", action="store_true")
    p = sub.add_parser("block"); p.add_argument("word"); p.add_argument("--remove", action="store_true")
    p = sub.add_parser("ingest"); p.add_argument("paths", nargs="+"); p.add_argument("--source", required=True)
    p.add_argument("--label", required=True); p.add_argument("--from", dest="frm"); p.add_argument("--mask", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    sub.add_parser("inbox")
    p = sub.add_parser("file"); p.add_argument("src"); p.add_argument("--to", required=True); p.add_argument("--note")
    sub.add_parser("check")
    args = ap.parse_args()
    if args.cmd == "setup":
        args.me = args.set_me
    {"setup": cmd_setup, "where": cmd_where, "init": cmd_init, "people": cmd_people, "allow": cmd_allow,
     "block": cmd_block, "ingest": cmd_ingest, "inbox": cmd_inbox, "file": cmd_file, "check": cmd_check}[args.cmd](args)


if __name__ == "__main__":
    main()
