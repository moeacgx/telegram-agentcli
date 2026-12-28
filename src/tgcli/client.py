"""Telethon client factory and per-invocation lifecycle."""

import contextlib
import os
from collections.abc import AsyncIterator

from telethon import TelegramClient
from telethon.sessions import StringSession

from . import config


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
    api_id, api_hash = config.require_credentials()
    label = config.select_account(args.account if args is not None else account)
    session_str = session or config.load_session(label)
    client = build_client(StringSession(session_str), api_id, api_hash, **options)
    client.tg_account = label
    try:
        await client.connect()
        yield client
    finally:
        await client.disconnect()
