# -*- coding: utf-8 -*-
"""库街区 API 客户端：端点、请求头、统一响应封装"""
from __future__ import annotations

import socket
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import requests

from .config import get_logger

BASE = "https://api.kurobbs.com"

# ---------------------------------------------------------------- 端点

EP = {
    "mine":        f"{BASE}/user/mineV2",
    "bbs_sign":    f"{BASE}/user/signIn",
    "role_list":   f"{BASE}/user/role/findRoleList",
    "forum_list":  f"{BASE}/forum/list",
    "post_detail": f"{BASE}/forum/getPostDetail",
    "like":        f"{BASE}/forum/like",
    "task_list":   f"{BASE}/encourage/level/getTaskProcess",
    "share":       f"{BASE}/encourage/level/shareTask",
    "gold":        f"{BASE}/encourage/gold/getTotalGold",
    "game_sign":   f"{BASE}/encourage/signIn/v2",
    "game_init":   f"{BASE}/encourage/signIn/initSignInV2",
    "game_replen": f"{BASE}/encourage/signIn/repleSigInV2",
    "game_record": f"{BASE}/encourage/signIn/queryRecordV2",
    "sms":         f"{BASE}/user/getSmsCode",
    "sdk_login":   f"{BASE}/user/sdkLogin",
    "game_widget": f"{BASE}/gamer/widget/game3/getData",
}

# ---------------------------------------------------------------- 错误码

CODE_OK = 200
CODE_ALREADY_SIGNED = 1511      # 福利中心：今日已签
CODE_BBS_SIGNED = 10101          # 板块签到重复：接口实际返回"当前版本过低"（官方埋的坑）
CODE_TOKEN_EXPIRED = 220
CODE_PARAM_ERROR = 10000
CODE_USER_ERROR = 1513
CODE_SMS_EXPIRED = 132

# ---------------------------------------------------------------- 请求头

_COMMON = {
    "Accept": "*/*",
    "Accept-Language": "zh-CN,zh-Hans;q=0.9",
    "Connection": "keep-alive",
}

BBS_HEADERS = {
    **_COMMON,
    "Host": "api.kurobbs.com",
    "source": "ios",
    "lang": "zh-Hans",
    "User-Agent": "KuroGameBox/48 CFNetwork/1492.0.1 Darwin/23.3.0",
    "channelId": "1",
    "channel": "appstore",
    "version": "2.2.0",
    "model": "iPhone15,2",
    "osVersion": "17.3",
    "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
}

GAME_HEADERS = {
    **_COMMON,
    "Host": "api.kurobbs.com",
    "Accept": "application/json, text/plain, */*",
    "Sec-Fetch-Site": "same-site",
    "source": "ios",
    "Sec-Fetch-Mode": "cors",
    "Origin": "https://web-static.kurobbs.com",
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) KuroGameBox/2.2.0"
    ),
}

USER_INFO_HEADERS = {
    "osversion": "Android",
    "countrycode": "CN",
    "ip": "10.0.2.233",
    "model": "2211133C",
    "source": "android",
    "lang": "zh-Hans",
    "version": "1.0.9",
    "versioncode": "1090",
    "content-type": "application/x-www-form-urlencoded",
    "accept-encoding": "gzip",
    "user-agent": "okhttp/3.10.0",
}

LOGIN_HEADERS = {
    "Host": "api.kurobbs.com",
    "osversion": "Android",
    "countrycode": "CN",
    "model": "MIX 2",
    "source": "android",
    "lang": "zh-Hans",
    "version": "2.2.0",
    "versioncode": "2200",
    "channelid": "4",
    "content-type": "application/x-www-form-urlencoded",
    "user-agent": "okhttp/3.11.0",
}

# 鸣潮服务器 ID
WUWA_SERVER_ID = "76402e5b20be2c39f095a152090afddc"
# 库街区签到固定 gameId（实测 3 返回参数错误，只有 2 可用）
BBS_SIGN_GAME_ID = "2"
# 鸣潮板块 forumId / gameId
WUWA_FORUM_ID = "9"
WUWA_GAME_ID = "3"


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- 响应

@dataclass
class ApiResult:
    ok: bool = False
    code: int = -1
    msg: str = ""
    data: Any = None

    @classmethod
    def from_json(cls, payload: Dict[str, Any]) -> "ApiResult":
        code = int(payload.get("code", -1))
        return cls(
            ok=(code == CODE_OK),
            code=code,
            msg=str(payload.get("msg") or payload.get("message") or ""),
            data=payload.get("data"),
        )

    def as_dict(self) -> Dict[str, Any]:
        return {"ok": self.ok, "code": self.code, "msg": self.msg}


class NetworkError(Exception):
    """网络异常"""


class TokenExpired(Exception):
    """token 失效"""


# ---------------------------------------------------------------- 客户端

class KuroClient:
    """封装三种请求头（论坛 / 游戏 / 用户信息）"""

    def __init__(self, token: str = "", devcode: str = "", distinct_id: str = ""):
        self.token = token
        self.devcode = devcode
        self.distinct_id = distinct_id
        self.ip = local_ip()
        self.session = requests.Session()
        self.log = get_logger()

    # ---- 请求头

    def bbs_headers(self) -> Dict[str, str]:
        h = dict(BBS_HEADERS)
        h.update({
            "Cookie": f"user_token={self.token}",
            "Ip": self.ip,
            "distinct_id": self.distinct_id,
            "devCode": self.devcode,
            "token": self.token,
        })
        return h

    def game_headers(self) -> Dict[str, str]:
        h = dict(GAME_HEADERS)
        h.update({
            "devCode": (
                f"{self.ip}, Mozilla/5.0 (iPhone; CPU iPhone OS 17_3 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) KuroGameBox/2.2.0"
            ),
            "token": self.token,
        })
        return h

    def user_headers(self) -> Dict[str, str]:
        h = dict(USER_INFO_HEADERS)
        h.update({
            "devcode": self.devcode,
            "distinct_id": self.distinct_id,
            "token": self.token,
        })
        return h

    # ---- 底层

    def _post(self, url: str, headers: Dict[str, str],
              data: Optional[Dict[str, Any]] = None,
              cookies: Optional[Dict[str, str]] = None,
              timeout: int = 20) -> ApiResult:
        try:
            r = self.session.post(url, headers=headers, data=data or {},
                                  cookies=cookies, timeout=timeout)
            r.raise_for_status()
            payload = r.json()
        except requests.RequestException as e:
            raise NetworkError(f"网络请求失败：{e}") from e
        except ValueError as e:
            raise NetworkError(f"响应解析失败：{e}") from e

        res = ApiResult.from_json(payload)
        self.log.debug("POST %s %s -> %s %s", url, data, res.code, res.msg)
        if res.code == CODE_TOKEN_EXPIRED:
            raise TokenExpired(res.msg or "登录已过期，请重新登录")
        return res

    # ---- 三个入口

    def bbs(self, key: str, data: Optional[Dict[str, Any]] = None) -> ApiResult:
        return self._post(EP[key], self.bbs_headers(), data)

    def game(self, key: str, data: Optional[Dict[str, Any]] = None) -> ApiResult:
        return self._post(EP[key], self.game_headers(), data)

    def user(self, key: str, data: Optional[Dict[str, Any]] = None) -> ApiResult:
        return self._post(EP[key], self.user_headers(), data)

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass
