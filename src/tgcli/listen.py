"""实时监听新消息，可按身份和订阅保存进度并补读。"""

import asyncio
import json
import os
import sys
from contextlib import ExitStack
from copy import copy
from datetime import datetime, timezone

from telethon import errors, events, functions, types

from . import agent_output, config, policy
from .client import run_with_client
from .listen_progress import HistoryGap, open_progress
from .output import TgError, fmt_message_row
from .resolve import resolve_chat

_PAGE_SIZE = 100


def _chat_label(chat, chat_id: int) -> str:
    title = getattr(chat, "title", None)
    if title:
        return title
    name = " ".join(
        x for x in (getattr(chat, "first_name", None), getattr(chat, "last_name", None)) if x
    )
    if name:
        return name
    return getattr(chat, "username", None) or str(chat_id)


class _Stream:
    """所有账号共用一个输出流，--once 只消耗第一条匹配的消息。"""

    def __init__(self, args):
        self.args = args
        self.since = datetime.now(timezone.utc).replace(microsecond=0)
        self.versioned = getattr(args, "json_v1", False)
        self.machine = self.versioned or args.json
        self.count = 0

    @property
    def finished(self) -> bool:
        return self.args.once and self.count > 0

    def line(self, data: dict, status: str = "ok") -> None:
        if self.versioned:
            key = "error" if status == "error" else "data"
            data = {"version": 1, "status": status, key: data}
        elif status == "error":
            data = {"event": data.get("event", "error"), "error": data}
        print(json.dumps(data, ensure_ascii=False), flush=True)

    def error(self, account, code, message, *, retryable=False, **details) -> None:
        if self.machine:
            self.line(
                dict(account=account, code=code, retryable=retryable, message=message, **details),
                "error",
            )
        else:
            print(f"[{account}] {message}", file=sys.stderr, flush=True)

    def backlog(self, account, chat_id, last, head_id) -> None:
        if self.machine:
            self.line(
                {
                    "event": "backlog",
                    "account": account,
                    "chat_id": chat_id,
                    "after_id": last,
                    "until_id": head_id,
                }
            )
        else:
            print(f"[{account}] 会话 {chat_id} 仍有积压，继续分页补读。", file=sys.stderr)

    def message(self, account, chat_id, msg, source) -> bool:
        if isinstance(msg, (types.MessageService, types.MessageEmpty)):
            return False
        if (self.args.media and not msg.media) or (self.args.mentions and not msg.mentioned):
            return False
        if self.machine:
            self.line(
                {
                    "event": "message",
                    "account": account,
                    "chat_id": chat_id,
                    "message_id": msg.id,
                    "date": msg.date.isoformat(),
                    "sender_id": msg.sender_id,
                    "text": msg.raw_text or "",
                    "media": type(msg.media).__name__ if msg.media else None,
                    "mentioned": bool(msg.mentioned),
                    "out": bool(msg.out),
                    "source": source,
                }
            )
        else:
            prefix = f"[{account}] " if "," in self.args.account else ""
            if not self.args.chat:
                prefix += f"[{_chat_label(msg.chat, chat_id)}] "
            print(prefix + fmt_message_row(msg, full=True), flush=True)
        self.count += 1
        return True


class _Listener:
    def __init__(self, args, client, stream):
        self.args = args
        self.client = client
        self.stream = stream
        self.peer = None
        self.target_id = None
        self.progress = None
        self.inbox = asyncio.Queue()
        self.pending = {}

    async def on_message(self, event) -> None:
        # 同一账号的回调可能并发，过滤后只入队，交给唯一的消费端合并和确认。
        if event.message is None or event.chat_id is None or self.stream.finished:
            return
        if not self.allowed(event.chat_id, event.is_private, event.is_group):
            return
        if not self.args.resume:
            self.inbox.put_nowait(event.message)
            return
        messages = self.pending.setdefault(event.chat_id, {})
        if not messages:
            self.inbox.put_nowait(event.chat_id)
        messages[event.message.id] = event.message

    def allowed(self, chat_id, private, group) -> bool:
        if self.target_id is not None:
            return chat_id == self.target_id
        if not policy.chat_allowed(chat_id):
            return False
        if self.args.scope == "private":
            return private
        if self.args.scope == "groups":
            return group
        return True

    async def catch_up(self, peer, chat_id, head, live=None) -> None:
        if live is None:
            live = self.pending.get(chat_id, {})
        last = self.progress.positions.get(chat_id, 0)
        scanned = 0
        try:
            async for msg in self.progress.messages(self.client, peer, chat_id, head, live):
                if self.stream.finished:
                    return
                source = "live" if msg.id in live else "catch_up"
                emitted = self.stream.message(self.args.account, chat_id, msg, source)
                # 输出和落盘之间不让出事件循环。被过滤的消息可以按页确认。
                last = msg.id
                scanned += 1
                if emitted or scanned % _PAGE_SIZE == 0:
                    self.progress.commit(chat_id, last)
                if self.stream.finished:
                    return
                if scanned == _PAGE_SIZE and last < head.id:
                    self.stream.backlog(self.args.account, chat_id, last, head.id)
                if scanned % _PAGE_SIZE == 0:
                    # 连续推送可能整批命中内存，页间让其他账号和取消请求得到处理。
                    await asyncio.sleep(0)
        except HistoryGap:
            self.stream.error(
                self.args.account,
                "history_gap",
                f"会话 {chat_id} 补读不完整，保留已确认进度，下次扫描重试。",
                event="history_gap",
                retryable=True,
                chat_id=chat_id,
                after_id=last,
                until_id=getattr(head, "id", None),
            )
        except (
            errors.ChannelPrivateError, errors.ChatAdminRequiredError, errors.ForbiddenError
        ) as exc:
            if self.target_id is not None:
                raise
            # 单个会话权限变化不应中断其他会话，错误码仍沿用统一的权限分类。
            self.stream.error(
                self.args.account,
                **agent_output.classify(exc),
                event="history_gap",
                chat_id=chat_id,
                after_id=last,
                until_id=head.id,
            )
        self.progress.commit(chat_id, last)

    async def scan(self) -> None:
        if self.target_id is not None:
            latest = await self.client.get_messages(self.peer, limit=1)
            if latest:
                await self.catch_up(self.peer, self.target_id, latest[0])
            return
        async for dialog in self.client.iter_dialogs():
            if self.stream.finished:
                return
            if not self.allowed(dialog.id, dialog.is_user, dialog.is_group):
                continue
            if dialog.message is not None or dialog.dialog.top_message:
                await self.catch_up(dialog.input_entity, dialog.id, dialog.message)
                if self.stream.finished:
                    return

    async def consume(self, runner) -> None:
        loop = asyncio.get_running_loop()
        if self.progress:
            await self.scan()
        interval = 30 if self.progress else 12
        timer = loop.call_later(interval, self.inbox.put_nowait, None)
        try:
            while not self.stream.finished:
                item = await self.inbox.get()
                if self.stream.finished:
                    return
                if item is runner:
                    await runner
                    raise ConnectionError("监听连接已断开。")
                if item is None:
                    if self.progress:
                        # 自动重连或同一会话的其他连接接管推送时，也可能没有新的回调。
                        await self.scan()
                    else:
                        await self.client(functions.updates.GetStateRequest())
                    timer = loop.call_later(interval, self.inbox.put_nowait, None)
                elif self.progress:
                    messages = self.pending.pop(item)
                    head = messages[max(messages)]
                    peer = self.peer or head.input_chat or item
                    await self.catch_up(peer, item, head, messages)
                else:
                    self.stream.message(self.args.account, item.chat_id, item, "live")
        finally:
            timer.cancel()

    async def run(self) -> None:
        async def on_raw(update) -> None:
            print(f"RAW {type(update).__name__}", file=sys.stderr, flush=True)

        if self.args.chat is not None:
            entity = await resolve_chat(self.client, self.args.chat)
            self.peer = await self.client.get_input_entity(entity)
            await policy.check_chat(self.client, self.peer)
            self.target_id = await self.client.get_peer_id(self.peer)

        # 在第一次扫描前接收推送，避免在补读和实时监听之间漏掉消息。
        with ExitStack() as stack:
            self.client.add_event_handler(self.on_message, events.NewMessage())
            stack.callback(self.client.remove_event_handler, self.on_message)
            if os.environ.get("TGC_DEBUG_LISTEN"):
                self.client.add_event_handler(on_raw, events.Raw())
                stack.callback(self.client.remove_event_handler, on_raw)
            if self.args.resume:
                me = await self.client.get_me()
                if me is None:
                    raise TgError("无法确定监听账号的实际身份，请重新登录。", code=2)
                self.progress = stack.enter_context(
                    open_progress(self.args, me.id, self.target_id, self.stream.since)
                )
            if not self.stream.machine:
                scope = {"all": "全部会话", "private": "私聊", "groups": "群组"}
                name = self.args.chat or scope[self.args.scope]
                start = f"（订阅起点 {self.progress.since.isoformat()}）" if self.progress else ""
                print(f"[{self.args.account}] 正在监听{name}{start}…", flush=True)
            runner = asyncio.create_task(self.client.run_until_disconnected())
            runner.add_done_callback(self.inbox.put_nowait)
            try:
                await self.consume(runner)
            finally:
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)


async def _listen_account(args, stream) -> int:
    while not stream.finished:
        try:
            # 每个并发任务分别进入账号上下文，重连后重新核对身份和权限。
            async with run_with_client(args) as client:
                await _Listener(args, client, stream).run()
            return 0
        except BrokenPipeError:
            raise
        except Exception as exc:
            error = agent_output.classify(exc)
            disconnected = isinstance(
                exc, (OSError, asyncio.TimeoutError, errors.ServerError, errors.TimedOutError)
            )
            if disconnected and error["retryable"]:
                error["event"] = "disconnected"
                if args.resume:
                    delay = error.get("retry_after") or 5
                    error["retry_after"] = delay
                    error["message"] += f" {delay} 秒后重连补读。"
                    stream.error(args.account, **error)
                    await asyncio.sleep(delay)
                    continue
            stream.error(args.account, **error)
            if isinstance(exc, TgError):
                return exc.code
            if disconnected or isinstance(exc, (errors.UnauthorizedError, errors.AuthKeyError)):
                return 2
            return 1
    return 0


async def cmd_listen(args) -> int:
    stream = _Stream(args)
    try:
        if args.timeout < 0:
            raise TgError("--timeout 不能为负数。")
        if args.subscription is not None:
            args.subscription = args.subscription.strip()
            if not args.subscription:
                raise TgError("订阅名不能为空。")
            args.resume = True
        labels = dict.fromkeys(config.normalize_account(s) for s in args.account.split(","))
    except TgError as exc:
        stream.error(args.account, **agent_output.classify(exc))
        return exc.code

    tasks = set()
    for label in labels:
        options = copy(args)
        options.account = label
        tasks.add(asyncio.create_task(_listen_account(options, stream)))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + args.timeout if args.timeout else None
    pending = tasks
    result = 0
    try:
        while pending and not stream.finished:
            remaining = max(0, deadline - loop.time()) if deadline is not None else None
            done, pending = await asyncio.wait(
                pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
            )
            if not done and not stream.finished:
                if stream.machine:
                    stream.line(
                        dict(event="timeout", accounts=list(labels), count=stream.count),
                        "ok" if stream.count else "empty",
                    )
                else:
                    print("监听超时。", file=sys.stderr)
                return 3
            for task in done:
                result = max(result, task.result())
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return result


def setup(subparsers, common=None) -> None:
    parents = [common] if common else []
    sp = subparsers.add_parser(
        "listen",
        parents=parents,
        help='实时监听新消息，例如 tg listen "Music Bot" --media --once --timeout 300',
    )
    scope = sp.add_mutually_exclusive_group()
    scope.add_argument("chat", nargs="?", help="只监听指定会话，默认全部会话")
    scope.add_argument(
        "--private", dest="scope", action="store_const", const="private", help="只监听私聊"
    )
    scope.add_argument(
        "--groups", dest="scope", action="store_const", const="groups", help="只监听普通群和超级群"
    )
    sp.add_argument("--mentions", action="store_true", help="只看 Telegram 标记为提及我的消息")
    sp.add_argument("--media", action="store_true", help="只看带媒体的消息")
    sp.add_argument("--once", action="store_true", help="任一账号收到首条匹配消息后退出")
    sp.add_argument(
        "--resume",
        action="store_true",
        help="保存进度，首次从启动所在秒（含）开始，重启和断线后按会话补读",
    )
    sp.add_argument("--subscription", metavar="NAME", help="使用具名进度，自动启用 --resume")
    sp.add_argument(
        "--timeout", type=int, default=0, help="总等待秒数，0 表示持续监听，超时退出码为 3"
    )
    sp.set_defaults(func=cmd_listen, scope="all")
