"""分批读取跨会话提及和回复，游标记录每个会话尚未读到的位置。"""

from collections import defaultdict, deque
from datetime import datetime, timezone

from telethon import errors, functions, types, utils

from .output import TgError

_DIALOGS = 100
_BATCHES = 8
_MESSAGES = 50
_PARENT_CHATS = 3
_UNAVAILABLE = (errors.ChannelPrivateError, errors.ChatAdminRequiredError, errors.PeerIdInvalidError)


def _window(dialogs, full):
    if not full:
        return dialogs, 0
    # 同一秒内的会话放在同一批。下一批从首个未处理的时间重新定位，跳过置顶。
    for index in range(len(dialogs) - 1, 0, -1):
        prev, current = dialogs[index - 1], dialogs[index]
        if current.pinned or not current.date:
            continue
        if prev.pinned or (prev.date and prev.date > current.date):
            return dialogs[:index], int(current.date.timestamp())
    raise TgError("会话列表缺少可区分的时间边界，无法安全翻页。")


def _position(values):
    if not values:
        return 0, 0, {}
    # 单个时间戳表示开始下一批；续读当前批时另有下一批时间和各会话的排他上界。
    if len(values) == 1 and 0 < values[0] < 2**31 - 1:
        return values[0], 0, {}
    if 4 <= len(values) <= 2 + 2 * _DIALOGS and len(values) % 2 == 0:
        start, following = values[:2]
        pending = dict(zip(values[2::2], values[3::2], strict=True))
        if (
            0 <= start < 2**31 - 1
            and 0 <= following < (start or 2**31 - 1)
            and all(0 <= offset < 2**31 for offset in pending.values())
        ):
            return start, following, pending
    raise TgError("跨会话查询的游标无效。")


async def _dialogs(client, page, cursor, groups, unread):
    from . import policy

    start, following, positions = _position(cursor.position)
    # StringSession 不保留会话实体。续查时重新取得输入实体，不把 access_hash 写入游标。
    dialogs = await client.get_dialogs(
        limit=_DIALOGS * 2 if positions else _DIALOGS + 1,
        offset_date=datetime.fromtimestamp(start + 1, timezone.utc) if start else None,
        ignore_pinned=bool(start),
    )
    full = len(dialogs) > _DIALOGS
    if start:
        dialogs = [d for d in dialogs if d.date and d.date.timestamp() <= start]
    if positions:
        by_id = {d.id: d for d in dialogs}
        # 新消息可能把旧批次中的会话移到了列表最前面。
        if start and positions.keys() - by_id.keys():
            recent = await client.get_dialogs(limit=_DIALOGS)
            by_id.update((d.id, d) for d in recent)
        if positions.keys() - by_id.keys():
            raise TgError("翻页期间会话列表已变化，无法定位待查会话，请重新查询。")
        dialogs = [by_id[chat_id] for chat_id in positions]
    else:
        if start and not any(d.date.timestamp() == start for d in dialogs):
            raise TgError("翻页期间会话时间边界已变化，请重新查询。")
        dialogs, following = _window(dialogs, full)
        if (
            following
            and page.since
            and datetime.fromtimestamp(following, timezone.utc) < page.since
        ):
            following = 0

    pending = deque()
    for dialog in dialogs:
        if not policy.chat_allowed(dialog.id) or (groups and not dialog.is_group):
            continue
        if unread and dialog.unread_mentions_count == 0:
            continue
        if page.since and dialog.date and dialog.date < page.since:
            continue
        if positions:
            offset = positions[dialog.id]
        elif dialog.message and (unread or not page.until or dialog.date < page.until):
            # 保存首页上界，避免下一次调用时将刚到的新消息插进已经开始的查询。
            offset = dialog.message.id + 1 if dialog.message.id < 2**31 - 1 else 0
        else:
            offset = 0
        pending.append((dialog, offset))
    return start, following, pending


async def _batch(client, page, dialog, offset, command, unread):
    entity = dialog.input_entity
    more = False
    if unread:
        result = await client(
            functions.messages.GetUnreadMentionsRequest(
                peer=entity,
                offset_id=offset,
                add_offset=0,
                limit=_MESSAGES + 1,
                max_id=0,
                min_id=0,
            )
        )
        batch = sorted(result.messages, key=lambda msg: msg.id, reverse=True)
        # 原始接口可能返回不足一页的切片，不能仅靠本页条数判断已读完。
        more = getattr(result, "count", 0) > len(batch)
    else:
        batch = await client.get_messages(
            entity,
            limit=_MESSAGES + 1,
            offset_id=offset,
            offset_date=None if offset else page.offset_date,
            filter=types.InputMessagesFilterMyMentions() if command == "mentions" else None,
        )
    if not batch:
        return [], 0
    if offset and batch[0].id >= offset:
        raise TgError("消息读取位置没有前进，无法安全翻页。")
    more = more or len(batch) > _MESSAGES
    rows = []
    for msg in batch[:_MESSAGES]:
        if isinstance(msg, types.MessageEmpty):
            continue
        if page.since and msg.date < page.since:
            return rows, 0
        if msg.chat_id == dialog.id and not msg.out and page.contains(msg):
            rows.append(msg)
    offset = batch[min(len(batch), _MESSAGES) - 1].id
    return rows, offset if more and offset > 1 else 0


async def _replies(client, dialog, batch, me_id, offset):
    from . import policy

    # 消息 ID 只在对应会话内有意义，跨会话引用必须连同目标会话一起核对。
    targets = defaultdict(set)
    references = {}
    for index, msg in enumerate(batch):
        header = msg.reply_to
        parent_id = getattr(header, "reply_to_msg_id", None)
        if not parent_id or msg.sender_id == me_id or isinstance(msg, types.MessageService):
            continue
        if header.reply_to_scheduled:
            continue
        peer = header.reply_to_peer_id
        target = utils.get_peer_id(peer) if peer else dialog.id
        if target != dialog.id and not policy.chat_allowed(target):
            continue
        if target not in targets and len(targets) >= _PARENT_CHATS:
            # 补查到达上限，下一批从这条尚未核实的消息继续。
            offset = batch[index - 1].id
            break
        targets[target].add(parent_id)
        references[msg.id] = (target, parent_id)

    parents = {}
    for target, ids in targets.items():
        try:
            entity = dialog.input_entity
            if target != dialog.id:
                entity = await client.get_input_entity(target)
                if await client.get_peer_id(entity) != target:
                    continue
                await policy.check_chat(client, entity)
            originals = await client.get_messages(entity, ids=sorted(ids))
        except (ValueError, *_UNAVAILABLE):
            continue
        for original in originals:
            if original and original.chat_id == target:
                parents[target, original.id] = original

    matches = []
    unknown = []
    for msg in batch:
        if msg.id not in references:
            continue
        parent = parents.get(references[msg.id])
        # 话题里的普通发言也会引用创建话题的服务消息。
        if parent and isinstance(parent.action, types.MessageActionTopicCreate):
            continue
        if not parent or parent.sender_id is None:
            unknown.append(msg.id)
        elif parent.sender_id == me_id:
            matches.append(msg)
    return matches, unknown, offset


async def inbox(client, page, command, *, groups, unread=False) -> dict:
    me_id = None
    if command == "replies":
        me = await client.get_me()
        if not me:
            raise TgError("无法确认当前账号的用户 ID。")
        me_id = me.id
    cursor = page.cursor(command, groups, unread, me_id)
    start, following, pending = await _dialogs(client, page, cursor, groups, unread)
    rows = []
    unavailable = []
    unverified = 0
    # 同一会话每次只取一批，然后排到队尾。即使没有命中，扫描和补查也有硬上限。
    for _ in range(_BATCHES):
        remaining = page.limit - len(rows)
        if not pending or not remaining:
            break
        dialog, offset = pending.popleft()
        try:
            matches, resume = await _batch(client, page, dialog, offset, command, unread)
        except _UNAVAILABLE:
            unavailable.append(dialog.id)
            continue
        unknown = []
        if me_id is not None:
            matches, unknown, resume = await _replies(client, dialog, matches, me_id, resume)
        if len(matches) > remaining:
            # 多取的命中尚未交付，不得把游标推进到原始批次末尾。
            matches = matches[:remaining]
            resume = matches[-1].id
        if resume:
            pending.append((dialog, resume))
        unverified += sum(msg_id >= resume for msg_id in unknown)
        for msg in matches:
            row = page.row(msg)
            if me_id is not None:
                row["reply_to_sender_id"] = me_id
                peer = msg.reply_to.reply_to_peer_id
                row["reply_to_chat_id"] = utils.get_peer_id(peer) if peer else dialog.id
            rows.append(row)

    next_cursor = None
    if pending:
        positions = [value for dialog, offset in pending for value in (dialog.id, offset)]
        next_cursor = cursor.encode(start, following, *positions)
    elif following:
        next_cursor = cursor.encode(following)
    rows.sort(key=lambda row: (row["date"], row["chat_id"], row["message_id"]), reverse=True)
    return page.result(
        rows,
        next_cursor,
        scan_limited=bool(next_cursor and len(rows) < page.limit),
        unverified_replies=unverified,
        unavailable_chat_ids=unavailable,
    )
