# -*- coding: utf-8 -*-
"""库街区签到助手 —— 入口"""
from __future__ import annotations

import argparse
import ctypes
import sys
import traceback


def enable_dpi() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def selftest(token: str = "", do_sign: bool = False) -> int:
    """打包/部署自检：不启动界面，直接跑核心链路。结果同时写入 logs/selftest.txt"""
    from wuwa import __version__
    from wuwa.client import KuroClient
    from wuwa.config import app_dir, config_dir, load_account, log_dir, save_account
    from wuwa.login import build_account
    from wuwa.signin import get_gold, run_all

    buf: list[str] = []

    def p(msg: str) -> None:
        buf.append(msg)
        try:
            print(msg)
        except Exception:
            pass

    try:
        p(f"=== 库街区签到助手 v{__version__} 自检 ===")
        p(f"程序目录: {app_dir()}")
        p(f"配置目录: {config_dir()}")
        p(f"日志目录: {log_dir()}")

        try:
            import cv2
            import numpy
            p(f"opencv: {cv2.__version__}  numpy: {numpy.__version__}")
        except Exception as e:
            p(f"[FAIL] 图像库不可用: {e}")
            return 2
        try:
            from Crypto.Cipher import AES  # noqa: F401
            p("pycryptodome: OK")
        except Exception as e:
            p(f"[FAIL] 加密库不可用: {e}")
            return 2

        acc = load_account()
        if token:
            acc.token = token
        if not acc.token:
            p("[SKIP] 无 token，跳过账号链路（用 --token 指定）")
            return 0

        client = KuroClient(acc.token, acc.devcode, acc.distinct_id)
        try:
            acc = build_account(acc.phone, acc.token, acc.user_id, client, acc)
            save_account(acc)
            p(f"登录态: OK  昵称={acc.nickname}  userId={acc.user_id}")
            p(f"鸣潮角色: {acc.role_name} Lv.{acc.role_level}  roleId={acc.role_id}")
            p(f"金币: {get_gold(client)}")
        except Exception as e:
            p(f"[FAIL] 账号链路异常: {e}")
            return 3
        finally:
            client.close()

        if do_sign:
            p("--- 执行签到 ---")
            try:
                report = run_all(acc, lambda lv, m: p(f"  [{lv}] {m}"), auto_replenish=False)
                p(f"结果: {report.summary()}")
            except Exception as e:
                p(f"[FAIL] 签到异常: {e}")
                return 4
        p("=== 自检通过 ===")
        return 0
    finally:
        try:
            log_dir().mkdir(parents=True, exist_ok=True)
            (log_dir() / "selftest.txt").write_text("\n".join(buf), encoding="utf-8")
        except Exception:
            pass


def quiet_run() -> int:
    """不启动界面，静默执行一次任务（供外部计划任务调用）

    退出码：0 成功，1 异常，2 未登录，3 登录已过期
    """
    from wuwa.client import TokenExpired
    from wuwa.config import get_logger, load_account, load_settings
    from wuwa.signin import run_all

    log = get_logger()
    acc = load_account()
    if not acc.logged_in:
        log.error("静默执行：未登录，已终止")
        return 2
    log.info("静默执行：开始")
    try:
        # 进程内没有界面，日志已由 run_all 写入 logs
        report = run_all(acc, lambda _lv, _m: None, settings=load_settings())
        log.info("静默执行：完成，%s", report.summary())
        return 0
    except TokenExpired:
        log.error("静默执行：登录已过期，请打开程序重新登录")
        return 3
    except Exception as e:
        log.exception("静默执行：失败 %s", e)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--selftest", action="store_true", help="运行自检，不启动界面")
    parser.add_argument("--token", default="", help="自检时使用的 token")
    parser.add_argument("--sign", action="store_true", help="自检时执行一次真实签到")
    parser.add_argument("--run", action="store_true",
                        help="不启动界面，静默执行一次任务后退出")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    if args.selftest:
        return selftest(args.token, args.sign)
    if args.run:
        return quiet_run()

    enable_dpi()
    try:
        from wuwa.ui import run
        run()
        return 0
    except Exception:
        detail = traceback.format_exc()
        try:
            from wuwa.config import log_dir
            (log_dir() / "crash.log").write_text(detail, encoding="utf-8")
        except Exception:
            pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("程序异常", detail[-1500:])
        except Exception:
            print(detail)
        return 1


if __name__ == "__main__":
    sys.exit(main())
