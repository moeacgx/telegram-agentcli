"""本地 REST 写请求的持久化去重和结果查询。"""

import hashlib
import json
import re

from telethon import errors

from . import config
from .folder_sync import SyncConflict
from .output import TgError

_TASKS = config.STATE_DIR / "api-tasks"
_ACTIVE = set()


class ApiError(Exception):
    def __init__(self, status, code, message, retryable=False):
        self.status = status
        self.body = {"success": False, "error": message, "code": code, "retryable": retryable}
        super().__init__(message)


def public_error(exc):
    if isinstance(exc, ApiError):
        return exc
    if isinstance(exc, SyncConflict):
        return ApiError(409, "sync_conflict", str(exc), True)
    if isinstance(exc, TgError):
        return ApiError(400, "invalid_request", str(exc))
    if isinstance(exc, errors.FloodError):
        return ApiError(429, "rate_limited", "Telegram 限流，请稍后重试。", True)
    if isinstance(exc, (errors.ServerError, errors.TimedOutError, OSError, TimeoutError)):
        return ApiError(503, "unavailable", "服务暂时不可用，请按原参数重试。", True)
    if isinstance(exc, errors.RPCError):
        return ApiError(409, "telegram_error", f"Telegram 拒绝操作（{type(exc).__name__}）。")
    return ApiError(500, "internal_error", "文件夹服务处理异常，请核对任务状态。")


def _digest(data):
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _read(task_id):
    try:
        return json.loads((_TASKS / task_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def task_info(task_id):
    task = _read(task_id) if re.fullmatch(r"[0-9a-f]{64}", task_id) else None
    if task is None:
        raise ApiError(404, "task_missing", "未找到该文件夹任务。")
    if task["status"] == "processing" and task_id not in _ACTIVE:
        task["status"] = "unknown"
    return {key: task[key] for key in ("task_id", "status", "result")}


async def execute_once(identity, operation, path, data, call):
    """调用方按实际 Telegram 身份串行写入，成功后相同请求直接返回原结果。"""
    request_id = data.get("request_id")
    if not isinstance(request_id, str) or not 1 <= len(request_id.strip()) <= 200:
        raise TgError("请传入 1 到 200 个字符的 request_id。")
    task_id = _digest([identity, request_id])
    fingerprint = _digest([operation, path, data])
    creating = operation in ("create_folder", "create_link")
    previous = _read(task_id)
    if previous:
        if previous["fingerprint"] != fingerprint:
            raise ApiError(409, "request_conflict", "此 request_id 已用于其他参数。")
        if previous["status"] == "completed":
            return previous["result"]
        if creating and previous["status"] in ("processing", "unknown"):
            raise _unknown(task_id)

    def record(status, result):
        task = {"task_id": task_id, "fingerprint": fingerprint, "status": status, "result": result}
        config.write_atomic(_TASKS / task_id, json.dumps(task, ensure_ascii=False))

    record("processing", None)
    _ACTIVE.add(task_id)
    try:
        response = await call()
        result = {**identity, **response, "task_id": task_id}
        record("completed", result)
        return result
    except Exception as exc:
        error = public_error(exc)
        # 创建操作在断线前可能已被接受，禁止因响应丢失而重复创建或换链。
        if creating and error.status >= 500:
            error = _unknown(task_id)
        error.body["task_id"] = task_id
        record("unknown" if error.body["code"] == "result_unknown" else "failed", error.body)
        raise error from None
    finally:
        _ACTIVE.discard(task_id)


def _unknown(task_id):
    error = ApiError(409, "result_unknown", "创建结果未确认，请刷新文件夹或链接列表核对。")
    error.body["task_id"] = task_id
    return error
