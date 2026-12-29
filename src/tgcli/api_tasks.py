"""本地 REST 写请求的持久化去重和结果查询。"""

import asyncio
import hashlib
import json
import re

from telethon import errors

from . import config
from .agent_output import classify
from .output import TgError, track_writes

_TASKS = config.STATE_DIR / "api-tasks"
_ACTIVE = set()


class ApiError(Exception):
    def __init__(self, status, code, message, retryable=False, *, error_code=None):
        self.status = status
        self.body = {"success": False, "error": message, "code": code, "retryable": retryable}
        self.body["error_code"] = error_code or code
        super().__init__(message)


def public_error(exc, *, write=False, request_id=None):
    """保留 REST 的旧码，分类更细时在 error_code 提供统一码。"""
    if isinstance(exc, ApiError):
        return exc

    detail = classify(exc, write=write, request_id=request_id)
    code = detail["code"]
    if code == "sync_conflict":
        status, legacy = 409, "sync_conflict"
    elif code == "write_unknown":
        status, legacy = 409, "result_unknown"
    elif code == "rate_limited":
        status, legacy = 429, "rate_limited"
    elif isinstance(exc, asyncio.TimeoutError):
        status, legacy = 504, "timeout"
    elif code in {"network_error", "server_error", "timeout"}:
        status, legacy = 503, "unavailable"
    elif isinstance(exc, errors.RPCError):
        status, legacy = 409, "telegram_error"
    elif code == "permission_denied":
        status, legacy = 403, "permission_denied"
    elif code == "internal_error":
        status, legacy = 500, "internal_error"
    else:
        status, legacy = 400, "invalid_request"
    error = ApiError(status, legacy, detail["message"], detail["retryable"], error_code=code)
    for key in ("retry_after", "request_id"):
        if key in detail:
            error.body[key] = detail[key]
    return error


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
    if task["status"] == "unknown":
        request_id = (task["result"] or {}).get("request_id")
        task["result"] = _unknown(task_id, request_id).body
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
            raise _unknown(task_id, request_id)

    def record(status, result):
        task = {"task_id": task_id, "fingerprint": fingerprint, "status": status, "result": result}
        config.write_atomic(_TASKS / task_id, json.dumps(task, ensure_ascii=False))

    def record_error(exc, write):
        error = task_error(exc, task_id, request_id, write)
        status = "unknown" if error.body["error_code"] == "write_unknown" else "failed"
        record(status, error.body)
        return error

    record("processing", None)
    _ACTIVE.add(task_id)
    try:
        with track_writes() as write:
            response = await call(task_id, write)
    except asyncio.CancelledError:
        # 预读会话和文件夹时超时可重试，实际提交之后才需要人工核对。
        record_error(asyncio.TimeoutError(), write)
        raise
    except Exception as exc:
        raise record_error(exc, write) from None
    else:
        result = {**identity, **response, "task_id": task_id}
        try:
            record("completed", result)
        except OSError:
            # Telegram 已返回，保留 processing 记录，避免创建操作因落盘失败而重放。
            raise _unknown(task_id, request_id) from None
        return result
    finally:
        _ACTIVE.discard(task_id)


def _unknown(task_id, request_id):
    error = public_error(TgError("写入结果未知", kind="write_unknown"), request_id=request_id)
    error.body["task_id"] = task_id
    return error


def task_error(exc, task_id, request_id, write):
    """持久化记录与外层超时响应都关联同一任务，按实际提交进度分类。"""
    error = public_error(exc, write=write.started, request_id=request_id)
    error.body["task_id"] = task_id
    return error
