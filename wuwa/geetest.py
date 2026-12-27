# -*- coding: utf-8 -*-
"""极验 Geetest4 滑块验证码求解（同步版，基于 requests + opencv）"""
from __future__ import annotations

import hashlib
import json
import random
import string
import time
from typing import Any, Dict, Tuple
from urllib.parse import urljoin

import requests
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

LOAD_URL = "https://gcaptcha4.geetest.com/load"
VERIFY_URL = "https://gcaptcha4.geetest.com/verify"
IMG_BASE = "https://static.geetest.com/"

RSA_KEY_N = int(
    "00C1E3934D1614465B33053E7F48EE4EC87B14B95EF88947713D25EECBFF7E74C7977D02DC1D9451F79DD5D1C10C29ACB6A9B4D6FB7D0A0279B6719E1772565F09AF627715919221AEF91899CAE08C0D686D748B20A3603BE2318CA6BC2B59706592A9219D0BF05C9F65023A21D2330807252AE0066D59CEEFA5F2748EA80BAB81",
    16,
)
RSA_KEY_E = 0x10001

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0"
)


class CaptchaError(Exception):
    """验证码处理失败"""


def _now_ms() -> int:
    return round(time.time() * 1000)


def _rand(alphabet: str, n: int) -> str:
    return "".join(random.choice(alphabet) for _ in range(n))


def _guid() -> str:
    return _rand(string.ascii_lowercase + string.digits, 16)


def _rsa_enc(plain: str) -> str:
    key = RSA.construct((RSA_KEY_N, RSA_KEY_E))
    cipher = PKCS1_v1_5.new(key).encrypt(plain.encode("utf-8"))
    hex_str = cipher.hex()
    return hex_str if len(hex_str) % 2 == 0 else "0" + hex_str


def _geetest_w(track: Dict[str, Any]) -> str:
    """AES-CBC(随机16位key) 密文hex + RSA(key) 密文hex"""
    key = _guid()
    rsa_hex = _rsa_enc(key)
    aes = AES.new(key.encode("utf-8"), AES.MODE_CBC, b"0000000000000000")
    aes_hex = aes.encrypt(pad(json.dumps(track).encode("utf-8"), 16, "pkcs7")).hex()
    return aes_hex + rsa_hex


def _parse_jsonp(text: str) -> Dict[str, Any]:
    try:
        start = text.index("(")
        end = text.rindex(")")
        return json.loads(text[start + 1:end])
    except (ValueError, json.JSONDecodeError) as e:
        raise CaptchaError(f"极验响应解析失败：{text[:120]}") from e


def _slide_distance(bg_bytes: bytes, slice_bytes: bytes) -> int:
    import cv2
    import numpy as np

    bg = cv2.imdecode(np.frombuffer(bg_bytes, np.uint8), cv2.IMREAD_COLOR)
    sl = cv2.imdecode(np.frombuffer(slice_bytes, np.uint8), cv2.IMREAD_COLOR)
    if bg is None or sl is None:
        raise CaptchaError("验证码图片解码失败")

    bg_edge = cv2.Canny(cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY), 100, 200)
    sl_edge = cv2.Canny(cv2.cvtColor(sl, cv2.COLOR_BGR2GRAY), 100, 200)
    res = cv2.matchTemplate(bg_edge, sl_edge, cv2.TM_CCOEFF_NORMED)
    _, _, _, max_loc = cv2.minMaxLoc(res)
    return int(max_loc[0])


class Geetest:
    """一次实例对应一次完整验证（load → 滑块 → verify）"""

    def __init__(self, captcha_id: str, timeout: int = 15):
        self.captcha_id = captcha_id
        self.timeout = timeout
        self.callback = f"geetest_{_now_ms()}"   # 必须是 geetest_ + 13 位毫秒时间戳
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})
        self.info: Dict[str, Any] = {}

    # ---- 三步

    def _load(self) -> None:
        params = {
            "callback": self.callback,
            "captcha_id": self.captcha_id,
            "client_type": "web",
            "pt": "1",
            "lang": "zho",
        }
        r = self.session.get(LOAD_URL, params=params, timeout=self.timeout)
        r.raise_for_status()
        payload = _parse_jsonp(r.text)
        if payload.get("status") != "success" or not payload.get("data"):
            raise CaptchaError(f"验证码加载失败：{payload}")
        self.info = payload["data"]

    def _pow(self) -> Tuple[str, str]:
        d = self.info["pow_detail"]
        message = "|".join([
            str(d["version"]),
            str(d["bits"]),
            d["hashfunc"],
            d["datetime"],
            str(self.captcha_id),
            self.info["lot_number"],
            _guid(),
        ])
        h = hashlib.new(d["hashfunc"])
        h.update(message.encode("utf-8"))
        return message, h.hexdigest()

    def _track(self, pow_msg: str, pow_sign: str) -> Dict[str, Any]:
        if self.info.get("captcha_type") != "slide":
            raise CaptchaError(f"暂不支持的验证码类型：{self.info.get('captcha_type')}")

        bg = self.session.get(urljoin(IMG_BASE, self.info["bg"]), timeout=self.timeout)
        sl = self.session.get(urljoin(IMG_BASE, self.info["slice"]), timeout=self.timeout)
        bg.raise_for_status()
        sl.raise_for_status()
        distance = _slide_distance(bg.content, sl.content)

        # 这些常量必须原样保留，改动会导致 verify 不通过
        return {
            "setLeft": distance,
            "passtime": 1718,
            "userresponse": distance / 1.0059466666666665 + 2,
            "device_id": "",
            "lot_number": self.info["lot_number"],
            "pow_msg": pow_msg,
            "pow_sign": pow_sign,
            "geetest": "captcha",
            "lang": "zh",
            "ep": "123",
            "biht": "1426265548",
            "dRjQ": "738u",
            "em": {"ph": 0, "cp": 0, "ek": "11", "wd": 1, "nt": 0, "si": 0, "sc": 0},
        }

    def _verify(self, w: str) -> Dict[str, Any]:
        params = {
            "callback": self.callback,
            "captcha_id": self.captcha_id,
            "client_type": "web",
            "lot_number": self.info["lot_number"],
            "payload": self.info["payload"],
            "process_token": self.info["process_token"],
            "payload_protocol": "1",
            "pt": "1",
            "w": w,
        }
        r = self.session.get(VERIFY_URL, params=params, timeout=self.timeout)
        r.raise_for_status()
        payload = _parse_jsonp(r.text)
        if payload.get("status") != "success":
            raise CaptchaError(f"验证未通过：{payload.get('reason') or payload}")
        return payload

    # ---- 对外

    def solve(self) -> str:
        self._load()
        pow_msg, pow_sign = self._pow()
        w = _geetest_w(self._track(pow_msg, pow_sign))
        return json.dumps(self._verify(w)["data"]["seccode"])

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def __enter__(self) -> "Geetest":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
