"""Telegram 命令行客户端。"""

import argparse
import asyncio
import contextlib
import io
import json
import sys

from telethon import errors

from . import (
    __version__,
    agent_output,
    auth,
    autoreply,
    chats,
    config,
    contacts,
    dialogs,
    discovery,
    doctor,
    folder_links,
    groups,
    listen,
    management,
    media,
    messages,
    policy,
    queries,
    resolve,
)
from .output import TgError, track_writes


class _MachineParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse 原文可能包含输入的敏感参数。
        raise TgError("请检查命令及参数，使用 --help 查看用法。", code=2)


def build_parser(*, machine=False) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--account", default=argparse.SUPPRESS, help="本次使用的账号名")
    common.add_argument(
        "--json", action="store_true", help="print raw tool output without line formatting"
    )

    parser = _MachineParser if machine else argparse.ArgumentParser
    p = parser(
        prog="tg",
        description="telegram-agentcli · Telegram 命令行客户端",
        epilog='Tip: messages starting with "-" need "--", e.g. tg send me -- -hello',
    )
    p.add_argument("--version", action="version", version=f"tg {__version__}")
    p.add_argument("--json-v1", action="store_true", help="使用版本化的 Agent 结果和错误格式")
    p.add_argument("--agent", action="store_true", help="按 TG_AGENT_POLICY 检查本次调用")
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

    for mod in (
        messages,
        chats,
        media,
        dialogs,
        groups,
        contacts,
        discovery,
        doctor,
        queries,
        listen,
        autoreply,
    ):
        mod.setup(sub, common)

    resolve.setup_alias(sub, common)
    folder_links.setup(sub, common)
    management.setup(sub, common)
    return p


def _execute(args) -> int:
    access = policy.agent_action(args.cmd) if args.agent else contextlib.nullcontext()
    with access:
        multi = args.cmd in {"chats", "listen"} and args.account and "," in args.account
        if args.cmd == "login" and args.replace_account and args.account is None:
            raise TgError("替换身份时请用 --account 指明要替换的账号标签。")
        if args.cmd == "transfer-owner" and args.web and policy.restricted():
            policy.denied("受限 Agent 请使用转让预览，由本机管理员确认网页转让。")
        if not multi and args.cmd not in {
            "accounts",
            "use",
            "task-status",
            "task-cancel",
            "login-batch",
            "doctor",
        }:
            label = config.select_account(args.account)
            policy.check_account(label)
            args.account = label
            if not getattr(args, "json", False) and not getattr(args, "web", False):
                print(f"账号　{args.account}", file=sys.stderr)
        return asyncio.run(args.func(args)) or 0


def _output_account(args) -> str | None:
    # 只回传通过校验的账号标签。多账号调用在每条结果中单独标明账号。
    if args is None or args.account is None or "," in args.account:
        return None
    try:
        return config.normalize_account(args.account)
    except TgError:
        return None


def _machine_result(args) -> int:
    args.json = True
    if args.cmd == "listen":
        # 逐条发送，不能把长连接的输出缓存在内存中。
        return _execute(args)
    if args.cmd == "login" and not args.web:
        raise TgError("机器模式请用 login --web。", code=2)
    if args.cmd == "transfer-owner" and args.confirm and not args.twofa_stdin:
        raise TgError("机器模式请使用 --web 或 --2fa-stdin。", code=2)
    # 复用现有 JSON 输出。仅提供人类可读文本的命令保留其文本结果。
    with contextlib.redirect_stdout(io.StringIO()) as output:
        code = _execute(args)
    raw = output.getvalue().strip()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {"message": raw} if raw else []
    result = agent_output.envelope(data, account=_output_account(args))
    print(json.dumps(result, ensure_ascii=False))
    return code or int(result["status"] in {"partial", "error"})


def _machine_main(argv) -> int:
    args = None
    try:
        with track_writes() as write:
            args = build_parser(machine=True).parse_args(argv)
            return _machine_result(args)
    except (KeyboardInterrupt, BrokenPipeError):
        return 130
    except Exception as exc:
        error = agent_output.classify(
            exc, write=write.started, request_id=getattr(args, "request_id", None)
        )
        result = agent_output.failure(error, account=_output_account(args))
        print(json.dumps(result, ensure_ascii=False))
        return exc.code if isinstance(exc, TgError) else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 全局标志也可放在子命令后，保留 -- 后原样发送的文本。
    boundary = argv.index("--") if "--" in argv else len(argv)
    if "--json-v1" in argv[:boundary] or "--json" in argv[:boundary]:
        # Windows 默认管道编码可能无法表示消息中的表情，机器输出统一使用 UTF-8。
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
    if "--json-v1" in argv[:boundary]:
        options = [arg for arg in argv[:boundary] if arg != "--json-v1"]
        return _machine_main(["--json-v1", *options, *argv[boundary:]])
    args = build_parser().parse_args(argv)
    try:
        return _execute(args)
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
    except (KeyboardInterrupt, BrokenPipeError):
        return 130
    except OSError:
        print("tg: 无法连接 Telegram，请检查本机网络与代理配置。", file=sys.stderr)
        print(
            "hint: check that the proxy is up (e.g. Clash 127.0.0.1:7890) "
            "and TELEGRAM_PROXY_* in .env",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
