"""Telegram 命令行客户端。"""

import argparse
import asyncio
import sys

from telethon import errors

from . import (
    __version__,
    auth,
    chats,
    config,
    contacts,
    dialogs,
    discovery,
    folder_links,
    groups,
    listen,
    management,
    media,
    messages,
    resolve,
)
from .output import TgError


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--account", default=argparse.SUPPRESS, help="本次使用的账号名")
    common.add_argument(
        "--json", action="store_true", help="print raw tool output without line formatting"
    )

    p = argparse.ArgumentParser(
        prog="tg",
        description="telegram-agentcli · Telegram 命令行客户端",
        epilog='Tip: messages starting with "-" need "--", e.g. tg send me -- -hello',
    )
    p.add_argument("--version", action="version", version=f"tg {__version__}")
    p.add_argument("--account", help="本次使用的账号名，省略时使用已选的默认账号")
    sub = p.add_subparsers(dest="cmd", required=True)

    # auth (no --account/--json needed, but harmless to keep consistent)
    sp = sub.add_parser("login", parents=[common], help="Log in (default: QR code)")
    sp.add_argument("--replace-account", action="store_true", help="确认允许替换该标签绑定的身份")
    methods = sp.add_mutually_exclusive_group()
    methods.add_argument("--web", action="store_true", help="生成五分钟有效的管理员登录链接")
    methods.add_argument(
        "--qr", action="store_true", default=False, help="QR login (this is the default)"
    )
    methods.add_argument(
        "--phone",
        nargs="?",
        const="",
        default=None,
        help="phone login instead of QR; optionally pass the number",
    )
    sp.set_defaults(func=auth.cmd_login)
    batch = sub.add_parser("login-batch", help="批量添加账号，打开管理员网页逐个授权")
    batch.add_argument("labels", nargs="*", help="可选账号标签，留空时可在网页按数量自动命名")
    source = batch.add_mutually_exclusive_group()
    source.add_argument("--count", type=int, help="自动生成指定数量的账号标签（1 到 50）")
    source.add_argument("--file", help="UTF-8 标签文本或含 accounts.txt 的 ZIP")
    source.add_argument("--retry", metavar="TASK_ID", help="重试已结束批次的失败和未完成项")
    batch.add_argument("--json", action="store_true", help="输出任务 JSON（默认）")
    batch.set_defaults(func=auth.cmd_login_batch)
    status = sub.add_parser("task-status", parents=[common], help="查询临时网页操作结果")
    status.add_argument("task_id")
    status.set_defaults(func=auth.cmd_task_status)
    cancel = sub.add_parser("task-cancel", parents=[common], help="取消等待中的网页任务")
    cancel.add_argument("task_id")
    cancel.set_defaults(func=auth.cmd_cancel_task)
    switch = sub.add_parser("use", help="核对账号并保存为默认账号")
    switch.add_argument("label")
    switch.add_argument("--json", action="store_true")
    switch.set_defaults(func=auth.cmd_use)
    sp2 = sub.add_parser("logout", parents=[common], help="Log out and remove the session")
    sp2.set_defaults(func=auth.cmd_logout)

    sp3 = sub.add_parser("accounts", parents=[common], help="List configured accounts")
    sp3.set_defaults(func=auth.cmd_accounts)

    for mod in (messages, chats, media, dialogs, groups, contacts, discovery, listen):
        mod.setup(sub, common)

    resolve.setup_alias(sub, common)
    folder_links.setup(sub, common)
    management.setup(sub, common)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd not in {"accounts", "use", "task-status", "task-cancel", "login-batch"}:
            if args.cmd == "login" and args.replace_account and args.account is None:
                raise TgError("替换身份时请用 --account 指明要替换的账号标签。")
            if args.cmd == "chats" and args.account and "," in args.account:
                return asyncio.run(chats.cmd_chats(args))
            args.account = config.select_account(args.account)
            if not getattr(args, "json", False) and not getattr(args, "web", False):
                print(f"账号　{args.account}", file=sys.stderr)
        asyncio.run(args.func(args))
        return 0
    except TgError as e:
        print(f"tg: {e}", file=sys.stderr)
        if e.hint:
            print(f"hint: {e.hint}", file=sys.stderr)
        return e.code
    except errors.AuthKeyDuplicatedError:
        print(
            "tg: session is in use by another connection (AuthKeyDuplicatedError)", file=sys.stderr
        )
        print(
            f"请为当前账号重新登录，执行 tg --account {args.account} login --qr",
            file=sys.stderr,
        )
        return 2
    except (errors.UnauthorizedError, errors.AuthKeyInvalidError):
        print("tg: session is no longer valid", file=sys.stderr)
        print(f"请重新登录，执行 tg --account {args.account} login --qr", file=sys.stderr)
        return 2
    except errors.SessionPasswordNeededError:
        print("tg: two-step verification password required", file=sys.stderr)
        return 2
    except errors.FloodWaitError as e:
        print(f"tg: rate-limited; Telegram asks to wait {e.seconds}s", file=sys.stderr)
        return 1
    except ValueError as e:
        # e.g. entity resolution failures ("Cannot find any entity ...")
        print(f"tg: {e}", file=sys.stderr)
        return 1
    except errors.RPCError as e:
        print(f"tg: Telegram API error: {e}", file=sys.stderr)
        return 1
    except (OSError, ConnectionError) as e:
        print(f"tg: cannot reach Telegram: {e}", file=sys.stderr)
        print(
            "hint: check that the proxy is up (e.g. Clash 127.0.0.1:7890) "
            "and TELEGRAM_PROXY_* in .env",
            file=sys.stderr,
        )
        return 2
    except (KeyboardInterrupt, BrokenPipeError):
        return 130


if __name__ == "__main__":
    sys.exit(main())
