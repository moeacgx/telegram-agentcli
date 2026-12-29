"""Telethon client factory and per-invocation lifecycle."""

import contextlib
import os
from collections.abc import AsyncIterator

from telethon import TelegramClient
from telethon.sessions import StringSession

from . import config, policy
from .output import TgError


def build_client(
    session: str | StringSession, api_id: int, api_hash: str, **options
) -> TelegramClient:
    """Build a client with proxy and device identity injected."""
    kwargs: dict = {"proxy": config.build_proxy()}
    for kw, env in (
        ("device_model", "TELEGRAM_DEVICE_MODEL"),
        ("system_version", "TELEGRAM_SYSTEM_VERSION"),
        ("app_version", "TELEGRAM_APP_VERSION"),
    ):
        if os.environ.get(env):
            kwargs[kw] = os.environ[env]
    return TelegramClient(session, api_id, api_hash, **kwargs, **options)


@contextlib.asynccontextmanager
async def run_with_client(
    args, *, account: str | None = None, session: str | None = None, **options
) -> AsyncIterator[TelegramClient]:
    """One short-lived client per invocation: connect → yield → disconnect."""
    label = config.select_account(args.account if args is not None else account)
    rule = policy.check_account(label)
    api_id, api_hash = config.require_credentials()
    session_str = session or config.load_session(label)
    # 连接时 Telethon 会创建推送任务，需要提前传入本账号的会话范围。
    with policy.chat_scope(rule):
        client = build_client(StringSession(session_str), api_id, api_hash, **options)
        client.tg_account = label
        try:
            await client.connect()
            if rule is not None:
                me = await client.get_me()
                if me is None:
                    raise TgError("账号授权已失效，请重新登录。", kind="session_expired")
                if me.id != rule["user_id"]:
                    policy.denied("当前 Telegram 身份与账号授权不符。")
            yield client
        finally:
            await client.disconnect()
