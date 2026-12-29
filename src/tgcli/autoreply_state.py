"""自动回复的本机开关、限额和发送凭据，按 Telegram 实际身份隔离。"""

import hashlib
import json
import math
import time
from contextlib import nullcontext
from pathlib import Path

from . import config
from .output import TgError

DEFAULT_LIMITS = {"min_interval": 30, "max_per_hour": 20, "max_length": 1000}
CHAT_MODES = {
    "enable": "enabled",
    "disable": "disabled",
    "pause": "paused",
    "takeover": "takeover",
    "resume": "enabled",
}


def rejected(reason, detail, *, code=None, retryable=False, **fields):
    return {
        "ok": False,
        "status": "rejected",
        "reason": reason,
        "detail": detail,
        "error": {
            "code": code or reason,
            "reason": reason,
            "message": detail,
            "retryable": retryable,
            **fields,
        },
        **fields,
    }


def rate_limited(wait, reason="telegram_rate_limited", detail="Telegram 限流。"):
    fields = {"retry_after": wait} if wait is not None else {}
    return rejected(reason, detail, code="rate_limited", retryable=True, **fields)


def unknown():
    return {
        "ok": False,
        "status": "unknown",
        "reason": "send_unconfirmed",
        "detail": "发送中或结果尚未确认，请核对 Telegram，禁止自动重发。",
        "error": {"code": "write_unknown", "retryable": False},
    }


def _lock():
    return config._file_lock(
        config.STATE_DIR / "auto-reply.lock", "自动回复状态正被占用，请稍后重试。", wait=True
    )


def _read(path: Path, default: dict) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or any(
            type(data.get(key)) is not type(value) for key, value in default.items()
        ):
            raise ValueError
        return data
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as exc:
        raise TgError(f"自动回复状态无法读取，请核对 {path}。") from exc


def _write(path: Path, data: dict):
    config.write_atomic(path, json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def _global_path():
    return config.STATE_DIR / "auto-reply" / "all.json"


def _global():
    return _read(_global_path(), {"paused_all": False, "revision": 0})


def _account_path(user_id):
    return config.STATE_DIR / "auto-reply" / f"{user_id}.json"


def _account(user_id):
    return _read(_account_path(user_id), {"chats": {}, "requests": {}, "handled": {}})


def _receipt(account, source):
    if source not in account["handled"]:
        return None
    receipt = account["handled"][source]
    if (
        isinstance(receipt, dict)
        and receipt.get("status") == "sent"
        and receipt.get("ok") is True
        and type(receipt.get("message_id")) is int
        and receipt["message_id"] > 0
    ):
        return {
            "ok": True,
            "status": "already_processed",
            "reason": "already_sent",
            "message_id": receipt["message_id"],
        }
    return unknown()


def refresh_receipt(result: dict) -> dict:
    """只读复查并发发送的凭据。只有磁盘已确认成功，才替换缓存的未知结果。"""
    if result.get("status") != "unknown":
        return result
    user_id = result.get("user_id")
    chat_id = result.get("chat_id")
    message_id = result.get("source_message_id")
    if not all(type(value) is int for value in (user_id, chat_id, message_id)):
        return result
    try:
        receipt = _receipt(_account(user_id), f"{chat_id}:{message_id}")
    except TgError:
        return result
    if not receipt or not receipt["ok"]:
        return result
    fields = ("account", "user_id", "chat_id", "source_message_id", "request_id", "dry_run")
    context = {key: result[key] for key in fields if key in result}
    return context | receipt


def configure(action, user_id=None, chat_id=None, **limits):
    """仅供本机管理命令调用。全部恢复只解除总开关，保留各会话的接管状态。"""
    with _lock() if action != "status" else nullcontext():
        control = _global()
        if action in ("pause-all", "resume-all"):
            control["paused_all"] = action == "pause-all"
            control["revision"] += 1
            _write(_global_path(), control)
        result = {"ok": True, "paused_all": control["paused_all"]}
        if chat_id is None:
            return result

        account = _account(user_id)
        rule = account["chats"].get(str(chat_id), {"mode": "disabled", "revision": 0})
        if action != "status":
            if action == "enable":
                rule.update(limits)
            elif action != "disable" and rule["mode"] == "disabled":
                return rejected("disabled", "请先由本机管理员启用该会话。")
            rule["mode"] = CHAT_MODES[action]
            rule["revision"] += 1
            account["chats"][str(chat_id)] = rule
            _write(_account_path(user_id), account)
        return {
            **result,
            "user_id": user_id,
            "chat_id": chat_id,
            "mode": rule["mode"],
            **{key: rule[key] for key in DEFAULT_LIMITS if key in rule},
        }


class Submission:
    """同一身份下请求编号绑定参数，原消息另行去重。只持久化摘要和结果。"""

    def __init__(self, user_id, chat_id, message_id, text, request_id):
        self.user_id = user_id
        self.chat_key = str(chat_id)
        self.source = f"{chat_id}:{message_id}"
        self.request_key = hashlib.sha256(request_id.encode()).hexdigest()
        self.fingerprint = hashlib.sha256(f"{self.source}:{text}".encode()).hexdigest()
        self.length = len(text.encode("utf-16-le")) // 2

    def _check(self, account, control, rule, now):
        previous = account["requests"].get(self.request_key)
        if previous is not None and previous != self.fingerprint:
            return rejected("request_conflict", "该 request_id 已用于其他会话、原消息或文本。")
        if receipt := _receipt(account, self.source):
            return receipt
        if control["paused_all"]:
            return rejected("paused_all", "管理员已暂停全部自动回复。")
        if not rule or rule["mode"] == "disabled":
            return rejected("disabled", "当前身份尚未为该会话启用自动回复。")
        if rule["mode"] == "takeover":
            return rejected("human_takeover", "该会话已由人工接管。")
        if rule["mode"] != "enabled":
            return rejected("paused", "该会话的自动回复已暂停。")
        if self.length > rule["max_length"]:
            return rejected("text_too_long", "回复超过长度限制。", max_length=rule["max_length"])

        retry_at = max(account.get("retry_at", 0), rule.get("retry_at", 0))
        if retry_at > now:
            return rate_limited(math.ceil(retry_at - now))
        rule["recent"] = {
            source: t for source, t in rule.get("recent", {}).items() if now - t < 3600
        }
        recent = sorted(rule["recent"].values())
        limit = rule["max_per_hour"]
        if len(recent) >= limit:
            wait = math.ceil(recent[-limit] + 3600 - now)
            return rate_limited(wait, "hourly_limit", "已达到每小时回复次数上限。")
        if recent and now - recent[-1] < rule["min_interval"]:
            wait = math.ceil(recent[-1] + rule["min_interval"] - now)
            return rate_limited(wait, "too_frequent", "未达到最短回复间隔。")
        return None

    def inspect(self):
        account = _account(self.user_id)
        control = _global()
        rule = account["chats"].get(self.chat_key)
        result = self._check(account, control, rule, time.time())
        version = (control["revision"], rule["revision"]) if not result else None
        return version, result

    def reserve(self, version, dry_run):
        # 干跑连锁文件都不创建。正式发送仅在本机读改写期间持锁。
        with nullcontext() if dry_run else _lock():
            account = _account(self.user_id)
            control = _global()
            rule = account["chats"].get(self.chat_key)
            now = time.time()
            if result := self._check(account, control, rule, now):
                return result
            # 核对消息期间可能先暂停又恢复，不能沿用暂停前的判断。
            if version != (control["revision"], rule["revision"]):
                return rejected(
                    "config_changed", "核对期间设置发生变化，请重新核对原消息。", retryable=True
                )
            if dry_run:
                return {"ok": True, "status": "dry_run"}

            # 发送前一次原子写入占用编号、原消息及额度。进程中断也不会自动重发。
            account["requests"][self.request_key] = self.fingerprint
            account["handled"][self.source] = unknown()
            rule["recent"][self.source] = now
            _write(_account_path(self.user_id), account)
        return None

    def finish(self, result, *, slow_mode=False):
        with _lock():
            account = _account(self.user_id)
            if result["status"] == "rejected":
                # 仅在 Telegram 明确拒绝时释放原消息和额度，编号仍绑定原参数。
                del account["handled"][self.source]
                rule = account["chats"][self.chat_key]
                rule["recent"].pop(self.source, None)
                if wait := result.get("retry_after"):
                    # 慢速模式只约束当前会话，普通限流由同一实际身份的全部会话共享。
                    scope = rule if slow_mode else account
                    scope["retry_at"] = max(scope.get("retry_at", 0), time.time() + wait)
            else:
                account["handled"][self.source] = result
            _write(_account_path(self.user_id), account)
        return result
