"""批量登录只接收标签清单，逐个交给 Telegram 授权。"""

import asyncio
import io
import zipfile
import zlib
from collections import Counter
from pathlib import Path

from . import config
from .output import RetryableInputError, TgError
from .webflow import WebFlow, fail_task

MAX_LABELS = 50
MAX_TEXT = 16 * 1024
MAX_ZIP = 256 * 1024
RETRYABLE = {"pending", "active", "failed", "conflict"}


def automatic_labels(count: int, reserved: set[str]) -> list[str]:
    accounts = config.list_accounts()
    occupied = reserved.union(row["account"] for row in accounts["accounts"])
    occupied.add(accounts["current"])
    labels = []
    number = 1
    while len(labels) < count:
        label = f"账号-{number:03d}"
        if label not in occupied:
            labels.append(label)
        number += 1
    return labels


def normalize_labels(labels: list[str]) -> list[str]:
    if not 1 <= len(labels) <= MAX_LABELS:
        raise TgError(f"每批请提供 1 到 {MAX_LABELS} 个账号标签。")
    result = []
    for index, label in enumerate(labels, 1):
        try:
            result.append(config.normalize_account(label))
        except TgError as exc:
            raise TgError(f"第 {index} 个标签无效。{exc}") from exc
    return result


def read_labels(filename: str) -> list[str]:
    path = Path(filename).expanduser()
    if path.suffix.lower() not in {".zip", ".txt"} or not path.is_file():
        raise TgError("请选择本地 TXT 或 ZIP 清单文件。")
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_ZIP + 1)
        if len(data) > MAX_ZIP:
            raise TgError("清单文件不能超过 256 KiB。")
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if archive.namelist() != ["accounts.txt"]:
                    raise TgError("ZIP 根目录应仅包含一个 accounts.txt。")
                info = archive.getinfo("accounts.txt")
                methods = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                if info.flag_bits & 1 or info.compress_type not in methods:
                    raise TgError("请选择未加密的普通 ZIP（存储或 Deflate）。")
                with archive.open(info) as stream:
                    data = stream.read(MAX_TEXT + 1)
        if len(data) > MAX_TEXT:
            raise TgError("标签文本不能超过 16 KiB。")
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise TgError("请将标签文本另存为 UTF-8。") from None
    except (OSError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
        raise TgError("清单读取失败，请检查文件权限和 ZIP 格式。") from None
    return normalize_labels([line for line in lines if line.strip()])


def retry_labels(task: dict) -> list[str]:
    if task["operation"] != "login_batch":
        raise TgError("请提供批量登录任务编号。")
    if task["status"] in {"pending", "processing", "unknown"}:
        raise TgError("原批次仍在进行或结果未知，请先核对原任务状态。")
    labels = [row["account"] for row in task["items"] if row["status"] in RETRYABLE]
    if not labels:
        raise TgError("该批次没有失败或未完成的账号。")
    return labels


class BatchFlow:
    """同一网页一次只授权一个标签，进度中只保留标签和操作结果。"""

    def __init__(self, labels):
        self.items = []
        self.active = None
        self.login = None
        self.finished = asyncio.Event()
        self.result = None
        self.failure = None
        self.revision = 0
        if labels:
            self.load(labels)

    def load(self, labels):
        self.items = [{"account": name, "status": "pending"} for name in normalize_labels(labels)]
        self.check_labels()

    def check_labels(self):
        reserved = {row["account"] for row in config.list_accounts()["accounts"]}
        for row in self.items:
            if row["status"] not in {"pending", "conflict", "failed"}:
                continue
            label = row["account"]
            if label in reserved:
                row.update(status="conflict", message="标签已存在或重复，请改名或跳过。")
            elif row["status"] == "conflict":
                row.update(status="pending", message="")
            if row["status"] != "failed":
                row.pop("error", None)
            reserved.add(label)
        self.revision += 1

    def progress(self):
        counts = Counter(row["status"] for row in self.items)
        return {"items": self.items, "summary": {"total": len(self.items), **counts}}

    @property
    def view(self):
        if self.login and not self.result:
            return {**self.login.view, "batch": True}
        step = "batch" if self.items else "import"
        return {"batch": True, **(self.result or {"step": step}), **self.progress()}

    def finish(self, step, message):
        self.result = {"step": step, "message": message}
        self.finished.set()

    def conclude(self):
        counts = self.progress()["summary"]
        failed = counts.get("failed", 0)
        unknown = counts.get("unknown", 0)
        done = counts.get("completed", 0)
        skipped = counts["total"] - done - failed - unknown
        if (failed or unknown) and done:
            status = "partial"
        elif unknown:
            status = "unknown"
        elif failed:
            status = "failed"
        elif done:
            status = "completed"
        else:
            status = "skipped"
        message = f"已登录 {done} 个，跳过 {skipped} 个，失败 {failed} 个。"
        if unknown:
            message += f"另有 {unknown} 个结果未知，请先核对实际登录状态。"
        self.finish(status, message)

    async def close(self):
        if self.login:
            await self.login.close()
            result = self.login.view
            if self.login.finished.is_set():
                self.active.update(status=result["step"], message=result["message"])
                if self.login.failure is not None:
                    self.active["error"] = self.login.failure
            else:
                self.active.update(status="pending", message="")
            self.login = self.active = None
            self.check_labels()

    async def collect(self):
        # 扫码可在浏览器停止轮询时完成。
        if self.login and self.login.finished.is_set():
            await self.close()
            if all(row["status"] == "completed" for row in self.items):
                self.conclude()

    async def apply(self, action, value):
        try:
            if action == "cancel":
                await self.close()
                self.finish("cancelled", "批次已取消，已登录的账号已保存。")
            elif self.login:
                if action == "list":
                    await self.close()
                else:
                    await self.authorize(action, value)
            elif action in {"poll", "open"}:
                return
            elif action == "import" and not self.items:
                self.load([line for line in value.splitlines() if line.strip()])
            elif action == "finish" and self.items:
                if any(row["status"] in {"pending", "conflict"} for row in self.items):
                    raise TgError("请先登录或跳过待处理项。")
                self.conclude()
            else:
                await self.change_item(action, value)
        except TgError as exc:
            raise RetryableInputError(str(exc)) from exc

    async def change_item(self, action, value):
        index, _, label = value.partition(":")
        if not index.isascii() or not index.isdigit() or len(index) > 2:
            raise TgError("请重新选择账号。")
        if int(index) >= len(self.items):
            raise TgError("请重新选择账号。")
        row = self.items[int(index)]
        status = row["status"]
        if action == "rename" and status in RETRYABLE:
            row.update(account=config.normalize_account(label), status="pending", message="")
        elif action == "skip" and status in RETRYABLE:
            row.pop("error", None)
            row.update(status="skipped", message="已手动跳过。")
        elif action == "restore" and status == "skipped":
            row.update(status="pending", message="")
        elif action == "start" and status in {"pending", "failed"}:
            self.check_labels()
            if row["status"] == "conflict":
                return
            name = row["account"]
            snapshot = config.login_snapshot(name)
            if snapshot.get("legacy") or "user_id" in snapshot or snapshot.get("unknown"):
                raise TgError("该标签已经被占用，请改名。")
            snapshot["batch"] = True
            self.login = WebFlow(name, None, None, snapshot=snapshot)
            self.active = row
            row.pop("error", None)
            row.update(status="active", message="")
            await self.login.begin()
            return
        else:
            raise TgError("账号状态已更新，请核对列表。")
        self.check_labels()

    async def authorize(self, action, value):
        try:
            await self.login.apply(action, value)
        except RetryableInputError:
            raise
        except Exception as exc:
            fail_task(self.login, exc)
        await self.collect()
