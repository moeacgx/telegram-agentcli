"""供 CLI、Skill 和 MCP 共用的一次性管理员网页。"""

import asyncio
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from telethon import errors

from . import config
from .auth import prepare_login
from .output import RetryableInputError, TgError
from .webflow import WebFlow

TTL = 300
HEARTBEAT_INTERVAL = 5
HEARTBEAT_TIMEOUT = 60
STATUS_DIR = config.STATE_DIR / "tasks"
ASSETS = Path(__file__).with_name("admin")
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": (
        "default-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'none'; object-src 'none'"
    ),
}


def _spawn(data):
    # 子进程独占回环端口，CLI 交回链接后可直接退出。通过管道传递任务参数。
    if os.name == "nt":
        options = {"creationflags": subprocess.CREATE_NO_WINDOW}
    else:
        options = {"start_new_session": True}
    process = subprocess.Popen(
        [sys.executable, "-m", "tgcli.web"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **options,
    )
    with process.stdin, process.stdout:
        process.stdin.write(json.dumps(data).encode() + b"\n")
        process.stdin.flush()
        line = process.stdout.readline()
    if not line:
        raise TgError("临时网页启动失败，请检查当前安装和配置。")
    result = json.loads(line)
    if "error" in result:
        raise TgError(result["error"])
    return result


async def launch(
    account=None, chat=None, user=None, *, session=None, replace_account=False
) -> dict:
    account = config.select_account(account)
    config.require_credentials()
    snapshot = None
    if chat is not None:
        if not chat.strip() or not user or not user.strip():
            raise TgError("转让需要会话和接收人。")
        session = session or config.load_session(account)
    else:
        snapshot = await prepare_login(account, replace_account)
    # 通过匿名管道固定发起转让时的账号会话，不受后续默认账号切换或重新登录影响。
    params = {
        "account": account,
        "chat": chat,
        "user": user,
        "session": session,
        "snapshot": snapshot,
    }
    return await asyncio.to_thread(_spawn, params)


def _task_path(task_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", task_id):
        raise TgError("任务编号格式错误。")
    return STATUS_DIR / task_id


def _read_task(task_id: str) -> dict:
    try:
        with _task_path(task_id).open(encoding="utf-8") as stream:
            result = json.load(stream)
            updated = os.fstat(stream.fileno()).st_mtime
    except FileNotFoundError:
        raise TgError("找不到任务，请检查编号或重新发起。") from None

    now = time.time()
    if result["status"] == "pending" and result["expires_at"] <= now:
        result.update(status="expired", message="链接已过期。")
    elif result["status"] == "processing" and now - updated > HEARTBEAT_TIMEOUT:
        # 只报告本次观察结果，保留原文件以便迟到的提交结果正常写入。
        result.update(
            status="unknown",
            message="网页任务失去响应，提交结果未知，请核对 Telegram 实际状态，避免重复提交。",
        )
    return result


async def task_status(task_id: str) -> dict:
    return _read_task(task_id)


async def cancel_task(task_id: str) -> dict:
    result = _read_task(task_id)
    status = result["status"]
    if status == "processing":
        return {**result, "message": "任务正在提交，无法取消。"}
    if status != "pending":
        return result
    marker = STATUS_DIR / f"{task_id}.cancel"
    try:
        marker.write_text(str(time.time()), encoding="utf-8")
    except OSError as exc:
        raise TgError("无法写入取消请求，请检查任务目录权限。") from exc
    for _ in range(50):
        await asyncio.sleep(0.1)
        try:
            current = _read_task(task_id)
        except TgError:
            break
        if current.get("status") == "processing":
            marker.unlink(missing_ok=True)
            return {**current, "message": "任务正在提交，无法取消。"}
        if current.get("status") != "pending":
            marker.unlink(missing_ok=True)
            return current
    current = _read_task(task_id)
    if current.get("status") == "pending":
        current = {**current, "message": "已发出取消请求，但任务尚未结束，请稍后查询状态。"}
    return current


class AdminPage:
    def __init__(self, flow, origin):
        self.flow = flow
        self.origin = origin
        self.task_id = secrets.token_hex(16)
        self.ticket = secrets.token_urlsafe(32)
        self.browser = None
        self.expires = int(time.time()) + TTL
        self.lock = asyncio.Lock()
        self.processing = False
        self.generation = 0

    @property
    def account(self):
        return self.flow.account or "default"

    def record(self, status, message=""):
        # 状态文件只保存任务编号、账号、时间、类型和结果，不包含链接或验证数据。
        result = {
            "task_id": self.task_id,
            "account": self.account,
            "operation": "transfer" if self.flow.chat else "login",
            "expires_at": self.expires,
            "status": status,
        }
        if message:
            result["message"] = message
        path = STATUS_DIR / self.task_id
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
        return result

    async def asset(self, request):
        name = request.url.path.strip("/") or "index.html"
        content_type = {
            "index.html": "text/html",
            "page.js": "text/javascript",
            "page.css": "text/css",
        }
        if name not in content_type:
            return Response(status_code=404)
        return Response(
            (ASSETS / name).read_bytes(), media_type=content_type[name], headers=HEADERS
        )

    async def action(self, request):
        if request.headers.get("origin") != self.origin:
            return Response(status_code=403)
        if request.headers.get("content-type") != "application/json":
            return Response(status_code=415)
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 8192:
                return Response(status_code=413)
        try:
            data = json.loads(raw)
            action, value = data["action"], data.get("value", "")
            if not isinstance(action, str) or not isinstance(value, str):
                return Response(status_code=400)
        except (ValueError, KeyError, TypeError):
            return Response(status_code=400)
        # 提交处理中不接受其他操作，避免重复提交；轮询请求排队等待当前结果。
        if self.processing and action != "poll":
            return Response(status_code=409)
        generation = self.generation
        async with self.lock:
            if self.flow.finished.is_set() and action != "poll":
                return Response(status_code=410)
            # 过期后只拒绝新的操作，轮询与取消仍可读取或收尾当前任务。
            if time.time() >= self.expires and action not in ("poll", "cancel"):
                return Response(status_code=410)
            first = action == "open" and self.browser is None
            key = self.ticket if first else self.browser
            auth = request.headers.get("authorization", "").encode()
            if not key or not secrets.compare_digest(auth, f"Bearer {key}".encode()):
                return Response(status_code=403)
            if action == "submit" and generation != self.generation:
                return Response(status_code=409)
            extra = {}
            if first:
                self.browser = secrets.token_urlsafe(32)
                self.ticket = None
                extra["session"] = self.browser
            submitting = action == "submit"
            if submitting:
                self.processing = True
                self.generation += 1
                # 最终提交先持久化 processing，期间不能被误报为过期。
                self.record("processing", "正在提交，请勿重复操作。")
            try:
                await self.flow.apply(action, value)
            except RetryableInputError as exc:
                extra["error"] = str(exc)
            except TgError as exc:
                self.flow.finish("failed", str(exc))
            except errors.FloodWaitError as exc:
                self.flow.finish("failed", f"Telegram 要求等待 {exc.seconds} 秒。")
            except errors.RPCError as exc:
                self.flow.finish("failed", f"Telegram 拒绝了操作（{type(exc).__name__}）。")
            except Exception:
                if submitting:
                    self.flow.finish(
                        "unknown",
                        "提交结果未知：连接或保存异常，请核对 Telegram 的实际状态后再操作。",
                    )
                else:
                    self.flow.finish("failed", "连接或保存失败，请核对实际状态后再操作。")
            finally:
                self.processing = False
                if submitting and not self.flow.finished.is_set():
                    # 可重填或进入下一步骤时恢复等待，便于继续操作。
                    self.record("pending")
            return JSONResponse(
                {
                    **self.flow.view,
                    **extra,
                    "task_id": self.task_id,
                    "remaining": self.expires - time.time(),
                    "account": self.account,
                },
                headers=HEADERS,
            )

    def app(self):
        return Starlette(
            routes=[
                Route("/action", self.action, methods=["POST"]),
                Route("/{path:path}", self.asset),
            ]
        )


def announce(data):
    print(json.dumps(data), flush=True)


async def serve(params):
    public = os.getenv("TG_WEB_ORIGIN", "").strip().rstrip("/")
    if public:
        url = urlsplit(public)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username is not None
            or url.path
            or url.query
            or url.fragment
        ):
            raise TgError("TG_WEB_ORIGIN 需要独立的 HTTPS 域名。")
        # 走固定代理时保持原端口；本机默认每任务随机端口，支持多账号并行。
        port = int(os.getenv("TG_WEB_PORT", "8766"))
    else:
        port = 0
    STATUS_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in STATUS_DIR.iterdir():
        if re.fullmatch(r"[0-9a-f]{32}(\.cancel|\.tmp)?", path.name) and path.is_file():
            with suppress(FileNotFoundError):
                if time.time() - path.stat().st_mtime > 86400:
                    path.unlink(missing_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        sock.listen()
        origin = public or f"http://127.0.0.1:{sock.getsockname()[1]}"
        flow = WebFlow(**params)
        page = AdminPage(flow, origin)
        settings = uvicorn.Config(
            page.app(), access_log=False, log_level="critical", proxy_headers=False, lifespan="off"
        )
        server = uvicorn.Server(settings)
        running = asyncio.create_task(server.serve(sockets=[sock]))
        result = page.record("pending")
        announce({**result, "url": f"{origin}/#{page.ticket}"})
        cancel_marker = STATUS_DIR / f"{page.task_id}.cancel"

        async def watch_task():
            next_heartbeat = 0
            while not flow.finished.is_set():
                if page.processing and time.monotonic() >= next_heartbeat:
                    # 提交可跨过链接有效期，更新状态文件时间供其他进程判断存活。
                    os.utime(STATUS_DIR / page.task_id, None)
                    next_heartbeat = time.monotonic() + HEARTBEAT_INTERVAL
                if cancel_marker.exists():
                    if page.processing:
                        # processing 期间不可取消，丢弃取消请求。
                        cancel_marker.unlink(missing_ok=True)
                    else:
                        async with page.lock:
                            if cancel_marker.exists():
                                cancel_marker.unlink(missing_ok=True)
                                if not flow.finished.is_set() and not page.processing:
                                    await flow.close()
                                    if not flow.finished.is_set():
                                        flow.finish("cancelled", "操作已取消。")
                await asyncio.sleep(0.2)

        watcher = asyncio.create_task(watch_task())
        try:
            await asyncio.wait_for(flow.finished.wait(), timeout=TTL)
        except asyncio.TimeoutError:
            async with page.lock:
                if not flow.finished.is_set():
                    await flow.close()
                    if not flow.finished.is_set():
                        flow.finish("expired", "链接已过期。")
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            cancel_marker.unlink(missing_ok=True)
            async with page.lock:
                if flow.finished.is_set():
                    page.record(flow.view.get("step", "failed"), flow.view.get("message", ""))
                else:
                    page.record(
                        "unknown", "网页任务异常结束，提交结果未知，请核对 Telegram 的实际状态。"
                    )
            await flow.close()
            # 给扫码页一次轮询机会，完成后只允许该浏览器读取最终结果。
            await asyncio.sleep(3)
            server.should_exit = True
            await running


if __name__ == "__main__":
    try:
        asyncio.run(serve(json.loads(sys.stdin.buffer.readline())))
    except TgError as exc:
        announce({"error": str(exc)})
    except (ValueError, OverflowError, OSError):
        announce({"error": "请检查任务目录权限或固定代理的 TG_WEB_PORT 配置。"})
