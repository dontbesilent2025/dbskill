#!/usr/bin/env python3
"""用一个假团队跑一遍：搭建、收入、过滤、归位、飞书拉取（假 lark-cli）、待办。只用标准库。

运行：python3 scripts/test_team_drive.py
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

FAKE_LARK = """#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if a[:2] == ["im", "+chat-messages-list"]:
    if "--start" in a:
        print(json.dumps({"ok": True, "data": {"messages": []}}))
    else:
        print(json.dumps({"ok": True, "data": {"messages": [
            {"sender": {"name": "小王"}, "create_time": "1764800000000", "content": json.dumps({"text": "客户A 想把交付改到下周三"})},
            {"sender": {"name": "客户A"}, "create_time": "1764800060000", "content": json.dumps({"text": "好的，报价单周一发我"})}]}}))
elif a[:2] == ["docs", "+fetch"]:
    print(json.dumps({"ok": True, "data": {"markdown": "# 销售周报\\n本周签了 2 单。"}}))
else:
    sys.exit("unexpected " + " ".join(a))
"""


class TeamDriveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.drive = base / "共享盘"
        self.drive.mkdir()
        self.src = base / "导出"
        self.src.mkdir()
        lark = base / "lark-cli"
        lark.write_text(FAKE_LARK, encoding="utf-8")
        lark.chmod(lark.stat().st_mode | stat.S_IEXEC)
        self.env = {**os.environ, "TEAM_DRIVE_CONFIG": str(base / "config.json"), "LARK_CLI": str(lark)}
        self.env.pop("TEAM_DRIVE", None)
        self.env.pop("TEAM_DRIVE_ME", None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_py(self, script, *args, ok=True, me=None):
        env = dict(self.env)
        if me:
            env["TEAM_DRIVE_ME"] = me
        r = subprocess.run([sys.executable, str(HERE / script), *args], capture_output=True, text=True, env=env)
        if ok and r.returncode != 0:
            self.fail(f"{script} {args} 失败：{r.stdout}{r.stderr}")
        if not ok and r.returncode == 0:
            self.fail(f"{script} {args} 本该失败：{r.stdout}")
        return r.stdout + r.stderr

    def build(self):
        self.run_py("drive.py", "setup", "--drive", str(self.drive), "--me", "老板")
        self.run_py("drive.py", "init", "--team", "测试团队", "--person", "老板:agent", "--person", "销售:agent", "--person", "小王:feishu")
        self.run_py("todo.py", "init")

    def test_setup_layout(self):
        self.build()
        for d in ["00-收件箱/老板", "00-收件箱/小王", "项目", "团队资料", "团队待办", "整理记录"]:
            self.assertTrue((self.drive / d).is_dir(), d)
        self.assertTrue((self.drive / "AGENTS.md").is_file())
        self.assertTrue((self.drive / "团队待办/待办.md").is_file())
        self.run_py("drive.py", "init", "--team", "x", "--person", "a:agent", "--person", "b:agent", ok=False)
        self.assertIn("目录完整", self.run_py("drive.py", "check"))

    def test_ingest_filters(self):
        self.build()
        f = self.src / "客户A群.txt"
        f.write_text("客户A：合同下周签\n", encoding="utf-8")
        out = self.run_py("drive.py", "ingest", str(f), "--source", "微信", "--label", "客户A群", ok=False)
        self.assertIn("不在收录名单", out)
        self.run_py("drive.py", "allow", "微信", "客户A群")
        self.run_py("drive.py", "ingest", str(f), "--source", "微信", "--label", "客户A群")
        got = list((self.drive / "00-收件箱/老板/微信").iterdir())
        self.assertEqual(len(got), 1)
        self.run_py("drive.py", "block", "体检")
        f.write_text("周五体检请假\n", encoding="utf-8")
        self.assertIn("屏蔽词", self.run_py("drive.py", "ingest", str(f), "--source", "微信", "--label", "客户A群", ok=False))
        f.write_text("对方账号 sk-abcdefghijklmnopqrstuvwxyz123456 卡号 6222020200112233445\n", encoding="utf-8")
        f.write_text("对方 key sk-abcdefghijklmnopqrstuvwxyz123456 卡 4111111111111111\n", encoding="utf-8")
        self.assertIn("敏感信息", self.run_py("drive.py", "ingest", str(f), "--source", "微信", "--label", "客户A群", ok=False))
        self.run_py("drive.py", "ingest", str(f), "--source", "微信", "--label", "客户A群", "--mask")
        texts = "".join(p.read_text(encoding="utf-8") for p in (self.drive / "00-收件箱/老板/微信").iterdir())
        self.assertNotIn("abcdefghijklmnop", texts)
        self.assertNotIn("4111111111111111", texts)

    def test_file_into_project(self):
        self.build()
        self.run_py("drive.py", "allow", "录音", "*")
        f = self.src / "会议.md"
        f.write_text("客户B 要求月底交付\n", encoding="utf-8")
        self.run_py("drive.py", "ingest", str(f), "--source", "录音", "--label", "客户B周会")
        rel = next((self.drive / "00-收件箱/老板/录音").iterdir()).relative_to(self.drive)
        self.run_py("drive.py", "file", str(rel), "--to", "团队待办", ok=False)
        self.run_py("drive.py", "file", str(rel), "--to", "项目/客户B/录音")
        self.assertEqual(len(list((self.drive / "项目/客户B/录音").iterdir())), 1)
        self.assertIn("0 个", self.run_py("drive.py", "inbox"))
        log = next((self.drive / "整理记录").iterdir()).read_text(encoding="utf-8")
        self.assertIn("归位", log)

    def test_feishu_pull(self):
        self.build()
        self.run_py("feishu_pull.py", "add", "--person", "小王", "--type", "chat", "--target", "oc_1", "--label", "销售群")
        self.run_py("feishu_pull.py", "add", "--person", "小王", "--type", "doc", "--target", "https://x.feishu.cn/docx/abc", "--label", "销售周报")
        self.run_py("feishu_pull.py", "add", "--person", "小王", "--type", "custom", "--label", "发消息", "--args", "im +messages-send", ok=False)
        out = self.run_py("feishu_pull.py", "run")
        self.assertIn("已收入", out)
        got = sorted(p.name for p in (self.drive / "00-收件箱/小王/飞书").iterdir())
        self.assertEqual(len(got), 2)
        chat = next(p for p in (self.drive / "00-收件箱/小王/飞书").iterdir() if "群消息" in p.name).read_text(encoding="utf-8")
        self.assertIn("小王：客户A 想把交付改到下周三", chat)
        out = self.run_py("feishu_pull.py", "run")
        self.assertIn("没有新消息", out)
        self.assertIn("内容没变", out)
        team = json.loads((self.drive / "团队盘.json").read_text(encoding="utf-8"))
        self.assertIn("销售群", team["allow"]["飞书"])

    def test_todo_rules(self):
        self.build()
        self.run_py("todo.py", "add", "写客户A报价单", "--owner", "销售", "--note", "交付 PDF")
        self.run_py("todo.py", "add", "确认交付日期", "--owner", "小王")
        self.run_py("todo.py", "add", "审一下报价", "--owner", "老板", me="销售")
        out = self.run_py("todo.py", "show")
        self.assertIn("审一下报价", out)
        self.run_py("todo.py", "update", "T001", "--status", "在做", ok=False)
        self.run_py("todo.py", "update", "T001", "--status", "在做", me="销售")
        self.run_py("todo.py", "update", "T001", "--status", "卡住", "--for", "销售", "--evidence", "x", ok=False)
        self.run_py("todo.py", "update", "T002", "--status", "在做", "--for", "小王", ok=False)
        self.run_py("todo.py", "update", "T002", "--status", "在做", "--for", "小王", "--evidence", "12-04 飞书说在问客户")
        self.run_py("todo.py", "return", "T003", "--note", "这周没空")
        data = json.loads((self.drive / "团队待办/待办.json").read_text(encoding="utf-8"))
        t2 = next(i for i in data["items"] if i["id"] == "T002")
        self.assertIn("代 小王", t2["history"][-1]["by"])
        t3 = next(i for i in data["items"] if i["id"] == "T003")
        self.assertEqual(t3["owner"], "销售")
        self.run_py("todo.py", "done", "T001", "--note", "已发")
        self.assertIn("最近完成", (self.drive / "团队待办/待办.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
