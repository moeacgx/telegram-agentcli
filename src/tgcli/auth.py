"""Login / logout / multi-account flows."""

import asyncio
import getpass
import io
import sys
from datetime import datetime, timezone

from telethon import errors
from telethon.sessions import StringSession

from . import config, policy
from .client import build_client, run_with_client
from .output import TgError, json_pp, mark_write

_MAX_QR_REFRESHES = 5


def render_qr(url: str) -> None:
    """Render a tg://login URL as an ASCII QR in the terminal."""
    import qrcode  # lazy: only needed for login

    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    buf = io.StringIO()
    qr.print_ascii(out=buf, invert=True)
    print("\nScan with your phone: Telegram Settings → Devices → Link Desktop Device\n")
    print(buf.getvalue())
    print(f"Or open this link on the logged-in phone: {url}\n")


def _seconds_until(qr) -> float:
    try:
        remaining = (qr.expires - datetime.now(timezone.utc)).total_seconds()
        return max(1.0, min(remaining, 120.0))
    except Exception:
        return 120.0


async def prepare_login(
    account: str, replace_account: bool, *, expected_version: str | None = None, connection=None
) -> dict:
    snapshot = config.login_snapshot(account)
    # 网页允许先修复连接配置。联网核对旧身份之前，先确认仍是发起时的会话。
    if expected_version is not None and snapshot["version"] != expected_version:
        raise TgError(f"登录期间账号 {account} 已发生变化，请核对后重新发起登录。")
    legacy = snapshot.pop("legacy", "")
    if replace_account:
        return {"version": snapshot["version"]}
    if legacy:
        # 旧配置只有会话字符串，先向 Telegram 核对原身份。
        try:
            async with run_with_client(
                None, account=account, session=legacy, connection=connection
            ) as client:
                me = await client.get_me()
        except TgError as exc:
            if exc.kind != "invalid_session":
                raise
            me = None
        except (
            errors.UnauthorizedError,
            errors.AuthKeyInvalidError,
            errors.AuthKeyDuplicatedError,
        ):
            me = None
        if me:
            snapshot["user_id"] = me.id
        else:
            snapshot["unknown"] = True
    if snapshot.get("unknown"):
        raise TgError(
            f"无法核对账号 {account} 的原身份，请使用新标签。",
            f"确认替换后可用 tg login --account {account} --replace-account。",
        )
    return snapshot


async def _save_session(args, client) -> None:
    user = await client.get_me()
    config.save_login(args.account, StringSession.save(client.session), user, args.login_snapshot)
    print(f"账号 {args.account} 已登录，Telegram ID {user.id}。")


async def _qr_login(args) -> None:
    client = build_client(StringSession())
    await client.connect()
    try:
        qr = await client.qr_login()
        render_qr(qr.url)
        for _ in range(_MAX_QR_REFRESHES):
            try:
                await qr.wait(timeout=_seconds_until(qr))
                break
            except asyncio.TimeoutError:
                await qr.recreate()
                print("QR code expired; a new one was generated.", file=sys.stderr)
                render_qr(qr.url)
            except errors.SessionPasswordNeededError:
                pw = getpass.getpass("Two-step verification password: ")
                try:
                    await client.sign_in(password=pw)
                except errors.PasswordHashInvalidError:
                    raise TgError("Incorrect 2FA password.", code=1) from None
                break
        else:
            raise TgError("QR login timed out after several refreshes. Try again.", code=1)
        await _save_session(args, client)
    finally:
        await client.disconnect()


async def _phone_login(args) -> None:
    client = build_client(StringSession())
    await client.connect()
    try:
        phone = args.phone or input("Phone number (international format, e.g. +86138...): ")
        await client.send_code_request(phone)
        code = input("Login code: ")
        try:
            await client.sign_in(phone, code)
        except errors.SessionPasswordNeededError:
            pw = getpass.getpass("Two-step verification password: ")
            await client.sign_in(password=pw)
        await _save_session(args, client)
    finally:
        await client.disconnect()


async def cmd_login(args) -> None:
    args.account = config.select_account(args.account)
    if args.web:
        from .web import launch

        print(json_pp(await launch(args.account, replace_account=args.replace_account)))
        return
    args.login_snapshot = await prepare_login(args.account, args.replace_account)
    if args.phone is not None:
        await _phone_login(args)
    else:
        await _qr_login(args)


async def cmd_login_batch(args) -> None:
    from .batch import read_labels
    from .web import launch_batch

    if args.account is not None:
        raise TgError("批量登录请直接提供标签列表，不能指定 --account。")
    if args.labels and args.file is not None:
        raise TgError("标签列表和 --file 只能选择一种。")
    labels = read_labels(args.file) if args.file is not None else args.labels
    print(json_pp(await launch_batch(labels, args.retry, count=args.count)))


async def cmd_task_status(args) -> None:
    from .web import task_status

    print(json_pp(await task_status(args.task_id)))


async def cmd_cancel_task(args) -> None:
    from .web import cancel_task

    print(json_pp(await cancel_task(args.task_id)))


async def cmd_logout(args) -> None:
    account = config.select_account(args.account)
    session = config.load_session(account)
    async with run_with_client(args, session=session) as client:
        mark_write()
        if not await client.log_out():
            raise TgError(f"Telegram 尚未确认账号 {account} 已退出。", kind="write_unknown")
    config.clear_login(account, session)
    print(f"账号 {account} 已退出。")


async def cmd_accounts(args) -> None:
    data = policy.visible_accounts(config.list_accounts())
    if args.json:
        print(json_pp(data))
        return
    print(f"当前默认账号　{data['current']}")
    if not data["accounts"]:
        print("请用 tg login --account <账号名> 登录。")
    for row in data["accounts"]:
        if "error" in row:
            print(f"{row['account']}\t异常　{row['error']}")
            continue
        username = "@" + row["username"] if row["username"] else ""
        print(f"{row['account']}\t{row['user_id'] or ''}\t{username}")


async def use_account(account: str, *, session: str | None = None) -> dict:
    label = config.normalize_account(account)
    policy.check_account(label)
    session = session or config.load_session(label)
    async with run_with_client(None, account=label, session=session) as client:
        me = await client.get_me()
    if not me or config.load_session(label) != session:
        raise TgError(f"账号 {label} 已失效或发生变化，请重新核对。", kind="session_expired")
    mark_write()
    config.set_default(label)
    return {"account": label, "user_id": me.id, "username": me.username}


async def cmd_use(args) -> None:
    args.account = config.normalize_account(args.label)
    result = await use_account(args.account)
    if args.json:
        print(json_pp(result))
    else:
        print(f"已切换默认账号为 {result['account']}（{result['user_id']}）。")
