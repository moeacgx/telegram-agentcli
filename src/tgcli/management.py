"""设置频道或群组的公开用户名、切换私密和转让所有权。"""

import getpass
import re
import sys
from contextlib import suppress

from telethon import errors, functions, types, utils
from telethon import password as pwd_mod

from .client import run_with_client
from .output import RetryableInputError, TgError, json_pp

_USERNAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,30}[A-Za-z0-9]")


async def _resolve_chat(client, chat: str):
    spec = chat.strip()
    if re.fullmatch(r"-?[0-9]+", spec):
        # StringSession 不保存实体，按带标记的会话 ID 取得 access_hash。
        async for dialog in client.iter_dialogs():
            if dialog.id == int(spec):
                entity = dialog.entity
                break
        else:
            raise TgError(f"找不到该会话，请用 tg --account {client.tg_account} chats 核对 ID。")
    elif re.fullmatch(r"@[A-Za-z0-9_]+", spec):
        entity = await client.get_entity(spec)
    else:
        raise TgError("请使用准确的会话 ID 或 @用户名。")
    if not isinstance(entity, (types.Chat, types.Channel)):
        raise TgError("请选择群组或频道。")
    return entity


def _chat_info(entity) -> dict:
    kind = "group"
    if isinstance(entity, types.Channel):
        kind = "channel" if entity.broadcast else "supergroup"
    return {"chat_id": utils.get_peer_id(entity), "title": entity.title, "chat_type": kind}


def _require_change_info(entity):
    if entity.creator or (entity.admin_rights and entity.admin_rights.change_info):
        return
    raise TgError("当前账号没有修改会话信息的权限。")


async def _upgrade_basic_chat(client, entity):
    result = await client(functions.messages.MigrateChatRequest(chat_id=entity.id))
    for channel in result.chats:
        if isinstance(channel, types.Channel) and channel.megagroup:
            return channel
    # 部分响应仅在旧群的迁移字段中携带新群引用。
    for chat in result.chats:
        if isinstance(chat, types.Chat) and chat.id == entity.id and chat.migrated_to:
            return await client.get_entity(chat.migrated_to)
    raise TgError(
        f"群组已升级，请用 tg --account {client.tg_account} chats 核对新 ID 后再设置用户名。"
    )


def _editable_username(channel):
    for item in channel.usernames or []:
        if item.editable:
            return item.username
    return channel.username


async def set_username(client, chat: str, username: str) -> dict:
    name = username.strip().removeprefix("@")
    if not _USERNAME_RE.fullmatch(name):
        raise TgError("用户名应为 5–32 位英文字母、数字或下划线，以字母开头且末尾不能是下划线。")
    entity = await _resolve_chat(client, chat)
    _require_change_info(entity)
    upgraded = isinstance(entity, types.Chat)
    previous = utils.get_peer_id(entity) if upgraded else None
    if upgraded:
        # 普通群还没有 InputChannel，先解析已占用的用户名，避免白白升级。
        try:
            await client(functions.contacts.ResolveUsernameRequest(username=name))
        except errors.UsernameNotOccupiedError:
            pass
        else:
            raise TgError(f"公开用户名 @{name} 已被占用。")
        entity = await _upgrade_basic_chat(client, entity)
    chat_id = utils.get_peer_id(entity)
    try:
        with suppress(errors.UsernameNotModifiedError):
            await client(functions.channels.UpdateUsernameRequest(entity, name))
        fresh = await client.get_entity(entity)
        actual = _editable_username(fresh)
        if not actual or actual.lower() != name.lower():
            raise TgError("Telegram 尚未确认新的用户名。")
    except Exception as exc:
        if not upgraded:
            raise
        raise TgError(
            f"群组已升级，新 ID 为 {chat_id}。公开用户名设置结果待核实（{type(exc).__name__}）。",
            f"核对后用 tg --account {client.tg_account} set-username {chat_id} {name} 重试。",
        ) from exc
    return {
        **_chat_info(fresh),
        "action": "set-username",
        "ok": True,
        "username": actual,
        "link": f"https://t.me/{actual}",
        "upgraded": upgraded,
        "previous_chat_id": previous,
        "new_chat_id": chat_id if upgraded else None,
    }


async def set_private(client, chat: str) -> dict:
    entity = await _resolve_chat(client, chat)
    result = {**_chat_info(entity), "action": "set-private", "ok": True, "changed": False}
    if isinstance(entity, types.Chat):
        return result
    chat_id = result["chat_id"]
    main = _editable_username(entity)
    others = any(item.active and not item.editable for item in entity.usernames or [])
    if not main and not others:
        return result
    _require_change_info(entity)
    error = None
    try:
        if main:
            await client(functions.channels.UpdateUsernameRequest(entity, ""))
        if others:
            await client(functions.channels.DeactivateAllUsernamesRequest(entity))
        fresh = await client.get_entity(entity)
    except Exception as exc:
        error = exc
        # 任一步失败都回读原实体，核对实际状态，避免误报或漏报。
        try:
            fresh = await client.get_entity(entity)
        except Exception as read_exc:
            raise TgError(
                f"会话 {chat_id} 设为私密时失败（{type(exc).__name__}），"
                f"回读状态也失败（{type(read_exc).__name__}），当前状态未知。",
                f"请用 tg --account {client.tg_account} chats 核对状态，"
                f"再用 tg --account {client.tg_account} set-private {chat_id} 重试。",
            ) from exc
    remaining = _public_usernames(fresh)
    if not remaining:
        # 回读确认已私密（包括部分步骤报错但实际已完成）按成功处理。
        return {**result, "changed": True}
    names = "、".join(f"@{name}" for name in remaining)
    if error is not None:
        raise TgError(
            f"会话 {chat_id} 设为私密时部分失败（{type(error).__name__}）："
            f"剩余公开名 {names}，当前仍未完全私密。",
            f"请用 tg --account {client.tg_account} set-private {chat_id} 按数字 ID 重试。",
        ) from error
    raise TgError(
        f"会话 {chat_id} 仍有公开用户名 {names}，当前未私密，请检查 Telegram 设置。",
        f"可用 tg --account {client.tg_account} set-private {chat_id} 按数字 ID 重试。",
    )


def _public_usernames(entity) -> list[str]:
    """列出实体当前仍处于公开状态的用户名（主名与收藏用户名）。"""
    names: list[str] = []
    for item in entity.usernames or []:
        if item.active and item.username and item.username not in names:
            names.append(item.username)
    username = getattr(entity, "username", None)
    if username and username not in names:
        names.insert(0, username)
    return names


async def _recipient(client, entity, spec):
    if re.fullmatch(r"@[A-Za-z0-9_]+", spec):
        user = await client.get_entity(spec)
    elif re.fullmatch(r"[0-9]+", spec):
        uid = int(spec)
        try:
            user = await client.get_entity(types.PeerUser(uid))
        except ValueError:
            async for member in client.iter_participants(entity):
                if member.id == uid:
                    user = member
                    break
            else:
                raise TgError("找不到该成员，请用接收人的准确 @用户名重试。") from None
    else:
        raise TgError("请使用接收人的数字 ID 或准确的 @用户名。")
    if not isinstance(user, types.User) or user.bot or user.deleted or user.is_self:
        raise TgError("请选择另一位有效的个人账号。")
    try:
        permissions = await client.get_permissions(entity, user)
    except errors.UserNotParticipantError:
        raise TgError("接收人需要先加入该群组或频道。") from None
    if permissions.is_banned or permissions.has_left:
        raise TgError("请选择在群组或频道内的有效成员。")
    return user, permissions


async def prepare_transfer(client, chat: str, user: str) -> tuple[dict, object, object]:
    entity = await _resolve_chat(client, chat)
    if not entity.creator:
        raise TgError("只有当前所有者可以转让群组或频道。")
    recipient, permissions = await _recipient(client, entity, user.strip())
    info = {
        **_chat_info(entity),
        "action": "transfer-owner",
        "dry_run": True,
        "user_id": recipient.id,
        "name": utils.get_display_name(recipient) or str(recipient.id),
        "username": recipient.username,
        "target_role": "admin" if permissions.is_admin else "member",
    }
    return info, entity, recipient


async def transfer(client, chat_entity, user_entity, secret: str) -> dict:
    if not secret:
        raise TgError("请提供 Telegram 两步验证密码。")
    pwd_info = await client(functions.account.GetPasswordRequest())
    if not pwd_info.has_password:
        raise TgError("请先在 Telegram 设置中启用两步验证。")
    check = pwd_mod.compute_check(pwd_info, secret)
    try:
        await client(functions.messages.EditChatCreatorRequest(chat_entity, user_entity, check))
    except errors.PasswordHashInvalidError:
        raise RetryableInputError("两步验证密码错误，请重新输入。") from None
    except (errors.PasswordTooFreshError, errors.SessionTooFreshError) as exc:
        raise TgError(f"Telegram 要求等待 {exc.seconds} 秒后再转让。") from None
    return {
        **_chat_info(chat_entity),
        "action": "transfer-owner",
        "ok": True,
        "transferred": True,
        "user_id": user_entity.id,
        "name": utils.get_display_name(user_entity),
    }


async def cmd_set_username(args) -> None:
    async with run_with_client(args) as client:
        res = await set_username(client, args.chat, args.username)
    if args.json:
        print(json_pp(res))
        return
    if res.get("upgraded"):
        print(f"Basic group upgraded to supergroup: {res['title']}")
        print(f"  old chat ID: {res['previous_chat_id']}")
        print(f"  new chat ID: {res['chat_id']}")
    print(f"Username set: @{res['username']}")
    if not res.get("upgraded"):
        print(f"Chat ID: {res['chat_id']}")
    print(f"Link: {res['link']}")


async def cmd_set_private(args) -> None:
    async with run_with_client(args) as client:
        res = await set_private(client, args.chat)
    if args.json:
        print(json_pp(res))
        return
    if res.get("changed"):
        print(f"Usernames cleared for {res['title']} ({res['chat_id']}); the chat is now private")
    else:
        print(f"{res['title']} ({res['chat_id']}) is already private")


def _print_transfer_preview(preview: dict) -> None:
    target = f"{preview['name']} (id {preview['user_id']}"
    if preview.get("username"):
        target += f", @{preview['username']}"
    target += ")"
    print("Ownership transfer preview (dry run; nothing was changed)")
    print(f"  Chat:   {preview['title']} ({preview['chat_id']}, {preview['chat_type']})")
    print(f"  Target: {target}")
    print(f"  Role:   {preview['target_role']}")
    print("Re-run with --confirm to transfer ownership (Telegram 2FA password required).")


async def cmd_transfer_owner(args) -> None:
    if args.twofa_stdin and not args.confirm:
        raise TgError("--2fa-stdin 需要同时使用 --confirm。")
    if args.web:
        from .web import launch

        print(json_pp(await launch(args.account, args.chat, args.user)))
        return
    async with run_with_client(args) as client:
        preview, chat_entity, user_entity = await prepare_transfer(client, args.chat, args.user)
        if not args.confirm:
            if args.json:
                print(json_pp(preview))
            else:
                _print_transfer_preview(preview)
            return
        if not args.json:
            print(
                f"将 {preview['title']}（{preview['chat_id']}）转交给 "
                f"{preview['name']}（{preview['user_id']}）",
                file=sys.stderr,
            )
        if args.twofa_stdin:
            secret = sys.stdin.readline().rstrip("\r\n")
        else:
            secret = getpass.getpass("Telegram 两步验证密码：")
        result = await transfer(client, chat_entity, user_entity, secret)
    if args.json:
        print(json_pp(result))
        return
    print(
        f"Ownership transferred: {result['title']} ({result['chat_id']}) "
        f"now belongs to {result['name']} (id {result['user_id']})"
    )


def setup(subparsers, common=None) -> None:
    parents = [common] if common else []

    sp = subparsers.add_parser(
        "set-username",
        parents=parents,
        help="Set a public username; basic groups are upgraded to supergroups automatically",
    )
    sp.add_argument("chat")
    sp.add_argument("username")
    sp.set_defaults(func=cmd_set_username)

    sp = subparsers.add_parser(
        "set-private",
        parents=parents,
        help="Clear the main username and deactivate collectible usernames",
    )
    sp.add_argument("chat")
    sp.set_defaults(func=cmd_set_private)

    sp = subparsers.add_parser(
        "transfer-owner",
        parents=parents,
        help="Preview or transfer chat ownership (--confirm, or --web for the browser flow)",
    )
    sp.add_argument("chat")
    sp.add_argument("user")
    method = sp.add_mutually_exclusive_group()
    method.add_argument("--dry-run", action="store_true", help="仅预览转让对象（默认）")
    method.add_argument("--confirm", action="store_true", help="输入两步验证密码并执行转让")
    method.add_argument("--web", action="store_true", help="生成管理员转让确认链接")
    sp.add_argument(
        "--2fa-stdin", dest="twofa_stdin", action="store_true", help="从标准输入读取两步验证密码"
    )
    sp.set_defaults(func=cmd_transfer_owner)
