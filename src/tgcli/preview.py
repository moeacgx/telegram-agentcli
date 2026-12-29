"""写操作预览共用的登录身份和目标会话信息。"""

from telethon import types, utils

from .output import TgError


def user_info(user) -> dict:
    return {
        "user_id": user.id,
        "name": utils.get_display_name(user) or str(user.id),
        "username": user.username,
    }


def chat_info(entity) -> dict:
    if isinstance(entity, types.User):
        kind = "user"
        title = utils.get_display_name(entity) or str(entity.id)
    elif isinstance(entity, types.Channel):
        kind = "channel" if entity.broadcast else "supergroup"
        title = entity.title
    elif isinstance(entity, types.Chat):
        kind = "group"
        title = entity.title
    else:
        raise TgError("无法读取目标会话，请核对会话 ID 和访问权限。")
    return {"chat_id": utils.get_peer_id(entity), "title": title, "chat_type": kind}


async def preview_info(client, entity, action: str) -> dict:
    me = await client.get_me()
    if me is None:
        raise TgError("无法确认当前账号的 Telegram 身份，请重新登录。", kind="session_expired")
    # 发送入口传入已固定的 InputPeer，管理入口已经取得完整实体。
    if isinstance(entity, types.InputPeerSelf):
        entity = me
    elif not isinstance(entity, (types.User, types.Chat, types.Channel)):
        entity = await client.get_entity(entity)
    return {
        "dry_run": True,
        "action": action,
        "account": client.tg_account,
        "actor": user_info(me),
        **chat_info(entity),
        "chat_username": getattr(entity, "username", None),
    }


def format_user(user: dict) -> str:
    handle = f" @{user['username']}" if user["username"] else ""
    return f"{user['name']!r}{handle}（ID {user['user_id']}）"


def print_preview(info: dict) -> None:
    handle = f" @{info['chat_username']}" if info["chat_username"] else ""
    print(f"仅预览　{info['action']}（未执行）")
    print(f"账号　{info['account']} · {format_user(info['actor'])}")
    print(f"会话　{info['title']!r}{handle}（ID {info['chat_id']}，{info['chat_type']}）")
    print(f"影响　{info['impact']}")
