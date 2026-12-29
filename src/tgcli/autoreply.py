"""按外部 Agent 提交的纯文本回复一条消息，所有开关由本机管理员控制。"""

from telethon import errors, types, utils

from .autoreply_state import (
    CHAT_MODES,
    DEFAULT_LIMITS,
    Submission,
    configure,
    rate_limited,
    rejected,
    unknown,
)
from .client import run_with_client
from .output import TgError, json_pp
from .resolve import resolve_chat


async def _target(client, chat):
    from .policy import check_chat

    # 只解析一次，权限检查、查询原消息和实际发送都使用同一个 InputPeer。
    reference = await resolve_chat(client, chat, exact=True)
    peer = await client.get_input_entity(reference)
    await check_chat(client, peer)
    me = await client.get_me()
    if not me:
        raise TgError("无法确认当前登录身份。")
    chat_id = me.id if isinstance(peer, types.InputPeerSelf) else utils.get_peer_id(peer)
    if isinstance(reference, int) and reference != chat_id:
        raise TgError("解析后的会话与指定 ID 不符。")
    return me, peer, chat_id


def _matches(message, chat_id, message_id):
    # 非频道按 ID 读取使用账号全局消息编号，传了 peer 仍需核对会话。
    return (
        message is not None
        and not isinstance(message, types.MessageEmpty)
        and message.id == message_id
        and message.chat_id == chat_id
    )


def _parent_id(message, chat_id):
    header = getattr(message, "reply_to", None)
    if getattr(header, "reply_to_scheduled", False):
        return None
    peer = getattr(header, "reply_to_peer_id", None)
    if peer is not None and utils.get_peer_id(peer) != chat_id:
        return None
    return getattr(header, "reply_to_msg_id", None)


def _mentions_me(message, me):
    # Telegram 也会把回复标为 mentioned。有回复头时必须验证显式提及或父消息。
    if message.mentioned and not message.reply_to:
        return True
    names = {me.username} if me.username else set()
    names.update(item.username for item in me.usernames or [] if item.active)
    mentions = {f"@{name}".casefold() for name in names}
    for entity, value in message.get_entities_text():
        if isinstance(entity, types.MessageEntityMentionName) and entity.user_id == me.id:
            return True
        if isinstance(entity, types.MessageEntityMention) and value.casefold() in mentions:
            return True
    return False


async def _addressed_to_me(client, peer, chat_id, message, me):
    if _mentions_me(message, me):
        return True
    parent_id = _parent_id(message, chat_id)
    if not parent_id or not 0 < parent_id < message.id:
        return False
    parent = await client.get_messages(peer, ids=parent_id)
    # 论坛普通发言也会引用建话题的服务消息，不能据此认定在回复话题创建者。
    return (
        _matches(parent, chat_id, parent_id)
        and not isinstance(parent.action, types.MessageActionTopicCreate)
        and parent.sender_id == me.id
    )


async def _check_messages(client, peer, chat_id, message_id, me):
    message = await client.get_messages(peer, ids=message_id)
    if not _matches(message, chat_id, message_id):
        return rejected("source_mismatch", "原消息不存在或不属于目标会话。")
    if message.out or message.sender_id == me.id:
        return rejected("own_message", "不能自动回复自己发出的消息。")
    if message.action or message.post or not message.sender_id or message.sender_id < 0:
        return rejected("unsupported_source", "只处理其他个人账号发来的普通消息。")
    private = isinstance(peer, types.InputPeerUser)
    if private and message.sender_id != chat_id:
        return rejected("sender_mismatch", "私聊原消息的作者与目标用户不符。")
    sender = await message.get_sender()
    if (
        not isinstance(sender, types.User)
        or sender.id != message.sender_id
        or sender.bot
        or sender.deleted
    ):
        return rejected("invalid_sender", "无法确认原作者是有效的个人账号。")
    if not private:
        if not message.is_group:
            return rejected("unsupported_chat", "只支持私聊和群组。")
        if not await _addressed_to_me(client, peer, chat_id, message, me):
            return rejected("not_addressed", "群消息未提及当前身份，也未回复其消息。")

    # 以频道身份代发时作者是频道，按本人过滤会漏掉这些带 out 标记的人工回复。
    async for item in client.iter_messages(peer, min_id=message_id):
        if item.chat_id != chat_id:
            return rejected("history_mismatch", "无法核对目标会话的最新发言。")
        if item.id <= message_id:
            break
        if item.out or item.sender_id == me.id:
            if _parent_id(item, chat_id) == message_id:
                return rejected("already_replied", "当前身份已经回复过这条消息。")
            return rejected("human_takeover", "原消息之后当前身份已有新发言。")
    return None


async def _send(client, peer, chat_id, message_id, text, submission):
    from .agent_output import classify

    slow_mode = False
    try:
        sent = await client.send_message(
            peer, text, reply_to=message_id, parse_mode=None, link_preview=False
        )
    except (errors.RPCError, errors.AuthKeyNotFound) as exc:
        error = classify(exc, write=True)
        code = error["code"]
        # 仅明确拒绝可以释放占位。未分类的非 4xx 响应也不能证明消息未送达。
        if code == "write_unknown" or (
            code == "telegram_error" and not 400 <= (exc.code or 0) < 500
        ):
            return unknown()
        if code == "rate_limited":
            slow_mode = isinstance(exc, errors.SlowModeWaitError)
            result = rate_limited(error.get("retry_after"))
        else:
            result = rejected("telegram_rejected", error["message"], code=code)
    except Exception:
        # 断线等情况可能已经送达，保留发送前的凭据，不回显异常中的正文。
        return unknown()
    else:
        if (
            not getattr(sent, "id", None)
            or getattr(sent, "chat_id", None) != chat_id
            or _parent_id(sent, chat_id) != message_id
        ):
            return unknown()
        result = {"ok": True, "status": "sent", "message_id": sent.id}
    try:
        return submission.finish(result, slow_mode=slow_mode)
    except (TgError, OSError):
        # 回写失败时磁盘上仍是发送前的占位，重试必须与该状态保持一致。
        return unknown()


async def reply(
    client, chat: str, message_id: int, text: str, request_id: str, dry_run: bool = False
) -> dict:
    """每次调用重新核对实际身份、会话、原消息和最新发言，干跑只读。"""
    if not isinstance(chat, str) or not chat.strip():
        return rejected("invalid_chat", "请指定会话。")
    if (
        isinstance(message_id, bool)
        or not isinstance(message_id, int)
        or not 0 < message_id <= 2**31 - 1
    ):
        return rejected("invalid_message_id", "原消息 ID 必须是有效的正整数。")
    if not isinstance(text, str) or not text.strip():
        return rejected("invalid_text", "回复文本不能为空。")
    if not isinstance(request_id, str) or not 1 <= len(request_id.strip()) <= 256:
        return rejected("invalid_request_id", "request_id 必须为 1 到 256 个字符。")
    if not isinstance(dry_run, bool):
        return rejected("invalid_dry_run", "dry_run 必须是布尔值。")

    request_id = request_id.strip()
    me, peer, chat_id = await _target(client, chat)
    if chat_id == me.id:
        return rejected("unsupported_chat", "不能为收藏夹启用自动回复。")
    submission = Submission(me.id, chat_id, message_id, text, request_id)
    version, result = submission.inspect()
    if result is None:
        result = await _check_messages(client, peer, chat_id, message_id, me)
    if result is None:
        result = submission.reserve(version, dry_run)
    if result is None:
        result = await _send(client, peer, chat_id, message_id, text, submission)
    return {
        "user_id": me.id,
        "chat_id": chat_id,
        "source_message_id": message_id,
        "request_id": request_id,
        "dry_run": dry_run,
        **result,
    }


def _show(args, result):
    structured = getattr(args, "json_v1", False)
    if structured or args.json or result["ok"]:
        print(json_pp({"account": args.account, **result}))
    if not structured and not result["ok"]:
        raise TgError(f"{result['reason']}：{result['detail']}")


async def cmd_reply(args):
    async with run_with_client(
        args,
        request_retries=0,
        flood_sleep_threshold=0,
        raise_last_call_error=True,
        auto_reconnect=False,
    ) as client:
        result = await reply(
            client, args.chat, args.message_id, args.text, args.request_id, args.dry_run
        )
    _show(args, result)


async def cmd_config(args):
    limits = {
        key: value
        for key, value in vars(args).items()
        if key in DEFAULT_LIMITS and value is not None
    }
    if limits and args.action != "enable":
        raise TgError("请用 enable 设置回复限制。", code=2)
    if args.action in ("pause-all", "resume-all") and args.chat is not None:
        raise TgError("全部暂停或恢复适用于本机全部身份，请省略会话。", code=2)
    if args.chat is None:
        if args.action in CHAT_MODES:
            raise TgError("请指定会话。", code=2)
        _show(args, configure(args.action))
        return
    if args.action == "enable":
        limits = DEFAULT_LIMITS | limits
        if not 1 <= limits["min_interval"] <= 3600 or limits["max_per_hour"] < 1:
            raise TgError("最短间隔为 1 到 3600 秒，每小时次数须为正整数。", code=2)
        if not 1 <= limits["max_length"] <= 4096:
            raise TgError("回复长度上限为 1 到 4096 个 UTF-16 单元。", code=2)

    async with run_with_client(args) as client:
        me, peer, chat_id = await _target(client, args.chat)
        if args.action == "enable":
            if chat_id == me.id:
                raise TgError("不能为收藏夹启用自动回复。")
            if isinstance(peer, types.InputPeerChannel):
                group = await client.get_entity(peer)
                if not group.megagroup:
                    raise TgError("只支持私聊和群组，不能为广播频道启用自动回复。")
        result = configure(args.action, me.id, chat_id, **limits)
    _show(args, result)


def setup(sub, common):
    parser = sub.add_parser("auto-reply", parents=[common], help="按本机规则提交一条自动回复")
    parser.add_argument("chat", help="目标会话")
    parser.add_argument("message_id", type=int, help="原消息 ID")
    parser.add_argument("text", help="外部 Agent 提供的纯文本")
    parser.add_argument("--request-id", required=True, help="当前身份下的唯一请求编号")
    parser.add_argument("--dry-run", action="store_true", help="只核对，不发送、不写入")
    parser.set_defaults(func=cmd_reply)

    admin = sub.add_parser("auto-reply-config", parents=[common], help="本机管理员控制自动回复")
    admin.set_defaults(func=cmd_config)
    admin.add_argument(
        "action",
        choices=(*CHAT_MODES, "status", "pause-all", "resume-all"),
        help="按会话启用、关闭、暂停、人工接管、恢复、查询，或暂停和恢复本机全部身份",
    )
    admin.add_argument("chat", nargs="?", help="指定会话，status 省略时只查看总开关")
    for key, help_text in (
        ("min_interval", "最短间隔（秒）"),
        ("max_per_hour", "每小时最多回复次数"),
        ("max_length", "回复长度上限（UTF-16 单元）"),
    ):
        admin.add_argument(
            "--" + key.replace("_", "-"),
            type=int,
            help=f"enable {help_text}，默认 {DEFAULT_LIMITS[key]}",
        )
