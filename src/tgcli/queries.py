"""CLI 和 MCP 共用的只读消息查询、时间范围与翻页。"""

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from telethon import errors

from .client import run_with_client
from .output import TgError, json_pp
from .query_inbox import inbox
from .resolve import resolve_chat

_MAX_ID = 2**31 - 1
_BAD_CURSOR = "游标无效，或与当前账号、查询条件不匹配。"


def _time(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        date = datetime.fromisoformat(text)
        if date.tzinfo is not None:
            return date.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    raise TgError(f"{name} 需要带时区的 ISO 时间，例如 2026-12-01T09:00:00+08:00。")


def _integer(value: int, name: str, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise TgError(f"{name} 必须是 {low} 到 {high} 之间的整数。")


class _Cursor:
    """只保存翻页位置，用条件摘要防止串用游标。权限在每次读取前重新检查。"""

    def __init__(self, token, *scope):
        data = json.dumps(scope, default=str, separators=(",", ":"))
        self.key = hashlib.sha256(data.encode()).hexdigest()[:24]
        self.position = []
        if token is None:
            return
        try:
            if not token or len(token) > 8192:
                raise ValueError
            raw = base64.b64decode(token, altchars=b"-_", validate=True)
            key, *position = json.loads(raw)
            if key != self.key or not position or any(type(n) is not int for n in position):
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            raise TgError(_BAD_CURSOR) from None
        self.position = position

    def encode(self, *position: int) -> str:
        data = json.dumps([self.key, *position], separators=(",", ":"))
        return base64.urlsafe_b64encode(data.encode()).decode()

    def message_offset(self, *, bidirectional=False) -> int:
        if not self.position:
            return 0
        if len(self.position) != 1 or not 1 <= abs(self.position[0]) <= _MAX_ID:
            raise TgError(_BAD_CURSOR)
        offset = self.position[0]
        if offset < 0 and not bidirectional:
            raise TgError(_BAD_CURSOR)
        return offset


@dataclass(frozen=True)
class _Page:
    account: str
    limit: int
    since: datetime | None
    until: datetime | None
    token: str | None

    def cursor(self, *scope) -> _Cursor:
        return _Cursor(self.token, "v1", self.account, self.since, self.until, *scope)

    def contains(self, msg) -> bool:
        return (self.since is None or self.since <= msg.date) and (
            self.until is None or msg.date < self.until
        )

    @property
    def offset_date(self):
        # Telegram 只接收整秒，向上取整后仍在本地按原始时间判断开区间。
        if self.until is None or self.until > datetime.fromtimestamp(_MAX_ID, timezone.utc):
            return None
        if self.until.microsecond:
            return self.until.replace(microsecond=0) + timedelta(seconds=1)
        return self.until

    def row(self, msg) -> dict:
        return {
            "account": self.account,
            "chat_id": msg.chat_id,
            "message_id": msg.id,
            "date": msg.date.astimezone(timezone.utc).isoformat(),
            "sender_id": msg.sender_id,
            "out": bool(msg.out),
            "text": msg.message or "",
            "media": type(msg.media).__name__ if msg.media else None,
            "reply_to_msg_id": getattr(msg.reply_to, "reply_to_msg_id", None),
        }

    def result(self, rows, next_cursor=None, **details) -> dict:
        return {
            "ok": True,
            "account": self.account,
            "messages": rows,
            "next_cursor": next_cursor,
            **details,
        }


async def _peer(client, chat):
    from . import policy

    entity = await client.get_input_entity(await resolve_chat(client, chat))
    await policy.check_chat(client, entity)
    return entity, await client.get_peer_id(entity)


async def _sender(client, sender, chat_id):
    if sender is None:
        return None, None
    value = str(sender).strip()
    if re.fullmatch(r"-?[0-9]+", value):
        sender_id = int(value)
        _integer(abs(sender_id), "发件人 ID 的绝对值", 1, 2**63 - 1)
        if chat_id > 0:
            return sender_id, None
        # StringSession 可能没有该用户的 access_hash，仍可按消息里的 ID 比对。
        try:
            peer = await client.get_input_entity(sender_id)
        except (ValueError, errors.UserIdInvalidError):
            return sender_id, None
        if await client.get_peer_id(peer) != sender_id:
            return sender_id, None
    elif re.fullmatch(r"@?[a-zA-Z][a-zA-Z0-9_]*", value):
        peer = await client.get_input_entity("@" + value.removeprefix("@"))
        sender_id = await client.get_peer_id(peer)
    else:
        raise TgError("sender 需要发件人 ID 或用户名。")
    # 私聊的服务端搜索忽略 from_id，交给本地逐条比对以保留翻页位置。
    return sender_id, peer if chat_id < 0 else None


async def _search(client, page, *, chat, query, sender):
    entity, chat_id = await _peer(client, chat)
    sender_id, from_user = await _sender(client, sender, chat_id)
    cursor = page.cursor("search", chat_id, query, sender_id)
    offset = cursor.message_offset()
    scan = 200 if sender_id is not None and from_user is None else page.limit
    batch = await client.get_messages(
        entity,
        search=query,
        from_user=from_user,
        offset_id=offset,
        offset_date=None if offset else page.offset_date,
        limit=scan + 1,
    )
    if offset and batch and batch[0].id >= offset:
        raise TgError("搜索位置没有前进，无法安全翻页。")
    rows = []
    next_cursor = None
    for index, msg in enumerate(batch):
        if page.since and msg.date < page.since:
            break
        matched = page.contains(msg) and (sender_id is None or msg.sender_id == sender_id)
        if index == scan or (matched and len(rows) == page.limit):
            next_cursor = cursor.encode(batch[index - 1].id)
            break
        if matched:
            rows.append(page.row(msg))
    return page.result(
        rows, next_cursor, chat_id=chat_id, scan_limited=bool(next_cursor and len(rows) < page.limit)
    )


async def _side(client, entity, page, cursor, anchor_id, edge, direction, count):
    if not count or (direction > 0 and edge == _MAX_ID):
        return [], None
    newer = direction > 0
    # 换向可能跨过首页锚点，为它多留一位，并保留一条预读消息判断是否有下一页。
    crosses_anchor = (anchor_id - edge) * direction > 0
    limit = count + 2 if crosses_anchor else count + 1
    batch = await client.get_messages(entity, offset_id=edge, reverse=newer, limit=limit)
    # 向后读到最新消息时 Telegram 可能补入锚点或更早的消息。
    batch = [msg for msg in batch if (msg.id - edge) * direction > 0]
    # 锚点恰好是预读消息时也一并越过。游标按原始消息推进，避免空页停在锚点前。
    if crosses_anchor and any(msg.id == anchor_id for msg in batch[: count + 1]):
        count += 1
    token = None
    if len(batch) > count:
        extra = batch[count]
        past_end = (newer and page.until and extra.date >= page.until) or (
            not newer and page.since and extra.date < page.since
        )
        if not past_end:
            token = cursor.encode(direction * batch[count - 1].id)
    rows = [msg for msg in batch[:count] if msg.id != anchor_id and page.contains(msg)]
    return rows, token


async def _context(client, page, *, chat, message_id, before, after):
    entity, chat_id = await _peer(client, chat)
    cursor = page.cursor("context", chat_id, message_id)
    position = cursor.message_offset(bidirectional=True)
    if (position < 0 and not before) or (position > 0 and not after):
        raise TgError("游标所指方向的消息条数必须大于零。")
    edge = abs(position) or message_id
    anchor = []
    if not position:
        msg = await client.get_messages(entity, ids=message_id)
        if not msg or msg.chat_id != chat_id:
            return page.result(
                [], chat_id=chat_id, anchor_id=message_id, before_cursor=None, after_cursor=None
            )
        if page.contains(msg):
            anchor.append(msg)

    # 负游标向更早翻，正游标向更新翻。每次从边界之外读取，锚点只在首页加入。
    older, before_cursor = await _side(
        client, entity, page, cursor, message_id, edge, -1, before if position <= 0 else 0
    )
    newer, after_cursor = await _side(
        client, entity, page, cursor, message_id, edge, 1, after if position >= 0 else 0
    )
    # 总条数不足以展示两侧时，先取离锚点最近的消息，余量让给另一侧。
    room = page.limit - len(anchor)
    left = min(len(older), max((room + 1) // 2, room - len(newer)))
    right = min(len(newer), room - left)
    if left < len(older):
        before_cursor = cursor.encode(-(older[left - 1].id if left else edge))
    if right < len(newer):
        after_cursor = cursor.encode(newer[right - 1].id if right else edge)
    rows = [page.row(msg) for msg in older[:left][::-1] + anchor + newer[:right]]
    # next_cursor 始终沿本次方向前进，单独保留反向游标供用户往回翻。
    next_cursor = before_cursor or after_cursor
    if position < 0 and rows and after:
        after_cursor = cursor.encode(rows[-1]["message_id"])
    if position > 0 and rows and before:
        before_cursor = cursor.encode(-rows[0]["message_id"])
    return page.result(
        rows,
        next_cursor,
        chat_id=chat_id,
        anchor_id=message_id,
        before_cursor=before_cursor,
        after_cursor=after_cursor,
    )


async def _run(command, account, limit, since, until, cursor, **options):
    start = _time(since, "since")
    end = _time(until, "until")
    if start and end and start >= end:
        raise TgError("since 必须早于 until。")
    if command == "context":
        _integer(options["message_id"], "message_id", 1, _MAX_ID)
        for side in ("before", "after"):
            _integer(options[side], side, 0, 100)
        if limit is None:
            limit = options["before"] + 1 + options["after"]
    if command == "search" and not options["query"].strip():
        raise TgError("搜索关键词不能为空。")
    _integer(limit, "limit", 1, 201 if command == "context" else 100)
    async with run_with_client(None, account=account) as client:
        page = _Page(client.tg_account, limit, start, end, cursor)
        if command == "search":
            return await _search(client, page, **options)
        if command == "context":
            return await _context(client, page, **options)
        return await inbox(client, page, command, **options)


async def cmd_query(args) -> None:
    names = ("chat", "query", "sender", "message_id", "before", "after", "groups", "unread")
    options = {name: getattr(args, name) for name in names if hasattr(args, name)}
    result = await _run(
        args.cmd, args.account, args.n, args.since, args.until, args.cursor, **options
    )
    print(json_pp(result))


def add_page_args(parser, *, default=20) -> None:
    parser.add_argument("--since", help="含起点，需带时区，如 2026-12-01T00:00:00+08:00")
    parser.add_argument("--until", help="不含终点，需带时区，如 2026-12-02T00:00:00Z")
    parser.add_argument("-n", "--limit", type=int, default=default, dest="n", help="每页消息上限")
    parser.add_argument("--cursor", help="沿用查询条件，传回上页的游标继续读取")


def setup(sub, common=None) -> None:
    parents = [common] if common else []
    commands = (("mentions", "查询提到我的消息"), ("replies", "查询回复我的消息"))
    for command, help_text in commands:
        parser = sub.add_parser(command, parents=parents, help=help_text)
        parser.add_argument("--groups", action="store_true", help="只看普通群和超级群")
        if command == "mentions":
            parser.add_argument("--unread", action="store_true", help="只看未读提及")
        add_page_args(parser)
        parser.set_defaults(func=cmd_query)

    parser = sub.add_parser("context", parents=parents, help="查看消息上下文，可向前或向后翻页")
    parser.add_argument("chat")
    parser.add_argument("message_id", type=int)
    parser.add_argument("--before", type=int, default=5, help="更早的消息条数（0–100）")
    parser.add_argument("--after", type=int, default=5, help="更新的消息条数（0–100）")
    add_page_args(parser, default=None)
    parser.set_defaults(func=cmd_query)


def register_mcp(mcp, require_scope) -> None:
    async def read(*args, **kwargs):
        require_scope("read")
        # CLI 安装无需 MCP，只有实际调用工具时才加载服务端错误处理。
        from .mcp_server import _guard

        with _guard():
            return await _run(*args, **kwargs)

    @mcp.tool()
    async def telegram_mentions(
        unread: bool = False,
        groups: bool = False,
        account: str | None = None,
        limit: int = 20,
        since: str | None = None,
        until: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """只读查询提及。时间须带时区，含 since 不含 until。空页仍可用 next_cursor 续查。"""
        return await read(
            "mentions", account, limit, since, until, cursor, unread=unread, groups=groups
        )

    @mcp.tool()
    async def telegram_replies(
        groups: bool = False,
        account: str | None = None,
        limit: int = 20,
        since: str | None = None,
        until: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """查找原消息作者为我的回复。时间须带时区，含 since 不含 until。空页也要检查游标。"""
        return await read("replies", account, limit, since, until, cursor, groups=groups)

    @mcp.tool()
    async def telegram_search(
        chat: str,
        query: str,
        sender: str | int | None = None,
        account: str | None = None,
        limit: int = 20,
        since: str | None = None,
        until: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """会话内按关键词搜索。sender 为 ID 或用户名。时间须带时区，含 since 不含 until。"""
        return await read(
            "search", account, limit, since, until, cursor, chat=chat, query=query, sender=sender
        )

    @mcp.tool()
    async def telegram_message_context(
        chat: str,
        message_id: int,
        before: int = 5,
        after: int = 5,
        account: str | None = None,
        limit: int | None = None,
        since: str | None = None,
        until: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """按时间正序读取上下文。时间须带时区，含 since 不含 until。

        传回 before_cursor 或 after_cursor 向更早或更新方向翻页。limit 包含锚点。
        """
        return await read(
            "context",
            account,
            limit,
            since,
            until,
            cursor,
            chat=chat,
            message_id=message_id,
            before=before,
            after=after,
        )
