"""Chat resolution: aliases, 'me', @username / numeric id, fuzzy dialog match."""

import argparse
import json
import re
from pathlib import Path

from . import config, policy
from .output import TgError


def _alias_file(account: str) -> Path:
    return config.STATE_DIR / "aliases" / f"account-{config.normalize_account(account)}.json"


def _load_aliases(account: str) -> dict:
    path = _alias_file(account)
    # 旧版别名仅归原默认账号，首次编辑后使用独立文件。
    if account == "default" and config.LEGACY_ALIAS_FILE and not path.exists():
        path = config.LEGACY_ALIAS_FILE
    try:
        aliases = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(aliases, dict) or not all(isinstance(v, str) for v in aliases.values()):
            raise ValueError
        return aliases
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as exc:
        raise TgError(f"账号 {account} 的别名文件无法读取，请检查 {path}。") from exc


def _save_aliases(account: str, aliases: dict) -> None:
    config.write_atomic(
        _alias_file(account), json.dumps(aliases, ensure_ascii=False, indent=2) + "\n"
    )


def _direct_reference(value: str) -> bool:
    return (
        value.startswith("@")
        or value.lower() in ("me", "saved")
        or value.removeprefix("-").isdigit()
    )


async def resolve_chat(client, spec: str, *, exact: bool = False):
    entity = await _resolve_chat(client, spec, exact=exact)
    if isinstance(entity, int):
        # Telethon 可能按去掉标记的数字查缓存。类型不同的群和用户不能相互替代。
        expected = entity
        entity = await client.get_input_entity(expected)
        if await client.get_peer_id(entity) != expected:
            raise TgError("解析出的会话与指定的会话 ID 不符，请核对完整 ID。")
    elif exact or policy.needs_chat_id():
        # 先固定别名或用户名指向的实体，再用同一个实体校验与执行。
        entity = await client.get_input_entity(entity)
    await policy.check_chat(client, entity)
    return entity


async def _resolve_chat(client, spec: str, *, exact: bool):
    """Resolve a chat reference to an entity accepted by telethon.

    Order: explicit @username (exact, before aliases) → alias file →
    me/saved → numeric id → exact/fuzzy dialog match.
    Dialog matches return the input entity (carries access_hash — a fresh
    session cannot resolve bare user ids it has never seen).

    exact=True 时只接受唯一精确名称，拒绝任何模糊命中，避免误发。
    """
    s = str(spec).strip()
    if not s:
        raise TgError("请指定会话。")
    if not _direct_reference(s):
        # 显式用户名和 ID 优先于别名，别名链解析到明确目标后立即停止。
        aliases = _load_aliases(client.tg_account)
        seen: list[str] = []
        while s in aliases and not _direct_reference(s):
            if s in seen:
                chain = " → ".join([*seen[seen.index(s) :], s])
                raise TgError(
                    f"别名存在循环引用：{chain}，"
                    f"请用 tg --account {client.tg_account} alias list 核对。"
                )
            seen.append(s)
            target = aliases[s]
            if target == s:
                break
            s = target.strip()
            if not s:
                raise TgError("会话别名的目标为空。")
    if s.startswith("@"):
        if not re.fullmatch(r"@[A-Za-z0-9_]+", s):
            raise TgError(f"无效的用户名：{spec}")
        return s  # 让 Telethon 精确按用户名解析
    if s.lower() in ("me", "saved"):
        return "me"
    if re.fullmatch(r"-?\d+", s):
        want = int(s)
        async for d in client.iter_dialogs():
            if d.id == want:
                return d.input_entity  # has access_hash
        return want  # not in dialogs; let telethon try (e.g. public channels)
    if exact:
        # 严格模式：只接受唯一的精确名称（含用户名），不做任何模糊匹配。
        matched = {}
        async for d in client.iter_dialogs():
            name = d.name or ""
            username = getattr(d.entity, "username", None) or ""
            if name.lower() == s.lower() or username.lower() == s.lower():
                matched[d.id] = d
        if len(matched) == 1:
            return next(iter(matched.values())).input_entity
        if len(matched) > 1:
            if policy.chat_limited():
                raise TgError("多个会话同名，请用已授权的 @用户名或数字 ID。")
            ids = ", ".join(str(i) for i in list(matched)[:5])
            raise TgError(f"'{spec}' 精确匹配到多个会话 [{ids}]；请用 @用户名 或数字 ID。")
        raise TgError(f"'{spec}' 没有精确匹配的会话；请用 @用户名 或数字 ID。")
    dialogs = await client.get_dialogs(limit=200)
    hits = [d for d in dialogs if s.lower() in (d.name or "").lower()]
    if not hits:
        # look at usernames too
        hits = [
            d
            for d in dialogs
            if d.entity is not None
            and getattr(d.entity, "username", None)
            and s.lower() in d.entity.username.lower()
        ]
    if not hits:
        return s  # let telethon resolve the bare username itself
    exact_hits = [d for d in hits if (d.name or "").lower() == s.lower()]
    if len(exact_hits) == 1:
        return exact_hits[0].input_entity
    if len(hits) > 1:
        if policy.chat_limited():
            raise TgError("匹配到多个会话，请用已授权的 @用户名或数字 ID。")
        ids = ", ".join(str(d.id) for d in hits[:5])
        raise TgError(
            f"'{spec}' matches multiple chats [{ids}]; use a more precise name or numeric id"
        )
    return hits[0].input_entity


# ---- alias subcommands (stretch) ----


async def cmd_alias_set(args) -> None:
    with config.account_lock(args.account):
        aliases = _load_aliases(args.account)
        aliases[args.name] = args.target
        _save_aliases(args.account, aliases)
    print(f"alias {args.name} → {args.target}")


async def cmd_alias_list(args) -> None:
    aliases = _load_aliases(args.account)
    if not aliases:
        print("[]" if args.json_v1 else "(no aliases)")
        return
    for name, target in sorted(aliases.items()):
        print(f"{name}\t→ {target}")


async def cmd_alias_rm(args) -> None:
    with config.account_lock(args.account):
        aliases = _load_aliases(args.account)
        if args.name not in aliases:
            raise TgError(f"alias '{args.name}' does not exist")
        del aliases[args.name]
        _save_aliases(args.account, aliases)
    print(f"alias {args.name} removed")


def setup_alias(subparsers, common=None) -> None:
    parents = [common] if common else []
    sp = subparsers.add_parser(
        "alias", parents=parents, help="Manage chat aliases (local shortcuts)"
    )
    sub = sp.add_subparsers(dest="alias_cmd", required=True)
    s1 = sub.add_parser("set", help="alias set NAME TARGET")
    s1.add_argument("name")
    s1.add_argument("target")
    s1.set_defaults(func=cmd_alias_set)
    s2 = sub.add_parser("list", help="list aliases")
    s2.set_defaults(func=cmd_alias_list)
    s3 = sub.add_parser("rm", help="alias rm NAME")
    s3.add_argument("name")
    s3.set_defaults(func=cmd_alias_rm)
    for parser in (s1, s2, s3):
        parser.add_argument("--account", default=argparse.SUPPRESS, help="本次操作的账号标签")
