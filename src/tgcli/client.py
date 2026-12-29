"""Telethon client factory and per-invocation lifecycle."""

import asyncio
import contextlib
import logging
import os
import struct
from collections.abc import AsyncIterator

from telethon import TelegramClient, functions
from telethon.sessions import StringSession

from . import config, policy
from .output import TgError, mark_write

# 连接失败可能带出代理地址或鉴权信息，交由各入口输出脱敏诊断。
_CLIENT_LOG = logging.getLogger(__name__ + ".transport")
_CLIENT_LOG.addHandler(logging.NullHandler())
_CLIENT_LOG.propagate = False


class _TelegramClient(TelegramClient):
    # SDK 的登录和格式化消息接口会先读取身份、验证参数或提及对象。
    # 在它们调用实际写入 RPC 时再标记，预读超时可安全重试。
    _SUBMISSIONS = (
        functions.auth.SendCodeRequest,
        functions.auth.ResendCodeRequest,
        functions.auth.SignInRequest,
        functions.auth.CheckPasswordRequest,
        functions.messages.SendMessageRequest,
        functions.messages.EditMessageRequest,
    )

    async def __call__(self, request, *args, **kwargs):
        if isinstance(request, self._SUBMISSIONS):
            mark_write()
        return await super().__call__(request, *args, **kwargs)


def build_client(
    session: StringSession, *, connection: dict | None = None, **options
) -> TelegramClient:
    """API、代理和超时来自同一份配置快照，网页保存只影响后续连接。"""
    values = config.connection_values() if connection is None else connection
    api_id, api_hash = config.require_credentials(values)
    options.setdefault("timeout", config.proxy_timeout(values))
    options.setdefault("base_logger", _CLIENT_LOG)
    options.setdefault("raise_last_call_error", True)
    # 地址族与既有会话一致，避免 SDK 把原数据中心重置到默认节点。
    options.setdefault("use_ipv6", ":" in (session.server_address or ""))
    kwargs: dict = {"proxy": config.build_proxy(values)}
    for kw, env in (
        ("device_model", "TELEGRAM_DEVICE_MODEL"),
        ("system_version", "TELEGRAM_SYSTEM_VERSION"),
        ("app_version", "TELEGRAM_APP_VERSION"),
    ):
        if os.environ.get(env):
            kwargs[kw] = os.environ[env]
    return _TelegramClient(session, api_id, api_hash, **kwargs, **options)


async def _connect(client, rule) -> None:
    await client.connect()
    if rule is None:
        return
    me = await client.get_me()
    if me is None:
        raise TgError("账号授权已失效，请重新登录。", kind="session_expired")
    if me.id != rule["user_id"]:
        policy.denied("当前 Telegram 身份与账号授权不符。")


@contextlib.asynccontextmanager
async def run_with_client(
    args,
    *,
    account: str | None = None,
    session: str | None = None,
    startup_timeout: float | None = None,
    **options,
) -> AsyncIterator[TelegramClient]:
    """One short-lived client per invocation: connect → yield → disconnect."""
    label = config.select_account(args.account if args is not None else account)
    rule = policy.check_account(label)
    session_str = session or config.load_session(label)
    if args is None or getattr(args, "json_v1", False):
        options.setdefault("flood_sleep_threshold", 0)
    try:
        saved = StringSession(session_str)
    except (ValueError, struct.error) as exc:
        raise TgError("本地会话格式无效，请重新登录。", kind="invalid_session") from exc
    # 连接时 Telethon 会创建推送任务，需要提前传入本账号的会话范围。
    with policy.chat_scope(rule):
        client = build_client(saved, **options)
        client.tg_account = label
        try:
            # 监听接管断线通知之前，SDK 还可能在等待初始化或身份核对的 RPC。
            await asyncio.wait_for(_connect(client, rule), timeout=startup_timeout)
            yield client
        finally:
            await client.disconnect()
