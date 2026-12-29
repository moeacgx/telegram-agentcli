"""Telegram 聊天文件夹的分享链接和加入操作。"""

import re
from urllib.parse import parse_qs, urlsplit

from telethon import errors, functions, types, utils

from . import policy
from .client import run_with_client
from .dialogs import _filter_title, _find_filter, _get_filters
from .management import _public_usernames
from .output import TgError, json_pp, mark_write


def _slug(link: str) -> str:
    value = link.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return value
    if "://" not in value:
        value = "https://" + value
    url = urlsplit(value)
    if url.scheme in {"http", "https"} and url.netloc.lower() in {"t.me", "telegram.me"}:
        match = re.fullmatch(r"/addlist/([A-Za-z0-9_-]+)/?", url.path)
        if match:
            return match[1]
    if url.scheme == "tg" and url.netloc == "addlist" and url.path in {"", "/"}:
        values = parse_qs(url.query).get("slug", [])
        if len(values) == 1 and re.fullmatch(r"[A-Za-z0-9_-]+", values[0]):
            return values[0]
    raise TgError("请提供 https://t.me/addlist/… 文件夹链接或链接末尾的标识。")


def _folder_info(folder):
    return {"folder_id": folder.id, "folder": _filter_title(folder)}


def _link_info(invite):
    return {
        "title": invite.title,
        "url": invite.url,
        "slug": _slug(invite.url),
        "chat_count": len(invite.peers),
        "chat_ids": [utils.get_peer_id(peer) for peer in invite.peers],
    }


def _select(rows, chats):
    """只在当前文件夹或邀请内匹配，防止额外加入或分享其他会话。"""
    if chats is None:
        return list(rows)
    if not chats:
        raise TgError("请指定至少一个会话。")
    selected = []
    for chat in chats:
        spec = str(chat).strip().casefold()
        if not spec:
            raise TgError("会话名称不能为空。")
        if re.fullmatch(r"-?\d+", spec):
            matches = [int(spec)] if int(spec) in rows else []
        elif spec.startswith("@"):
            matches = [key for key, row in rows.items() if spec in row["usernames"]]
        else:
            matches = [key for key, row in rows.items() if row["title"].casefold() == spec]
        if not matches:
            raise TgError(f"当前文件夹或链接中找不到会话 {chat}，请核对会话 ID。")
        if len(matches) > 1:
            raise TgError(f"会话 {chat} 重名，请用数字 ID 选择：{matches}")
        if matches[0] not in selected:
            selected.append(matches[0])
    return selected


def _chat_info(chat_id, entity):
    names = _public_usernames(entity) if isinstance(entity, types.Channel) else []
    return {
        "id": chat_id,
        "title": getattr(entity, "title", None) or str(chat_id),
        "usernames": ["@" + name.lower() for name in names],
        "type": "channel" if getattr(entity, "broadcast", False) else "group",
    }


def _active_chat(entity):
    if not isinstance(entity, (types.Channel, types.Chat)) or entity.left:
        return False
    return not isinstance(entity, types.Chat) or not (entity.deactivated or entity.migrated_to)


def _can_share(entity, row):
    if not _active_chat(entity):
        return False
    if entity.creator or (entity.admin_rights and entity.admin_rights.invite_users):
        return True
    return isinstance(entity, types.Channel) and bool(row["usernames"]) and not entity.join_request


async def matching_dialogs(client, ids):
    wanted = set(ids)
    found = {}
    if wanted:
        async for dialog in client.iter_dialogs():
            if dialog.id in wanted:
                found[dialog.id] = dialog
                if len(found) == len(wanted):
                    break
    return found


async def _share_peers(client, folder, chats):
    # 置顶会话和普通会话分开存放。私聊和机器人不能通过文件夹分享。
    peers = {
        utils.get_peer_id(peer): peer
        for peer in [*folder.pinned_peers, *folder.include_peers]
        if isinstance(peer, (types.InputPeerChat, types.InputPeerChannel))
    }
    if not peers:
        raise TgError("文件夹里没有可分享的群组或频道。")
    dialogs = await matching_dialogs(client, peers)
    entities = {key: dialog.entity for key, dialog in dialogs.items()}
    rows = {key: _chat_info(key, entities.get(key)) for key in peers}
    selected = _select(rows, chats)
    skipped = [key for key in selected if not _can_share(entities.get(key), rows[key])]
    if (chats is not None or len(skipped) == len(selected)) and any(
        _active_chat(entities.get(key)) for key in skipped
    ):
        raise TgError("当前账号缺少分享所选会话的邀请权限。", kind="permission_denied")
    if skipped and chats is not None:
        raise TgError(f"指定的会话无法分享，请检查邀请权限和成员状态：{skipped}")
    allowed = [peers[key] for key in selected if key not in skipped]
    if not allowed:
        raise TgError("没有可分享的会话，请检查群组或频道的邀请权限。")
    policy.pin_target("chats", *sorted(utils.get_peer_id(peer) for peer in allowed))
    return allowed, skipped


async def share(client, folder: str | int, title: str = "", chats=None):
    target = await _find_filter(client, folder)
    policy.pin_target("folder", target.id)
    if isinstance(target, types.DialogFilter):
        categories = (
            "contacts",
            "non_contacts",
            "groups",
            "broadcasts",
            "bots",
            "exclude_muted",
            "exclude_read",
            "exclude_archived",
        )
        if target.exclude_peers or any(getattr(target, name) for name in categories):
            raise TgError("文件夹含自动分类或排除规则，请先用指定会话创建独立文件夹再分享。")
    peers, skipped = await _share_peers(client, target, chats)
    mark_write()
    result = await client(
        functions.chatlists.ExportChatlistInviteRequest(
            types.InputChatlistDialogFilter(target.id), title, peers
        )
    )
    return {**_folder_info(result.filter), **_link_info(result.invite), "skipped_ids": skipped}


async def _invites(client, target):
    if not isinstance(target, types.DialogFilterChatlist):
        return []
    result = await client(
        functions.chatlists.GetExportedInvitesRequest(types.InputChatlistDialogFilter(target.id))
    )
    return result.invites


async def links(client, folder: str | int):
    target = await _find_filter(client, folder)
    invites = await _invites(client, target)
    return {**_folder_info(target), "links": [_link_info(item) for item in invites]}


async def _owned_link(client, folder, link):
    slug = _slug(link)
    target = await _find_filter(client, folder)
    policy.pin_target("folder", target.id)
    invites = await _invites(client, target)
    if not any(_slug(invite.url) == slug for invite in invites):
        raise TgError("该账号在指定文件夹中没有这个分享链接，请用 folder-links 核对。")
    return target, slug


async def edit(client, folder: str | int, link: str, title=None, chats=None):
    if title is None and chats is None:
        raise TgError("请提供新的链接标题或完整的会话列表。")
    target, slug = await _owned_link(client, folder, link)
    peers = None
    if chats is not None:
        peers, _ = await _share_peers(client, target, chats)
    mark_write()
    invite = await client(
        functions.chatlists.EditExportedInviteRequest(
            types.InputChatlistDialogFilter(target.id), slug, title=title, peers=peers
        )
    )
    return {**_folder_info(target), **_link_info(invite)}


async def revoke(client, folder: str | int, link: str):
    target, slug = await _owned_link(client, folder, link)
    mark_write()
    deleted = await client(
        functions.chatlists.DeleteExportedInviteRequest(
            types.InputChatlistDialogFilter(target.id), slug
        )
    )
    if not deleted:
        raise TgError("Telegram 尚未确认撤销，请用 folder-links 核对。", kind="write_unknown")
    return {**_folder_info(target), "revoked": True}


async def _check_invite(client, slug):
    try:
        invite = await client(functions.chatlists.CheckChatlistInviteRequest(slug))
    except (errors.InviteHashInvalidError, errors.InviteHashExpiredError):
        raise TgError("文件夹分享链接无效或已失效。") from None
    entities = {utils.get_peer_id(chat): chat for chat in invite.chats}
    existing = isinstance(invite, types.chatlists.ChatlistInviteAlready)
    if existing:
        folder_id = invite.filter_id
        folders = await _get_filters(client)
        title = next((_filter_title(f) for f in folders if f.id == folder_id), str(folder_id))
        missing, already = invite.missing_peers, invite.already_peers
    else:
        folder_id = None
        title = _filter_title(invite)
        missing, already = invite.peers, []
    rows = {}
    added_ids = {utils.get_peer_id(peer) for peer in already}
    for peer in [*missing, *already]:
        key = utils.get_peer_id(peer)
        rows[key] = _chat_info(key, entities.get(key))
        rows[key]["already_added"] = key in added_ids
    info = {"folder_id": folder_id, "folder": title, "already_added": existing}
    return info, rows, entities


async def preview(client, link: str):
    info, rows, _ = await _check_invite(client, _slug(link))
    return {**info, "chats": list(rows.values())}


async def join(client, link: str, chats=None):
    slug = _slug(link)
    info, rows, entities = await _check_invite(client, slug)
    selected = _select(rows, chats)
    policy.pin_target("chats", *sorted(selected))
    pending = [key for key in selected if not rows[key]["already_added"]]
    # 选择不变时，管理员中途退出的群也不能在重试中被自动重新加入。
    policy.pin_target("pending", *sorted(pending))
    if not pending and not info["already_added"]:
        raise TgError("该链接没有可添加的会话。")
    if pending:
        # 新会话还不在当前账号的会话列表里，直接用预览返回的实体构造输入。
        try:
            peers = [utils.get_input_peer(entities[key]) for key in pending]
        except (KeyError, TypeError):
            raise TgError("无法获取所选会话的加入信息，请重新预览链接。") from None
        mark_write()
        updates = await client(functions.chatlists.JoinChatlistInviteRequest(slug, peers))
        for update in getattr(updates, "updates", []):
            if isinstance(update, types.UpdateDialogFilter) and isinstance(
                update.filter, types.DialogFilterChatlist
            ):
                info.update(_folder_info(update.filter))
                break
    return {
        "folder": info["folder"],
        "folder_id": info["folder_id"],
        "added_ids": pending,
        "already_ids": [key for key in selected if rows[key]["already_added"]],
    }


def _print_result(result):
    print(f"文件夹　{result['folder']}")
    if "links" in result and not result["links"]:
        print("当前账号尚未创建分享链接。")
    invites = [result] if "url" in result else result.get("links", [])
    for item in invites:
        print(f"{item['title'] or '未命名链接'}　{item['url']}")
        print("分享的会话 ID　" + ", ".join(map(str, item["chat_ids"])))
    if result.get("skipped_ids"):
        print("无法分享，已跳过　" + ", ".join(map(str, result["skipped_ids"])))
    if result.get("revoked"):
        print("分享链接已撤销。")
    for row in result.get("chats", []):
        state = "已添加" if row["already_added"] else "可添加"
        kind = "频道" if row["type"] == "channel" else "群组"
        print(f"[{row['id']}] {row['title']}　{kind}　{state}")
    if "added_ids" in result:
        added = len(result["added_ids"])
        existing = len(result["already_ids"])
        print(f"本次添加 {added} 个，此前已添加 {existing} 个。")


async def cmd_folder_link(args):
    keys = ("folder", "link", "title", "chats")
    params = {key: getattr(args, key) for key in keys if hasattr(args, key)}
    async with run_with_client(args) as client:
        result = await args.operation(client, **params)
    if args.json:
        print(json_pp({"account": args.account, **result}))
    else:
        _print_result(result)


def setup(subparsers, common):
    commands = [
        ("folder-share", share, "生成文件夹分享链接"),
        ("folder-links", links, "列出自己创建的文件夹分享链接"),
        ("folder-link-edit", edit, "修改链接标题或替换分享范围"),
        ("folder-link-revoke", revoke, "撤销指定的文件夹分享链接"),
        ("folder-preview", preview, "预览文件夹链接中的会话"),
        ("folder-join", join, "加入共享文件夹或补加会话"),
    ]
    for name, operation, description in commands:
        parser = subparsers.add_parser(name, parents=[common], help=description)
        if operation in (share, links, edit, revoke):
            parser.add_argument("folder", help="文件夹 ID 或唯一完整名称")
        if operation in (edit, revoke, preview, join):
            parser.add_argument("link", help="t.me/addlist/… 链接或链接标识")
        if operation in (share, edit):
            parser.add_argument(
                "--title", default="" if operation is share else None, help="链接标题"
            )
        if operation in (share, edit, join):
            parser.add_argument(
                "--chat",
                dest="chats",
                action="append",
                help="会话 ID、@用户名或完整名称，可重复",
            )
        parser.set_defaults(func=cmd_folder_link, operation=operation)
