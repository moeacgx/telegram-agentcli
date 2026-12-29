"""Telegram MCP 服务端，默认使用带 Bearer 鉴权的本机 Streamable HTTP。"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import sys
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from telethon import functions, types

from . import (
    agent_output,
    auth,
    autoreply,
    autoreply_state,
    config,
    doctor,
    folder_links,
    management,
    messages,
    policy,
    queries,
)
from .chats import account_chats, query_accounts
from .client import run_with_client
from .http_common import header_authorized, port_arg
from .output import TgError, track_writes
from .resolve import resolve_chat

_HTTP_HOST = "127.0.0.1"
_HTTP_PORT = 8765
_HTTP_PATH = "/mcp"
_ALL_SCOPES = ("read", "write", "admin", "login")
_MAX_REQUESTS = 1024


@dataclass
class _Request:
    fingerprint: str
    future: asyncio.Future
    targets: dict[str, tuple[int, ...]]

    def can_retry(self, tool: str) -> bool:
        if not self.future.done():
            return False
        result, error = self.future.result()
        if error:
            return error["retryable"]
        # 被拒绝的自主回复需要重新核对接管和暂停，发送凭据由持久化层去重。
        return tool == "telegram_auto_reply" and result.get("status") == "rejected"


_REQUESTS: dict[tuple[str, str], _Request] = {}
_IMPLICIT_REQUESTS: dict[str, str] = {}
_ACTIVE_SCOPES: frozenset[str] = frozenset({"read"})

_INSTRUCTIONS = (
    "用户点名时用 telegram_accounts 核对并显式传 account，仅本次生效。"
    "明确要求切换默认账号时才用 telegram_use_account。不同账号可并行，逐个标明结果。"
    "账号记录含 error 时单独报告，其他已确认的账号可继续。无法唯一确认时询问用户。"
    "只有用户明确同意替换身份时才同时指定 account 和 replace_account=true。"
    "批量添加用 telegram_login_batch。只给出数量时传 count 自动命名，无需逐个询问标签。"
    "数量和标签都未指定时让管理员在网页选择数量或导入清单。"
    "批次按 items 汇报各账号状态，partial 表示部分失败，跳过项不算登录成功。"
    "重试已结束批次用新 request_id 和原 retry_task_id。"
    "文件夹分享链接用 telegram_folder_share 创建，用 telegram_folder_links 核对已有链接。"
    "收到 addlist 链接先用 telegram_folder_preview 预览，"
    "仅在用户要求加入时用 telegram_folder_join。"
    "指定会话时传预览中的精确 ID，编辑链接的 chats 是替换后的完整范围。"
    "权限由 TG_MCP_SCOPES / --scopes 控制"
    "（read、write、admin、login，默认 read）。"
    "如设置 TG_AGENT_POLICY，还须满足账号身份、会话和动作授权。"
    "发送、修改公开用户名、设为私密或转让可先传 dry_run=true 预览实际目标。"
    "自主回复使用 telegram_auto_reply，必须先在本机为指定账号和会话启用。"
    "被暂停、限频或人工接管时不要改用普通发送绕过限制。"
    "写入、登录和切换需唯一 request_id，取消使用 task_id。"
    "收到 pending 时，立即向发起操作的管理员展示完整 url，保留井号及其后内容，"
    "用 telegram_task_status 查询 task_id，processing 时继续等待，只有 completed 表示成功。"
    "遇到 unknown 时用原 task_id 复查并核对 Telegram 实际状态，避免重复提交。"
    "同一进程最多缓存 1024 个请求。重试时复用 request_id 和原参数，"
    "省略账号的请求在缓存有效期内始终绑定首次选择的账号。"
)


class _ToolFailure(RuntimeError):
    def __init__(self, detail: dict):
        self.detail = detail
        super().__init__(detail["message"])


class TelegramMCP(FastMCP):
    json_v1 = False

    async def call_tool(self, name, arguments):
        # 包含 SDK 的参数校验，避免把校验错误中的原始输入发给客户端。
        try:
            # telegram_send 要在 SDK 完成参数转换后，按实际的 reply_to 区分动作。
            action = (
                contextlib.nullcontext() if name == "telegram_send" else policy.agent_action(name)
            )
            with action:
                result = await super().call_tool(name, arguments)
        except Exception as exc:
            if isinstance(exc, ToolError) and exc.__cause__ is not None:
                exc = exc.__cause__
            detail = exc.detail if isinstance(exc, _ToolFailure) else agent_output.classify(exc)
            response = agent_output.failure(detail)
        else:
            if not self.json_v1:
                return result
            # FastMCP 将带结构化输出的工具返回为（文本块，数据）。
            data = result[1] if isinstance(result, tuple) else result
            response = agent_output.envelope(data)
        return CallToolResult(
            isError=response["status"] == "error",
            structuredContent=response,
            content=[TextContent(type="text", text=json.dumps(response, ensure_ascii=False))],
        )


mcp = TelegramMCP("telegram-agentcli", instructions=_INSTRUCTIONS, streamable_http_path=_HTTP_PATH)


def _parse_scopes(raw: str | None) -> frozenset[str]:
    if raw is None or not raw.strip():
        return frozenset({"read"})
    scopes = {part.strip().lower() for part in raw.split(",") if part.strip()}
    unknown = scopes - set(_ALL_SCOPES)
    if unknown:
        raise ValueError(
            f"未知 scope：{', '.join(sorted(unknown))}；可选：{', '.join(_ALL_SCOPES)}"
        )
    return frozenset(scopes or {"read"})


def _require_scope(*needed: str) -> None:
    if not _ACTIVE_SCOPES.intersection(needed):
        policy.denied(f"需要 scope {' 或 '.join(needed)}。")


def _public_error(exc: Exception) -> str:
    if isinstance(exc, TgError):
        message = f"{str(exc).rstrip('。')}。{exc.hint}" if exc.hint else str(exc)
    elif isinstance(exc, (ValueError, RuntimeError)):
        message = str(exc)
    else:
        message = f"操作失败（{type(exc).__name__}），请核对状态后再试。"
    return message


@contextlib.contextmanager
def _guard() -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        raise _ToolFailure(agent_output.classify(exc)) from None


def _request_id(value: str | None) -> str:
    if not isinstance(value, str):
        raise ValueError("request_id 必须是非空字符串")
    rid = value.strip()
    if not rid:
        raise ValueError("request_id 不能为空")
    if len(rid) > 256:
        raise ValueError("request_id 过长（最多 256 字符）")
    return rid


async def _idempotent(
    account: str | None,
    rid: str | None,
    tool: str,
    params: dict[str, Any],
    call: Callable[[str, str | None], Awaitable[dict[str, Any]]],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    if dry_run and rid is None:
        return await call(config.select_account(account), None)
    rid = _request_id(rid)
    # 默认账号切换后仍按首次绑定查找。每次都核对授权和本地会话，再复用结果。
    label = _IMPLICIT_REQUESTS.get(rid) if account is None else None
    if label is None:
        label = "" if tool == "telegram_login_batch" else config.select_account(account)
    rule = policy.check_account(label)
    login = tool in {"telegram_login", "telegram_login_batch"}
    session = None if login else config.load_session(label)
    key = (label, rid)
    raw = json.dumps([tool, params, rule, session], sort_keys=True).encode()
    fingerprint = hashlib.sha256(raw).hexdigest()
    previous = _REQUESTS.get(key)
    if previous and previous.fingerprint != fingerprint:
        raise TgError("请求参数、账号会话或授权已变化，请核对原操作。", kind="request_conflict")
    if dry_run:
        # 复用原请求的账号和已解析目标，只在副本上核对，预览本身不占用编号。
        with policy.request_targets(previous.targets.copy() if previous else {}):
            return await call(label, session)
    if previous is not None:
        if account is None:
            _IMPLICIT_REQUESTS[rid] = label
        if not previous.can_retry(tool):
            result, error = await asyncio.shield(previous.future)
            if error:
                raise _ToolFailure(error)
            if tool == "telegram_auto_reply" and result.get("status") == "unknown":
                return autoreply_state.refresh_receipt(result)
            return result
        del _REQUESTS[key]
    if len(_REQUESTS) >= _MAX_REQUESTS:
        oldest = next((k for k, req in _REQUESTS.items() if req.future.done()), None)
        if oldest is None:
            raise RuntimeError("正在处理的请求过多，请稍后再试。")
        del _REQUESTS[oldest]
        if _IMPLICIT_REQUESTS.get(oldest[1]) == oldest[0]:
            del _IMPLICIT_REQUESTS[oldest[1]]
    future = asyncio.get_running_loop().create_future()
    targets = previous.targets if previous is not None else {}
    _REQUESTS[key] = _Request(fingerprint, future, targets)
    if account is None:
        _IMPLICIT_REQUESTS[rid] = label
    try:
        with track_writes() as write, policy.request_targets(targets):
            result = await call(label, session)
        if label:
            result["account"] = label
    except asyncio.CancelledError:
        error = agent_output.classify(TimeoutError(), write=write.started, request_id=rid)
        future.set_result((None, error))
        raise
    except Exception as exc:
        error = agent_output.classify(exc, write=write.started, request_id=rid)
        future.set_result((None, error))
        raise _ToolFailure(error) from None
    future.set_result((result, None))
    return result


def _limit(value: int, maximum: int = 100) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"limit 必须是 1 到 {maximum} 之间的整数")
    return value


def _required(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 不能为空")
    return value


def _message_dict(msg: Any) -> dict[str, Any]:
    date = getattr(msg, "date", None)
    reply_to = getattr(msg, "reply_to", None)
    media = getattr(msg, "media", None)
    return {
        "id": msg.id,
        "date": date.isoformat() if hasattr(date, "isoformat") else str(date or ""),
        "sender_id": getattr(msg, "sender_id", None),
        "out": bool(getattr(msg, "out", False)),
        "text": getattr(msg, "text", None) or "",
        "reply_to_msg_id": getattr(reply_to, "reply_to_msg_id", None),
        "media": type(media).__name__ if media is not None else None,
    }


def _admin_row(uid: Any, rank: str, users: dict[int, Any]) -> dict[str, Any]:
    user = users.get(uid)
    name = ""
    if user is not None:
        name = " ".join(
            part
            for part in (
                getattr(user, "first_name", None),
                getattr(user, "last_name", None),
            )
            if part
        )
    return {
        "id": uid,
        "rank": rank,
        "name": name,
        "username": getattr(user, "username", None) if user is not None else None,
    }


@mcp.tool()
async def telegram_accounts() -> dict[str, Any]:
    """列出已有账号标签、默认账号和已记录的身份。"""
    _require_scope("read", "login", "write", "admin")
    return policy.visible_accounts(config.list_accounts())


@mcp.tool()
async def telegram_doctor(account: str | None = None, all_accounts: bool = False) -> dict[str, Any]:
    """诊断一个账号或全部账号的本地会话、配置、网络和授权。需要 read 权限。"""
    _require_scope("read")
    return await doctor.diagnose(account=account, all_accounts=all_accounts)


@mcp.tool()
async def telegram_use_account(account: str, request_id: str) -> dict[str, Any]:
    """仅在明确要求切换默认账号时调用，需 login 权限。"""
    _require_scope("login")

    async def switch(label, session):
        return await auth.use_account(label, session=session)

    return await _idempotent(account, _request_id(request_id), "telegram_use_account", {}, switch)


@mcp.tool()
async def telegram_context(account: str | None = None) -> dict[str, Any]:
    """核对本次指定账号的实际 Telegram 身份和授权范围。"""
    label = config.select_account(account)
    policy.check_account(label)
    info = {"account": label, "logged_in": False, "me": None, "scopes": sorted(_ACTIVE_SCOPES)}
    try:
        session = config.load_session(label)
    except TgError as exc:
        return {
            **info,
            "status": "not_logged_in",
            "message": _public_error(exc),
            "error": agent_output.classify(exc),
        }
    try:
        async with run_with_client(None, account=label, session=session) as client:
            me = await client.get_me()
    except Exception as exc:
        detail = agent_output.classify(exc)
        return {**info, "status": "error", "message": detail["message"], "error": detail}
    if me is None:
        error = agent_output.classify(TgError("请重新登录该账号。", kind="session_expired"))
        return {**info, "status": "not_logged_in", "message": error["message"], "error": error}
    return {
        **info,
        "status": "ok",
        "logged_in": True,
        "me": {
            "id": me.id,
            "username": me.username,
            "first_name": me.first_name,
            "last_name": me.last_name,
        },
    }


@mcp.tool()
async def telegram_chats(
    query: str | None = None,
    limit: int = 20,
    account: str | None = None,
    unread_only: bool = False,
) -> dict[str, Any]:
    """查询最近会话。account 可用逗号分隔多个账号并行查询，按账号返回结果。"""
    _require_scope("read")
    options = {"limit": _limit(limit), "query": query, "unread_only": unread_only}
    with _guard():
        if account and "," in account:
            return await query_accounts(account, **options)
        return await account_chats(config.select_account(account), **options)


@mcp.tool()
async def telegram_history(
    chat: str, limit: int = 10, media_only: bool = False, account: str | None = None
) -> dict[str, Any]:
    """读取会话最近消息；chat 支持别名/me/@username/数字 id，limit 为 1-100。需要 read 权限。"""
    _require_scope("read")
    _required(chat, "chat")
    limit = _limit(limit)
    label = config.select_account(account)
    with _guard():
        async with run_with_client(None, account=label) as client:
            entity = await resolve_chat(client, chat)
            collected: list[Any] = []
            scan_left = 300 if media_only else limit
            offset_id = 0
            while len(collected) < limit and scan_left > 0:
                batch = await client.get_messages(
                    entity, limit=min(scan_left, 50), offset_id=offset_id
                )
                if not batch:
                    break
                offset_id = batch[-1].id
                scan_left -= len(batch)
                for msg in batch:
                    if media_only and getattr(msg, "media", None) is None:
                        continue
                    collected.append(msg)
                    if len(collected) >= limit:
                        break
            return {
                "ok": True,
                "account": label,
                "chat": chat,
                "messages": [_message_dict(msg) for msg in collected],
            }


@mcp.tool()
async def telegram_send(
    chat: str,
    text: str,
    request_id: str | None = None,
    reply_to: int | None = None,
    parse_mode: str | None = None,
    account: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """发送文本。需要 write 权限。dry_run 仅核对身份、目标和内容，发送需 request_id。"""
    _require_scope("write")
    _required(chat, "chat")
    if not isinstance(text, str) or not text:
        raise ValueError("text 不能为空")
    if reply_to is not None and (
        isinstance(reply_to, bool) or not isinstance(reply_to, int) or reply_to <= 0
    ):
        raise ValueError("reply_to 必须是正整数")
    if parse_mode not in (None, "md", "markdown", "html"):
        raise ValueError("parse_mode 只能是 md / markdown / html 或省略")
    rid = None if dry_run and request_id is None else _request_id(request_id)

    async def _do(label, session) -> dict[str, Any]:
        async with run_with_client(None, account=label, session=session) as client:
            entity = await resolve_chat(client, chat, exact=True)
            if dry_run:
                return await messages.preview_send(client, entity, text, reply_to, parse_mode)
            msg = await client.send_message(entity, text, reply_to=reply_to, parse_mode=parse_mode)
            return {"ok": True, "chat": chat, "message_id": msg.id, "request_id": rid}

    params = {"chat": chat, "text": text, "reply_to": reply_to, "parse_mode": parse_mode}
    with policy.agent_action("reply" if reply_to is not None else "send"):
        return await _idempotent(account, rid, "telegram_send", params, _do, dry_run=dry_run)


@mcp.tool()
async def telegram_auto_reply(
    chat: str,
    message_id: int,
    text: str,
    request_id: str,
    account: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """按本机授权和接管状态回复指定原消息。需 write，dry_run 仅检查本次是否可发。"""
    _require_scope("write")
    rid = _request_id(request_id)

    async def submit(label, session):
        async with run_with_client(
            None,
            account=label,
            session=session,
            request_retries=0,
            flood_sleep_threshold=0,
            raise_last_call_error=True,
            auto_reconnect=False,
        ) as client:
            result = await autoreply.reply(client, chat, message_id, text, rid, dry_run)
            return {"account": label, **result}

    params = {"chat": chat, "message_id": message_id, "text": text}
    return await _idempotent(account, rid, "telegram_auto_reply", params, submit, dry_run=dry_run)


@mcp.tool()
async def telegram_admins(chat: str, account: str | None = None) -> dict[str, Any]:
    """列出群组或频道管理员。需要 read 权限。"""
    _require_scope("read")
    _required(chat, "chat")
    label = config.select_account(account)
    with _guard():
        async with run_with_client(None, account=label) as client:
            entity = await resolve_chat(client, chat)
            peer = await client.get_input_entity(entity)
            users: dict[int, Any] = {}
            rows: list[dict[str, Any]] = []
            if isinstance(peer, types.InputPeerChannel):
                res = await client(
                    functions.channels.GetParticipantsRequest(
                        peer,
                        types.ChannelParticipantsAdmins(),
                        offset=0,
                        limit=50,
                        hash=0,
                    )
                )
                users = {user.id: user for user in getattr(res, "users", []) or []}
                for participant in getattr(res, "participants", []) or []:
                    uid = getattr(participant, "user_id", None)
                    if isinstance(participant, types.ChannelParticipantCreator):
                        rank = getattr(participant, "rank", None) or "creator"
                    else:
                        rank = getattr(participant, "rank", None) or "admin"
                    rows.append(_admin_row(uid, rank, users))
            elif isinstance(peer, types.InputPeerChat):
                res = await client(functions.messages.GetFullChatRequest(chat_id=peer.chat_id))
                users = {user.id: user for user in getattr(res, "users", []) or []}
                participants = (
                    getattr(getattr(res.full_chat, "participants", None), "participants", []) or []
                )
                for participant in participants:
                    if isinstance(participant, types.ChatParticipantCreator):
                        rows.append(_admin_row(participant.user_id, "creator", users))
                    elif isinstance(participant, types.ChatParticipantAdmin):
                        rows.append(_admin_row(participant.user_id, "admin", users))
            else:
                raise TgError("只有群组和频道才有管理员列表")
            return {"ok": True, "account": label, "chat": chat, "admins": rows}


@mcp.tool()
async def telegram_folder_preview(link: str, account: str | None = None) -> dict[str, Any]:
    """预览 Telegram 文件夹分享链接，列出会话 ID 和添加状态。需要 read 或 admin。"""
    _require_scope("read", "admin")
    with _guard():
        async with run_with_client(None, account=account) as client:
            result = await folder_links.preview(client, link)
            return {"account": client.tg_account, **result}


@mcp.tool()
async def telegram_folder_links(folder: str, account: str | None = None) -> dict[str, Any]:
    """列出指定文件夹下当前账号创建的分享链接和会话 ID。需要 admin。"""
    _require_scope("admin")
    with _guard():
        async with run_with_client(None, account=account) as client:
            result = await folder_links.links(client, folder)
            return {"account": client.tg_account, **result}


async def _folder_write(operation, account, request_id, **params):
    _require_scope("admin")

    async def execute(label, session):
        async with run_with_client(None, account=label, session=session) as client:
            return await operation(client, **params)

    return await _idempotent(
        account, _request_id(request_id), f"folder_{operation.__name__}", params, execute
    )


@mcp.tool()
async def telegram_folder_share(
    folder: str,
    request_id: str,
    account: str | None = None,
    title: str = "",
    chats: list[str] | None = None,
) -> dict[str, Any]:
    """生成文件夹链接，需 admin。按 ID 或完整名称选文件夹。

    默认分享全部可分享的群组和频道。
    chats 可限定会话 ID、@用户名或唯一完整名称。返回 url、chat_ids 和 skipped_ids。
    """
    return await _folder_write(
        folder_links.share, account, request_id, folder=folder, title=title, chats=chats
    )


@mcp.tool()
async def telegram_folder_link_edit(
    folder: str,
    link: str,
    request_id: str,
    account: str | None = None,
    title: str | None = None,
    chats: list[str] | None = None,
) -> dict[str, Any]:
    """修改已有链接，需 admin。指定 chats 时替换整个分享范围，省略时只修改标题。"""
    return await _folder_write(
        folder_links.edit,
        account,
        request_id,
        folder=folder,
        link=link,
        title=title,
        chats=chats,
    )


@mcp.tool()
async def telegram_folder_link_revoke(
    folder: str, link: str, request_id: str, account: str | None = None
) -> dict[str, Any]:
    """撤销指定文件夹下当前账号创建的一条分享链接。需要 admin。"""
    return await _folder_write(folder_links.revoke, account, request_id, folder=folder, link=link)


@mcp.tool()
async def telegram_folder_join(
    link: str, request_id: str, account: str | None = None, chats: list[str] | None = None
) -> dict[str, Any]:
    """按链接添加文件夹，需 admin。默认添加全部缺少的会话，chats 可指定预览中的 ID。"""
    return await _folder_write(folder_links.join, account, request_id, link=link, chats=chats)


@mcp.tool()
async def telegram_set_username(
    chat: str,
    username: str,
    request_id: str | None = None,
    account: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """设置公开用户名，普通群会升级。需 admin。dry_run 只预览，提交需 request_id。"""
    _require_scope("admin")
    _required(chat, "chat")
    if not isinstance(username, str):
        raise ValueError("username 必须是字符串")

    async def _do(label, session) -> dict[str, Any]:
        async with run_with_client(None, account=label, session=session) as client:
            return await management.set_username(client, chat, username, dry_run=dry_run)

    params = {"chat": chat, "username": username}
    return await _idempotent(
        account, request_id, "telegram_set_username", params, _do, dry_run=dry_run
    )


@mcp.tool()
async def telegram_set_private(
    chat: str,
    request_id: str | None = None,
    account: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """将群组或频道设为私密。需 admin。dry_run 只预览，提交需 request_id。"""
    _require_scope("admin")
    _required(chat, "chat")

    async def _do(label, session) -> dict[str, Any]:
        async with run_with_client(None, account=label, session=session) as client:
            return await management.set_private(client, chat, dry_run=dry_run)

    return await _idempotent(
        account, request_id, "telegram_set_private", {"chat": chat}, _do, dry_run=dry_run
    )


@mcp.tool()
async def telegram_transfer_owner(
    chat_id: str,
    user_id: str,
    request_id: str | None = None,
    dry_run: bool = False,
    confirm: bool = False,
    two_factor_secret: str | None = None,
    account: str | None = None,
) -> dict[str, Any]:
    """转让群组或频道所有权。需要 admin 权限，发起转让时必须提供 request_id。

    dry_run=True 只返回预览；默认通过 web.launch 返回临时确认链接；
    同时提供 two_factor_secret 与 confirm=True 时直接完成转让。
    """
    _require_scope("admin")
    _required(chat_id, "chat_id")
    _required(user_id, "user_id")
    secret = two_factor_secret if two_factor_secret else None
    if dry_run:
        if confirm or secret is not None:
            raise ValueError("dry_run 不能与 confirm / two_factor_secret 同时使用")
        async with run_with_client(None, account=account) as client:
            info, _, _ = await management.prepare_transfer(client, chat_id, user_id)
            return {"ok": True, "account": client.tg_account, "dry_run": True, "preview": info}
    if confirm != (secret is not None):
        raise ValueError("直接转让必须同时提供 two_factor_secret 和 confirm=true")
    if not confirm and policy.restricted():
        policy.denied("受限 Agent 请使用转让预览，由本机管理员确认网页转让。")
    rid = _request_id(request_id)

    async def _do(label, session) -> dict[str, Any]:
        if not confirm:
            from .web import launch

            return await launch(label, chat_id, user_id, session=session)

        async with run_with_client(None, account=label, session=session) as client:
            _, chat_entity, user_entity = await management.prepare_transfer(
                client, chat_id, user_id
            )
            return await management.transfer(client, chat_entity, user_entity, secret)

    params = {
        "chat_id": chat_id,
        "user_id": user_id,
        "confirm": confirm,
        "two_factor_secret": secret,
    }
    return await _idempotent(account, rid, "telegram_transfer_owner", params, _do)


@mcp.tool()
async def telegram_login(
    request_id: str, account: str | None = None, replace_account: bool = False
) -> dict[str, Any]:
    """为指定账号发起网页登录，需要 login 权限与 request_id。

    仅在用户明确同意替换指定标签绑定的身份时传 replace_account=true。
    返回任务信息与临时链接，用 telegram_task_status 查询进度。
    """
    _require_scope("login")
    rid = _request_id(request_id)

    if replace_account and account is None:
        raise ValueError("替换身份时请用 account 指明要替换的账号标签。")

    async def _do(label, session) -> dict[str, Any]:
        from .web import launch

        return await launch(label, replace_account=replace_account)

    params = {"replace_account": replace_account}
    return await _idempotent(account, rid, "telegram_login", params, _do)


@mcp.tool()
async def telegram_login_batch(
    request_id: str,
    labels: list[str] | None = None,
    retry_task_id: str | None = None,
    count: int | None = None,
) -> dict[str, Any]:
    """批量添加账号，需要 login 权限。返回一次性网页链接和 task_id。

    用 count 自动分配 1 到 50 个标签，或用 labels 指定名称。两者省略时可在网页操作。
    管理员逐个扫码或用手机号登录。重试已结束批次时只传 retry_task_id 和新的
    request_id。查询 telegram_task_status 的 items 和 summary 核对每个账号。
    """
    _require_scope("login")
    rid = _request_id(request_id)

    async def start_batch(label, session):
        from .web import launch_batch

        return await launch_batch(labels or [], retry_task_id, count=count)

    params = {"labels": labels or [], "retry_task_id": retry_task_id, "count": count}
    return await _idempotent(None, rid, "telegram_login_batch", params, start_batch)


@mcp.tool()
async def telegram_task_status(task_id: str) -> dict[str, Any]:
    """查询网页登录/转让任务状态；需要 read、login 或 admin 权限。"""
    _require_scope("read", "login", "admin")
    tid = _required(task_id, "task_id").strip()
    with _guard():
        from .web import task_status

        return await task_status(tid)


@mcp.tool()
async def telegram_task_cancel(task_id: str) -> dict[str, Any]:
    """按唯一任务号取消仍在等待的登录或转让。"""
    from .web import cancel_task, task_status

    _require_scope("login", "admin")
    with _guard():
        task = await task_status(task_id)
        _require_scope("login" if task["operation"] in {"login", "login_batch"} else "admin")
        return await cancel_task(task_id)


queries.register_mcp(mcp, _require_scope)


class _BearerAuthMiddleware:
    """对全部 HTTP 请求强制校验 Authorization: Bearer。"""

    def __init__(self, app: Any, expected_token: bytes) -> None:
        self.app = app
        self.expected_token = expected_token

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        if not header_authorized(scope, self.expected_token):
            body = b'{"error":"unauthorized"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def _serve_http(port: int) -> None:
    token = os.environ.get("TG_MCP_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "请先在本机设置环境变量 TG_MCP_TOKEN，再启动 HTTP 服务。"
            "客户端使用同一令牌进行 Bearer 鉴权。"
            "仅支持 stdio 的客户端请显式添加 --transport stdio。"
        )
    import uvicorn

    app = mcp.streamable_http_app()
    wrapped = _BearerAuthMiddleware(app, token.encode("utf-8"))
    print(
        f"tg-mcp: Streamable HTTP（Bearer 鉴权） http://{_HTTP_HOST}:{port}{_HTTP_PATH}",
        file=sys.stderr,
    )
    uvicorn.run(
        wrapped,
        host=_HTTP_HOST,
        port=port,
        log_level="warning",
        access_log=False,
    )


def main() -> int:
    """两种传输共用同一套工具、权限和账号选择规则。"""
    global _ACTIVE_SCOPES
    parser = argparse.ArgumentParser(
        prog="tg-mcp",
        description=(
            "Telegram MCP 服务端，默认使用 Streamable HTTP，"
            f"地址 http://{_HTTP_HOST}:{_HTTP_PORT}{_HTTP_PATH}。"
            "请设置 TG_MCP_TOKEN，客户端使用同一令牌进行 Bearer 鉴权。"
        ),
    )
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio"),
        default="streamable-http",
        help="默认 streamable-http。旧版配置请补上 --transport stdio，无需 HTTP 令牌",
    )
    parser.add_argument(
        "--port", type=port_arg, default=_HTTP_PORT, help="本机 HTTP 端口，默认 %(default)s"
    )
    parser.add_argument("--json-v1", action="store_true", help="为成功结果也启用 Agent v1 格式")
    parser.add_argument(
        "--scopes",
        default=None,
        metavar="SCOPES",
        help="逗号分隔权限：read,write,admin,login；优先于 TG_MCP_SCOPES，默认 read",
    )
    args = parser.parse_args(sys.argv[1:])
    mcp.json_v1 = args.json_v1
    raw_scopes = args.scopes if args.scopes is not None else os.environ.get("TG_MCP_SCOPES")
    try:
        _ACTIVE_SCOPES = _parse_scopes(raw_scopes)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        if args.transport == "streamable-http":
            _serve_http(args.port)
        else:
            mcp.run(transport="stdio")
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"tg-mcp: {_public_error(exc)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
