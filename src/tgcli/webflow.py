"""临时页面的 Telegram 操作。每个任务独占一个连接。"""

import asyncio
import base64
from contextlib import suppress

import qrcode
from qrcode.image.svg import SvgPathImage
from telethon import errors
from telethon.sessions import StringSession

from . import config
from .auth import _seconds_until, prepare_login
from .client import build_client
from .output import RetryableInputError, TgError
from .web_config import ConnectionEditor, connection_summary


def qr_image(url: str) -> str:
    data = qrcode.make(url, image_factory=SvgPathImage).to_string()
    return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")


class WebFlow:
    def __init__(self, account, chat, user, session=None, snapshot=None, replace_account=False):
        self.account = account
        self.chat = chat
        self.user = user
        self.session = session
        self.snapshot = snapshot
        self.replace_account = replace_account
        self.editor = None
        self.client = None
        self.scanner = None
        self.view = {"step": "start"}
        self.finished = asyncio.Event()

    def finish(self, step, message):
        self.view = {"step": step, "message": message}
        self.finished.set()

    async def close(self):
        if self.editor:
            self.editor.close()
            self.editor = None
        if self.scanner:
            # 手机已经确认扫码时，等待身份核对和会话保存完成。
            if self.view["step"] != "saving":
                self.scanner.cancel()
            with suppress(asyncio.CancelledError):
                await self.scanner
            self.scanner = None
        if self.client:
            await self.client.disconnect()
            self.client = None

    async def connect(self):
        if not self.chat:
            summary = connection_summary()
            if summary["issues"]:
                self.view = {"step": "choose", "connection": summary}
                raise RetryableInputError("请先修复 API 或代理配置。")
            if not self.snapshot.get("batch"):
                self.snapshot = await prepare_login(
                    self.account, self.replace_account, expected_version=self.snapshot["version"]
                )
        values = config.connection_values()
        self.client = build_client(
            StringSession(self.session),
            *config.require_credentials(values),
            timeout=config.proxy_timeout(values),
        )
        self.client.tg_account = self.account
        await self.client.connect()

    async def save_login(self):
        user = await self.client.get_me()
        try:
            config.save_login(
                self.account, StringSession.save(self.client.session), user, self.snapshot
            )
        except (TgError, OSError) as exc:
            if not self.snapshot.get("batch"):
                raise
            # 仅登出这次新建但未保存的会话，保留原有账号。
            revoked = False
            with suppress(Exception):
                revoked = await asyncio.wait_for(self.client.log_out(), timeout=10)
            message = str(exc) if isinstance(exc, TgError) else "账号保存失败。"
            if not revoked:
                message += "请在 Telegram 设备管理中核对本次登录。"
            status = "duplicate" if isinstance(exc, config.DuplicateAccount) else "failed"
            self.finish(status, message)
            return
        self.finish("completed", f"账号 {self.account} 已登录，Telegram ID {user.id}。")

    async def scan(self, qr):
        try:
            while True:
                self.view = {"step": "qr", "image": qr_image(qr.url)}
                try:
                    await qr.wait(timeout=_seconds_until(qr))
                except asyncio.TimeoutError:
                    await qr.recreate()
                else:
                    self.view = {"step": "saving"}
                    await asyncio.wait_for(self.save_login(), timeout=45)
                    return
        except errors.SessionPasswordNeededError:
            self.view = {"step": "secret"}
        except TgError as exc:
            self.finish("failed", str(exc))
        except Exception:
            self.finish("failed", "扫码登录失败，请重新发起登录。")

    async def begin(self):
        if not self.chat:
            self.view = {"step": "choose", "connection": connection_summary()}
            return
        from .management import prepare_transfer

        await self.connect()
        info, self.source, self.recipient = await prepare_transfer(
            self.client, self.chat, self.user
        )
        self.view = {"step": "transfer", "target": info}

    async def apply(self, action: str, value: str | dict):
        step = self.view["step"]
        if action == "cancel":
            await self.close()
            if not self.finished.is_set():
                self.finish("cancelled", "操作已取消。")
        elif action == "open" and step == "start":
            await self.begin()
        elif action == "configure" and step == "choose":
            summary = connection_summary()
            self.editor = ConnectionEditor(remote=summary["remote"])
            self.view = {"step": "configure", "connection": summary}
            if self.editor.path:
                self.view["code_file"] = self.editor.path.name
        elif action in {"config_check", "config_save"} and step == "configure":
            await self.editor.submit(value, save=action == "config_save")
            if action == "config_save":
                await self.close()
                await self.begin()
                self.view["message"] = "共享配置已保存，请选择登录方式。"
        elif action == "back" and step in {"qr", "phone", "code", "configure"}:
            await self.close()
            if not self.finished.is_set():
                await self.begin()
        elif action == "qr" and step == "choose":
            await self.connect()
            qr = await self.client.qr_login()
            self.scanner = asyncio.create_task(self.scan(qr))
            # 先注册 Telegram 事件监听，再返回二维码。
            await asyncio.sleep(0)
        elif action == "phone" and step == "choose":
            self.view = {"step": "phone"}
        elif action == "submit" and value:
            await self.submit(step, value)
        elif action != "poll":
            raise RetryableInputError("操作状态已更新，请核对页面。")

    async def submit(self, step, value):
        try:
            if step == "phone":
                self.phone = value.strip()
                if not self.client:
                    await self.connect()
                await self.client.send_code_request(self.phone)
                self.view = {"step": "code"}
            elif step == "code":
                code = value.strip()
                if not code.isdigit():
                    raise RetryableInputError("请填写登录验证码。")
                await self.client.sign_in(self.phone, code)
                await self.save_login()
            elif step == "secret":
                await self.client.sign_in(password=value)
                await self.save_login()
            elif step == "transfer":
                from .management import transfer

                await transfer(self.client, self.source, self.recipient, value)
                self.finish("completed", "所有权已转让。")
            else:
                raise RetryableInputError("请检查当前操作步骤。")
        except errors.SessionPasswordNeededError:
            self.view = {"step": "secret"}
        except errors.PasswordHashInvalidError:
            raise RetryableInputError("两步验证密码错误，请重新输入。") from None
        except errors.PhoneNumberInvalidError:
            raise RetryableInputError("请检查手机号及国际区号。") from None
        except errors.PhoneCodeInvalidError:
            raise RetryableInputError("登录验证码错误，请重新输入。") from None
        except errors.PhoneCodeExpiredError:
            self.view = {"step": "phone"}
            raise RetryableInputError("验证码已过期，请重新获取。") from None
