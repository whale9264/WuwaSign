# -*- coding: utf-8 -*-
"""图形界面（tkinter，无第三方 UI 依赖）"""
from __future__ import annotations

import base64
import datetime
import json
import queue
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable, Optional

import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

from . import __version__
from .client import KuroClient, NetworkError, TokenExpired
from .config import (Account, Settings, app_dir, clear_account, config_dir,
                     load_account, load_settings, log_dir, purge_old_logs,
                     save_account, save_settings)
from .login import (LoginError, build_account, login_with_token, new_device,
                    sdk_login, send_sms, validate_phone)
from .signin import SignReport, client_for, get_gold, run_all

# ---------------------------------------------------------------- 配色

BG = "#0f1115"
CARD = "#171a21"
CARD_2 = "#1d2129"
BORDER = "#262b35"
TEXT = "#e6e9ef"
MUTED = "#8b93a3"
ACCENT = "#4c7dff"
ACCENT_HOVER = "#3f6ce8"
GREEN = "#3fb950"
ORANGE = "#d29922"
RED = "#f85149"
BLUE = "#58a6ff"

FONT = "Microsoft YaHei UI"
MONO = "Consolas"


def _fmt_now() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def _settings_text(st: Settings) -> str:
    """把任务设置压成一行简短说明"""
    names = (("bbs_sign", "社区签到"), ("welfare", "游戏签到"),
             ("browse", "浏览"), ("like", "点赞"), ("share", "分享"))
    on = [label for key, label in names if getattr(st, key)]
    parts = ["任务设置：" + ("、".join(on) if on else "全部关闭")]
    if st.browse:
        parts.append(f"浏览 {st.browse_count} 篇")
    if st.like:
        parts.append(f"点赞 {st.like_count} 次")
    if st.share:
        parts.append(f"分享 {st.share_count} 次")
    if st.auto_replenish:
        parts.append("自动补签")
    if st.auto_start:
        parts.append("启动 5 秒后自动执行")
    return "，".join(parts)


class Button(tk.Button):
    """扁平按钮，带 hover 效果"""

    def __init__(self, master: tk.Misc, text: str, command: Callable[[], None],
                 kind: str = "primary", width: int = 0, **kw: Any):
        if kind == "primary":
            bg, fg, hover, active_fg = ACCENT, "#ffffff", ACCENT_HOVER, "#ffffff"
        elif kind == "ghost":
            bg, fg, hover, active_fg = CARD_2, TEXT, "#252b36", TEXT
        elif kind == "danger":
            bg, fg, hover, active_fg = "#33211f", "#ff9d94", "#432927", "#ffb6ae"
        else:
            bg, fg, hover, active_fg = CARD_2, MUTED, "#252b36", TEXT

        super().__init__(
            master, text=text, command=command,
            bg=bg, fg=fg, activebackground=hover, activeforeground=active_fg,
            disabledforeground="#5a6272", relief="flat", bd=0,
            highlightthickness=0, cursor="hand2",
            font=(FONT, 10), padx=16, pady=8,
            **({"width": width} if width else {}), **kw,
        )
        self._bg, self._hover = bg, hover
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _e: Any) -> None:
        if str(self["state"]) != "disabled":
            self.configure(bg=self._hover)

    def _on_leave(self, _e: Any) -> None:
        self.configure(bg=self._bg)

    def set_bg(self, bg: str) -> None:
        self._bg = bg
        self.configure(bg=bg)


# ---------------------------------------------------------------- 登录窗口

class LoginDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, on_success: Callable[[Account], None]):
        super().__init__(master)
        self.on_success = on_success
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self._countdown = 0
        self._busy = False
        self.mode = "sms"

        self.title("登录库街区账号")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self._build()
        self.update_idletasks()
        self._center(master, 470, self.winfo_reqheight())
        self.grab_set()
        self.phone_entry.focus_set()
        self.after(60, self._poll)

    # ---- 布局

    def _build(self) -> None:
        wrap = tk.Frame(self, bg=BG, padx=28, pady=22)
        wrap.pack(fill="both", expand=True)

        tk.Label(wrap, text="登录库街区账号", bg=BG, fg=TEXT,
                 font=(FONT, 15, "bold")).pack(anchor="w")
        tk.Label(wrap, text="登录一次长期有效，之后一键签到无需再输验证码", bg=BG,
                 fg=MUTED, font=(FONT, 9)).pack(anchor="w", pady=(2, 14))

        seg = tk.Frame(wrap, bg=CARD_2)
        seg.pack(anchor="w", pady=(0, 16))
        self.tabs: dict[str, tk.Label] = {}
        for mode, text in (("sms", "短信登录"), ("token", "Token 登录")):
            lb = tk.Label(seg, text=text, bg=CARD_2, fg=MUTED,
                          font=(FONT, 10), padx=16, pady=7, cursor="hand2")
            lb.pack(side="left")
            lb.bind("<Button-1>", lambda _e, m=mode: self._switch_to(m))
            self.tabs[mode] = lb

        self.body = tk.Frame(wrap, bg=BG)
        self.body.pack(fill="both", expand=True)
        self.sms_page = tk.Frame(self.body, bg=BG)
        self.token_page = tk.Frame(self.body, bg=BG)

        # --- 短信页
        p = self.sms_page
        tk.Label(p, text="手机号", bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
        row1 = tk.Frame(p, bg=BG)
        row1.pack(fill="x", pady=(4, 12))
        self.phone_entry = self._entry(row1)
        self.phone_entry.pack(side="left", fill="x", expand=True, ipady=7, ipadx=8)
        self.code_btn = Button(row1, "获取验证码", self._send_code, kind="ghost")
        self.code_btn.pack(side="left", padx=(8, 0))

        tk.Label(p, text="短信验证码", bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
        self.sms_entry = self._entry(p)
        self.sms_entry.pack(fill="x", pady=(4, 10), ipady=7, ipadx=8)
        self.sms_entry.bind("<Return>", lambda _e: self._do_login())

        tk.Label(p, text="注意：短信登录会签发新的登录凭证，可能让手机 App 掉线。"
                         "\n想在手机和电脑上同时使用，请改用「Token 登录」。",
                 bg=BG, fg="#d29922", font=(FONT, 8), wraplength=400,
                 justify="left").pack(anchor="w", pady=(0, 12))
        self.login_btn = Button(p, "登 录", self._do_login)
        self.login_btn.pack(fill="x", ipady=3)

        # --- Token 页
        p2 = self.token_page
        tk.Label(p2, text="库街区 token", bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
        self.token_text = tk.Text(
            p2, height=4, bg=CARD_2, fg=TEXT, insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=ACCENT, font=(MONO, 9), padx=8, pady=8, wrap="char",
        )
        self.token_text.pack(fill="x", pady=(4, 8))
        tk.Label(p2, text="以 eyJhbGciOiJIUzI1NiJ9 开头的长字符串；短信通道异常时可改用此方式",
                 bg=BG, fg="#4d5563", font=(FONT, 8), wraplength=400,
                 justify="left").pack(anchor="w", pady=(0, 6))
        tk.Label(p2,
                 text="获取方式：解包安卓备份，打开 "
                      "库街区(com.kurogame.kjq).bak/apps/com.kurogame.kjq/f/mmkv/user_data，"
                      "或在整个备份里搜索 eyJhbGciOiJIUzI1NiJ9；也可以抓包取请求头里的 token。",
                 bg=BG, fg="#4d5563", font=(FONT, 8), wraplength=400,
                 justify="left").pack(anchor="w", pady=(0, 12))
        self.token_btn = Button(p2, "用 Token 登录", self._do_token_login)
        self.token_btn.pack(fill="x", ipady=3)

        self.hint = tk.Label(wrap, text="", bg=BG, fg=MUTED, font=(FONT, 9),
                             wraplength=400, justify="left")
        self.hint.pack(fill="x", pady=(10, 0))

        tk.Label(wrap, text="登录凭证仅加密保存在本机，不会上传到任何服务器",
                 bg=BG, fg="#4d5563", font=(FONT, 8)).pack(side="bottom", anchor="w",
                                                          pady=(14, 0))

        self._switch_to("sms")

    def _entry(self, master: tk.Misc) -> tk.Entry:
        return tk.Entry(
            master, bg=CARD_2, fg=TEXT, insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=ACCENT,
            font=(FONT, 11),
        )

    def _center(self, master: tk.Misc, w: int, h: int) -> None:
        self.update_idletasks()
        x = master.winfo_rootx() + (master.winfo_width() - w) // 2
        y = master.winfo_rooty() + (master.winfo_height() - h) // 3
        self.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")

    # ---- 交互

    def _switch_to(self, mode: str) -> None:
        self.mode = mode
        for m, lb in self.tabs.items():
            active = m == mode
            lb.configure(bg=ACCENT if active else CARD_2,
                         fg="#ffffff" if active else MUTED)
        self.sms_page.pack_forget()
        self.token_page.pack_forget()
        page = self.sms_page if mode == "sms" else self.token_page
        page.pack(fill="both", expand=True)
        self._hint("")
        if mode == "sms":
            self.phone_entry.focus_set()
        else:
            self.token_text.focus_set()

    def _do_token_login(self) -> None:
        if self._busy:
            return
        token = self.token_text.get("1.0", "end").strip()
        if not token:
            self._hint("请粘贴 token", RED)
            return
        self._set_busy(True)
        self._hint("正在校验 token…", MUTED)

        def work() -> None:
            try:
                acc = login_with_token(token)
                save_account(acc)
                self.q.put(("ok", acc))
            except Exception as e:
                self.q.put(("error", str(e)))
            finally:
                self.q.put(("idle", None))

        threading.Thread(target=work, daemon=True).start()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.login_btn.configure(state=state)
        self.token_btn.configure(state=state)
        if not self._countdown:
            self.code_btn.configure(state=state)

    def _hint(self, text: str, color: str = MUTED) -> None:
        self.hint.configure(text=text, fg=color)

    def _send_code(self) -> None:
        if self._busy:
            return
        try:
            phone = validate_phone(self.phone_entry.get())
        except LoginError as e:
            self._hint(str(e), RED)
            return

        self._set_busy(True)
        self._hint("正在识别滑块验证码…", MUTED)

        def work() -> None:
            try:
                send_sms(phone, lambda lv, msg: self.q.put(("hint", msg)))
                self.q.put(("code_sent", None))
            except Exception as e:
                self.q.put(("error", str(e)))
            finally:
                self.q.put(("idle", None))

        threading.Thread(target=work, daemon=True).start()

    def _do_login(self) -> None:
        if self._busy:
            return
        try:
            phone = validate_phone(self.phone_entry.get())
        except LoginError as e:
            self._hint(str(e), RED)
            return
        code = self.sms_entry.get().strip()
        if not code:
            self._hint("请输入短信验证码", RED)
            return

        self._set_busy(True)
        self._hint("正在登录…", MUTED)

        def work() -> None:
            client: Optional[KuroClient] = None
            try:
                token, user_id = sdk_login(phone, code)
                acc = Account()
                acc.devcode, acc.distinct_id = new_device()
                client = KuroClient(token, acc.devcode, acc.distinct_id)
                acc = build_account(phone, token, user_id, client, acc)
                save_account(acc)
                self.q.put(("success", acc))
            except Exception as e:
                self.q.put(("error", str(e)))
            finally:
                if client:
                    client.close()
                self.q.put(("idle", None))

        threading.Thread(target=work, daemon=True).start()

    def _start_countdown(self) -> None:
        self._countdown = 60
        self._tick()

    def _tick(self) -> None:
        if self._countdown <= 0:
            self.code_btn.configure(state="normal", text="重新获取")
            return
        self.code_btn.configure(state="disabled", text=f"{self._countdown}s 后重发")
        self._countdown -= 1
        self.after(1000, self._tick)

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "hint":
                    self._hint(str(payload))
                elif kind == "code_sent":
                    self._hint("验证码已发送，请查收短信", GREEN)
                    self._start_countdown()
                    self.sms_entry.focus_set()
                elif kind == "error":
                    self._hint(str(payload), RED)
                elif kind == "idle":
                    self._set_busy(False)
                elif kind in ("success", "ok"):
                    self.destroy()
                    self.on_success(payload)
                    return
        except queue.Empty:
            pass
        self.after(60, self._poll)

    def _close(self) -> None:
        self.grab_release()
        self.destroy()


# ---------------------------------------------------------------- 进度条

class ProgressBar(tk.Canvas):
    """细进度条"""

    def __init__(self, master: tk.Misc, height: int = 6, **kw: Any):
        super().__init__(master, height=height, bg=CARD_2,
                         highlightthickness=0, bd=0, **kw)
        self._value = 0.0
        self._color = GREEN
        self.bind("<Configure>", lambda _e: self._draw())

    def set(self, value: float, color: str = GREEN) -> None:
        self._value = max(0.0, min(1.0, value))
        self._color = color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), 1)
        h = max(self.winfo_height(), 1)
        self.create_rectangle(0, 0, w, h, fill=CARD_2, outline="")
        if self._value > 0:
            self.create_rectangle(0, 0, max(int(w * self._value), 2), h,
                                  fill=self._color, outline="")


# ---------------------------------------------------------------- 任务设置

class Stepper(tk.Frame):
    """自绘数字步进器（原生 Spinbox 的箭头在深色主题下很突兀）"""

    def __init__(self, master: tk.Misc, var: tk.StringVar,
                 low: int, high: int, width: int = 3):
        super().__init__(master, bg=CARD_2, highlightthickness=1,
                         highlightbackground=BORDER)
        self.var = var
        self.low, self.high = low, high
        self._minus = self._arrow("−", -1)
        self._minus.pack(side="left", padx=(6, 0), pady=2)
        self._val = tk.Label(self, text=str(var.get()), bg=CARD_2, fg=TEXT,
                             width=width, font=(FONT, 9))
        self._val.pack(side="left", pady=2)
        self._plus = self._arrow("+", 1)
        self._plus.pack(side="left", padx=(0, 6), pady=2)

    def _arrow(self, text: str, delta: int) -> tk.Label:
        lbl = tk.Label(self, text=text, bg=CARD_2, fg=MUTED,
                       font=(FONT, 10), cursor="hand2", padx=2)
        lbl.bind("<Button-1>", lambda _e: self._step(delta))
        lbl.bind("<Enter>", lambda _e: lbl.configure(fg=TEXT))
        lbl.bind("<Leave>", lambda _e: lbl.configure(fg=MUTED))
        return lbl

    def _step(self, delta: int) -> None:
        try:
            cur = int(float(self.var.get()))
        except (TypeError, ValueError):
            cur = self.low
        cur = max(self.low, min(self.high, cur + delta))
        self.var.set(str(cur))
        self._val.configure(text=str(cur))


class SettingsDialog(tk.Toplevel):
    """任务开关与次数设置"""

    LIMITS = {"like_count": (1, 20), "share_count": (1, 5), "browse_count": (1, 20)}

    def __init__(self, master: tk.Misc, settings: Settings,
                 on_save: Callable[[Settings], None]):
        super().__init__(master)
        self.title("任务设置")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(master)
        self._on_save = on_save
        self.vars: dict[str, tk.BooleanVar] = {
            k: tk.BooleanVar(value=getattr(settings, k))
            for k in ("bbs_sign", "welfare", "browse", "like", "share",
                      "auto_replenish", "auto_start")
        }
        self.counts: dict[str, tk.StringVar] = {
            k: tk.StringVar(value=str(getattr(settings, k)))
            for k in ("browse_count", "like_count", "share_count")
        }
        self._build()
        self.update_idletasks()
        self._center(master, 470, self.winfo_reqheight())
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _build(self) -> None:
        wrap = tk.Frame(self, bg=BG, padx=26, pady=20)
        wrap.pack(fill="both", expand=True)

        tk.Label(wrap, text="任务设置", bg=BG, fg=TEXT,
                 font=(FONT, 13, "bold")).pack(anchor="w")
        tk.Label(wrap, text="取消勾选的任务不会执行；次数按库街区每日任务要求填写",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(anchor="w", pady=(2, 16))

        body = tk.Frame(wrap, bg=BG)
        body.pack(fill="x")

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", anchor="n")
        for key, text in (("bbs_sign", "社区签到"), ("welfare", "游戏签到奖励"),
                          ("browse", "浏览帖子"), ("like", "点赞"), ("share", "分享"),
                          ("auto_replenish", "自动补签漏签天数"),
                          ("auto_start", "打开程序 5 秒后自动执行")):
            self._check(left, key, text).pack(anchor="w", pady=4)

        right = tk.Frame(body, bg=BG)
        right.pack(side="right", anchor="ne")
        self._field(right, "游戏", None, text="鸣潮 (3)")
        self._field(right, "点赞次数", "like_count")
        self._field(right, "分享次数", "share_count")
        self._field(right, "浏览篇数", "browse_count")

        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x", pady=(20, 0))
        Button(btns, "保存设置", self._save).pack(side="right")
        Button(btns, "取消", self.destroy, kind="ghost").pack(side="right", padx=(0, 8))

    def _check(self, parent: tk.Misc, key: str, text: str) -> tk.Checkbutton:
        return tk.Checkbutton(
            parent, text=text, variable=self.vars[key], bg=BG, fg=TEXT,
            activebackground=BG, activeforeground=TEXT, selectcolor=CARD_2,
            font=(FONT, 10), bd=0, highlightthickness=0, cursor="hand2",
            anchor="w", padx=0,
        )

    def _field(self, parent: tk.Misc, label: str, key: Optional[str],
               text: str = "") -> None:
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=f"{label}：", bg=BG, fg=MUTED, font=(FONT, 9),
                 width=9, anchor="w").pack(side="left")
        if key is None:
            tk.Label(row, text=text, bg=CARD_2, fg=TEXT, font=(FONT, 9),
                     width=12, anchor="w", padx=8, pady=4).pack(side="left")
            return
        low, high = self.LIMITS[key]
        Stepper(row, self.counts[key], low, high).pack(side="left")

    def _center(self, master: tk.Misc, w: int, h: int) -> None:
        x = master.winfo_rootx() + (master.winfo_width() - w) // 2
        y = master.winfo_rooty() + (master.winfo_height() - h) // 3
        self.geometry(f"{w}x{h}+{max(x, 20)}+{max(y, 20)}")

    def _save(self) -> None:
        st = Settings(
            **{k: bool(v.get()) for k, v in self.vars.items()},
            **{k: v.get() for k, v in self.counts.items()},
        ).clamped()
        try:
            save_settings(st)
        except Exception as e:
            messagebox.showerror("保存失败", str(e), parent=self)
            return
        self._on_save(st)
        self.destroy()


# ---------------------------------------------------------------- 主窗口

class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.acc: Account = load_account()
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.busy = False
        self.settings: Settings = load_settings()
        self._auto_job: Optional[str] = None
        self._auto_left = 0

        root.title("库街区签到助手")
        root.configure(bg=BG)
        root.minsize(760, 600)

        self._build()
        self._fit_window()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._poll)
        self.root.after(400, self._bootstrap)

    # ---- 布局

    def _build(self) -> None:
        outer = tk.Frame(self.root, bg=BG, padx=22, pady=18)
        outer.pack(fill="both", expand=True)

        # 顶栏
        top = tk.Frame(outer, bg=BG)
        top.pack(fill="x")
        left = tk.Frame(top, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(left, text="库街区签到助手", bg=BG, fg=TEXT,
                 font=(FONT, 19, "bold")).pack(anchor="w")
        tk.Label(left, text="库街区 · 每日签到 / 福利中心 / 论坛任务", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(top, bg=BG)
        right.pack(side="right", anchor="e")
        Button(right, "打开目录", self._open_dir, kind="plain").pack(side="right")

        # 账号卡片
        card = tk.Frame(outer, bg=CARD, highlightthickness=1,
                        highlightbackground=BORDER, padx=18, pady=16)
        card.pack(fill="x", pady=(18, 14))

        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")

        self.avatar = tk.Canvas(head, width=54, height=54, bg=CARD,
                                highlightthickness=0)
        self.avatar.pack(side="left", padx=(0, 14))

        info = tk.Frame(head, bg=CARD)
        info.pack(side="left", fill="both", expand=True)
        self.name_lbl = tk.Label(info, text="未登录", bg=CARD, fg=TEXT,
                                 font=(FONT, 13, "bold"), anchor="w")
        self.name_lbl.pack(anchor="w")
        self.sub_lbl = tk.Label(info, text="点击右侧按钮，用手机号登录库街区账号",
                                bg=CARD, fg=MUTED, font=(FONT, 9), anchor="w")
        self.sub_lbl.pack(anchor="w", pady=(3, 0))
        self.role_lbl = tk.Label(info, text="", bg=CARD, fg=BLUE,
                                 font=(FONT, 9), anchor="w")
        self.role_lbl.pack(anchor="w", pady=(3, 0))

        btns = tk.Frame(head, bg=CARD)
        btns.pack(side="right")
        self.login_btn = Button(btns, "登录账号", self._open_login)
        self.login_btn.pack(side="right")
        self.logout_btn = Button(btns, "退出登录", self._logout, kind="danger")
        self.logout_btn.pack(side="right", padx=(0, 8))
        self.logout_btn.pack_forget()

        # token 行（登录后显示，末尾小按钮一键复制）
        self.tok_row = tk.Frame(card, bg=CARD)
        self.tok_chip = tk.Button(
            self.tok_row, text="复制", command=self._copy_token,
            bg=CARD_2, fg=MUTED, activebackground="#252b36",
            activeforeground=TEXT, relief="flat", bd=0, highlightthickness=0,
            cursor="hand2", font=(FONT, 8), padx=12, pady=3,
        )
        self.tok_chip.pack(side="right", padx=(10, 0))
        self.tok_chip.bind("<Enter>", lambda _e: self.tok_chip.configure(fg=TEXT))
        self.tok_chip.bind("<Leave>", lambda _e: self.tok_chip.configure(fg=MUTED))
        self.tok_lbl = tk.Label(self.tok_row, text="", bg=CARD, fg="#6b7280",
                                font=(MONO, 8), anchor="w")
        self.tok_lbl.pack(side="left", fill="x", expand=True)

        # 设备标识行（DID / devcode，登录后显示，各自可一键复制）
        self.did_row = tk.Frame(card, bg=CARD)
        self.did_chip_dev = tk.Button(
            self.did_row, text="复制设备码", command=self._copy_devcode,
            bg=CARD_2, fg=MUTED, activebackground="#252b36",
            activeforeground=TEXT, relief="flat", bd=0, highlightthickness=0,
            cursor="hand2", font=(FONT, 8), padx=10, pady=3,
        )
        self.did_chip_dev.pack(side="right", padx=(10, 0))
        self.did_chip_dev.bind("<Enter>", lambda _e: self.did_chip_dev.configure(fg=TEXT))
        self.did_chip_dev.bind("<Leave>", lambda _e: self.did_chip_dev.configure(fg=MUTED))
        self.did_chip_did = tk.Button(
            self.did_row, text="复制 DID", command=self._copy_distinct_id,
            bg=CARD_2, fg=MUTED, activebackground="#252b36",
            activeforeground=TEXT, relief="flat", bd=0, highlightthickness=0,
            cursor="hand2", font=(FONT, 8), padx=10, pady=3,
        )
        self.did_chip_did.pack(side="right", padx=(10, 0))
        self.did_chip_did.bind("<Enter>", lambda _e: self.did_chip_did.configure(fg=TEXT))
        self.did_chip_did.bind("<Leave>", lambda _e: self.did_chip_did.configure(fg=MUTED))
        self.did_lbl = tk.Label(self.did_row, text="", bg=CARD, fg="#6b7280",
                                font=(MONO, 8), anchor="w")
        self.did_lbl.pack(side="left", fill="x", expand=True)
        self._tok_fit_job: Optional[str] = None
        self.root.bind("<Configure>", self._on_resize, add="+")

        # 操作区
        action = tk.Frame(outer, bg=BG)
        action.pack(fill="x", pady=(0, 10))
        self.sign_btn = Button(action, "开始执行任务", self._run_sign, width=14)
        self.sign_btn.configure(pady=10)
        self.sign_btn.pack(side="left")

        self.cfg_btn = Button(action, "任务设置", self._open_settings,
                              width=10, kind="ghost")
        self.cfg_btn.configure(pady=10)
        self.cfg_btn.pack(side="left", padx=(10, 0))

        self.status_lbl = tk.Label(action, text="", bg=BG, fg=MUTED, font=(FONT, 9))
        self.status_lbl.pack(side="right")

        self.progress = ProgressBar(outer, height=6)
        self.progress.pack(fill="x", pady=(0, 12))

        # 日志区
        logwrap = tk.Frame(outer, bg=CARD, highlightthickness=1,
                           highlightbackground=BORDER)
        logwrap.pack(fill="both", expand=True)

        bar = tk.Frame(logwrap, bg=CARD, padx=14, pady=8)
        bar.pack(fill="x")
        tk.Label(bar, text="运行日志", bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="left")
        Button(bar, "清空", self._clear_log, kind="plain").pack(side="right")
        Button(bar, "打开日志", self._open_logs, kind="plain").pack(side="right", padx=(0, 6))

        body = tk.Frame(logwrap, bg="#0c0e12")
        body.pack(fill="both", expand=True, padx=1, pady=(0, 1))

        self.log = tk.Text(
            body, bg="#0c0e12", fg="#c9d1d9", insertbackground=TEXT,
            relief="flat", bd=0, highlightthickness=0, wrap="word",
            font=(MONO, 9), padx=14, pady=10, spacing3=3, state="disabled",
        )
        self.log.pack(side="left", fill="both", expand=True)

        self.log.tag_configure("time", foreground="#5a6272")
        self.log.tag_configure("info", foreground="#c9d1d9")
        self.log.tag_configure("success", foreground=GREEN)
        self.log.tag_configure("warn", foreground=ORANGE)
        self.log.tag_configure("error", foreground=RED)
        self.log.tag_configure("title", foreground=BLUE)

        # 底栏
        self.foot = tk.Label(outer, text=f"v{__version__} · 数据仅保存在本机",
                             bg=BG, fg="#4d5563", font=(FONT, 8))
        self.foot.pack(fill="x", pady=(8, 0))

    # ---- 状态刷新

    def _fit_window(self) -> None:
        """按内容实际需要和屏幕可用区域自适应窗口大小，避免高 DPI 下被裁切"""
        r = self.root
        r.update_idletasks()
        w = max(900, r.winfo_reqwidth() + 24)
        h = max(700, r.winfo_reqheight() + 16)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        w = min(w, sw - 60)
        h = min(h, sh - 90)
        x = (sw - w) // 2
        y = max((sh - h) // 2 - 30, 20)
        r.geometry(f"{w}x{h}+{x}+{y}")

    def _draw_avatar(self, text: str) -> None:
        self.avatar.delete("all")
        self.avatar.create_oval(2, 2, 52, 52, fill=ACCENT, outline="")
        self.avatar.create_text(27, 27, text=text, fill="#ffffff",
                                font=(FONT, 18, "bold"))

    def refresh_account(self) -> None:
        acc = self.acc
        if acc.logged_in:
            self.name_lbl.configure(text=acc.display_name)
            bits = [acc.masked_phone()] if acc.phone else []
            if not bits and acc.user_id:
                bits.append(f"ID {acc.user_id}")
            if acc.region:
                bits.append(acc.region)
            self.sub_lbl.configure(text=" · ".join(bits) or "已登录")
            role = f"{acc.role_name}  Lv.{acc.role_level}" if acc.role_name else "未找到鸣潮角色"
            self.role_lbl.configure(text=f"鸣潮：{role}")
            self._draw_avatar((acc.nickname or "我")[:1])
            self.login_btn.configure(text="切换账号")
            self.logout_btn.pack(side="right", padx=(0, 8))
            if acc.token:
                self.tok_row.pack(fill="x", pady=(12, 0))
                self.tok_lbl.configure(text=acc.token)
                self.root.after(60, self._fit_token)
            else:
                self.tok_row.pack_forget()
            if acc.distinct_id or acc.devcode:
                parts = []
                if acc.distinct_id:
                    parts.append(f"DID {acc.distinct_id}")
                if acc.devcode:
                    parts.append(f"设备码 {acc.devcode}")
                self.did_lbl.configure(text="    ".join(parts))
                self.did_row.pack(fill="x", pady=(6, 0))
            else:
                self.did_row.pack_forget()
            self.sign_btn.configure(state="normal")
        else:
            self.name_lbl.configure(text="未登录")
            self.sub_lbl.configure(text="点击右侧按钮，用手机号登录库街区账号")
            self.role_lbl.configure(text="")
            self._draw_avatar("?")
            self.login_btn.configure(text="登录账号")
            self.logout_btn.pack_forget()
            self.tok_row.pack_forget()
            self.did_row.pack_forget()
            self.sign_btn.configure(state="disabled")

    def _set_status(self, text: str, color: str = MUTED) -> None:
        self.status_lbl.configure(text=text, fg=color)

    # ---- 日志

    def _log(self, level: str, msg: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", f"{_fmt_now()} ", "time")
        self.log.insert("end", msg + "\n", level if level in
                        ("info", "success", "warn", "error", "title") else "info")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _open_logs(self) -> None:
        try:
            import os
            os.startfile(str(log_dir()))
        except Exception as e:
            self._log("error", f"打开日志目录失败：{e}")

    def _open_dir(self) -> None:
        try:
            import os
            os.startfile(str(app_dir()))
        except Exception as e:
            self._log("error", f"打开目录失败：{e}")

    # ---- 启动自检

    def _bootstrap(self) -> None:
        purge_old_logs()
        self._log("title", f"库街区签到助手 v{__version__} 已启动")
        self._log("info", "当前" + _settings_text(self.settings))
        self.refresh_account()

        if not self.acc.logged_in:
            self._log("info", "尚未登录，请先点击右上角「登录账号」")
            self._set_status("未登录")
            if self.settings.auto_start:
                self._log("warn", "已开启自动执行，但当前未登录，本次跳过")
            return

        self._log("info", f"已读取本地登录态：{self.acc.display_name}")
        threading.Thread(target=self._verify_session, daemon=True).start()

        if self.settings.auto_start:
            self._start_auto_countdown(5)

    # ---- 启动后自动执行

    def _start_auto_countdown(self, remain: int = 5) -> None:
        if self.busy or self._auto_job is not None:
            return
        self._auto_left = remain
        self._log("info", f"{remain} 秒后自动执行任务（可在「任务设置」里关闭）")
        self._set_status(f"{remain} 秒后自动执行…", ORANGE)
        self._auto_job = self.root.after(1000, self._auto_tick)

    def _auto_tick(self) -> None:
        self._auto_left -= 1
        if self._auto_left <= 0:
            self._auto_job = None
            self._set_status("自动执行中…", MUTED)
            self._run_sign()
            return
        self._set_status(f"{self._auto_left} 秒后自动执行…", ORANGE)
        self._auto_job = self.root.after(1000, self._auto_tick)

    def _cancel_auto(self) -> None:
        if self._auto_job is None:
            return
        try:
            self.root.after_cancel(self._auto_job)
        except Exception:
            pass
        self._auto_job = None
        self._log("info", "已取消自动执行")

    # ---- token 行

    def _on_resize(self, _event: Any = None) -> None:
        if not self.acc.token:
            return
        if self._tok_fit_job:
            try:
                self.root.after_cancel(self._tok_fit_job)
            except Exception:
                pass
        self._tok_fit_job = self.root.after(120, self._fit_token)

    def _fit_token(self) -> None:
        self._tok_fit_job = None
        token = self.acc.token
        if not token:
            return
        self.root.update_idletasks()
        avail = self.tok_row.winfo_width() - self.tok_chip.winfo_width() - 10
        if avail <= 20:
            return
        font = tkfont.Font(font=(MONO, 8))
        for size in (8, 7, 6):
            font.configure(size=size)
            if font.measure(token) <= avail:
                self.tok_lbl.configure(text=token, font=font)
                return
        total = font.measure(token) or 1
        keep = max(12, int(len(token) * avail / total) - 2)
        head = keep * 2 // 3
        tail = keep - head
        self.tok_lbl.configure(text=f"{token[:head]}……{token[-tail:]}", font=font)

    def _copy_token(self) -> None:
        self._copy_value(self.acc.token, self.tok_chip, "复制", "token")

    def _copy_value(self, value: str, chip: tk.Button, text: str, what: str) -> None:
        """通用复制：把 value 写进剪贴板，chip 短暂变「已复制」"""
        if not value:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        chip.configure(text="已复制", fg=GREEN)
        self._log("info", f"已复制 {what} 到剪贴板")

        def reset() -> None:
            try:
                chip.configure(text=text, fg=MUTED)
            except tk.TclError:
                pass

        self.root.after(1200, reset)

    def _copy_distinct_id(self) -> None:
        self._copy_value(self.acc.distinct_id, self.did_chip_did, "复制 DID", "DID")

    def _copy_devcode(self) -> None:
        self._copy_value(self.acc.devcode, self.did_chip_dev, "复制设备码", "设备码")

    def _verify_session(self) -> None:
        client = client_for(self.acc)
        try:
            gold = get_gold(client)
            if gold is not None:
                self.q.put(("gold", gold))
            self.q.put(("log", ("info", "登录态有效")))
        except TokenExpired:
            self.q.put(("expired", None))
        except NetworkError as e:
            self.q.put(("log", ("warn", f"网络异常：{e}")))
        finally:
            client.close()

    # ---- 登录

    def _open_login(self) -> None:
        self._cancel_auto()
        LoginDialog(self.root, self._on_login_ok)

    def _on_login_ok(self, acc: Account) -> None:
        self.acc = acc
        self.refresh_account()
        self._log("success", f"登录成功：{acc.display_name}（{acc.masked_phone()}）")
        if acc.role_name:
            self._log("info", f"鸣潮角色：{acc.role_name} Lv.{acc.role_level}")
        else:
            self._log("warn", "该账号下未找到鸣潮角色，福利中心签到将不可用")
        self._set_status("已登录")
        threading.Thread(target=self._refresh_gold, daemon=True).start()

    def _logout(self) -> None:
        if not messagebox.askyesno("退出登录", "确定要清除本机保存的账号信息吗？"):
            return
        self._cancel_auto()
        clear_account()
        self.acc = Account()
        self.refresh_account()
        self._log("warn", "已退出登录，本地账号信息已清除")
        self._set_status("未登录")

    # ---- 任务设置

    def _open_settings(self) -> None:
        if self.busy:
            return
        self._cancel_auto()
        SettingsDialog(self.root, self.settings, self._on_settings_saved)

    def _on_settings_saved(self, st: Settings) -> None:
        self.settings = st
        self._log("info", "任务设置已保存：" + _settings_text(st))

    # ---- 签到

    def _set_busy(self, busy: bool, note: str = "") -> None:
        self.busy = busy
        self.sign_btn.configure(state="disabled" if busy else "normal",
                                text="执行中…" if busy else "开始执行任务")
        self.cfg_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.progress.set(0.0)
        if note:
            self._set_status(note, MUTED)

    def _run_sign(self) -> None:
        if self.busy:
            return
        if not self.acc.logged_in:
            messagebox.showinfo("提示", "请先登录库街区账号")
            return

        self._cancel_auto()
        self._set_busy(True, "正在执行…")
        acc = self.acc
        st = self.settings

        def work() -> None:
            try:
                report = run_all(
                    acc,
                    lambda lv, m: self.q.put(("log", (lv, m))),
                    settings=st,
                    progress=lambda r, t: self.q.put(("progress", (r, t))),
                )
                self.q.put(("report", report))
            except TokenExpired as e:
                self.q.put(("expired", str(e)))
            except Exception as e:
                self.q.put(("log", ("error", f"执行失败：{e}")))
                self.q.put(("report", None))
            finally:
                self.q.put(("idle", None))

        threading.Thread(target=work, daemon=True).start()

    def _on_report(self, report: Optional[SignReport]) -> None:
        if report is None:
            self.progress.set(0.0, RED)
            self._set_status("执行失败", RED)
            return

        today = datetime.date.today().isoformat()
        self.acc.last_sign_date = today
        self.acc.last_summary = report.summary()
        if report.gold is not None:
            self.acc.last_gold = report.gold
        save_account(self.acc)

        if report.gold is not None:
            self._log("title", f"当前金币：{report.gold}" +
                      (f"（本次 +{report.gain}）" if report.gain else ""))
        self.progress.set(1.0)
        self._log("success", "任务执行完成")
        self._set_status(f"已完成 · {_fmt_now()}", GREEN)

    def _refresh_gold(self) -> None:
        client = client_for(self.acc)
        try:
            gold = get_gold(client)
            if gold is not None:
                self.q.put(("gold", gold))
        except Exception:
            pass
        finally:
            client.close()

    # ---- 消息泵

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    level, msg = payload
                    self._log(level, msg)
                elif kind == "gold":
                    self.acc.last_gold = int(payload)
                    save_account(self.acc)
                    self.foot.configure(
                        text=f"v{__version__} · 金币 {payload} · 数据仅保存在本机")
                elif kind == "report":
                    self._on_report(payload)
                elif kind == "progress":
                    ratio, note = payload
                    self.progress.set(ratio)
                    if note:
                        self.status_lbl.configure(text=note, fg=MUTED)
                elif kind == "idle":
                    self._set_busy(False)
                elif kind == "expired":
                    self._log("error", "登录已过期，请重新登录")
                    self._set_status("登录过期", RED)
                    self.acc.token = ""
                    save_account(self.acc)
                    self.refresh_account()
                    if messagebox.askyesno(
                            "登录已过期",
                            "账号登录态已失效，现在重新登录吗？\n\n"
                            "提示：在手机 App 里重新登录，也会让本程序的凭证失效。\n"
                            "如果手机和电脑都要用，请用从手机里提取的 token 登录，"
                            "两边共用同一个凭证就不会互相顶掉。",
                            parent=self.root):
                        self._open_login()
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _on_close(self) -> None:
        self.root.destroy()


def run() -> None:
    root = tk.Tk()
    root.report_callback_exception = _report_callback_exception
    _apply_icon(root)
    App(root)
    root.mainloop()


def _report_callback_exception(exc_type, exc, tb) -> None:
    """界面回调里的异常默认会被 Tk 吞掉（打包成 windowed 后连 stderr 都没有），这里落盘"""
    import traceback
    from .config import get_logger, log_dir

    detail = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        get_logger().error("界面回调异常：\n%s", detail)
    except Exception:
        pass
    try:
        with (log_dir() / "crash.log").open("a", encoding="utf-8") as fh:
            fh.write(detail + "\n")
    except Exception:
        pass


def _apply_icon(root: tk.Tk) -> None:
    """窗口图标优先用打包进 exe 的 app.ico"""
    import sys

    for base in (getattr(sys, "_MEIPASS", None), app_dir()):
        if not base:
            continue
        ico = Path(base) / "app.ico"
        if ico.exists():
            try:
                root.iconbitmap(default=str(ico))
                return
            except tk.TclError:
                continue
