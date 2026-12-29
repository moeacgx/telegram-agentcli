"""临时登录页的共享连接配置。远程页面另需运行设备上的管理员授权。"""

import asyncio
import os
import re
import secrets
import ssl
from contextlib import suppress
from io import StringIO

from dotenv import dotenv_values
from dotenv.parser import parse_stream
from python_socks import ProxyType
from python_socks.async_.asyncio import Proxy

from . import config
from .output import RetryableInputError, TgError

_TELEGRAM_HOST = "api.telegram.org"
_TELEGRAM_PORT = 443


def connection_summary() -> dict:
    values = config.connection_values()
    issues = []
    try:
        config.require_credentials(values)
        api = "自定义 API" if values["TELEGRAM_API_ID"] else "内置 API"
    except TgError as exc:
        api = "API 配置有误"
        issues.append(str(exc))
    try:
        config.proxy_timeout(values)
        proxy = "已配置代理" if config.build_proxy(values) else "直连"
    except TgError as exc:
        proxy = "代理配置有误"
        issues.append(str(exc))
    return {
        "api": api,
        "proxy": proxy,
        "issues": issues,
        "api_env": [key for key in config.API_KEYS if key in os.environ],
        "proxy_env": [key for key in config.PROXY_KEYS if key in os.environ],
        "rdns_env": "TELEGRAM_PROXY_RDNS" in os.environ,
        "timeout_env": "TELEGRAM_PROXY_TIMEOUT" in os.environ,
        "remote": bool(os.getenv("TG_WEB_ORIGIN", "").strip()),
        "custom_file": bool(os.getenv("TG_CONFIG_FILE")),
    }


def _field(data: dict, key: str) -> str:
    value = data.get(key, "")
    # 禁止换行注入和 dotenv 变量展开，避免把其他环境变量当成代理凭据。
    if not isinstance(value, str) or re.search(r"[\x00-\x1f\x7f]|\$\{", value):
        raise config.ConnectionConfigError("请填写单行文本，不能包含控制字符或环境变量引用。")
    return value if key == "password" else value.strip()


def _changes(data: dict, *, save: bool) -> dict[str, str]:
    api = _field(data, "api") if save else "keep"
    proxy = _field(data, "proxy")
    changes = {}
    if api == "builtin":
        changes.update(dict.fromkeys(config.API_KEYS, ""))
    elif api == "custom":
        api_id, api_hash = _field(data, "api_id"), _field(data, "api_hash")
        if not api_id or not api_hash:
            raise config.ConnectionConfigError("自定义 API 需要同时填写 API ID 和 API Hash。")
        changes.update(TELEGRAM_API_ID=api_id, TELEGRAM_API_HASH=api_hash)
    elif api != "keep":
        raise config.ConnectionConfigError("请选择 API 来源。")

    if proxy == "direct":
        changes.update(dict.fromkeys(config.PROXY_KEYS, ""))
    elif proxy in {"socks5", "socks4", "http"}:
        # 更换代理时一并替换鉴权，不能把已有密码发送到新主机。
        changes.update(
            TELEGRAM_PROXY_TYPE=proxy,
            TELEGRAM_PROXY_HOST=_field(data, "host"),
            TELEGRAM_PROXY_PORT=_field(data, "port"),
            TELEGRAM_PROXY_USERNAME=_field(data, "username"),
            TELEGRAM_PROXY_PASSWORD=_field(data, "password"),
        )
    elif proxy != "keep":
        raise config.ConnectionConfigError("请选择代理类型。")
    timeout = _field(data, "timeout")
    if timeout:
        changes["TELEGRAM_PROXY_TIMEOUT"] = timeout
    if changes.keys() & os.environ.keys():
        raise config.ConnectionConfigError("该组配置受环境变量覆盖，请在运行设备上修改环境变量。")
    return changes


async def _handshake(proxy: tuple | None, timeout: int) -> None:
    # 只对固定 Telegram 站点做带证书校验的 TLS 握手，不发送 HTTP 请求或登录数据。
    context = ssl.create_default_context()
    if proxy:
        kind, host, port = proxy[:3]
        tunnel = Proxy.create(
            proxy_type=ProxyType[kind.upper()],
            host=host,
            port=port,
            rdns=proxy[3] if len(proxy) > 3 else True,
            username=proxy[4] if len(proxy) > 4 else None,
            password=proxy[5] if len(proxy) > 5 else None,
        )
        sock = await tunnel.connect(
            dest_host=_TELEGRAM_HOST, dest_port=_TELEGRAM_PORT, timeout=timeout
        )
        try:
            _, writer = await asyncio.open_connection(
                sock=sock, ssl=context, server_hostname=_TELEGRAM_HOST
            )
        except BaseException:
            sock.close()
            raise
    else:
        _, writer = await asyncio.open_connection(_TELEGRAM_HOST, _TELEGRAM_PORT, ssl=context)
    writer.close()
    await writer.wait_closed()


async def _check_connection(changes: dict) -> None:
    values = config.connection_values() | changes
    proxy = config.build_proxy(values)
    timeout = config.proxy_timeout(values)
    try:
        await asyncio.wait_for(_handshake(proxy, timeout), timeout=timeout)
    except asyncio.TimeoutError:
        raise TgError("连接 Telegram 超时，请检查网络或代理。") from None
    except Exception:
        # 代理可能回显鉴权信息、主机名或自定义错误文本。
        raise TgError("无法完成 Telegram 安全连接，请检查网络、代理和鉴权。") from None


def _assignment(key: str, value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"{key}='{escaped}'"


def _rewrite(source: str, changes: dict) -> str:
    # 按 dotenv 的完整语句替换，避免误改多行值中的同名文本或留下重复的旧凭据。
    newline = "\r\n" if "\r\n" in source else "\n"
    parts = ["\ufeff"] if source.startswith("\ufeff") else []
    remaining = dict(changes)
    for binding in parse_stream(StringIO(source.removeprefix("\ufeff"))):
        if binding.error:
            raise config.ConnectionConfigError("共享配置文件有无法解析的行，请先在运行设备上修复。")
        raw = binding.original.string
        key = binding.key
        if key not in changes:
            parts.append(raw)
            continue
        remaining.pop(key, None)
        leading = raw[: len(raw) - len(raw.lstrip())]
        parts.append(leading + _assignment(key, changes[key]) + newline)
    if remaining and parts and not parts[-1].endswith(("\n", "\r", "\ufeff")):
        parts.append(newline)
    parts.extend(_assignment(key, value) + newline for key, value in remaining.items())
    updated = "".join(parts)
    parsed = dotenv_values(stream=StringIO(updated.removeprefix("\ufeff")), interpolate=False)
    if any(parsed.get(key) != value for key, value in changes.items()):
        raise config.ConnectionConfigError("配置内容无法准确保存，请检查特殊字符。")
    return updated


def _save(changes: dict) -> None:
    if not changes:
        raise config.ConnectionConfigError("请先选择要修改的 API、代理或超时。")
    with config._file_lock(config.STATE_DIR / "connection.lock", "其他页面正在保存，请稍后重试。"):
        values = config.connection_values() | changes
        config.require_credentials(values)
        config.build_proxy(values)
        config.proxy_timeout(values)
        try:
            source = config.ENV_FILE.read_bytes().decode("utf-8")
        except FileNotFoundError:
            source = ""
        config.write_atomic(config.ENV_FILE, _rewrite(source, changes), newline="")


class ConnectionEditor:
    """本机复用已认证的浏览器会话。远程授权码仅在本次编辑期间有效。"""

    def __init__(self, *, remote: bool):
        self.path = None
        if not remote:
            return
        self._code = secrets.token_urlsafe(18)
        self.path = config.STATE_DIR / f"web-config-{secrets.token_hex(6)}.txt"
        try:
            config.write_atomic(self.path, self._code)
        except OSError:
            raise RetryableInputError("无法生成本机授权码，请检查配置目录权限。") from None

    def close(self):
        if self.path:
            self._code = None
            with suppress(OSError):
                self.path.unlink(missing_ok=True)

    async def submit(self, data: dict, *, save: bool):
        try:
            if self.path:
                code = _field(data, "code")
                valid = self._code and code.isascii() and secrets.compare_digest(code, self._code)
                if not valid:
                    raise TgError("本机授权码无效，请在运行设备上核对本页对应的授权文件。")
            if save and data.get("confirmed") is not True:
                raise TgError("请确认本次保存将影响共用该文件的所有账号。")
            changes = _changes(data, save=save)
            if save:
                _save(changes)
            else:
                await _check_connection(changes)
        except TgError as exc:
            raise RetryableInputError(str(exc)) from None
        except (OSError, UnicodeError):
            raise RetryableInputError("无法读写共享配置，请检查文件编码和目录权限。") from None
