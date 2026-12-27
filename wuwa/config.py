# -*- coding: utf-8 -*-
"""路径、配置存储（token 用 Windows DPAPI 加密）、日志"""
from __future__ import annotations

import base64
import ctypes
import datetime
import json
import logging
import os
import sys
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

APP_NAME = "库街区签到助手"
CONFIG_FILE = "account.json"
SETTINGS_FILE = "settings.json"


# ---------------------------------------------------------------- 路径

def app_dir() -> Path:
    """程序所在目录（打包后为 exe 同级目录，保证绿色免安装）"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def config_dir() -> Path:
    d = app_dir() / "config"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir() -> Path:
    d = app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- DPAPI

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    fn.restype = wintypes.BOOL

    blob_in, _buf = _make_blob(data)
    blob_out = _DATA_BLOB()
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI 调用失败，错误码 {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def encrypt_text(text: str) -> str:
    """用当前 Windows 用户凭据加密，换机器/换用户无法解密"""
    if not text:
        return ""
    try:
        return "dpapi:" + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii")
    except Exception:
        # 非 Windows 或调用失败时退回简单编码，仅防肉眼直读
        return "plain:" + base64.b64encode(text.encode("utf-8")).decode("ascii")


def decrypt_text(blob: str) -> str:
    if not blob:
        return ""
    try:
        if blob.startswith("dpapi:"):
            return _dpapi(base64.b64decode(blob[6:]), False).decode("utf-8")
        if blob.startswith("plain:"):
            return base64.b64decode(blob[6:]).decode("utf-8")
        return blob
    except Exception:
        return ""


# ---------------------------------------------------------------- 数据模型

@dataclass
class Account:
    """登录态与账号档案"""
    phone: str = ""
    user_id: str = ""
    nickname: str = ""
    signature: str = ""
    region: str = ""
    role_id: str = ""
    role_name: str = ""
    role_level: str = ""
    server_id: str = ""
    devcode: str = ""
    distinct_id: str = ""
    token: str = ""
    last_sign_date: str = ""
    last_gold: int = 0
    last_summary: str = ""

    @property
    def logged_in(self) -> bool:
        return bool(self.token and self.user_id)

    @property
    def display_name(self) -> str:
        return self.nickname or (self.phone and self.phone[:3] + "****" + self.phone[-4:]) or "未命名"

    def masked_phone(self) -> str:
        return self.phone[:3] + "****" + self.phone[-4:] if len(self.phone) == 11 else self.phone


# ---------------------------------------------------------------- 任务设置

@dataclass
class Settings:
    """任务开关与次数设置"""
    welfare: bool = True          # 游戏签到奖励（福利中心月度签到）
    bbs_sign: bool = True         # 社区签到（库街区用户签到）
    browse: bool = True           # 浏览帖子
    like: bool = True             # 点赞
    share: bool = True            # 分享
    auto_replenish: bool = False  # 自动补签漏签天数
    auto_start: bool = False      # 打开程序 5 秒后自动执行一次
    browse_count: int = 3
    like_count: int = 5
    share_count: int = 1

    def clamped(self) -> "Settings":
        self.browse_count = _clamp_int(self.browse_count, 1, 20, 3)
        self.like_count = _clamp_int(self.like_count, 1, 20, 5)
        self.share_count = _clamp_int(self.share_count, 1, 5, 1)
        return self


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(n, high))


def settings_path() -> Path:
    return config_dir() / SETTINGS_FILE


def load_settings() -> Settings:
    p = settings_path()
    if not p.exists():
        return Settings()
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return Settings()
    known = {f for f in Settings.__dataclass_fields__}
    st = Settings(**{k: v for k, v in raw.items() if k in known})
    return st.clamped()


def save_settings(st: Settings) -> None:
    st.clamped()
    p = settings_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(st), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


# ---------------------------------------------------------------- 读写

def config_path() -> Path:
    return config_dir() / CONFIG_FILE


def load_account() -> Account:
    p = config_path()
    if not p.exists():
        return Account()
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return Account()
    token = decrypt_text(raw.pop("token_enc", ""))
    known = {f for f in Account.__dataclass_fields__}
    acc = Account(**{k: v for k, v in raw.items() if k in known})
    acc.token = token
    return acc


def save_account(acc: Account) -> None:
    data = asdict(acc)
    token = data.pop("token", "")
    data["token_enc"] = encrypt_text(token)
    p = config_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def clear_account() -> None:
    p = config_path()
    if p.exists():
        p.unlink()


# ---------------------------------------------------------------- 日志

_logger: Optional[logging.Logger] = None


def get_logger() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger

    logger = logging.getLogger("wuwa")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    if not logger.handlers:
        fh = logging.FileHandler(
            log_dir() / f"{datetime.date.today():%Y-%m-%d}.log", encoding="utf-8"
        )
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(fh)
    _logger = logger
    return logger


def purge_old_logs(keep_days: int = 14) -> None:
    try:
        cutoff = datetime.date.today() - datetime.timedelta(days=keep_days)
        for f in log_dir().glob("*.log"):
            try:
                if datetime.date.fromisoformat(f.stem) < cutoff:
                    f.unlink()
            except Exception:
                pass
    except Exception:
        pass
