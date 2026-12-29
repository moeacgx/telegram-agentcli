"""按 Telegram 会话 ID 增量维护文件夹和指定分享链接。"""

from telethon import functions, types

from . import folder_links as links
from .dialogs import _filter_title, _find_filter, _get_filters, create_filter, save_filter
from .output import TgError, mark_write


class SyncConflict(TgError):
    """Telegram 的最新状态和期望有差异，可重新读取后继续增量同步。"""

    def __init__(self, message):
        super().__init__(message, kind="sync_conflict")


async def _members(client, folder):
    peers = [*folder.pinned_peers, *folder.include_peers]
    return {await client.get_peer_id(peer): peer for peer in peers}


async def folders(client):
    return [
        {
            "id": folder.id,
            "title": _filter_title(folder),
            "chat_count": len(await _members(client, folder)),
            "shared": isinstance(folder, types.DialogFilterChatlist),
        }
        for folder in await _get_filters(client)
    ]


async def chats(client, folder_id):
    folder = await _find_filter(client, folder_id)
    members = await _members(client, folder)
    dialogs = await links.matching_dialogs(client, members)
    rows = []
    for key in members:
        dialog = dialogs.get(key)
        entity = dialog.entity if dialog else None
        row = links._chat_info(key, entity)
        rows.append(
            {
                "id": key,
                "title": dialog.name if dialog else str(key),
                "shareable": links._can_share(entity, row),
            }
        )
    return rows


async def _candidates(client, ids, *, sharing, preview):
    dialogs = await links.matching_dialogs(client, ids)
    allowed = {}
    for key in ids:
        dialog = dialogs.get(key)
        if not dialog or not links._active_chat(dialog.entity):
            continue
        if sharing and not links._can_share(dialog.entity, links._chat_info(key, dialog.entity)):
            if not preview:
                raise TgError("当前账号缺少分享所选会话的邀请权限。", kind="permission_denied")
            continue
        allowed[key] = dialog.input_entity
    return allowed, [key for key in ids if key not in allowed]


async def create(client, ids, title=None):
    peers, skipped = await _candidates(client, ids, sharing=True, preview=title is None)
    result = {"added": list(peers), "skipped_ids": skipped}
    if title is not None:
        if skipped or not peers:
            raise TgError(f"请先预览并排除无法分享的频道：{skipped}")
        folder = await create_filter(client, title, list(peers.values()))
        result.update(links._folder_info(folder))
    return result


async def _invite(client, folder, slug):
    for item in await links._invites(client, folder):
        if links._slug(item.url) == slug:
            return links._link_info(item)
    raise TgError("指定的分享链接已失效或不属于当前账号和文件夹，请核对原链接。")


async def _remove(client, folder, removed):
    # 频道失效后无法再解析实体，直接按文件夹内已有的 ID 删除。
    for field in ("pinned_peers", "include_peers"):
        peers = getattr(folder, field)
        setattr(folder, field, [p for p in peers if await client.get_peer_id(p) not in removed])


async def sync(client, folder_id, add, remove, slug=None, *, preview=False):
    folder = await _find_filter(client, folder_id)
    current = await _members(client, folder)
    invite = await _invite(client, folder, slug) if slug else None
    shared = invite["chat_ids"] if invite else []
    excluded = {await client.get_peer_id(p) for p in getattr(folder, "exclude_peers", [])}
    needed = [key for key in add if key not in current or (invite and key not in shared)]
    candidates, skipped = await _candidates(client, needed, sharing=bool(invite), preview=preview)
    skipped.extend(key for key in needed if key in excluded and key not in skipped)
    if skipped and not preview:
        raise TgError(f"请检查频道成员状态、排除规则和邀请权限：{skipped}")
    added = [key for key in add if key not in current and key not in skipped]
    link_added = [key for key in add if invite and key not in shared and key not in skipped]
    dropping = set(remove)
    deferred = []
    # 链接可能只分享文件夹的一部分，两个范围都不能因本次移除而清空。
    if shared and not link_added and dropping.issuperset(shared):
        deferred.append(shared[-1])
        dropping.remove(shared[-1])
    categories = ("contacts", "non_contacts", "groups", "broadcasts", "bots")
    automatic = any(getattr(folder, field, False) for field in categories)
    if current and not automatic and not added and dropping.issuperset(current):
        last = next(reversed(current))
        deferred.append(last)
        dropping.remove(last)
    removed = [key for key in current if key in dropping]
    link_removed = [key for key in shared if key in dropping]
    result = {
        **links._folder_info(folder),
        "added": added,
        "removed": removed,
        "skipped_ids": skipped,
        "deferred_ids": deferred,
        "link_added": link_added,
        "link_removed": link_removed,
        "invite_url": invite["url"] if invite else None,
        "invite_url_unchanged": True if invite else None,
    }
    if preview or not (added or removed or link_added or link_removed):
        return result

    desired = [key for key in shared if key not in dropping] + link_added
    peers = {**current, **candidates}
    if invite and not set(desired).issubset(peers):
        raise TgError("分享范围中有当前文件夹无法解析的会话，请先核对原链接。")
    # 遍历会话期间管理员可能更改了文件夹，禁止用旧快照覆盖手动修改。
    if (needed or invite) and await _find_filter(client, folder_id) != folder:
        raise SyncConflict("文件夹已更新，请重新计算增量。")
    # 先扩充文件夹，再原位编辑链接，确认后才清理旧频道。重试按实时差集继续。
    folder.include_peers.extend(candidates[key] for key in added)
    editing_link = bool(link_added or link_removed)
    if editing_link:
        if added:
            await save_filter(client, folder)
        _verify_link(await _invite(client, folder, slug), invite, shared)
        request = functions.chatlists.EditExportedInviteRequest(
            types.InputChatlistDialogFilter(folder.id), slug, peers=[peers[key] for key in desired]
        )
        mark_write()
        updated = await client(request)
        _verify_link(links._link_info(updated), invite, desired)
        if removed:
            folder = await _find_filter(client, folder_id)
    if removed or (added and not editing_link):
        await _remove(client, folder, dropping)
        await save_filter(client, folder)
    latest = await _find_filter(client, folder_id)
    actual = await _members(client, latest)
    if not set(add).issubset(actual) or dropping.intersection(actual):
        raise SyncConflict("Telegram 尚未确认文件夹内容，请重试同步。")
    if invite:
        _verify_link(await _invite(client, latest, slug), invite, desired)
    return result


def _verify_link(actual, original, desired):
    if actual["url"] != original["url"]:
        raise TgError("Telegram 返回的地址与原分享链接不符，请人工核对。")
    if set(actual["chat_ids"]) != set(desired):
        raise SyncConflict("Telegram 尚未确认原链接的分享范围，请重试同步。")
