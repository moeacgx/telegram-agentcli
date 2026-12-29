"""Agent 入口按账号、实际身份、会话和动作授权。手动 CLI 不进入此策略。"""

import json
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from . import config
from .output import AccessDenied, TgError

# 只有能在实际调用路径核实目标的命令才可以授予受限 Agent。
_ACTIONS = {
    "accounts",
    "me",
    "use",
    "doctor",
    "chats",
    "hist",
    "admins",
    "search",
    "mentions",
    "replies",
    "context",
    "listen",
    "send",
    "reply",
    "auto-reply",
    "set-username",
    "set-private",
    "transfer-owner",
    "folder-links",
    "folder-share",
    "folder-link-edit",
    "folder-link-revoke",
    "folder-preview",
    "folder-join",
}
_MCP_ACTIONS = {
    "telegram_context": "me",
    "telegram_use_account": "use",
    "telegram_history": "hist",
    "telegram_message_context": "context",
}
_invocation: ContextVar[tuple[str, dict] | None] = ContextVar("agent_action", default=None)
_allowed_chats: ContextVar[frozenset[int] | None] = ContextVar("allowed_chats", default=None)
_targets: ContextVar[dict | None] = ContextVar("request_targets", default=None)


def _rules(path: str) -> dict:
    try:
        document = json.loads(Path(path).expanduser().read_text(encoding="utf-8-sig"))
        if not isinstance(document, dict) or document.keys() != {"accounts"}:
            raise ValueError
        accounts = document["accounts"]
        if not isinstance(accounts, dict):
            raise ValueError
        result = {}
        for name, rule in accounts.items():
            label = config.normalize_account(name)
            if label in result or not isinstance(rule, dict):
                raise ValueError
            if rule.keys() - {"user_id", "actions", "chats"}:
                raise ValueError
            uid = rule.get("user_id")
            actions = rule.get("actions")
            chats = rule.get("chats", [])
            if type(uid) is not int or uid <= 0:
                raise ValueError
            if not isinstance(actions, list) or any(
                not isinstance(item, str) or item not in _ACTIONS for item in actions
            ):
                raise ValueError
            if not isinstance(chats, list) or any(type(i) is not int or not i for i in chats):
                raise ValueError
            result[label] = rule
        return result
    except (OSError, ValueError, TgError) as exc:
        raise TgError("无法读取有效的 TG_AGENT_POLICY 授权文件。", kind="config_error") from exc


def denied(message: str):
    raise AccessDenied(message)


@contextmanager
def request_targets(targets: dict):
    """每个可重试请求单独保存已解析的目标，重试前再次核对。"""
    token = _targets.set(targets)
    try:
        yield
    finally:
        _targets.reset(token)


def pin_target(name: str, *ids: int) -> None:
    targets = _targets.get()
    if targets is not None and targets.setdefault(name, ids) != ids:
        raise TgError("重试目标已经变化，请核对原请求和实际目标。", kind="request_conflict")


def needs_chat_id() -> bool:
    return chat_limited() or _targets.get() is not None


@contextmanager
def agent_action(name: str):
    """每次工具调用单独加载，异步并发的账号和权限互不覆盖。"""
    if name == "auto-reply-config":
        denied("自主回复规则仅允许在本机手动配置。")
    path = os.environ.get("TG_AGENT_POLICY", "").strip()
    if not path:
        yield
        return
    action = _MCP_ACTIONS.get(name, name.removeprefix("telegram_").replace("_", "-"))
    if action not in _ACTIONS:
        denied("受限 Agent 不能执行此操作，请由管理员在本机处理。")
    rules = _rules(path)
    if not any(action in rule["actions"] for rule in rules.values()):
        denied(f"未授权动作 {action}。")
    token = _invocation.set((action, rules))
    try:
        yield
    finally:
        _invocation.reset(token)


def restricted() -> bool:
    return _invocation.get() is not None


def check_account(label: str) -> dict | None:
    invocation = _invocation.get()
    if invocation is None:
        return None
    action, rules = invocation
    rule = rules.get(label)
    if rule is None or action not in rule["actions"]:
        denied(f"此账号未授权动作 {action}。")
    if "chats" in rule and action.startswith("folder-"):
        denied("文件夹操作涉及多个会话，需单独授权无会话限制的账号。")
    return rule


def visible_accounts(data: dict) -> dict:
    invocation = _invocation.get()
    if invocation is None:
        return data
    action, rules = invocation
    rows = []
    for row in data["accounts"]:
        rule = rules.get(row["account"])
        if not rule or action not in rule["actions"]:
            continue
        if row.get("user_id") not in (None, rule["user_id"]):
            row = {
                "account": row["account"],
                "ok": False,
                "error": "账号实际身份与授权不符。",
                "code": "permission_denied",
                "retryable": False,
            }
        rows.append(row)
    labels = {row["account"] for row in rows}
    current = data["current"] if data["current"] in labels else None
    return {"current": current, "accounts": rows}


@contextmanager
def chat_scope(rule: dict | None):
    allowed = frozenset(rule["chats"]) if rule and "chats" in rule else None
    token = _allowed_chats.set(allowed)
    try:
        yield
    finally:
        _allowed_chats.reset(token)


def chat_allowed(chat_id: int) -> bool:
    allowed = _allowed_chats.get()
    return allowed is None or chat_id in allowed


def chat_limited() -> bool:
    return _allowed_chats.get() is not None


async def check_chat(client, entity) -> None:
    if not needs_chat_id():
        return
    chat_id = await client.get_peer_id(entity)
    if not chat_allowed(chat_id):
        denied("该会话不在授权范围内。")
    pin_target("chat", chat_id)
