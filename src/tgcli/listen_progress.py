"""监听进度与单个会话的有界补读。"""

import hashlib
import json
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from telethon import types

from . import config
from .output import TgError


class HistoryGap(Exception):
    """历史记录未能覆盖已知的最新消息。"""


class ProgressError(TgError):
    """仅包含可公开的本地进度错误，不携带路径和底层异常原文。"""

    def __init__(self, message):
        super().__init__(message, kind="local_error")


@dataclass
class Progress:
    path: Path
    since: datetime
    positions: dict[int, int]

    @classmethod
    def load(cls, path: Path, since: datetime) -> "Progress":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["version"] != 1 or type(data["since"]) is not int:
                raise ValueError
            since = datetime.fromtimestamp(data["since"], timezone.utc)
            positions = {}
            for key, value in data["positions"].items():
                chat_id = int(key)
                if not chat_id or str(chat_id) != key or type(value) is not int or value <= 0:
                    raise ValueError
                positions[chat_id] = value
            return cls(path, since, positions)
        except FileNotFoundError:
            # 即使首次没有会话，也要记住起点，以便补读离线期间出现的新会话。
            progress = cls(path, since, {})
            progress.save(progress.positions)
            return progress
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
            raise ProgressError("无法读取监听进度，请检查本地进度文件。") from exc

    def save(self, positions: dict[int, int]) -> None:
        data = {"version": 1, "since": int(self.since.timestamp()), "positions": positions}
        try:
            config.write_atomic(self.path, json.dumps(data) + "\n")
        except OSError as exc:
            raise ProgressError("无法保存监听进度，请检查本地存储。") from exc
        self.positions = positions

    def commit(self, chat_id: int, message_id: int) -> None:
        if message_id > self.positions.get(chat_id, 0):
            self.save(self.positions | {chat_id: message_id})

    async def messages(self, client, peer, chat_id: int, head, live: dict):
        """按 ID 升序合并历史和推送，以上次确认的位置为开区间下界。"""
        if head is None or isinstance(head, types.MessageEmpty) or head.chat_id != chat_id:
            raise HistoryGap
        cursor = self.positions.get(chat_id)
        if cursor is None:
            if head.date < self.since:
                return
            # 首次出现的会话从订阅起始秒（含）开始。offset_date 是排他的。
            earlier = await client.get_messages(peer, limit=1, offset_date=self.since)
            if earlier and (earlier[0].chat_id != chat_id or earlier[0].date >= self.since):
                raise HistoryGap
            cursor = earlier[0].id if earlier else 0
        if head.id <= cursor:
            return

        # 推送可能乱序或在补读前被撤回。分页等待期间新到的推送也要在越过其 ID 前合并。
        def buffered_messages():
            ids = (mid for mid in live if cursor < mid < head.id)
            return [live.get(head.id, head)] + [live[mid] for mid in sorted(ids, reverse=True)]

        buffered = buffered_messages()
        seen = len(live)
        if head.id - cursor == len(buffered):
            for message in reversed(buffered):
                yield message
            return

        # Telethon 自动分页。上界固定，持续到来的推送留给下一次补读。
        async for message in client.iter_messages(
            peer, min_id=cursor, max_id=head.id + 1, reverse=True, limit=None
        ):
            if message.id <= cursor:
                continue
            if message.id > head.id or message.chat_id != chat_id:
                raise HistoryGap
            while cursor < message.id:
                if len(live) != seen:
                    buffered = buffered_messages()
                    seen = len(live)
                current = buffered.pop() if buffered[-1].id <= message.id else message
                cursor = current.id
                yield current
            if cursor == head.id:
                return
        # 私聊和普通群的 ID 并不连续，不能用 ID 差判断漏读的条数。
        if len(live) != seen:
            buffered = buffered_messages()
        for message in reversed(buffered):
            if message.id != cursor + 1:
                raise HistoryGap
            yield message
            cursor = message.id


@contextmanager
def open_progress(args, user_id: int, target_id: int | None, since: datetime):
    # 订阅由实际会话和过滤条件决定。别名、账号标签、输出格式和超时不参与。
    subscription = [
        args.subscription or "default",
        target_id,
        args.scope,
        args.media,
        args.mentions,
    ]
    key = hashlib.sha256(json.dumps(subscription).encode()).hexdigest()
    path = config.STATE_DIR / "listen" / str(user_id) / f"{key}.json"
    with ExitStack() as stack:
        try:
            stack.enter_context(config._file_lock(path.with_suffix(".lock"), "监听订阅已被占用。"))
        except TgError as exc:
            raise ProgressError("该身份的同一监听订阅已在运行。") from exc
        except OSError as exc:
            raise ProgressError("无法打开监听进度锁，请检查本地存储。") from exc
        yield Progress.load(path, since)
