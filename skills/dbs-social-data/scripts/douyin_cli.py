#!/usr/bin/env python3
"""用抖音官方 CLI（douyin-open-cli）免费提取登录账号自己的抖音作品。

只在本机已经安装 CLI、并且留有登录记录时才会被调用；这里从不发起扫码登录。
CLI 只能查当前登录账号自己的作品，查别人的作品会返回「只能查自己的视频」，
调用方据此改走 TikHub 与轻抖。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any

CLI_NAME = "douyin-open-cli"
NOT_OWN_ERR_NO = 28001007
CALL_TIMEOUT = 60.0
LIST_PAGE_SIZE = 30
LIST_MAX_PAGES = 12
INTERNAL_URL = re.compile(r"https?://[^\s]*\.byted\.org/\S*")


class CliUnavailable(RuntimeError):
    """CLI 不能用（没装、没登录、调用失败），调用方应改走付费接口。"""


def find_cli() -> str:
    found = shutil.which(CLI_NAME)
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / CLI_NAME
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    return ""


def run_cli(cli: str, args: list[str], timeout: float = CALL_TIMEOUT) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            [cli, *args], capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CliUnavailable(f"抖音 CLI 调用失败：{error}") from error
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise CliUnavailable("抖音 CLI 没有返回可解析的结果。") from error


def status() -> dict[str, Any]:
    """只读检查：CLI 是否安装、本机是否留有登录记录。不联网、不扫码。"""
    cli = find_cli()
    if not cli:
        return {"installed": False, "has_login": False}
    try:
        result = run_cli(cli, ["auth", "status"], timeout=15.0)
    except CliUnavailable:
        return {"installed": True, "has_login": False}
    data = result.get("data") if isinstance(result, dict) else None
    data = data if isinstance(data, dict) else {}
    # 访问令牌过期时业务命令会自动续期，所以只要留有登录记录就值得一试。
    has_login = bool(data.get("logged_in") or data.get("open_id"))
    return {"installed": True, "has_login": has_login}


def aweme_id_from_url(resolved_url: str) -> str:
    parsed = urllib.parse.urlparse(resolved_url)
    query = urllib.parse.parse_qs(parsed.query)
    for key in ("modal_id", "aweme_id", "item_id"):
        value = (query.get(key) or [""])[0]
        if value.isdigit():
            return value
    parts = [part for part in parsed.path.split("/") if part]
    for marker in ("video", "note", "slides"):
        if marker in parts:
            index = parts.index(marker)
            if index + 1 < len(parts) and parts[index + 1].isdigit():
                return parts[index + 1]
    return ""


def clean_text(text: str) -> str:
    """删掉外部打不开的抖音内部截图链接，其余内容原样保留。"""
    lines = [line for line in text.splitlines() if not INTERNAL_URL.fullmatch(line.strip())]
    return INTERNAL_URL.sub("", "\n".join(lines)).strip()


def error_no(result: dict[str, Any]) -> int | None:
    data = result.get("data")
    if isinstance(data, dict):
        value = data.get("err_no")
        if isinstance(value, int):
            return value
    return None


def fetch_text(cli: str, aweme_id: str) -> dict[str, Any]:
    result = run_cli(cli, ["video", "text", "--video-id", aweme_id])
    if result.get("ok"):
        payload = (result.get("data") or {}).get("data") or {}
        text = clean_text(str(payload.get("high_quality_text") or ""))
        if text:
            return {"ok": True, "text": text}
        return {"ok": False, "own": True, "reason": "抖音 CLI 返回的全文为空"}
    if error_no(result) == NOT_OWN_ERR_NO:
        return {"ok": False, "own": False, "reason": "不是当前登录账号自己的作品"}
    error = result.get("error") if isinstance(result.get("error"), dict) else {}
    return {
        "ok": False,
        "own": None,
        "reason": f"抖音 CLI 调用未成功：{error.get('code') or '未知错误'}",
    }


def summarize_item(entry: dict[str, Any]) -> dict[str, Any]:
    info = entry.get("ItemInfo") or {}
    base = info.get("BaseInfo") or {}
    stats = info.get("StatisticsInfo") or {}
    author = ""
    for related in (entry.get("RelatedUserInfo") or {}).values():
        nickname = ((related or {}).get("BaseInfo") or {}).get("Nickname")
        if nickname:
            author = nickname
            break
    desc = str(base.get("Desc") or "")
    title = str(base.get("ItemTitle") or "").strip() or desc.split("\n", 1)[0].strip()
    return {
        "aweme_id": str(base.get("Id") or ""),
        "author": author,
        "title": title,
        "description": desc,
        "create_time": base.get("CreateTime"),
        "digg_count": stats.get("DiggCountI64"),
        "comment_count": stats.get("CommentCountI64"),
        "collect_count": stats.get("CollectCount"),
        "share_count": stats.get("ShareCountI64"),
        "play_count": None,
    }


def find_stats(cli: str, aweme_id: str) -> dict[str, Any] | None:
    """在登录账号自己的作品列表里翻页找这条作品，取标题、作者和赞评藏转。"""
    cursor = 0
    for _ in range(LIST_MAX_PAGES):
        args = ["video", "list", "--count", str(LIST_PAGE_SIZE)]
        if cursor:
            args += ["--max-time", str(cursor)]
        result = run_cli(cli, args)
        if not result.get("ok"):
            return None
        page = (result.get("data") or {}).get("data") or {}
        for entry in page.get("AwemeList") or []:
            if str(((entry.get("ItemInfo") or {}).get("BaseInfo") or {}).get("Id")) == aweme_id:
                return summarize_item(entry)
        if not page.get("HasMore") or not page.get("Cursor"):
            return None
        cursor = page["Cursor"]
    return None


def extract(resolved_url: str, share_url: str, need_text: bool, need_data: bool) -> dict[str, Any]:
    """尝试用 CLI 处理一条抖音作品。

    返回 {"ok": True, ...} 表示成功；{"ok": False, "fallback": True, "reason": ...}
    表示应改走 TikHub 与轻抖。
    """
    cli = find_cli()
    if not cli:
        return {"ok": False, "fallback": True, "reason": "本机没有安装抖音 CLI"}
    aweme_id = aweme_id_from_url(resolved_url)
    if not aweme_id:
        return {"ok": False, "fallback": True, "reason": "链接里没有找到单条作品编号"}
    try:
        text_result: dict[str, Any] | None = None
        if need_text:
            text_result = fetch_text(cli, aweme_id)
            if not text_result["ok"]:
                return {"ok": False, "fallback": True, "reason": text_result["reason"]}
        stats = find_stats(cli, aweme_id) if (need_data or need_text) else None
    except CliUnavailable as error:
        return {"ok": False, "fallback": True, "reason": str(error)}
    if need_data and not stats and not need_text:
        return {"ok": False, "fallback": True, "reason": "当前登录账号的作品里没有这条"}
    return {
        "ok": True,
        "aweme_id": aweme_id,
        "share_url": share_url,
        "text": (text_result or {}).get("text", ""),
        "stats": stats,
    }


def transcript_item(cli_result: dict[str, Any]) -> dict[str, Any]:
    """转成轻抖条目的字段，交给 extract_video_transcript.save_item 保存。"""
    stats = cli_result.get("stats") or {}
    return {
        "status": 1000,
        "awemeId": cli_result["aweme_id"],
        "videoTitle": stats.get("title") or "",
        "authorName": stats.get("author") or "",
        "originLink": cli_result["share_url"],
        "videoContent": cli_result["text"],
        "platformName": "抖音（官方 CLI）",
    }
