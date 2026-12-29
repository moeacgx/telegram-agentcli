"""实时监听新消息，可按身份和订阅保存进度并补读。"""

import asyncio
import json
import os
import sys
from contextlib import ExitStack, suppress
from copy import copy
from datetime import datetime, timezone

from telethon import errors, events, functions, types

from . import agent_output, config, policy
from .client import run_with_client
from .listen_progress import HistoryGap, ProgressError, open_progress
from .output import TgError, fmt_message_row
from .resolve import resolve_chat

_PAGE_SIZE = 100
_START_WAIT = 60


class _OutputError(Exception):
    """本地输出失败，不能按 Telegram 断线重试。"""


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
        self.output_error = None
        self.starting = set()
        self.stopping = set()
        self.ready = asyncio.Event()

    def startup_done(self, account) -> None:
        self.starting.discard(account)
        if not self.starting:
            self.ready.set()

    async def stop_accounts(self, tasks) -> None:
        # 先标记停止，再取消和回收任务，避免连接恰好完成时又开始监听或重试。
        self.stopping.update(tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for account in tasks.values():
            self.startup_done(account)

    @property
    def finished(self) -> bool:
        return self.output_error is not None or (self.args.once and self.count > 0)

    def write(self, text: str, *, file=None) -> None:
        if self.output_error is not None:
            raise _OutputError from self.output_error
        try:
            print(text, file=file, flush=True)
        except (OSError, ValueError) as exc:
            # 各账号共用输出流，关闭管道、磁盘已满或编码失败时立即停止消费。
            self.output_error = exc
            raise _OutputError from exc

    def line(self, data: dict, status: str = "ok") -> None:
        if self.versioned:
            # 逐条复用公共正文清洗。错误已按公开分类生成，保留会话、游标和重试信息。
            data = agent_output.envelope(data)
            data["status"] = status
            if status == "error":
                data["error"] = data.pop("data")
        elif status == "error":
            data = {"event": data.get("event", "error"), "error": data}
        self.write(json.dumps(data, ensure_ascii=False))

    def terminal_error(self, account, **error) -> None:
        # 仅在账号确定退出时提示起点缺口，任务回收后再解除等待。
        if account in self.starting:
            since = self.since.isoformat()
            error.setdefault("event", "start_gap")
            error.update(start_gap=True, since=since)
            error["message"] = f"未能确认订阅起点 {since}，可能有补读缺口。{error['message']}"
        self.error(account, **error)

    def error(self, account, code, message, *, retryable=False, **details) -> None:
        if self.machine:
            details.setdefault("event", "error")
            if account is not None:
                details["account"] = account
            self.line(dict(code=code, retryable=retryable, message=message, **details), "error")
        else:
            prefix = f"[{account}] " if account else ""
            self.write(prefix + message, file=sys.stderr)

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
            self.write(f"[{account}] 会话 {chat_id} 仍有积压，继续分页补读。", file=sys.stderr)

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
            self.write(prefix + fmt_message_row(msg, full=True))
        self.count += 1
        return True


class _Listener:
    def __init__(self, args, stream):
        self.args = args
        self.stream = stream
        self.client = None
        self.peer = None
        self.target_id = None
        self.progress = None
        self.inbox = None
        self.queued = set()
        self.pending = {}
        self.reading = {}

    def enqueue(self, chat_id) -> None:
        # 入队标记只合并唤醒通知。未确认的推送单独保留，缺口之后仍能再次入队。
        if chat_id not in self.queued:
            self.queued.add(chat_id)
            self.inbox.put_nowait(chat_id)

    async def on_message(self, event) -> None:
        # 同一账号的回调可能并发，过滤后只入队，交给唯一的消费端合并和确认。
        if event.message is None or event.chat_id is None or self.stream.finished:
            return
        if not self.allowed(event.chat_id, event.is_private, event.is_group):
            return
        if not self.args.resume:
            self.inbox.put_nowait(event.message)
            return
        last = self.progress.positions.get(event.chat_id, 0)
        if event.message.id <= last or (not last and event.message.date < self.progress.since):
            return
        self.pending.setdefault(event.chat_id, {})[event.message.id] = event.message
        self.enqueue(event.chat_id)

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

    async def catch_up(self, peer, chat_id, head) -> None:
        live = self.pending.setdefault(chat_id, {})
        if live and head is not None:
            # 最新推送已撤回时，后续扫描仍要尝试用新补齐的历史确认这条推送。
            latest = live[max(live)]
            if latest.id > head.id:
                head = latest
        last = self.progress.positions.get(chat_id, 0)
        self.reading = dict(chat_id=chat_id, after_id=last, until_id=getattr(head, "id", None))
        scanned = 0
        error = None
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
                    self.reading["after_id"] = last
                if self.stream.finished:
                    return
                if scanned == _PAGE_SIZE and last < head.id:
                    self.stream.backlog(self.args.account, chat_id, last, head.id)
                if scanned % _PAGE_SIZE == 0:
                    # 连续推送可能整批命中内存，页间让其他账号和取消请求得到处理。
                    await asyncio.sleep(0)
        except HistoryGap:
            error = {
                "code": "history_gap",
                "message": f"会话 {chat_id} 补读不完整，保留已确认进度，下次扫描重试。",
                "retryable": True,
            }
        except (
            errors.ChannelPrivateError,
            errors.ChatAdminRequiredError,
            errors.ForbiddenError,
        ) as exc:
            if self.target_id is not None:
                raise
            # 单个会话权限变化不应中断其他会话，错误码仍沿用统一的权限分类。
            error = agent_output.classify(exc)
        self.progress.commit(chat_id, last)
        if error:
            self.reading["after_id"] = last
            self.stream.error(self.args.account, event="history_gap", **error, **self.reading)
        self.reading.clear()
        # 缺口或权限错误时只丢弃确认过的部分，等待后续推送或定时扫描补齐。
        for message_id in list(live):
            if message_id <= last:
                del live[message_id]
        if not live:
            del self.pending[chat_id]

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

    async def consume(self) -> None:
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
                if item is None:
                    if self.progress:
                        # 自动重连或同一会话的其他连接接管推送时，也可能没有新的回调。
                        await self.scan()
                    else:
                        await self.client(functions.updates.GetStateRequest())
                    timer = loop.call_later(interval, self.inbox.put_nowait, None)
                elif self.progress:
                    self.queued.remove(item)
                    messages = self.pending.get(item)
                    if not messages:
                        continue
                    head = messages[max(messages)]
                    peer = self.peer or head.input_chat or item
                    await self.catch_up(peer, item, head)
                else:
                    self.stream.message(self.args.account, item.chat_id, item, "live")
        finally:
            timer.cancel()

    async def listen(self) -> None:
        async def on_raw(update) -> None:
            print(f"RAW {type(update).__name__}", file=sys.stderr, flush=True)

        if self.args.chat is not None:
            entity = await resolve_chat(self.client, self.args.chat)
            self.peer = await self.client.get_input_entity(entity)
            self.target_id = await self.client.get_peer_id(self.peer)

        # 在第一次扫描前接收推送，避免在补读和实时监听之间漏掉消息。
        with ExitStack() as stack:
            if self.args.resume:
                me = await self.client.get_me()
                if self.args.account in self.stream.stopping:
                    return
                if me is None:
                    raise TgError("监听账号授权已失效。", code=2, kind="session_expired")
                progress = stack.enter_context(
                    open_progress(self.args, me.id, self.target_id, self.stream.since)
                )
                # 重连时仅复用同一实际身份、同一订阅且仍有权限的未确认推送。
                if self.progress and self.progress.path != progress.path:
                    self.pending.clear()
                self.progress = progress
                for chat_id in list(self.pending):
                    if self.target_id is None and not policy.chat_allowed(chat_id):
                        del self.pending[chat_id]
                    elif self.pending[chat_id]:
                        self.enqueue(chat_id)
                self.stream.startup_done(self.args.account)
            self.client.add_event_handler(self.on_message, events.NewMessage())
            stack.callback(self.client.remove_event_handler, self.on_message)
            if os.environ.get("TGC_DEBUG_LISTEN"):
                self.client.add_event_handler(on_raw, events.Raw())
                stack.callback(self.client.remove_event_handler, on_raw)
            if self.args.resume and self.args.once:
                await self.stream.ready.wait()
            if self.stream.finished:
                return
            if not self.stream.machine:
                scope = {"all": "全部会话", "private": "私聊", "groups": "群组"}
                name = self.args.chat or scope[self.args.scope]
                start = f"（订阅起点 {self.progress.since.isoformat()}）" if self.progress else ""
                self.stream.write(f"[{self.args.account}] 正在监听{name}{start}…")
            # 与 Telethon 的 run_until_disconnected 一样，主动请求接收更新。
            await self.client(functions.updates.GetStateRequest())
            await self.consume()

    async def run(self, client) -> None:
        self.client = client
        self.inbox = asyncio.Queue()
        self.queued.clear()
        # 直接观察连接终止信号。即使请求滞留在 SDK 发送队列里，也能取消消费任务。
        disconnected = client.disconnected
        consumer = asyncio.create_task(self.listen())
        try:
            await asyncio.wait((consumer, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if consumer.done() and not consumer.cancelled():
                return consumer.result()
            # 外部取消会直接打断上面的 wait。这里的子任务取消来自 SDK 中止 RPC，
            # 授权失效时，更新循环会先写入原因，再取消请求并完成断线通知。
            update_error = getattr(client, "_updates_error", None)
            if update_error is not None:
                raise update_error
            if disconnected.done() and not disconnected.cancelled():
                disconnected.result()
            raise ConnectionError("监听连接已断开。")
        finally:
            consumer.cancel()
            disconnected.cancel()
            await asyncio.gather(consumer, disconnected, return_exceptions=True)


async def _listen_account(args, stream) -> int:
    listener = _Listener(args, stream)
    while not stream.finished:
        try:
            # 每个并发任务分别进入账号上下文，重连后重新核对身份和权限。
            async with run_with_client(args, startup_timeout=40) as client:
                # Python 3.10 的 wait_for 在连接完成与取消同时发生时可能仍返回客户端。
                if args.account in stream.stopping:
                    return 0
                await listener.run(client)
            return 0
        except _OutputError:
            raise
        except Exception as exc:
            if args.account in stream.stopping:
                return 0
            error = agent_output.classify(exc)
            error.update(listener.reading)
            listener.reading.clear()
            if isinstance(exc, ProgressError):
                error["message"] = str(exc)
            disconnected = error["code"] in {"network_error", "timeout", "server_error"}
            if disconnected:
                error["event"] = "disconnected"
                error["retry_after"] = 5
            elif error["code"] == "rate_limited" and "retry_after" in error:
                error["event"] = "rate_limited"
            # 等待限流解除时保留起点等待状态，启动和总时限仍由多账号协调器控制。
            if args.resume and error["retryable"] and "retry_after" in error:
                delay = max(1, error["retry_after"])
                if disconnected:
                    error["message"] += f" {delay} 秒后重连补读。"
                stream.error(args.account, **error)
                await asyncio.sleep(delay)
                continue
            stream.terminal_error(args.account, **error)
            if disconnected or error["code"] == "session_expired":
                return 2
            if isinstance(exc, TgError):
                return exc.code
            return 1
    return 0


async def _run(args) -> int:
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
        # 账号参数可能还未通过标签校验，不能直接回显。
        stream.error(None, **agent_output.classify(exc))
        return exc.code

    tasks = {}
    if args.resume:
        stream.starting.update(labels)
    for label in labels:
        options = copy(args)
        options.account = label
        tasks[asyncio.create_task(_listen_account(options, stream))] = label
    loop = asyncio.get_running_loop()
    deadline = loop.time() + args.timeout if args.timeout else None
    start_deadline = deadline
    if deadline is None and args.once and len(stream.starting) > 1:
        # 仅无总超时的多账号单次订阅设置独立上限，重连不重置计时。
        start_deadline = loop.time() + _START_WAIT
    pending = set(tasks)
    result = 0
    try:
        while pending and not stream.finished:
            until = start_deadline if stream.starting else deadline
            remaining = max(0, until - loop.time()) if until is not None else None
            done, pending = await asyncio.wait(
                pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
            )
            if not done and not stream.finished:
                seconds = args.timeout or _START_WAIT
                for account in sorted(stream.starting):
                    stream.terminal_error(
                        account,
                        code="timeout",
                        message=f"等待初始化已达 {seconds} 秒，正在停止该账号监听。",
                        retryable=True,
                        timeout=seconds,
                    )
                if deadline is None:
                    # 等待期间可能所有起点都已落盘，健康账号继续等待首条消息。
                    expired = {
                        task: account
                        for task, account in tasks.items()
                        if account in stream.starting
                    }
                    if expired:
                        await stream.stop_accounts(expired)
                        pending.difference_update(expired)
                        result = max(result, 3)
                    continue
                if stream.machine:
                    stream.line(
                        dict(event="timeout", accounts=list(labels), count=stream.count),
                        "ok" if stream.count else "empty",
                    )
                else:
                    stream.write("监听超时。", file=sys.stderr)
                return 3
            for task in done:
                if task.cancelled():
                    # 连接上下文在交出客户端之前也可能被 SDK 中止，隔离到当前账号。
                    error = agent_output.classify(ConnectionError())
                    stream.terminal_error(tasks[task], **error, event="disconnected")
                    result = max(result, 2)
                else:
                    result = max(result, task.result())
                stream.startup_done(tasks[task])
    finally:
        await stream.stop_accounts(tasks)
    # 其他账号可能先结束，写入失败的任务仍在清理连接。
    if stream.output_error is not None:
        raise _OutputError from stream.output_error
    return result


async def cmd_listen(args) -> int:
    try:
        return await _run(args)
    except _OutputError as exc:
        if isinstance(exc.__cause__, BrokenPipeError):
            raise exc.__cause__ from None
        # 标准输出本身已不可用，只尝试在标准错误上说明本地故障。
        with suppress(OSError, ValueError):
            print("tg: 监听输出失败，请检查本地输出流。", file=sys.stderr, flush=True)
        return 1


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
