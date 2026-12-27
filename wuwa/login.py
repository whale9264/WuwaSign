# -*- coding: utf-8 -*-
"""短信登录：极验 → 发验证码 → sdkLogin → 拉昵称/角色"""
from __future__ import annotations

import re
import uuid
from typing import Any, Callable, Dict, List, Optional

from .client import (CODE_SMS_EXPIRED, EP, LOGIN_HEADERS, KuroClient,
                     NetworkError, TokenExpired)
from .config import Account, get_logger
from .geetest import CaptchaError, Geetest

# 库街区 App 的极验 captcha_id
CAPTCHA_ID = "3f7e2d848ce0cb7e7d019d621e556ce2"

LogFn = Optional[Callable[[str, str], None]]


class LoginError(Exception):
    """登录流程失败"""


def validate_phone(phone: str) -> str:
    phone = (phone or "").strip().replace(" ", "").replace("-", "")
    if not re.fullmatch(r"1[3-9]\d{9}", phone):
        raise LoginError("手机号格式有误，请输入 11 位手机号")
    return phone


def new_device() -> tuple[str, str]:
    """随机设备标识：devcode 40 位大写 hex，distinct_id 为 uuid4（服务端不绑定设备）"""
    return uuid.uuid4().hex.upper(), str(uuid.uuid4())


def _emit(log: LogFn, level: str, text: str) -> None:
    get_logger().info("%s %s", level, text)
    if log:
        log(level, text)


def send_sms(phone: str, log: LogFn = None, attempts: int = 3) -> None:
    """过极验后请求短信验证码"""
    phone = validate_phone(phone)
    last_err: Optional[Exception] = None

    for i in range(1, attempts + 1):
        _emit(log, "info", f"正在识别滑块验证码…（第 {i}/{attempts} 次）")
        try:
            with Geetest(CAPTCHA_ID) as gt:
                sec_code = gt.solve()
        except (CaptchaError, Exception) as e:      # 网络抖动 / 识别失败都重试
            last_err = e
            _emit(log, "warn", f"验证码识别失败：{e}")
            continue

        try:
            r = requests_post(EP["sms"], {"mobile": phone, "geeTestData": sec_code})
        except NetworkError as e:
            last_err = e
            _emit(log, "warn", str(e))
            continue

        if r == 200:
            _emit(log, "success", f"验证码已发送至 {phone[:3]}****{phone[-4:]}")
            return
        if r == 10000:
            raise LoginError("手机号格式有误，请检查后重试")
        last_err = LoginError(f"发送失败（code={r}），请重试")
        _emit(log, "warn", str(last_err))

    raise LoginError(f"验证码发送失败：{last_err}")


def requests_post(url: str, data: Dict[str, Any]) -> int:
    """不带 token 的裸 POST，返回 code

    必须带 devcode 头（原客户端用 event_hook 每请求补上），否则服务端回 102。
    """
    import requests

    headers = dict(LOGIN_HEADERS)
    headers["devcode"] = new_device()[0]
    try:
        r = requests.post(url, headers=headers, data=data, timeout=20)
        r.raise_for_status()
        return int(r.json().get("code", -1))
    except requests.RequestException as e:
        raise NetworkError(f"网络请求失败：{e}") from e
    except ValueError as e:
        raise NetworkError(f"响应解析失败：{e}") from e


def sdk_login(phone: str, code: str) -> tuple[str, str]:
    """用短信码换 token，返回 (token, userId)"""
    import requests

    phone = validate_phone(phone)
    code = (code or "").strip()
    if not code:
        raise LoginError("请输入短信验证码")

    try:
        headers = dict(LOGIN_HEADERS)
        headers["devcode"] = new_device()[0]
        r = requests.post(
            EP["sdk_login"],
            headers=headers,
            data={"code": code, "gameList": "", "mobile": phone},
            timeout=20,
        )
        r.raise_for_status()
        payload = r.json()
    except requests.RequestException as e:
        raise NetworkError(f"登录请求失败：{e}") from e
    except ValueError as e:
        raise NetworkError(f"响应解析失败：{e}") from e

    c = int(payload.get("code", -1))
    if c == CODE_SMS_EXPIRED:
        raise LoginError("验证码已过期，请重新获取")
    if c != 200:
        raise LoginError(f"登录失败：{payload.get('msg') or '未知错误'}")

    data = payload.get("data") or {}
    token = data.get("token") or ""
    user_id = str(data.get("userId") or "")
    if not token:
        raise LoginError("登录失败：未获取到 token")
    return token, user_id


def _unwrap(data: Any, *keys: str) -> Dict[str, Any]:
    """兼容 data 直接是对象或包了一层 user/roleList 的情况"""
    if not isinstance(data, dict):
        return {}
    for k in keys:
        v = data.get(k)
        if isinstance(v, dict):
            return v
    return data


def fetch_profile(client: KuroClient) -> Dict[str, Any]:
    res = client.user("mine")
    if not res.ok:
        raise LoginError(f"获取账号信息失败：{res.msg}")
    return _unwrap(res.data, "user", "mine", "userInfo")


def fetch_roles(client: KuroClient) -> List[Dict[str, Any]]:
    res = client.bbs("role_list", {"gameId": "3"})
    if not res.ok:
        raise LoginError(f"获取鸣潮角色失败：{res.msg}")
    data = res.data
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for k in ("roleList", "list", "roles"):
            v = data.get(k)
            if isinstance(v, list):
                return [r for r in v if isinstance(r, dict)]
    return []


def pick_role(roles: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not roles:
        return None
    for r in roles:
        if r.get("isDefault") in (True, 1, "1", "true"):
            return r
    return roles[0]


def login_with_token(token: str) -> Account:
    """直接用已有 token 登录（备用入口）"""
    token = (token or "").strip().strip('"').strip()
    if len(token) < 20:
        raise LoginError("token 格式不正确，请检查是否粘贴完整")
    acc = Account()
    acc.devcode, acc.distinct_id = new_device()
    client = KuroClient(token, acc.devcode, acc.distinct_id)
    try:
        acc = build_account("", token, "", client, acc)
    except TokenExpired:
        raise LoginError("token 已失效，请重新获取") from None
    except NetworkError as e:
        raise LoginError(str(e)) from None
    finally:
        client.close()
    return acc


def build_account(phone: str, token: str, user_id: str, client: KuroClient,
                  acc: Optional[Account] = None) -> Account:
    """补齐昵称、角色等信息"""
    acc = acc or Account()
    acc.phone = phone
    acc.token = token
    acc.user_id = user_id or acc.user_id
    if not acc.devcode or not acc.distinct_id:
        acc.devcode, acc.distinct_id = new_device()
    client.token = acc.token
    client.devcode = acc.devcode
    client.distinct_id = acc.distinct_id

    prof = fetch_profile(client)
    acc.user_id = str(prof.get("userId") or acc.user_id)
    acc.nickname = (prof.get("nickName") or prof.get("userName")
                    or prof.get("nickname") or "")
    acc.signature = prof.get("signature") or ""
    acc.region = prof.get("ipRegion") or ""
    mobile = str(prof.get("mobile") or "")
    if not acc.phone and mobile.isdigit() and len(mobile) == 11:
        acc.phone = mobile

    role = pick_role(fetch_roles(client))
    if role:
        acc.role_id = str(role.get("roleId") or "")
        acc.role_name = role.get("roleName") or ""
        acc.role_level = str(role.get("gameLevel") or "")
        acc.server_id = str(role.get("serverId") or "")
    return acc
