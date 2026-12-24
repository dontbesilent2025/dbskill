#!/usr/bin/env python3
"""查公开的社媒数据：搜同题、翻账号、读评论、看榜单、比作品、评估达人。

每次先估算费用，超过上限就停下，不发请求。只读公开数据，不使用平台登录凭证。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import tikhub_api as tikhub

TikHubError = tikhub.TikHubError
DY = "/api/v1/douyin"
CACHE_DIR = Path.home() / ".dbs" / "social-data"
CACHE_SECONDS = 7 * 86400
PRICE = {  # 美元／次，2026-12-24 核对；以服务商当前价格为准
    "search_douyin": 0.01, "search_other": 0.01, "billboard": 0.001, "basic": 0.001,
    "stats_single": 0.001, "stats_batch": 0.025, "creator_price": 0.02, "creator": 0.002,
    "youtube_caption": 0.008,
}
BATCH_FROM = 15  # 条数到这里就用批量接口：略贵，但比逐条查稳得多
BOARDS = {
    "low-fan": "fetch_hot_total_low_fan_list", "finish": "fetch_hot_total_high_play_list",
    "like": "fetch_hot_total_high_like_list", "follow": "fetch_hot_total_high_fan_list",
    "topic": "fetch_hot_total_high_topic_list",
}
SORTS = {
    "douyin": {"general": "0", "like": "1", "latest": "2"},
    "wechat": {"general": "default", "like": "hot", "latest": "latest"},
    "xiaohongshu": {"general": "general", "like": "popularity_descending", "latest": "time_descending"},
}
# 会改动平台状态、索取登录凭证、刷量或生成设备身份的接口，一律不调用。
BLOCKED = re.compile(
    r"increase|cookie|login|register|captcha|encrypt|decrypt|sign|token|temp_mail|sora|private_message"
    r"|send_|generate_|ttwid|creator_v2|/creator/get_|douplus|order|user_fans(?:$|_list)|follower|following|user_follow$|user_followees|retweet_user_list|_members$"
    r"|guest|device|/demo/|/wss|_ws$|xb_|x_bogus|a_bogus|upload|publish|delete|submit",
    re.I,
)
# 翻页游标和公开主页标识的名字里也带 token、session，不能当成登录凭证。
SAFE_PARAMS = {"user_url_token", "pagination_token", "continuation_token", "page_token", "rank_token", "search_session_id"}
CREDENTIAL_PARAMS = re.compile(r"^(?!(?:" + "|".join(sorted(SAFE_PARAMS)) + r")$).*(?:cookie|token|password|session|proxy)", re.I)


class NeedsConfirmation(RuntimeError):
    def __init__(self, cost: float, limit: float):
        super().__init__(f"预计最多花 {cost:.3f} 美元，超过本次上限 {limit:.3f} 美元，还没有发出请求。")
        self.cost, self.limit = cost, limit


class Client:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.timeout = args.timeout
        self.requests = 0
        self.missing_plays = 0
        self.plays_error = ""
        self.estimated = 0.0
        self._key = ""

    def budget(self, cost: float) -> None:
        """按最多可能花的钱检查上限；--estimate 时到这里就结束。"""
        self.estimated = round(cost, 4)
        if self.args.estimate:
            raise SystemExit(emit({"ok": True, "estimate_only": True, "max_cost_usd": self.estimated}, self.args))
        if cost > self.args.max_cost + 1e-9:
            raise NeedsConfirmation(cost, self.args.max_cost)

    def key(self) -> str:
        self._key = self._key or tikhub.get_api_key()
        return self._key

    def get(self, path: str, **params: Any) -> dict[str, Any]:
        return self._send(lambda: tikhub.request_json(
            self.args.base_url, path, self.key(), {k: str(v) for k, v in params.items()}, self.timeout))

    def _send(self, action: Any) -> dict[str, Any]:
        """服务商会随机返回「不扣费」的失败，这种最多重试 2 次；其他失败直接报出，不重复花钱。"""
        for attempt in range(3):
            self.requests += 1
            try:
                return check(action())
            except TikHubError as error:
                if (attempt < 2 and "won't be charged" in str(error)
                        and not re.match(r"HTTP (?:401|402|403|429)", str(error))):
                    time.sleep(1 + attempt)
                    continue
                raise TikHubError(plain_error(str(error))) from error
        raise TikHubError("请求没有成功。")

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._send(lambda: self._post(path, body))

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        key = self.key()
        request = urllib.request.Request(
            tikhub.normalize_base_url(self.args.base_url) + tikhub.normalize_api_path(path),
            data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"Accept": "application/json", "Content-Type": "application/json",
                     "Authorization": f"Bearer {key}", "User-Agent": "dbs-social-data/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:1000].replace(key, "[REDACTED]")
            raise TikHubError(f"HTTP {error.code}：{detail}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise TikHubError(f"网络请求失败：{getattr(error, 'reason', error)}") from error
        except json.JSONDecodeError as error:
            raise TikHubError("接口没有返回合法 JSON。") from error
        if not isinstance(data, dict):
            raise TikHubError("接口返回的 JSON 顶层不是对象。")
        return data


def plain_error(text: str) -> str:
    code = re.match(r"HTTP (\d+)", text)
    reasons = {"400": "服务商没有查成功，这次不扣费；可以稍后再试", "401": "凭证无效或已过期", "402": "余额不足",
               "403": "账户或凭证没有这项权限", "404": "这个接口已下线，或内容不存在", "429": "请求太频繁"}
    if not code or code.group(1) not in reasons:
        return text
    if code.group(1) == "400" and "won't be charged" not in text:
        return text
    return f"{reasons[code.group(1)]}（HTTP {code.group(1)}）。"


def check(response: dict[str, Any]) -> dict[str, Any]:
    if response.get("code") not in (None, 200):
        raise TikHubError(str(response.get("message_zh") or response.get("message") or "接口返回失败"))
    return response


def emit(result: dict[str, Any], args: argparse.Namespace) -> int:
    tikhub.emit_json(result, args.output)
    return 0 if result.get("ok") else 1


def day(timestamp: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(int(timestamp)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return ""


def rate(part: Any, whole: Any) -> float | None:
    """百分比；分母缺失时返回 None，不用 0 冒充。"""
    if not whole or part is None:
        return None
    return round(100 * part / whole, 2)


def work_row(aweme: dict[str, Any]) -> dict[str, Any]:
    stats, author = aweme.get("statistics") or {}, aweme.get("author") or {}
    likes = stats.get("digg_count")
    aweme_id = str(aweme.get("aweme_id") or "")
    return {
        "id": aweme_id, "title": (aweme.get("desc") or "").strip(), "author": author.get("nickname"),
        "author_sec_user_id": author.get("sec_uid"), "author_fans": author.get("follower_count") or None,
        "published": day(aweme.get("create_time")), "published_ts": aweme.get("create_time"),
        "seconds": round((aweme.get("duration") or (aweme.get("video") or {}).get("duration") or 0) / 1000),
        "likes": likes, "comments": stats.get("comment_count"), "collects": stats.get("collect_count"),
        "shares": stats.get("share_count"), "collect_per_100_likes": rate(stats.get("collect_count"), likes),
        "share_per_100_likes": rate(stats.get("share_count"), likes), "pinned": bool(aweme.get("is_top")),
        "url": f"https://www.douyin.com/video/{aweme_id}",
    }


def plays_cost(count: int) -> float:
    full, rest = divmod(count, 50)
    return full * PRICE["stats_batch"] + (rest * PRICE["stats_single"] if rest < BATCH_FROM else PRICE["stats_batch"])


def add_plays(client: Client, rows: list[dict[str, Any]]) -> None:
    """作品详情里的播放量恒为 0，只有统计接口给真实值；条数少时逐条查更便宜。"""
    jobs: list[tuple[str, list[dict[str, Any]]]] = []
    for start in range(0, len(rows), 50):
        chunk = rows[start:start + 50]
        if len(chunk) < BATCH_FROM:
            jobs += [("fetch_video_statistics", [row]) for row in chunk]
        else:
            jobs.append(("fetch_multi_video_statistics", chunk))

    def run(job: tuple[str, list[dict[str, Any]]]) -> None:
        name, chunk = job
        try:
            data = client.get(f"{DY}/app/v3/{name}", aweme_ids=",".join(r["id"] for r in chunk)).get("data") or {}
        except TikHubError as error:
            client.plays_error = client.plays_error or str(error)
            return
        found = {str(s.get("aweme_id")): s.get("play_count") for s in data.get("statistics_list") or []}
        for row in chunk:
            row["plays"] = found.get(row["id"]) or None

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(run, jobs))
    client.missing_plays = sum(1 for row in rows if not row.get("plays"))
    for row in rows:
        plays = row.setdefault("plays", None)
        for name, field in (("like", "likes"), ("comment", "comments"), ("collect", "collects"), ("share", "shares")):
            row[f"{name}_rate"] = rate(row.get(field), plays)


def median(values: list[Any]) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.median(values), 2) if values else None


# ---------- 找同题 ----------

def search(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget(args.pages * PRICE["search_douyin" if args.platform == "douyin" else "search_other"]
                  + (plays_cost(args.pages * 10) if args.plays and args.platform == "douyin" else 0))
    rows: dict[str, dict[str, Any]] = {}
    sort, warning, more = SORTS[args.platform][args.sort], "", False
    state: dict[str, Any] = {"cursor": 0, "search_id": "", "backtrace": ""}
    for page in range(1, args.pages + 1):
        before = len(rows)
        try:
            if args.platform == "douyin":
                data = client.post(f"{DY}/search/fetch_video_search_v2", {
                    "keyword": args.keyword, "sort_type": sort, "publish_time": args.within,
                    "filter_duration": "0", "content_type": "0", **state}).get("data") or {}
                for item in data.get("business_data") or []:
                    aweme = (item.get("data") or {}).get("aweme_info")
                    if aweme:
                        row = work_row(aweme)
                        rows.setdefault(row["id"], row)
                config = data.get("business_config") or {}
                following = config.get("next_page") or {}
                more = bool(config.get("has_more"))
                state = {"cursor": following.get("cursor", 0), "search_id": following.get("search_id", ""),
                         "backtrace": config.get("backtrace", "")}
            elif args.platform == "wechat":
                body = {"keyword": args.keyword, "sort": sort, "raw": False}
                if state.get("cursor"):
                    body["cursor"] = state["cursor"]
                data = client.post("/api/v1/wechat_search/v2/fetch_search_videos", body).get("data") or {}
                for item in data.get("items") or []:
                    rows.setdefault(str(item.get("docID")), {
                        "id": item.get("docID"), "title": re.sub(r"<[^>]+>", "", item.get("title") or ""),
                        "author": (item.get("source") or {}).get("title"), "published": day(item.get("pubTime")),
                        "duration": item.get("duration")})
                state["cursor"] = data.get("cursor")
                more = bool(data.get("continue_flag") and data.get("cursor"))
            else:
                data = client.get("/api/v1/xiaohongshu/app_v2/search_notes", keyword=args.keyword, page=page,
                                  sort_type=sort).get("data") or {}
                data = data.get("data") or data
                for item in data.get("items") or []:
                    note = item.get("note") or item.get("note_card") or {}
                    if note:
                        note_id = str(note.get("id") or item.get("id") or "")
                        rows.setdefault(note_id, {
                            "id": note_id, "title": note.get("title") or note.get("display_title") or note.get("desc"),
                            "author": (note.get("user") or {}).get("nickname"), "likes": note.get("liked_count"),
                            "collects": note.get("collected_count"), "comments": note.get("comments_count"),
                            "shares": note.get("shared_count"), "published": day(note.get("timestamp"))})
                more = bool(data.get("has_more", rows))
        except TikHubError as error:
            if not rows:
                raise
            warning = f"第 {page} 页失败，已保留前面的结果：{error}"
            break
        if not more or len(rows) == before:
            break
    result = list(rows.values())
    if args.plays and args.platform == "douyin":
        add_plays(client, result[:args.pages * 10])  # 每页实际 7～8 条；不超过预估的条数
    if args.sort == "like" and args.platform != "wechat":
        result.sort(key=lambda r: _number(r.get("likes")), reverse=True)
    likes = [r.get("likes") for r in result if isinstance(r.get("likes"), int)]
    if args.platform == "wechat":
        warning = (warning + " 视频号搜索只给标题、作者和时间，不给点赞数。").strip()
    return {"platform": args.platform, "keyword": args.keyword, "count": len(result), "has_more": more,
            "likes_median": median(likes), "warning": warning or None, "items": result,
            "note": "搜索结果偏向平台愿意推荐的作品，不代表同题作品的平均表现。标题命中关键词也不等于讲的是同一个题。"}


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return -1.0


def plays(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    """只给挑中的几条补播放量。"""
    ids = []
    for value in args.input:
        match = re.fullmatch(r"\d{15,22}", value) or re.search(r"(?:/(?:video|note|slides)/|modal_id=)(\d{15,22})", value)
        if not match:
            raise TikHubError(f"看不出作品编号：{value}。请给作品编号或 douyin.com/video/ 开头的链接。")
        ids.append(match.group(match.lastindex or 0))
    rows = [{"id": i, "url": f"https://www.douyin.com/video/{i}"} for i in dict.fromkeys(ids)]
    client.budget(plays_cost(len(rows)))
    add_plays(client, rows)
    return {"count": len(rows), "items": [{"id": r["id"], "plays": r["plays"], "url": r["url"]} for r in rows]}


# ---------- 账号与作品 ----------

def resolve(client: Client, value: str) -> tuple[str, str, dict[str, Any] | None]:
    """返回（类型、sec_user_id、作品）。支持主页链接、作品链接和 sec_user_id。"""
    value = value.strip()
    if re.fullmatch(r"MS4w[\w-]{20,}", value):
        return "user", value, None
    if re.fullmatch(r"\d{15,22}", value):
        aweme_id = value
    else:
        share = tikhub.extract_share_url(value)
        if tikhub.detect_platform(share) != "douyin":
            raise TikHubError("这一项目前只支持抖音链接。")
        final = tikhub.resolve_douyin_url(share, client.timeout)
        kind, sec_user_id = tikhub.classify_douyin_url(final)
        if kind == "user":
            return "user", sec_user_id, None
        match = re.search(r"/(?:video|note|slides)/(\d+)|[?&]modal_id=(\d+)", final)
        if not match:
            raise TikHubError("没有从链接里找到作品编号。")
        aweme_id = match.group(1) or match.group(2)
    data = client.get(f"{DY}/app/v3/fetch_one_video", aweme_id=aweme_id).get("data") or {}
    aweme = data.get("aweme_detail") or data.get("aweme_info")
    if not aweme:
        raise TikHubError("没有查到这条作品，可能已删除、设为私密或不可见。")
    return "video", (aweme.get("author") or {}).get("sec_uid") or "", aweme


def fetch_posts(client: Client, sec_user_id: str, pages: int, by_likes: bool = False,
                min_likes: int = 0) -> tuple[list[dict[str, Any]], bool, str]:
    """翻主页。返回（作品、是否已经查全、提示）。没有新作品或游标不变就停，避免重复花钱。"""
    rows: dict[str, dict[str, Any]] = {}
    cursor, warning = 0, ""
    for _ in range(pages):
        try:
            data = client.get(f"{DY}/app/v3/fetch_user_post_videos", sec_user_id=sec_user_id, max_cursor=cursor,
                              count=20, sort_type=1 if by_likes else 0).get("data") or {}
        except TikHubError as error:
            if not rows:
                raise
            warning = f"翻到一半失败，已保留 {len(rows)} 条：{error}"
            return list(rows.values()), False, warning
        fresh = [work_row(a) for a in data.get("aweme_list") or [] if str(a.get("aweme_id")) not in rows]
        for row in fresh:
            row["co_created"] = bool(row["author_sec_user_id"] and row["author_sec_user_id"] != sec_user_id)
            rows[row["id"]] = row
        if not data.get("has_more"):
            return list(rows.values()), True, warning
        if by_likes and min_likes and any(not r["pinned"] and (r["likes"] or 0) < min_likes for r in fresh):
            return list(rows.values()), True, warning
        following = data.get("max_cursor")
        if not fresh or not following or following == cursor:
            return list(rows.values()), False, "接口没有给出下一页，已停止翻页。"
        cursor = following
    return list(rows.values()), False, warning


def account(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget((2 + args.pages) * PRICE["basic"] + (plays_cost(args.pages * 20) if args.plays else 0))
    _, sec_user_id, _ = resolve(client, args.input)
    profile = (client.get(f"{DY}/app/v3/handler_user_profile", sec_user_id=sec_user_id).get("data") or {}).get("user") or {}
    by_likes = args.sort == "like"
    rows, complete, warning = fetch_posts(client, sec_user_id, args.pages, by_likes, args.min_likes)
    scanned = len(rows)
    own = [r for r in rows if not r["co_created"]]
    baseline = None if by_likes else median([r["likes"] for r in own])
    rows = [r for r in rows if (r["likes"] or 0) >= args.min_likes]
    rows.sort(key=lambda r: (r["likes"] or 0) if by_likes else (r["published_ts"] or 0), reverse=True)
    if args.plays:
        add_plays(client, rows)
    for row in rows:
        if baseline:
            row["likes_vs_median"] = round((row["likes"] or 0) / baseline, 1)
    return {
        "account": {"nickname": profile.get("nickname"), "sec_user_id": sec_user_id,
                    "fans": profile.get("follower_count"), "works": profile.get("aweme_count"),
                    "signature": profile.get("signature")},
        "scanned": scanned, "count": len(rows), "complete": complete, "likes_median": baseline,
        "warning": warning or None, "items": rows,
        "note": "complete 为 false 表示没有翻完，不能说「全部」。co_created 为 true 的是别人发布、这个账号参与共创的作品。"}


def compare(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget((1 + math.ceil((args.sample + 5) / 20) + 1) * PRICE["basic"] + plays_cost(args.sample + 1))
    kind, sec_user_id, aweme = resolve(client, args.input)
    if kind != "video" or not aweme:
        raise TikHubError("对比需要一条作品的链接，不是主页链接。")
    target = work_row(aweme)
    rows, _, warning = fetch_posts(client, sec_user_id, math.ceil((args.sample + 5) / 20) + 1)
    now = time.time()
    peers = [r for r in rows if r["id"] != target["id"] and not r["co_created"] and not r["pinned"]]
    mature = [r for r in peers if now - (r["published_ts"] or now) >= 72 * 3600]
    peers = sorted(mature, key=lambda r: r["published_ts"] or 0, reverse=True)[:args.sample]
    add_plays(client, [target, *peers])
    metrics = {}
    for field in ("plays", "likes", "comments", "collects", "shares", "like_rate", "comment_rate", "collect_rate", "share_rate"):
        values = [r[field] for r in peers if r.get(field) is not None]
        middle, mine = median(values), target.get(field)
        metrics[field] = {"this": mine, "median": middle,
                          "ratio": round(mine / middle, 2) if mine is not None and middle else None,
                          "beats_percent": round(100 * sum(v < mine for v in values) / len(values)) if values and mine is not None else None}
    hours = round((now - (target["published_ts"] or now)) / 3600, 1)
    notes = []
    if hours < 72:
        notes.append(f"这条才发 {hours} 小时，参照作品都已满 72 小时，播放和点赞总数还会涨；现在主要看比率。")
    if len(peers) < 8:
        notes.append(f"可参照的作品只有 {len(peers)} 条，中位数不稳。")
    return {"target": target, "hours_since_published": hours, "sample_size": len(peers), "metrics": metrics,
            "warning": warning or None, "notes": notes,
            "note": "比率单位是百分比。参照作品是同账号最近发布、满 72 小时、非置顶非共创的作品。"}


# ---------- 评论 ----------

NOISE = re.compile(r"互粉|互关|回关|互赞|关注我|已关注|求关注|加我|私我|沙发|打卡|路过")
QUESTION = re.compile(r"[?？]|吗|怎么|为什么|为啥|有没有|请教|多少|哪里|哪个|如何|是不是|能不能|可不可以|什么|咋|求")
DISAGREE = re.compile(r"不对|不是这样|错了|不同意|不认同|不至于|扯|骗|假的|未必|凭什么|但是|可是|反而|胡说|瞎说")
PRAISE = re.compile(r"^(?:老师|姐|哥|姐姐|主播|博主|真的|太|很|好|棒|厉害|牛|赞|优秀|漂亮|美|干货|满满|学到了|支持|加油|来了|说得|说的|对|是的|哈|啊|呀|了|的|[!！。,，~～\s])+$")


def comments(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget((1 + args.pages) * PRICE["basic"])
    kind, _, aweme = resolve(client, args.input)
    if kind != "video" or not aweme:
        raise TikHubError("读评论需要一条作品的链接。")
    target, seen = work_row(aweme), {}
    cursor, more, warning = 0, False, ""
    for _ in range(args.pages):
        try:
            data = client.get(f"{DY}/app/v3/fetch_video_comments", aweme_id=target["id"], cursor=cursor, count=20).get("data") or {}
        except TikHubError as error:
            if not seen:
                raise
            warning = f"翻到一半失败，已保留前面的评论：{error}"
            break
        fresh = [c for c in data.get("comments") or [] if str(c.get("cid")) not in seen]
        for c in fresh:
            seen[str(c.get("cid"))] = {"text": (c.get("text") or "").strip(), "likes": c.get("digg_count") or 0,
                                       "replies": c.get("reply_comment_total") or 0}
        more, following = bool(data.get("has_more")), data.get("cursor")
        if not more or not fresh or following == cursor:
            break
        cursor = following
    useful, dropped, texts = [], 0, {}
    for c in seen.values():
        plain = re.sub(r"\[[^\]]{1,8}\]|@\S+", "", c["text"]).strip()
        if len(re.sub(r"[\W_]", "", plain)) < 3 or NOISE.search(plain) or PRAISE.match(plain):
            dropped += 1
            continue
        if plain in texts:
            texts[plain]["same_text"] += 1
            continue
        texts[plain] = c
        c["same_text"] = 1
        c["kind"] = "提问" if QUESTION.search(plain) else "异议" if DISAGREE.search(plain) else "其他"
        useful.append(c)
    useful.sort(key=lambda c: c["likes"] + 2 * c["replies"], reverse=True)
    return {"work": target, "read": len(seen), "total": target["comments"], "dropped_noise": dropped, "useful": len(useful), "has_more": more,
            "warning": warning or None, "items": useful,
            "note": "kind 是按关键词粗分的，归纳前要读原文。只读了靠前的一部分，和 total 比着看；same_text 是一字不差的评论出现了几次。评论者不代表全部观众。结果不含评论者身份。"}


# ---------- 榜单 ----------

def hot(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget((args.pages + (1 if args.tag else 0)) * PRICE["billboard"])
    tags = None
    if args.tag:
        catalog = client.get(f"{DY}/billboard/fetch_content_tag").get("data") or {}
        catalog = catalog.get("data") if isinstance(catalog, dict) else catalog
        labels = {t["label"]: t["value"] for t in catalog or []}
        if args.tag not in labels:
            raise TikHubError(f"没有「{args.tag}」这个领域，可选：{'、'.join(labels)}")
        tags = [{"value": labels[args.tag]}]
    rows: dict[str, dict[str, Any]] = {}
    warning = ""
    for page in range(1, args.pages + 1):
        try:
            data = client.post(f"{DY}/billboard/{BOARDS[args.board]}", {
                "page": page, "page_size": 20, "date_window": args.window, "keyword": args.keyword, "tags": tags}).get("data") or {}
        except TikHubError as error:
            if not rows:
                raise
            warning = f"第 {page} 页失败，已保留前面的结果：{error}"
            break
        data = data.get("data") or data
        before = len(rows)
        for o in data.get("objs") or []:
            if args.board == "topic":
                trend = [t.get("value") or 0 for t in o.get("trends") or []]
                rows.setdefault(str(o.get("challenge_id")), {
                    "topic": o.get("challenge_name"), "plays": o.get("play_cnt"), "works": o.get("publish_cnt"),
                    "heat": o.get("score"), "avg_plays": o.get("avg_play_cnt"), "daily_heat": trend[-7:]})
            else:
                fans, plays = o.get("fans_cnt"), o.get("play_cnt")
                rows.setdefault(str(o.get("item_id")), {
                    "title": o.get("item_title"), "author": o.get("nick_name"), "fans": fans, "plays": plays,
                    "likes": o.get("like_cnt"), "like_rate": rate(o.get("like_cnt"), plays),
                    "plays_per_fan": round(plays / fans, 1) if fans and plays else None,
                    "seconds": round((o.get("item_duration") or 0) / 1000), "published": day(o.get("publish_time")),
                    "url": f"https://www.douyin.com/video/{o.get('item_id')}"})
        if len(rows) == before:
            break
    return {"board": args.board, "window_hours": args.window, "keyword": args.keyword or None, "tag": args.tag or None,
            "count": len(rows), "warning": warning or None, "items": list(rows.values()),
            "note": "榜单只收已经跑出来的作品，看不到同样拍法没跑出来的有多少。关键词按标题匹配，可能混进不相关的作品。"}


# ---------- 达人 ----------

def creator(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget(PRICE["basic"] + 4 * PRICE["creator"] + PRICE["creator_price"])
    _, sec_user_id, _ = resolve(client, args.input)
    base = f"{DY}/xingtu_v2"
    try:
        found = client.get(f"{base}/get_xingtu_kolid_by_sec_user_id", sec_user_id=sec_user_id).get("data") or {}
    except TikHubError as error:
        raise TikHubError(f"没有查到星图资料，这个账号可能没有入驻星图：{error}") from error
    kol = found.get("id")
    if not kol:
        raise TikHubError("这个账号没有星图资料，可能没有入驻星图。")
    jobs = {"info": (f"{base}/get_author_base_info", {"o_author_id": kol}),
            "spread": (f"{base}/get_author_spread_info", {"o_author_id": kol}),
            "fans": (f"{base}/get_author_fans_distribution", {"o_author_id": kol}),
            "price": (f"{DY}/xingtu/kol_service_price_v1", {"kolId": kol, "platformChannel": "_1"})}

    def run(item: tuple[str, tuple[str, dict[str, Any]]]) -> tuple[str, dict[str, Any], str]:
        name, (path, params) = item
        try:
            return name, client.get(path, **params).get("data") or {}, ""
        except TikHubError as error:
            return name, {}, str(error)

    with ThreadPoolExecutor(4) as pool:
        got = {name: (data, error) for name, data, error in pool.map(run, jobs.items())}
    info, spread = got["info"][0], got["spread"][0]
    prices = [{"type": p.get("desc"), "price_cny": p.get("price"), "settlement": p.get("settlement_desc")}
              for p in got["price"][0].get("price_info") or [] if p.get("enable") and p.get("price")]
    portrait = []
    for d in got["fans"][0].get("distributions") or []:
        items = sorted(d.get("distribution_list") or [], key=lambda x: _number(x.get("distribution_value")), reverse=True)
        total = sum(max(_number(x.get("distribution_value")), 0) for x in items)
        portrait.append({"dimension": d.get("type_display"), "summary": d.get("description"),
                         "top": [{"name": x.get("distribution_key"), "share_of_listed": rate(_number(x.get("distribution_value")), total)}
                                 for x in items[:5]]})

    def basis_points(name: str) -> float | None:
        value = (spread.get(name) or {}).get("value")
        return round(int(value) / 100, 2) if value not in (None, "") else None

    def count(name: str) -> int | None:
        number = _number(spread.get(name))
        return int(number) if number >= 0 else None

    middle = count("play_mid")
    for p in prices:
        p["cny_per_1000_median_plays"] = round(p["price_cny"] / middle * 1000, 1) if middle and p["settlement"] == "固定价格" else None
    if not count("item_num"):
        spread, middle = {}, None  # 近期没有可统计的作品时，平均值 0 没有意义
    return {
        "creator": {"nickname": found.get("nick_name"), "tag": found.get("tag"), "fans": info.get("follower"),
                    "city": info.get("city"), "home": f"https://www.douyin.com/user/{sec_user_id}"},
        "recent": {"works": count("item_num"), "median_plays": middle, "avg_likes": count("like_avg"),
                   "avg_comments": count("comment_avg"), "avg_shares": count("share_avg"),
                   "finish_rate": basis_points("play_over_rate"), "interact_rate": basis_points("interact_rate")},
        "prices": prices, "fans_portrait": portrait,
        "failed": {name: error for name, (_, error) in got.items() if error} or None,
        "note": "报价是星图公开标价，成交价可能不同。每千次播放成本按播放中位数算，不是实际投放结果。结果不含达人联系方式。"}


# ---------- 已有字幕 ----------

def subtitle(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget(2 * PRICE["youtube_caption"])
    match = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([\w-]{11})", args.input)
    if not match:
        raise TikHubError("字幕查询目前只支持 YouTube 链接。")
    path, video_id = "/api/v1/youtube/web_v2/get_video_captions", match.group(1)
    data = client.get(path, video_id=video_id).get("data") or {}
    languages = {c.get("language_code"): c.get("language_name") for c in data.get("captions") or []}
    if not languages:
        raise TikHubError("这条视频没有字幕，TikHub 不会替没有字幕的视频做语音转写。")
    code = args.language or next((c for c in languages if str(c).startswith("zh")), None) or next(iter(languages))
    if code not in languages:
        raise TikHubError(f"没有 {code} 字幕，可选：{'、'.join(languages)}")
    data = client.get(path, video_id=video_id, language_code=code, format="srt").get("data") or {}
    for _ in range(8):
        if not (data.get("job_id") and not caption_text(data)):
            break
        time.sleep(2)
        data = client.get(f"{path}_result", job_id=data["job_id"], format="srt").get("data") or {}
    text = caption_text(data)
    if not text:
        raise TikHubError("服务商没有返回字幕正文。")
    target = Path(args.output_dir).expanduser() / f"{video_id}.{code}.srt"
    if target.exists() and not args.overwrite:
        raise TikHubError(f"文件已存在，没有覆盖：{target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return {"video_id": video_id, "language": code, "available": languages, "path": str(target.resolve())}


def caption_text(data: Any) -> str:
    if isinstance(data, str):
        return data if "-->" in data else ""
    if isinstance(data, dict):
        return next((t for t in map(caption_text, data.values()) if t), "")
    if isinstance(data, list):
        return next((t for t in map(caption_text, data) if t), "")
    return ""


# ---------- 其他平台：查接口、调接口 ----------

def cached(name: str, load: Any) -> Any:
    path = CACHE_DIR / name
    try:
        if time.time() - path.stat().st_mtime < CACHE_SECONDS:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    value = load()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return value


def load_catalog(client: Client) -> dict[str, Any]:
    def load() -> dict[str, Any]:
        request = urllib.request.Request(tikhub.normalize_base_url(client.args.base_url) + "/openapi.json",
                                         headers={"User-Agent": "dbs-social-data/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=max(60, client.timeout)) as response:
                spec = json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            raise TikHubError(f"接口清单下载失败：{error}") from error
        schemas = (spec.get("components") or {}).get("schemas") or {}
        catalog = {}
        for path, methods in spec.get("paths", {}).items():
            for method, op in methods.items():
                if method not in ("get", "post"):
                    continue
                params = [{"name": p["name"], "required": bool(p.get("required")), "default": (p.get("schema") or {}).get("default")}
                          for p in op.get("parameters") or []]
                for content in ((op.get("requestBody") or {}).get("content") or {}).values():
                    schema = content.get("schema") or {}
                    schema = schemas.get(schema.get("$ref", "").split("/")[-1], schema)
                    params += [{"name": k, "required": k in (schema.get("required") or []), "default": v.get("default")}
                               for k, v in (schema.get("properties") or {}).items()]
                catalog[path] = {"method": method.upper(), "summary": (op.get("summary") or "").split("/")[0], "params": params}
        return catalog
    return cached("endpoints.json", load)


def load_prices(client: Client) -> dict[str, float]:
    def load() -> dict[str, float]:
        def rows(node: Any) -> list[dict[str, Any]]:
            if isinstance(node, list):
                return node if node and isinstance(node[0], dict) and "endpoint_uri" in node[0] else []
            if isinstance(node, dict):
                return next((r for r in map(rows, node.values()) if r), [])
            return []
        data = rows(client.get("/api/v1/tikhub/user/get_all_endpoints_info"))
        if not data:
            raise TikHubError("没有取到价格表。")
        return {r["endpoint_uri"].strip(): float(r["endpoint_cost"]) for r in data}
    return cached("prices.json", load)


def refusal(path: str, params: dict[str, Any]) -> str:
    if BLOCKED.search(path):
        return "这个接口会改动平台状态、需要登录凭证，或会批量取得个人名单，不在本工具的使用范围内。"
    if any(CREDENTIAL_PARAMS.search(name) and value for name, value in params.items()):
        return "不接收平台登录凭证。"
    return ""


def endpoints(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    client.budget(PRICE["basic"])
    words = args.query.lower().split()
    catalog, prices = load_catalog(client), load_prices(client)
    found = [{"path": path, "price_usd": prices.get(path), **entry} for path, entry in catalog.items()
             if all(w in f"{path} {entry['summary']}".lower() for w in words) and not BLOCKED.search(path)]
    return {"query": args.query, "count": len(found), "items": found[:args.limit]}


def call(client: Client, args: argparse.Namespace) -> dict[str, Any]:
    path = tikhub.normalize_api_path(args.path)
    params: dict[str, Any] = dict(tikhub.parse_params(args.param))
    reason = refusal(path, params)
    if reason:
        raise TikHubError(reason)
    entry = load_catalog(client).get(path)
    if not entry:
        raise TikHubError("接口清单里没有这个路径，先用 endpoints 查。")
    price = load_prices(client).get(path)
    if price is None:
        raise TikHubError("查不到这个接口的价格，没有调用。")
    if any(CREDENTIAL_PARAMS.search(p["name"]) and p["required"] for p in entry["params"]):
        raise TikHubError("这个接口必须提供平台登录凭证，不在本工具的使用范围内。")
    client.budget(price)
    if entry["method"] == "GET":
        response = client.get(path, **params)
    else:
        for name, value in params.items():
            try:
                params[name] = json.loads(value)
            except ValueError:
                pass
        response = client.post(path, params)
    return {"path": path, "data": response.get("data")}


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("必须大于 0")
    return number


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--max-cost", type=float, default=0.1, help="本次最多花多少美元，默认 0.1")
    common.add_argument("--estimate", action="store_true", help="只估算费用，不发请求")
    common.add_argument("--output", type=Path, help="把 JSON 存到文件")
    common.add_argument("--timeout", type=float, default=45.0)
    common.add_argument("--base-url", default=tikhub.os.environ.get("TIKHUB_BASE_URL", tikhub.DEFAULT_BASE_URL))
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, handler: Any, text: str) -> argparse.ArgumentParser:
        item = sub.add_parser(name, parents=[common], help=text)
        item.set_defaults(handler=handler)
        return item

    p = add("search", search, "按关键词找同题作品")
    p.add_argument("--keyword", required=True)
    p.add_argument("--platform", choices=tuple(SORTS), default="douyin")
    p.add_argument("--sort", choices=("general", "like", "latest"), default="like")
    p.add_argument("--within", choices=("0", "1", "7", "180"), default="0", help="抖音：最近几天内发布，0 为不限")
    p.add_argument("--pages", type=positive, default=2)
    p.add_argument("--plays", action="store_true", help="抖音：补查播放量")
    p = add("plays", plays, "只给挑中的几条抖音作品补播放量")
    p.add_argument("input", nargs="+", help="作品编号或 douyin.com/video/ 链接，可以给多条")
    p = add("account", account, "翻抖音账号的作品")
    p.add_argument("input", help="主页链接、作品链接或 sec_user_id")
    p.add_argument("--sort", choices=("like", "time"), default="like")
    p.add_argument("--min-likes", type=int, default=0)
    p.add_argument("--pages", type=positive, default=5, help="每页 20 条")
    p.add_argument("--plays", action="store_true", help="补查播放量和各项比率")
    p = add("compare", compare, "把一条作品和同账号近期作品的中位数比")
    p.add_argument("input", help="作品链接或作品编号")
    p.add_argument("--sample", type=positive, default=20)
    p = add("comments", comments, "读评论，滤掉互粉和纯夸奖")
    p.add_argument("input", help="作品链接或作品编号")
    p.add_argument("--pages", type=positive, default=5, help="每页最多 20 条，一页约 10 秒")
    p = add("hot", hot, "看抖音榜单")
    p.add_argument("--board", choices=tuple(BOARDS), default="low-fan",
                   help="low-fan 低粉爆款，finish 高完播，like 高点赞，follow 高涨粉，topic 飙升话题")
    p.add_argument("--window", type=int, choices=(1, 24, 72, 168), default=24, help="近多少小时")
    p.add_argument("--keyword", default="")
    p.add_argument("--tag", default="", help="领域，例如 美食")
    p.add_argument("--pages", type=positive, default=1)
    p = add("creator", creator, "查抖音达人的星图报价、粉丝画像和近期表现")
    p.add_argument("input", help="主页链接、作品链接或 sec_user_id")
    p = add("subtitle", subtitle, "取 YouTube 视频已有的字幕")
    p.add_argument("input")
    p.add_argument("--language", default="")
    p.add_argument("--output-dir", default="短视频文字稿")
    p.add_argument("--overwrite", action="store_true")
    p = add("endpoints", endpoints, "按关键词查其他平台可用的接口、参数和价格")
    p.add_argument("query", help="例如：bilibili 评论")
    p.add_argument("--limit", type=positive, default=20)
    p = add("call", call, "调用 endpoints 查到的只读接口")
    p.add_argument("--path", required=True)
    p.add_argument("--param", action="append", default=[], metavar="KEY=VALUE")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    client = Client(args)
    try:
        result = args.handler(client, args)
    except NeedsConfirmation as error:
        tikhub.emit_json({"ok": False, "needs_confirmation": True, "max_cost_usd": round(error.cost, 4),
                          "limit_usd": error.limit, "message": str(error)}, None)
        return 3
    except (TikHubError, OSError) as error:
        tikhub.emit_json({"ok": False, "error": str(error), "requests": client.requests}, None)
        return 2
    return emit({"ok": True, "command": args.command, "requests": client.requests,
                 "max_cost_usd": client.estimated, "missing_plays": client.missing_plays or None,
                 "plays_error": client.plays_error or None, **result}, args)


if __name__ == "__main__":
    raise SystemExit(main())
