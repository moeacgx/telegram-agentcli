"""Chat management: archive, mute, chat info, invite links, history, user status."""

import os
import re
import time
from datetime import datetime

from telethon import functions, types

from .client import run_with_client
from .output import TgError, fmt_date, json_pp, mark_write
from .resolve import resolve_chat

# "forever" mute: the official clients pin mute_until to a far-future timestamp
_MUTE_FOREVER = 2**31 - 1


async def _input_peer(client, chat, *, exact=True):
    return await client.get_input_entity(await resolve_chat(client, chat, exact=exact))


async def cmd_archive(args) -> None:
    await _set_folder(args, 1, "Archived")


async def cmd_unarchive(args) -> None:
    await _set_folder(args, 0, "Unarchived")


async def _set_folder(args, folder: int, done: str) -> None:
    async with run_with_client(args) as client:
        entity = await resolve_chat(client, args.chat, exact=True)
        mark_write()
        await client.edit_folder(entity, folder=folder)
        print(done)


async def cmd_mute(args) -> None:
    if args.hours:
        until = int(time.time()) + args.hours * 3600
        human = f"muted for {args.hours}h"
    else:
        until = _MUTE_FOREVER
        human = "muted permanently"
    await _update_notify(args, until, human)


async def cmd_unmute(args) -> None:
    await _update_notify(args, 0, "unmuted")


async def _update_notify(args, mute_until: int, done: str) -> None:
    async with run_with_client(args) as client:
        entity = await resolve_chat(client, args.chat, exact=True)
        mark_write()
        await client(
            functions.account.UpdateNotifySettingsRequest(
                peer=entity,
                settings=types.InputPeerNotifySettings(mute_until=mute_until),
            )
        )
        print(done)


async def cmd_chat_title(args) -> None:
    async with run_with_client(args) as client:
        peer = await _input_peer(client, args.chat)
        mark_write()
        if isinstance(peer, types.InputPeerChannel):
            await client(functions.channels.EditTitleRequest(channel=peer, title=args.title))
        elif isinstance(peer, types.InputPeerChat):
            await client(
                functions.messages.EditChatTitleRequest(chat_id=peer.chat_id, title=args.title)
            )
        else:
            raise TgError("chat titles can only be changed for groups and channels")
        print("Chat title updated")


async def cmd_chat_about(args) -> None:
    async with run_with_client(args) as client:
        entity = await resolve_chat(client, args.chat, exact=True)
        mark_write()
        await client(functions.messages.EditChatAboutRequest(peer=entity, about=args.text))
        print("Chat description updated")


async def cmd_chat_photo(args) -> None:
    path = os.path.expanduser(args.file)
    if not os.path.exists(path):
        raise TgError(f"file not found: {path}")
    async with run_with_client(args) as client:
        peer = await _input_peer(client, args.chat)
        uploaded = await client.upload_file(path)
        photo = types.InputChatUploadedPhoto(file=uploaded)
        mark_write()
        if isinstance(peer, types.InputPeerChannel):
            await client(functions.channels.EditPhotoRequest(channel=peer, photo=photo))
        elif isinstance(peer, types.InputPeerChat):
            await client(functions.messages.EditChatPhotoRequest(chat_id=peer.chat_id, photo=photo))
        else:
            raise TgError("chat photos can only be changed for groups and channels")
        print("Chat photo updated")


async def cmd_invite_link(args) -> None:
    async with run_with_client(args) as client:
        entity = await resolve_chat(client, args.chat, exact=True)
        mark_write()
        res = await client(functions.messages.ExportChatInviteRequest(peer=entity))
        link = getattr(res, "link", None)
        if not link:
            raise TgError("no invite link returned (check your admin rights)")
        print(link)


def _invite_hash(link: str) -> str | None:
    m = re.search(r"t\.me/(?:\+|joinchat/)([A-Za-z0-9_-]+)", link)
    return m.group(1) if m else None


def _invite_username(link: str) -> str | None:
    m = re.search(r"t\.me/([A-Za-z0-9_]{4,})", link)
    return m.group(1) if m else link.lstrip("@")


async def cmd_join(args) -> None:
    if re.search(r"(?i)(?:t\.me/|telegram\.me/|tg://)addlist[/?]", args.link):
        raise TgError("文件夹链接请用 tg folder-preview 预览或 tg folder-join 加入。")
    async with run_with_client(args) as client:
        h = _invite_hash(args.link)
        mark_write()
        if h:
            await client(functions.messages.ImportChatInviteRequest(hash=h))
            print("Joined private group")
            return
        name = _invite_username(args.link)
        await client(functions.channels.JoinChannelRequest(channel=name))
        print(f"Joined @{name}")


async def cmd_clear_history(args) -> None:
    async with run_with_client(args) as client:
        peer = await client.get_input_entity(await resolve_chat(client, args.chat, exact=True))
        mark_write()
        if isinstance(peer, types.InputPeerChannel):
            # supergroups/channels reject messages.DeleteHistoryRequest
            await client(
                functions.channels.DeleteHistoryRequest(
                    channel=peer, max_id=0, for_everyone=not args.self_only
                )
            )
        else:
            await client(
                functions.messages.DeleteHistoryRequest(
                    peer=peer,
                    max_id=0,
                    revoke=not args.self_only,
                )
            )
        scope = "for both sides" if not args.self_only else "locally only"
        print(f"History cleared ({scope})")


def _status_text(status) -> str:
    if isinstance(status, types.UserStatusOnline):
        if status.expires > datetime.now(status.expires.tzinfo):
            return "online"
        return f"last seen {fmt_date(status.expires)}"
    if isinstance(status, types.UserStatusOffline):
        return f"last seen {fmt_date(status.was_online)}"
    if isinstance(status, types.UserStatusRecently):
        return "last seen recently"
    if isinstance(status, types.UserStatusLastWeek):
        return "last seen within a week"
    if isinstance(status, types.UserStatusLastMonth):
        return "last seen within a month"
    if isinstance(status, types.UserStatusLongAgo):
        return "last seen a long time ago"
    return str(status)


async def cmd_status(args) -> None:
    async with run_with_client(args) as client:
        user = await client.get_entity(await resolve_chat(client, args.user))
        name = " ".join(x for x in (user.first_name, user.last_name) if x)
        print(f"{name} ({user.id}): {_status_text(user.status)}")


async def cmd_common_chats(args) -> None:
    async with run_with_client(args) as client:
        peer = await _input_peer(client, args.user, exact=False)
        if isinstance(peer, types.InputPeerSelf):
            raise TgError("cannot list common chats with yourself")
        if not isinstance(peer, types.InputPeerUser):
            raise TgError(f"'{args.user}' is not a user")
        user = types.InputUser(user_id=peer.user_id, access_hash=peer.access_hash)
        res = await client(
            functions.messages.GetCommonChatsRequest(user_id=user, max_id=0, limit=100)
        )
        chats = getattr(res, "chats", []) or []
        if args.json:
            print(json_pp([c.to_dict() for c in chats]))
            return
        if not chats:
            print("(no common chats)")
            return
        for c in chats:
            title = getattr(c, "title", None) or "?"
            uname = getattr(c, "username", None) or ""
            print(f"{c.id:>14}  {title}  {'@' + uname if uname else ''}")


# ---- dialog folders ----


def _filter_title(f) -> str:
    t = getattr(f, "title", None)
    return getattr(t, "text", None) or str(t or "?")


async def _get_filters(client) -> list:
    res = await client(functions.messages.GetDialogFiltersRequest())
    folders = getattr(res, "filters", None) or []
    allowed = (types.DialogFilter, types.DialogFilterChatlist)
    return [f for f in folders if isinstance(f, allowed)]


async def _find_filter(client, spec: str | int):
    filters = await _get_filters(client)
    # 自动化传入整数 ID，失效后禁止回退到同名文件夹。
    if isinstance(spec, int):
        for folder in filters:
            if folder.id == spec:
                return folder
        raise TgError(f"找不到文件夹 ID {spec}。")
    spec = spec.strip()
    if not spec:
        raise TgError("请指定文件夹 ID 或完整名称。")
    for folder in filters:
        if str(folder.id) == spec:
            return folder
    matches = [f for f in filters if _filter_title(f).casefold() == spec.casefold()]
    if len(matches) > 1:
        ids = ", ".join(str(f.id) for f in matches)
        raise TgError(f"存在同名文件夹，请用文件夹 ID 指定目标（{ids}）。")
    if matches:
        return matches[0]
    raise TgError(f"找不到文件夹 {spec!r}。", f"tg --account {client.tg_account} folders")


async def cmd_folders(args) -> None:
    async with run_with_client(args) as client:
        filters = await _get_filters(client)
        if args.json:
            print(json_pp([f.to_dict() for f in filters]))
            return
        if not filters:
            print("(no folders — create one with: tg folder-create <name> --chat <chat>)")
            return
        for f in filters:
            size = len(f.pinned_peers) + len(f.include_peers)
            print(f"[{f.id:>2}] {_filter_title(f)}  ({size} chats)")


async def save_filter(client, folder):
    request = functions.messages.UpdateDialogFilterRequest(id=folder.id, filter=folder)
    mark_write()
    if not await client(request):
        raise TgError("Telegram 未确认文件夹更新，请核对文件夹内容。", kind="write_unknown")


async def create_filter(client, title, peers):
    existing = await _get_filters(client)
    folder = types.DialogFilter(
        id=max((f.id for f in existing), default=1) + 1,
        title=types.TextWithEntities(text=title, entities=[]),
        pinned_peers=[],
        include_peers=peers,
        exclude_peers=[],
    )
    await save_filter(client, folder)
    return folder


async def cmd_folder_create(args) -> None:
    if not args.chat:
        raise TgError("pass at least one chat: --chat <chat>")
    async with run_with_client(args) as client:
        peers = [await _input_peer(client, c) for c in args.chat]
        folder = await create_filter(client, args.name, peers)
        print(f"Folder created: [{folder.id}] {args.name} ({len(peers)} chats)")


async def cmd_folder_assign(args) -> None:
    async with run_with_client(args) as client:
        filt = await _find_filter(client, args.folder)
        known = {await client.get_peer_id(p) for p in [*filt.pinned_peers, *filt.include_peers]}
        added = 0
        for c in args.chat:
            peer = await _input_peer(client, c)
            peer_id = await client.get_peer_id(peer)
            if peer_id not in known:
                known.add(peer_id)
                filt.include_peers.append(peer)
                added += 1
        await save_filter(client, filt)
        print(f"Added {added} chat(s) to folder [{filt.id}] {_filter_title(filt)}")


async def cmd_folder_rm(args) -> None:
    async with run_with_client(args) as client:
        filt = await _find_filter(client, args.folder)
        # 已失效的频道无法重新获取实体，直接匹配文件夹里的带标记 ID。
        wanted = set()
        for chat in args.chat:
            if re.fullmatch(r"-\d+", chat.strip()):
                wanted.add(int(chat))
            else:
                wanted.add(await client.get_peer_id(await _input_peer(client, chat)))
        kept = [p for p in filt.include_peers if await client.get_peer_id(p) not in wanted]
        pinned = [p for p in filt.pinned_peers if await client.get_peer_id(p) not in wanted]
        removed = len(filt.include_peers) + len(filt.pinned_peers) - len(kept) - len(pinned)
        if not removed:
            raise TgError("none of the given chats are in that folder")
        # 没有自动分类规则时，至少保留一个普通或置顶会话。
        if (
            not kept
            and not pinned
            and not any(
                getattr(filt, f, False)
                for f in ("contacts", "non_contacts", "groups", "broadcasts", "bots")
            )
        ):
            raise TgError("文件夹至少需要保留一个会话。")
        filt.include_peers = kept
        filt.pinned_peers = pinned
        await save_filter(client, filt)
        print(f"Removed {removed} chat(s) from folder [{filt.id}] {_filter_title(filt)}")


async def cmd_folder_del(args) -> None:
    async with run_with_client(args) as client:
        filt = await _find_filter(client, args.folder)
        if isinstance(filt, types.DialogFilterChatlist):
            raise TgError(
                "请在 Telegram 中管理共享文件夹的退出或删除。撤销链接用 folder-link-revoke。"
            )
        mark_write()
        await client(functions.messages.UpdateDialogFilterRequest(id=filt.id))
        print(f"Folder deleted: [{filt.id}] {_filter_title(filt)}")


async def cmd_folder_order(args) -> None:
    async with run_with_client(args) as client:
        ids = []
        for spec in args.folder:
            filt = await _find_filter(client, spec)
            if filt.id in ids:
                raise TgError(f"folder {spec!r} listed twice")
            ids.append(filt.id)
        all_ids = [f.id for f in await _get_filters(client)]
        missing = [i for i in all_ids if i not in ids]
        mark_write()
        await client(functions.messages.UpdateDialogFiltersOrderRequest(order=ids + missing))
        print("Folder order updated: " + " → ".join(str(i) for i in ids))


def setup(subparsers, common=None) -> None:
    parents = [common] if common else []
    sp = subparsers.add_parser("archive", parents=parents, help="Archive a chat")
    sp.add_argument("chat")
    sp.set_defaults(func=cmd_archive)

    sp = subparsers.add_parser("unarchive", parents=parents, help="Unarchive a chat")
    sp.add_argument("chat")
    sp.set_defaults(func=cmd_unarchive)

    sp = subparsers.add_parser(
        "mute", parents=parents, help="Mute notifications (permanent unless [hours] given)"
    )
    sp.add_argument("chat")
    sp.add_argument("hours", nargs="?", type=int, default=None)
    sp.set_defaults(func=cmd_mute)

    sp = subparsers.add_parser("unmute", parents=parents, help="Unmute notifications")
    sp.add_argument("chat")
    sp.set_defaults(func=cmd_unmute)

    sp = subparsers.add_parser("chat-title", parents=parents, help="Change group/channel title")
    sp.add_argument("chat")
    sp.add_argument("title")
    sp.set_defaults(func=cmd_chat_title)

    sp = subparsers.add_parser("chat-about", parents=parents, help="Change chat description")
    sp.add_argument("chat")
    sp.add_argument("text")
    sp.set_defaults(func=cmd_chat_about)

    sp = subparsers.add_parser("chat-photo", parents=parents, help="Change the chat photo")
    sp.add_argument("chat")
    sp.add_argument("file", help="path to an image")
    sp.set_defaults(func=cmd_chat_photo)

    sp = subparsers.add_parser("invite-link", parents=parents, help="Export a chat invite link")
    sp.add_argument("chat")
    sp.set_defaults(func=cmd_invite_link)

    sp = subparsers.add_parser(
        "join", parents=parents, help="Join via t.me link, @username, or invite hash"
    )
    sp.add_argument("link", help="e.g. t.me/+abc123, t.me/joinchat/abc123, or t.me/somechannel")
    sp.set_defaults(func=cmd_join)

    sp = subparsers.add_parser(
        "clear-history",
        parents=parents,
        help="Delete all messages in a chat (both sides; --self-only keeps the other copy)",
    )
    sp.add_argument("chat")
    sp.add_argument(
        "--self-only", action="store_true", help="delete only your own copy (private chats)"
    )
    sp.set_defaults(func=cmd_clear_history)

    sp = subparsers.add_parser("status", parents=parents, help="Show a user's online status")
    sp.add_argument("user")
    sp.set_defaults(func=cmd_status)

    sp = subparsers.add_parser(
        "common-chats", parents=parents, help="List chats you share with a user"
    )
    sp.add_argument("user")
    sp.set_defaults(func=cmd_common_chats)

    sp = subparsers.add_parser("folders", parents=parents, help="List dialog folders")
    sp.set_defaults(func=cmd_folders)

    sp = subparsers.add_parser(
        "folder-create",
        parents=parents,
        help='Create a folder, e.g. tg folder-create Work --chat "@boss"',
    )
    sp.add_argument("name")
    sp.add_argument("--chat", action="append", default=[], help="chat to include (repeatable)")
    sp.set_defaults(func=cmd_folder_create)

    sp = subparsers.add_parser(
        "folder-assign", parents=parents, help="Add chats to an existing folder"
    )
    sp.add_argument("folder", help="folder name or id")
    sp.add_argument("chat", nargs="+")
    sp.set_defaults(func=cmd_folder_assign)

    sp = subparsers.add_parser("folder-rm", parents=parents, help="Remove chats from a folder")
    sp.add_argument("folder", help="folder name or id")
    sp.add_argument("chat", nargs="+")
    sp.set_defaults(func=cmd_folder_rm)

    sp = subparsers.add_parser("folder-del", parents=parents, help="Delete a folder")
    sp.add_argument("folder", help="folder name or id")
    sp.set_defaults(func=cmd_folder_del)

    sp = subparsers.add_parser(
        "folder-order", parents=parents, help="Reorder folders (pass all of them in order)"
    )
    sp.add_argument("folder", nargs="+", help="folder names/ids in the wanted order")
    sp.set_defaults(func=cmd_folder_order)
