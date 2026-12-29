"""CLI、MCP 和 REST 共用的公开错误与 v1 结果格式。"""

import argparse
import asyncio
import re

from python_socks import ProxyError
from telethon import errors

from .output import AccessDenied, TgError

# 异常原文和 hint 可能含输入、代理地址或登录凭据，只对外提供固定提示。
_MESSAGES = {
    "invalid_request": "请求参数无效，请核对必填项、格式和目标后重试。",
    "config_error": "配置无效，请检查 Telegram API 和代理设置。",
    "no_session": "账号尚未登录，请先登录。",
    "invalid_session": "本地会话格式无效，请重新登录。",
    "local_error": "本地会话记录损坏或无法读取，请核对账号文件。",
    "session_expired": "账号会话已失效，请重新登录。",
    "auth_required": "需要完成账号验证，请由管理员在登录页面操作。",
    "permission_denied": "权限不足，请核对账号和操作权限。",
    "rate_limited": "Telegram 已限流，请稍后重试。",
    "network_error": "连接失败，请检查网络和代理后重试。",
    "timeout": "请求超时，请稍后重试。",
    "server_error": "Telegram 服务暂时不可用，请稍后重试。",
    "telegram_error": "Telegram 拒绝了操作，请核对目标和权限。",
    "internal_error": "处理请求时发生异常，请核对任务状态后再操作。",
    "request_conflict": "该请求号已用于其他参数，请核对原请求。",
    "sync_conflict": "文件夹状态已变化，请按原编号和参数重试。",
    "write_unknown": (
        "写入结果未知，请先核对任务和 Telegram 实际状态。"
        "如需重试，请沿用原请求号（request_id）和原参数。"
    ),
}
_UNCERTAIN = {"timeout", "network_error", "server_error", "internal_error"}
_RETRYABLE = {"rate_limited", "timeout", "network_error", "server_error", "sync_conflict"}


def _kind(exc):
    if isinstance(exc, TgError):
        return exc.kind
    if isinstance(exc, (errors.SessionPasswordNeededError, errors.PasswordHashInvalidError)):
        return "auth_required"
    if isinstance(exc, (errors.UnauthorizedError, errors.AuthKeyError)):
        return "session_expired"
    if isinstance(exc, errors.AuthKeyNotFound):
        # 数据中心可能暂时无法识别该会话，单次失败无法判定授权已失效。
        return "server_error"
    if isinstance(exc, errors.InvalidBufferError):
        return "rate_limited" if exc.code == 429 else "network_error"
    if isinstance(
        exc,
        (
            PermissionError,
            errors.ForbiddenError,
            errors.ChatAdminRequiredError,
            errors.ChatRestrictedError,
            errors.ChatForwardsRestrictedError,
            errors.ChatSendInlineForbiddenError,
            errors.ChannelBannedError,
            errors.ChannelPrivateError,
            errors.UserBannedInChannelError,
            errors.UserBlockedError,
            errors.UserIsBlockedError,
        ),
    ):
        return "permission_denied"
    if isinstance(exc, (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError)):
        return "config_error"
    if isinstance(exc, (errors.FloodError, errors.PeerFloodError)):
        return "rate_limited"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, errors.TimedOutError)):
        return "timeout"
    if isinstance(exc, (OSError, asyncio.IncompleteReadError, ProxyError)):
        return "network_error"
    if isinstance(exc, errors.ServerError):
        return "server_error"
    if isinstance(
        exc,
        (
            ValueError,
            TypeError,
            argparse.ArgumentError,
            argparse.ArgumentTypeError,
            errors.BadRequestError,
        ),
    ):
        return "invalid_request"
    if isinstance(exc, errors.RPCError):
        return "telegram_error"
    return "internal_error"


def _is_code(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]*", value))


def _error(code, *, retry_after=None, request_id=None):
    if not _is_code(code):
        code = "internal_error"
    result = {
        "code": code,
        "message": _MESSAGES.get(code, "操作失败，请核对操作状态。"),
        "retryable": code in _RETRYABLE,
    }
    if type(retry_after) is int and retry_after >= 0 and code != "write_unknown":
        result["retry_after"] = retry_after
        if code == "rate_limited":
            result["message"] = f"Telegram 已限流，请等待 {retry_after} 秒后重试。"
    if isinstance(request_id, str) and not _PRIVATE_TEXT.search(request_id):
        result["request_id"] = request_id
    return result


def classify(exc, *, write=False, request_id=None) -> dict:
    """只在写操作可能已经提交时传入 write，明确拒绝和限流仍按原类型处理。"""
    code = _kind(exc)
    if write and code in _UNCERTAIN:
        code = "write_unknown"
    seconds = getattr(exc, "seconds", None) if code == "rate_limited" else None
    result = _error(code, retry_after=seconds, request_id=request_id)
    if isinstance(exc, AccessDenied):
        result["message"] = str(exc)
    return result


def _safe_error(error):
    """保留诊断和自动回复的公开字段，不复制异常上下文。"""
    if not isinstance(error, dict):
        return "操作失败，请核对账号或任务状态。" if error else error
    result = _error(
        error.get("code"),
        retry_after=error.get("retry_after"),
        request_id=error.get("request_id"),
    )
    structured = _is_code(error.get("code")) and type(error.get("retryable")) is bool
    if structured and result["code"] != "write_unknown":
        result["retryable"] = error["retryable"]
        message = error.get("message")
        if isinstance(message, str) and message and not _PRIVATE_TEXT.search(message):
            result["message"] = message
    for key in ("reason", "reason_code"):
        if _is_code(error.get(key)):
            result[key] = error[key]
    return result


_TASK_MESSAGES = {
    "not_logged_in": _MESSAGES["no_session"],
    "unknown": _MESSAGES["write_unknown"],
    "failed": "任务失败，请核对账号和任务明细后重试。",
    "expired": "表单已过期，请重新发起。",
    "cancelled": "任务已取消，如需继续请重新发起。",
    "conflict": "账号标签冲突，请改名或跳过。",
    "duplicate": "该身份已绑定，请核对已有账号。",
    "skipped": "该项已跳过。",
}
_FAILED = {*_TASK_MESSAGES, *_MESSAGES, "error", "canceled", "denied", "rejected"}
_COLLECTIONS = (
    "results",
    "accounts",
    "items",
    "messages",
    "chats",
    "users",
    "admins",
    "folders",
    "links",
)


def task_failure(state: str) -> dict | None:
    """旧任务和读取时推断的终态没有原始异常，按任务状态补齐公开错误。"""
    if state not in _TASK_MESSAGES:
        return None
    codes = {"unknown": "write_unknown", "not_logged_in": "no_session"}
    return {
        "code": codes.get(state, f"task_{state}"),
        "message": _TASK_MESSAGES[state],
        "retryable": False,
    }


def _state(data):
    # Telegram 的用户资料也有 status，值可能是在线状态对象。
    value = data.get("status", data.get("step"))
    return value if isinstance(value, str) else ""


def _failed(data):
    return (
        _state(data) in _FAILED
        or data.get("ok") is False
        or data.get("success") is False
        or bool(data.get("error"))
    )


def _status(data):
    if isinstance(data, list):
        return "ok" if data else "empty"
    if not isinstance(data, dict):
        return "ok"
    state = _state(data)
    if state in _FAILED:
        return "error"
    if state in {"partial", "empty"}:
        return state
    # 表单按自身状态汇总，待填写的空清单和已完成批次中的手动跳过项均属有效结果。
    if state in {"pending", "processing", "completed"}:
        return "error" if _failed(data) else "ok"
    for key in ("results", "accounts", "items"):
        rows = data.get(key)
        if isinstance(rows, list) and rows:
            # 多账号查询的外层 ok 表示全部成功，需先区分部分失败和全部失败。
            states = {_status(row) for row in rows}
            if states == {"error"}:
                return "error"
            if "error" in states or "partial" in states:
                return "partial"
            if states == {"empty"}:
                return "empty"
    if _failed(data):
        return "error"
    collections = [data[key] for key in _COLLECTIONS if isinstance(data.get(key), list)]
    if collections and not any(collections):
        return "empty"
    return "ok"


_PRIVATE_KEYS = {
    "session",
    "sessions",
    "sessionkey",
    "sessiondata",
    "sessionfile",
    "sessionpath",
    "auth",
    "authorization",
    "credentials",
    "proxy",
    "proxyauthorization",
    "telegramproxy",
    "httpproxy",
    "httpsproxy",
    "proxyauth",
    "proxypass",
    "pwd",
    "otp",
    "2fa",
    "2facode",
    "twofa",
    "twofactor",
    "twofactorcode",
    "twofactorauth",
    "logincode",
    "verificationcode",
    "phonecode",
    "phonecodehash",
    "qr",
    "qrcode",
    "browser",
    "traceback",
    "stacktrace",
    "exception",
    "rawerror",
    "rawinput",
    "input",
    "hint",
    "errormessage",
    "debug",
    "raw",
    "loginlink",
    "authcode",
    "smscode",
    "vcard",
    "令牌",
    "手机号",
    "电话号码",
    "密码",
    "验证码",
    "代理凭据",
}
_PRIVATE_SUFFIXES = (
    "sessionstring",
    "stringsession",
    "telegramsession",
    "tgsession",
    "authkey",
    "accesshash",
    "apihash",
    "apiid",
    "apikey",
    "proxyuri",
    "proxycredentials",
    "proxylogin",
    "token",
    "password",
    "passphrase",
    "secret",
    "cookie",
    "ticket",
    "phone",
    "phonenumber",
    "proxyurl",
    "proxyusername",
    "proxyuser",
    "loginurl",
)
_ADMIN_LINK = re.compile(r"https?://[^/@?#\s]+/#[A-Za-z0-9_-]+", re.IGNORECASE)
_PRIVATE_TEXT = re.compile(
    r"tg://login\b|https?://[^/\s]+/#|(?:https?|socks\d*)://[^/\s]+@|bearer\s+\S+"
    r"|(?:token|session|api[_-]?(?:hash|id)|access[_-]?hash|password|secret|phone|2fa)"
    r"[\"']?\s*[:=]"
    r"|\+\d{8,15}\b",
    re.IGNORECASE,
)


def _clean(value, *, launch=False):
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if not isinstance(value, dict):
        if isinstance(value, str) and _PRIVATE_TEXT.search(value):
            return "[已隐藏]"
        return value

    # 多账号查询沿用字符串 error，v1 将同级的机器字段收拢到同一错误对象。
    if value.get("ok") is False and "account" in value and isinstance(value.get("error"), str):
        value = value.copy()
        error = {"message": value["error"]}
        for key in ("code", "retryable", "retry_after"):
            if key in value:
                error[key] = value.pop(key)
        value["error"] = error

    result = {}
    state = _state(value)
    failed = _failed(value)
    for key, item in value.items():
        name = re.sub(r"[\s_.-]+", "", str(key).casefold())
        if (
            name in _PRIVATE_KEYS
            or name.endswith(_PRIVATE_SUFFIXES)
            or name.startswith("telegramsessionstring")
        ):
            continue
        if name == "error":
            result[key] = _safe_error(item)
        elif name == "message" and failed and isinstance(item, str):
            result[key] = _TASK_MESSAGES.get(state) or _MESSAGES.get(
                state, "操作未完成，请核对账号或任务状态。"
            )
        elif name in {"reason", "reasoncode"} and not _is_code(item):
            continue
        elif name in {"detail", "details", "diagnostics"} and isinstance(item, str):
            continue
        elif name == "image" and state == "qr":
            continue
        elif launch and key == "url" and isinstance(item, str) and _ADMIN_LINK.fullmatch(item):
            # web.launch 仅在首次返回的 pending 对象中提供管理员链接。
            result[key] = item
        elif isinstance(item, str):
            # 正文和回复是业务数据，诊断文本才需要按凭据特征过滤。
            if name in {"text", "replytext"}:
                if not _ADMIN_LINK.search(item) and "tg://login" not in item.lower():
                    result[key] = item
            elif not _PRIVATE_TEXT.search(item):
                result[key] = item
        else:
            result[key] = _clean(item)
    return result


def envelope(data, *, account=None) -> dict:
    """封装业务结果，保留原数据结构，同时提升账号与翻页游标。"""
    status = _status(data)
    launch = (
        isinstance(data, dict)
        and data.get("status") == "pending"
        and "task_id" in data
        and status == "ok"
    )
    clean = _clean(data, launch=launch)
    result = {"version": 1, "status": status, "data": clean}
    if isinstance(clean, dict):
        if account is None:
            account = clean.get("account")
        if clean.get("next_cursor") is not None:
            result["next_cursor"] = clean["next_cursor"]
    if account is not None:
        result["account"] = account
    return result


def failure(error: dict, *, account=None) -> dict:
    """封装未能产生业务结果的错误。"""
    result = {"version": 1, "status": "error", "error": _safe_error(error)}
    if account is not None:
        result["account"] = account
    return result
