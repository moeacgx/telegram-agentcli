"""供 TopicBackup 调用的本机文件夹 REST 接口。"""

import argparse
import asyncio
import json
import os
import re
from collections import defaultdict

import uvicorn
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.routing import Route, Router

from . import config, folder_links, folder_sync
from .api_tasks import ApiError, execute_once, public_error, task_info, unknown_write
from .client import run_with_client
from .http_common import header_authorized, port_arg
from .output import TgError


def _ids(values):
    if not isinstance(values, list) or any(type(key) is not int or key >= 0 for key in values):
        raise TgError("会话列表必须是 Telegram 群组或频道的负整数 ID 数组。")
    return list(dict.fromkeys(values))


def _title(data, *, required=False):
    value = data.get("title", "")
    if not isinstance(value, str) or (required and not value.strip()):
        raise TgError("请填写有效标题。")
    return value.strip()


def _changes(operation, data):
    add, remove = data.get("add", []), data.get("remove", [])
    if operation == "replace":
        add, remove = [data.get("new_chat_id")], [data.get("old_chat_id")]
    elif operation == "add":
        add, remove = data.get("chats", add), []
    elif operation == "remove":
        add, remove = [], data.get("chats", remove)
    add, remove = _ids(add), _ids(remove)
    if set(add).intersection(remove):
        raise TgError("不能同时添加和移除同一个会话。")
    if not add and not remove and operation != "preview":
        raise TgError("请指定要添加或移除的会话。")
    slug = data.get("invite_slug")
    if "invite_slug" in data and (
        not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", slug)
    ):
        raise TgError("请传入有效的分享链接标识，或省略 invite_slug。")
    return add, remove, slug


async def _operate(client, operation, path, data):
    folder_id = path.get("folder_id")
    if operation == "folders":
        return {"folders": await folder_sync.folders(client)}
    if operation == "links":
        return await folder_links.links(client, folder_id)
    if operation == "chats":
        return {"folder_id": folder_id, "chats": await folder_sync.chats(client, folder_id)}
    if operation in ("create_folder", "preview_folder"):
        title = _title(data, required=True) if operation == "create_folder" else None
        return await folder_sync.create(client, _ids(data.get("chats")), title)
    if operation == "create_link":
        if data.get("include_all_shareable") is True:
            if "chats" in data:
                raise TgError("请在指定会话和全部可分享会话中二选一。")
            chats = None
        else:
            chats = _ids(data.get("chats"))
        return await folder_links.share(client, folder_id, _title(data), chats)
    if operation == "edit_link":
        title = _title(data) if "title" in data else None
        chats = _ids(data["chats"]) if "chats" in data else None
        return await folder_links.edit(client, folder_id, path["slug"], title, chats)
    if operation == "revoke_link":
        return await folder_links.revoke(client, folder_id, path["slug"])
    return await folder_sync.sync(
        client, folder_id, *_changes(operation, data), preview=operation == "preview"
    )


async def _payload(request):
    if request.method in ("GET", "HEAD"):
        return dict(request.query_params)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 65536:
            raise ApiError(413, "too_large", "请求体超过 64 KiB。", error_code="invalid_request")
        body.extend(chunk)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise TgError("请提交有效 JSON。") from None
    if not isinstance(data, dict):
        raise TgError("请求体需要是 JSON 对象。")
    return data


class FolderAPI:
    def __init__(self, token):
        self.token = token.encode()
        self.locks = defaultdict(asyncio.Lock)
        routes = []

        def route(method, path, operation):
            async def endpoint(request):
                # 在调用方超时前结束挂起的 Telegram 请求，释放同账号的同步锁。
                result = await asyncio.wait_for(self.dispatch(operation, request), timeout=30)
                return JSONResponse(
                    {"success": True, **result}, headers={"Cache-Control": "no-store"}
                )

            routes.append(Route("/api/v1" + path, endpoint, methods=[method], name=operation))

        route("GET", "/health", "health")
        route("GET", "/accounts", "accounts")
        route("GET", "/accounts/{account}", "account")
        route("GET", "/tasks/{task_id}", "task")
        route("GET", "/folders", "folders")
        route("POST", "/folders", "create_folder")
        route("POST", "/folders/preview", "preview_folder")
        base = "/folders/{folder_id:int}"
        route("GET", base + "/chats", "chats")
        route("GET", base + "/links", "links")
        route("POST", base + "/links", "create_link")
        route("PATCH", base + "/links/{slug}", "edit_link")
        route("DELETE", base + "/links/{slug}", "revoke_link")
        for action in ("preview", "sync", "add", "remove", "replace"):
            route("POST", base + "/" + action, action)
        self.router = Router(routes, redirect_slashes=False)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.router(scope, receive, send)
            return
        scope["app"] = self
        try:
            if not header_authorized(scope, self.token):
                raise ApiError(401, "unauthorized", "访问令牌无效。", error_code="auth_required")
            await self.router(scope, receive, send)
            return
        except HTTPException as exc:
            error = ApiError(
                exc.status_code,
                "invalid_route",
                "请检查接口路径和请求方法。",
                error_code="invalid_request",
            )
        except Exception as exc:
            # 任务内部的 ApiError 已完成分类，外层超时或断开连接仍需关联原任务。
            write = scope.get("state", {}).get("folder_write")
            if write and not isinstance(exc, ApiError):
                error = unknown_write(*write)
            else:
                error = public_error(exc)
        response = JSONResponse(error.body, error.status, headers={"Cache-Control": "no-store"})
        await response(scope, receive, send)

    async def dispatch(self, operation, request):
        path = request.path_params
        if operation == "health":
            return {"service": "telegram-agentcli", "version": 1}
        if operation == "accounts":
            return config.list_accounts()
        if operation == "task":
            return task_info(path["task_id"])
        data = await _payload(request)
        label = path.get("account", data.get("account"))
        if not isinstance(label, str):
            raise TgError("请明确传入 account。")
        account = config.normalize_account(label)
        reading = request.method in ("GET", "HEAD")
        if not reading and type(data.get("user_id")) is not int:
            raise TgError("请传入文件夹列表返回的 user_id。")
        # 由持久化任务决定是否重试，避免客户端在创建链接超时后自行重复提交。
        async with run_with_client(
            None,
            account=account,
            request_retries=0,
            raise_last_call_error=True,
            auto_reconnect=False,
            flood_sleep_threshold=0,
        ) as client:
            me = await client.get_me()
            if not me:
                raise ApiError(
                    409,
                    "login_required",
                    "账号授权已失效，请重新登录。",
                    error_code="session_expired",
                )
            identity = {"account": account, "user_id": me.id}
            if operation == "account":
                current = config.select_account() == account
                return {**identity, "username": me.username, "current": current}
            if not reading and data["user_id"] != me.id:
                raise ApiError(409, "identity_changed", "账号对应的用户已变化，请重新选择账号。")

            async def write():
                # 验参和持久化去重通过后，才可能真正写入。
                request.state.folder_write = (identity, data["request_id"])
                return await _operate(client, operation, path, data)

            # 同一 Telegram 用户可能绑定多个标签，按真实身份串行读改写。
            async with self.locks[me.id]:
                if reading or operation in ("preview", "preview_folder"):
                    result = await _operate(client, operation, path, data)
                    return {**identity, **result}
                return await execute_once(identity, operation, path, data, write)


def main():
    parser = argparse.ArgumentParser(description="启动 Telegram 文件夹 REST 服务")
    parser.add_argument("--port", type=port_arg, default=8767)
    args = parser.parse_args()
    token = os.environ.get("TG_API_TOKEN", "").strip()
    if not token or not token.isascii() or not token.isprintable():
        parser.error("请先设置 TG_API_TOKEN，使用可打印的 ASCII 字符。")
    try:
        with config._file_lock(config.STATE_DIR / "api.lock", "该配置已有 tg-api 服务在运行。"):
            uvicorn.run(FolderAPI(token), host="127.0.0.1", port=args.port, access_log=False)
    except TgError as exc:
        parser.error(str(exc))
