# -*- coding: utf-8 -*-
"""签到流程：福利中心月签 + 板块签到 + 每日任务"""
from __future__ import annotations

import datetime
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .client import (BBS_SIGN_GAME_ID, CODE_ALREADY_SIGNED, CODE_BBS_SIGNED,
                     CODE_OK, WUWA_FORUM_ID, WUWA_GAME_ID, WUWA_SERVER_ID,
                     ApiResult, KuroClient)
from .config import Account, Settings, get_logger, load_settings

LogFn = Callable[[str, str], None]
ProgressFn = Callable[[float, str], None]

TASK_SIGN = "用户签到"
TASK_VIEW = "浏览3篇帖子"
TASK_LIKE = "点赞5次"
TASK_SHARE = "分享1次帖子"


def _emit(progress: Optional[ProgressFn], ratio: float, text: str = "") -> None:
    if progress is None:
        return
    try:
        progress(max(0.0, min(1.0, ratio)), text)
    except Exception:
        pass


def task_kind(remark: str) -> str:
    """按服务端任务名（会随次数变化）归类"""
    if "签到" in remark:
        return "sign"
    if "浏览" in remark:
        return "view"
    if "点赞" in remark:
        return "like"
    if "分享" in remark:
        return "share"
    return ""


def _log(log: LogFn, level: str, msg: str) -> None:
    logger = get_logger()
    if level == "error":
        logger.error(msg)
    elif level in ("warn", "warning"):
        logger.warning(msg)
    else:
        logger.info(msg)
    log(level, msg)


def client_for(acc: Account) -> KuroClient:
    return KuroClient(acc.token, acc.devcode, acc.distinct_id)


@dataclass
class SignReport:
    welfare: str = ""
    bbs: str = ""
    tasks: List[str] = field(default_factory=list)
    gold: Optional[int] = None
    gain: Optional[int] = None
    ok: bool = True

    def summary(self) -> str:
        parts = []
        for item in (self.welfare, self.bbs):
            if item and item != "已跳过":
                parts.append(item)
        if self.gold is not None:
            parts.append(f"金币 {self.gold}")
        return "｜".join(parts) or "无结果"


# ---------------------------------------------------------------- 福利中心

def _this_month() -> str:
    """接口只认两位月份（如 "11"），传 "2026-11" 会返回 1501 未查询到活动配置"""
    return datetime.date.today().strftime("%m")


def today_reward(client: KuroClient, acc: Account) -> str:
    """查询今日签到的奖励名称，失败返回空串"""
    try:
        res = client.game("game_record", {
            "gameId": WUWA_GAME_ID,
            "serverId": acc.server_id or WUWA_SERVER_ID,
            "roleId": acc.role_id,
            "userId": acc.user_id,
            "reqMonth": _this_month(),
        })
    except Exception:
        return ""
    if not res.ok:
        return ""
    records = res.data if isinstance(res.data, list) else []
    today = datetime.date.today().isoformat()

    def _fmt(r: Dict[str, Any]) -> str:
        name = str(r.get("goodsName") or "")
        try:
            num = int(r.get("goodsNum") or 1)
        except (TypeError, ValueError):
            num = 1
        if not name:
            return ""
        return f"{name}×{num}" if num > 1 else name

    for r in records:
        if not isinstance(r, dict):
            continue
        raw = str(r.get("sigInDate") or r.get("signInDate") or r.get("date") or "")
        if raw[:10] == today:
            name = _fmt(r)
            if name:
                return name
    return _fmt(records[0]) if records and isinstance(records[0], dict) else ""


def welfare_sign(client: KuroClient, acc: Account, log: LogFn) -> str:
    """鸣潮福利中心月度签到"""
    if not acc.role_id:
        _log(log, "warn", "未找到鸣潮角色，跳过福利中心签到")
        return "未绑定角色"

    res: ApiResult = client.game("game_sign", {
        "gameId": WUWA_GAME_ID,
        "serverId": acc.server_id or WUWA_SERVER_ID,
        "roleId": acc.role_id,
        "userId": acc.user_id,
        "reqMonth": _this_month(),
    })

    if res.code == CODE_ALREADY_SIGNED or "已签到" in res.msg:
        reward = today_reward(client, acc)
        text = "福利中心：今日已签到" + (f"，获得「{reward}」" if reward else "")
        _log(log, "success", text)
        return "已签到"

    if res.ok:
        reward = today_reward(client, acc)
        text = f"福利中心：签到成功" + (f"，获得「{reward}」" if reward else "")
        _log(log, "success", text)
        return "签到成功"

    _log(log, "error", f"福利中心：签到失败（{res.code} {res.msg}）")
    return f"失败：{res.msg}"


def check_replenish(client: KuroClient, acc: Account, log: LogFn) -> Dict[str, Any]:
    """查询漏签情况（仅在开启自动补签时调用）"""
    try:
        res = client.game("game_init", {
            "gameId": WUWA_GAME_ID,
            "serverId": acc.server_id or WUWA_SERVER_ID,
            "roleId": acc.role_id,
            "userId": acc.user_id,
        })
    except Exception as e:
        _log(log, "warn", f"补签信息查询失败：{e}")
        return {}
    if not res.ok or not isinstance(res.data, dict):
        return {}
    d = res.data
    # 官方字段拼写为 omissionNnm（两个 n），老代码写成 omissionNum 导致永远取不到
    missing = int(d.get("omissionNnm") or d.get("omissionNum") or 0)
    return {
        "missing": missing,
        "repleNum": int(d.get("repleNum") or 0),
        "expendGold": int(d.get("expendGold") or 0),
        "isSigIn": bool(d.get("isSigIn")),
        "sigInNum": int(d.get("sigInNum") or 0),
    }


def replenish_sign(client: KuroClient, acc: Account, log: LogFn) -> str:
    info = check_replenish(client, acc, log)
    if not info:
        return "无法获取补签信息"
    times = min(info["repleNum"], info["missing"])
    if times <= 0:
        _log(log, "info", "补签：当前没有可补签的天数")
        return "无需补签"
    cost = info["expendGold"] * times
    _log(log, "info", f"补签：漏签 {info['missing']} 天，本次补 {times} 天，共需 {cost} 金币")

    res = client.game("game_replen", {
        "gameId": WUWA_GAME_ID,
        "serverId": acc.server_id or WUWA_SERVER_ID,
        "roleId": acc.role_id,
        "userId": acc.user_id,
        "repleNum": str(times),
    })
    if res.ok:
        _log(log, "success", f"补签成功：{times} 天")
        return f"补签 {times} 天"
    _log(log, "warn", f"补签失败：{res.msg}")
    return f"补签失败：{res.msg}"


# ---------------------------------------------------------------- 板块签到

def bbs_sign(client: KuroClient, log: LogFn) -> str:
    """库街区用户签到（gameId 固定为 2，实测其它值均报参数错误）"""
    res = client.bbs("bbs_sign", {"gameId": BBS_SIGN_GAME_ID})
    if res.ok:
        _log(log, "success", "库街区：签到成功（+30 金币）")
        return "签到成功"
    # 重复签到时服务端返回 10101「当前版本过低」，实为已签到
    if res.code == CODE_BBS_SIGNED:
        _log(log, "success", "库街区：今日已签到")
        return "已签到"
    _log(log, "error", f"库街区：签到失败（{res.code} {res.msg}）")
    return f"失败：{res.msg}"


# ---------------------------------------------------------------- 每日任务

def get_tasks(client: KuroClient) -> List[Dict[str, Any]]:
    res = client.bbs("task_list", {"gameId": "0"})
    if res.ok and isinstance(res.data, dict):
        tasks = res.data.get("dailyTask")
        if isinstance(tasks, list):
            return [t for t in tasks if isinstance(t, dict)]
    return []


def task_done(task: Dict[str, Any]) -> bool:
    """process 字段是浮点数（1.0），不能直接和字符串 "1" 比较"""
    try:
        return float(task.get("process") or 0) >= 1
    except (TypeError, ValueError):
        return False


def daily_gold(client: KuroClient) -> tuple[int, int]:
    """(今日已得金币, 今日上限)"""
    res = client.bbs("task_list", {"gameId": "0"})
    if res.ok and isinstance(res.data, dict):
        try:
            return (int(res.data.get("currentDailyGold") or 0),
                    int(res.data.get("maxDailyGold") or 0))
        except (TypeError, ValueError):
            pass
    return (0, 0)


def get_forum_posts(client: KuroClient, size: int = 20) -> List[Dict[str, Any]]:
    res = client.bbs("forum_list", {
        "forumId": WUWA_FORUM_ID,
        "gameId": WUWA_GAME_ID,
        "pageIndex": "1",
        "pageSize": str(size),
        "searchType": "3",
        "timeType": "0",
    })
    if res.ok and isinstance(res.data, dict):
        posts = res.data.get("postList")
        if isinstance(posts, list):
            return [p for p in posts if isinstance(p, dict) and p.get("postId")]
    return []


def _view_post(client: KuroClient, post_id: str) -> bool:
    res = client.bbs("post_detail", {
        "isOnlyPublisher": "0",
        "postId": post_id,
        "showOrderTyper": "2",
    })
    return res.ok


def _like_post(client: KuroClient, post_id: str, user_id: str, forum_id: Any = 11) -> bool:
    res = client.bbs("like", {
        "forumId": forum_id or 11,
        "gameId": 3,
        "likeType": 1,
        "operateType": 1,
        "postCommentId": "",
        "postCommentReplyId": "",
        "postId": post_id,
        "postType": 1,
        "toUserId": user_id,
    })
    return res.ok


def _share(client: KuroClient) -> bool:
    return client.bbs("share", {"gameId": 3}).ok


def task_view_posts(client: KuroClient, log: LogFn, count: int = 3) -> str:
    posts = get_forum_posts(client)
    if not posts:
        _log(log, "warn", "浏览帖子：获取帖子列表失败")
        return "获取列表失败"
    need = 3
    target = min(count, len(posts))
    done = 0
    for p in posts[:target]:
        if _view_post(client, str(p["postId"])):
            done += 1
        time.sleep(0.7)
    ok = done >= min(need, target)
    _log(log, "success" if ok else "warn", f"浏览帖子：{done}/{target}（任务需要 {need} 篇）")
    if not ok:
        _log(log, "warn", f"浏览次数不足，任务可能无法完成；建议把浏览篇数设为 {need}")
    return f"{done}/{target}"


def task_like_posts(client: KuroClient, log: LogFn, count: int = 5) -> str:
    posts = get_forum_posts(client)
    if not posts:
        _log(log, "warn", "点赞：获取帖子列表失败")
        return "获取列表失败"
    need = 5
    target = min(max(count, 1), len(posts))
    done = 0
    for p in posts[:target]:
        if _like_post(client, str(p["postId"]), str(p.get("userId") or ""),
                      p.get("forumId") or 11):
            done += 1
        time.sleep(0.7)
    ok = done >= min(need, target)
    _log(log, "success" if ok else "warn", f"点赞：{done}/{target}（任务需要 {need} 次）")
    if not ok:
        _log(log, "warn", f"点赞次数不足，任务可能无法完成；建议把点赞次数设为 {need}")
    return f"{done}/{target}"


def task_share(client: KuroClient, log: LogFn, count: int = 1) -> str:
    target = max(1, count)
    done = 0
    for _ in range(target):
        if _share(client):
            done += 1
        time.sleep(0.5)
    ok = done >= 1
    _log(log, "success" if ok else "warn", f"分享帖子：{done}/{target}")
    return f"{done}/{target}"


def run_daily_tasks(client: KuroClient, log: LogFn, settings: Settings,
                    progress: Optional[ProgressFn] = None) -> List[str]:
    tasks = get_tasks(client)
    if not tasks:
        _log(log, "warn", "未获取到每日任务列表")
        return []

    pending = [t for t in tasks if not task_done(t)]
    if not pending:
        _log(log, "info", "每日任务：今日已全部完成")
        return []

    enabled = {
        "sign": settings.bbs_sign,
        "view": settings.browse,
        "like": settings.like,
        "share": settings.share,
    }
    todo = []
    for t in pending:
        remark = str(t.get("remark") or "")
        kind = task_kind(remark)
        if not kind:
            continue
        if not enabled.get(kind, True):
            _log(log, "info", f"任务「{remark}」已在设置中关闭，跳过")
            continue
        todo.append((kind, remark))

    if not todo:
        _log(log, "info", "每日任务：没有需要执行的任务")
        return []

    results: List[str] = []
    for i, (kind, remark) in enumerate(todo):
        _emit(progress, i / len(todo), f"执行：{remark}")
        _log(log, "info", f"执行任务：{remark}")
        try:
            if kind == "sign":
                r = bbs_sign(client, log)
            elif kind == "view":
                r = task_view_posts(client, log, settings.browse_count)
            elif kind == "like":
                r = task_like_posts(client, log, settings.like_count)
            else:
                r = task_share(client, log, settings.share_count)
        except Exception as e:
            _log(log, "error", f"{remark} 执行异常：{e}")
            r = "异常"
        results.append(f"{remark} {r}")
        _emit(progress, (i + 1) / len(todo), f"完成：{remark}")
        time.sleep(0.8)
    return results


# ---------------------------------------------------------------- 总流程

def get_gold(client: KuroClient) -> Optional[int]:
    res = client.bbs("gold")
    if res.ok and isinstance(res.data, dict):
        try:
            return int(res.data.get("goldNum") or 0)
        except (TypeError, ValueError):
            return None
    return None


def run_all(acc: Account, log: LogFn, settings: Optional[Settings] = None,
            auto_replenish: Optional[bool] = None,
            progress: Optional[ProgressFn] = None) -> SignReport:
    """按任务设置执行完整签到流程"""
    st = (settings or load_settings()).clamped()
    if auto_replenish is None:
        auto_replenish = st.auto_replenish

    report = SignReport()
    client = client_for(acc)
    try:
        _emit(progress, 0.02, "读取账号信息")
        gold_before = get_gold(client)

        if st.welfare:
            _log(log, "info", "① 游戏签到奖励（福利中心月度签到）")
            report.welfare = welfare_sign(client, acc, log)
        else:
            report.welfare = "已跳过"
            _log(log, "info", "① 游戏签到奖励：已关闭，跳过")
        _emit(progress, 0.30, "福利中心完成")

        if st.bbs_sign:
            _log(log, "info", "② 社区签到")
            report.bbs = bbs_sign(client, log)
        else:
            report.bbs = "已跳过"
            _log(log, "info", "② 社区签到：已关闭，跳过")
        _emit(progress, 0.45, "社区签到完成")

        _log(log, "info", "③ 库街区每日任务")
        report.tasks = run_daily_tasks(
            client, log, st,
            progress=lambda r, t: _emit(progress, 0.45 + 0.45 * r, t))
        _emit(progress, 0.92, "每日任务完成")

        if auto_replenish and acc.role_id:
            _log(log, "info", "④ 自动补签检查")
            replenish_sign(client, acc, log)

        tasks_after = get_tasks(client)
        gain = sum(int(t.get("gainGold") or 0) for t in tasks_after if task_done(t))

        report.gold = get_gold(client)
        if gold_before is not None and report.gold is not None:
            report.gain = report.gold - gold_before
        elif gain:
            report.gain = gain

        done = sum(1 for t in tasks_after if task_done(t))
        if tasks_after:
            cur, mx = daily_gold(client)
            _log(log, "info", f"今日任务进度：{done}/{len(tasks_after)}，今日金币 {cur}/{mx}")
        _emit(progress, 1.0, "全部完成")
        return report
    finally:
        client.close()
