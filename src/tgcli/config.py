"""Configuration: .env precedence, proxy tuple, session persistence."""

import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path

from dotenv import dotenv_values

from .output import TgError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_BASE = Path.home() / ".config" / "telegram-agentcli"
_override = os.getenv("TG_CONFIG_FILE")
ENV_FILE = Path(_override).expanduser().resolve() if _override else _BASE / ".env"
STATE_DIR = ENV_FILE.with_name(ENV_FILE.name + ".tg") if _override else _BASE
LEGACY_ALIAS_FILE = None if _override else Path.home() / ".config" / "tg" / "aliases.json"
_DEFAULT = STATE_DIR / "current"
_PREFIX = "TELEGRAM_SESSION_STRING"
_DEFAULT_API_ID = 6
_DEFAULT_API_HASH = "eb06d4abfb49dc3eeb1aeb98ae0f581e"


def _settings():
    # 兼容旧源码安装的配置。禁止自动加载调用方项目的 .env。
    values = {}
    if not _override and Path(__file__).resolve().parent == PROJECT_ROOT / "src" / "tgcli":
        values.update(dotenv_values(PROJECT_ROOT / ".env"))
    values.update(dotenv_values(ENV_FILE))
    return values


for _key, _value in _settings().items():
    # 会话独立读取，避免网页子进程把配置文件里的会话误认为系统固定值。
    if (
        _key.startswith(("TELEGRAM_", "TG_"))
        and not _key.startswith(_PREFIX)
        and _key != "TG_CONFIG_FILE"
        and _value
    ):
        os.environ.setdefault(_key, _value)


def require_credentials() -> tuple[int, str]:
    """自定义凭据必须成对提供，两项均为空时使用内置配置。"""
    raw_id = os.environ.get("TELEGRAM_API_ID", "").strip()
    api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not raw_id and not api_hash:
        return _DEFAULT_API_ID, _DEFAULT_API_HASH
    if not raw_id or not api_hash:
        raise TgError(
            "自定义 API 需要同时填写 TELEGRAM_API_ID 和 TELEGRAM_API_HASH。",
            "将两项都留空即可使用内置 API。",
            code=2,
        )
    if not re.fullmatch(r"[0-9]{1,10}", raw_id) or not 0 < int(raw_id) <= 2**31 - 1:
        raise TgError("TELEGRAM_API_ID 需要填写有效的正整数。", code=2)
    return int(raw_id), api_hash


def build_proxy() -> tuple | None:
    """Build the telethon proxy tuple from TELEGRAM_PROXY_* vars.

    Telethon tuple form: (type, addr, port[, rdns, username, password]).
    NOTE: the 4th element is rdns, NOT username.
    """
    ptype = os.environ.get("TELEGRAM_PROXY_TYPE", "").strip().lower()
    host = os.environ.get("TELEGRAM_PROXY_HOST", "").strip()
    port = os.environ.get("TELEGRAM_PROXY_PORT", "").strip()
    if not (ptype or host or port):
        return None
    if not (ptype and host and port):
        raise TgError(
            "请同时设置 TELEGRAM_PROXY_TYPE、TELEGRAM_PROXY_HOST 和 TELEGRAM_PROXY_PORT。", code=2
        )
    user = os.environ.get("TELEGRAM_PROXY_USERNAME", "").strip()
    pw = os.environ.get("TELEGRAM_PROXY_PASSWORD", "").strip()
    rdns_raw = os.environ.get("TELEGRAM_PROXY_RDNS", "true").strip().lower()
    rdns = rdns_raw not in ("0", "false", "no")
    try:
        port_int = int(port)
    except ValueError:
        raise TgError(f"TELEGRAM_PROXY_PORT must be an integer, got: {port}", code=2) from None
    if user:
        return (ptype, host, port_int, rdns, user, pw)
    return (ptype, host, port_int)


def normalize_account(label: str) -> str:
    label = label.strip().lower()
    if not re.fullmatch(r"\w[\w-]{0,63}", label):
        raise TgError("账号名需为 1 到 64 个字母、汉字、数字或下划线，内部可用短横线。", code=2)
    return label


def select_account(account: str | None = None) -> str:
    if account is not None:
        return normalize_account(account)
    try:
        return normalize_account(_DEFAULT.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "default"


def session_env_var(account: str) -> str:
    return _PREFIX if account == "default" else f"{_PREFIX}_{account.upper()}"


def _account_file(account: str) -> Path:
    return STATE_DIR / "accounts" / f"account-{normalize_account(account)}.json"


def account_lock(account: str):
    # CLI 和网页可能在不同进程中同时保存。只锁住本地核对和写入，关闭文件即释放。
    path = _account_file(account).with_suffix(".lock")
    return _file_lock(path, f"账号 {account} 正在更新，请核对后重试。")


@contextmanager
def _file_lock(path: Path, message: str, *, wait: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                stream.seek(0)
                mode = msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK
                msvcrt.locking(stream.fileno(), mode, 1)
            else:
                import fcntl

                mode = fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB
                fcntl.flock(stream, mode)
        except OSError as exc:
            raise TgError(message) from exc
        yield


def batch_lock():
    # 只在本地分配标签和保存身份时持有，等待其他进程完成同一段操作。
    return _file_lock(STATE_DIR / "batch.lock", "其他批次正在更新，请稍后重试。", wait=True)


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            stream.write(text)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _record(account: str, settings=None) -> dict:
    key = session_env_var(account)
    value = os.getenv(key, "").strip()
    if value:
        return {"session": value, "external": True}
    try:
        record = json.loads(_account_file(account).read_text(encoding="utf-8"))
        if record == {}:
            return record
        if not isinstance(record, dict) or not isinstance(record.get("session"), str):
            raise ValueError("会话记录格式错误")
        if not record["session"].strip() or type(record.get("user_id")) is not int:
            raise ValueError("缺少会话或用户 ID")
        if record.get("username") is not None and not isinstance(record["username"], str):
            raise ValueError("用户名格式错误")
        return record
    except FileNotFoundError:
        values = _settings() if settings is None else settings
        return {"session": (values.get(key) or "").strip()}
    except ValueError as exc:
        raise TgError(f"账号 {account} 的会话文件损坏，请重新登录。") from exc


def ensure_login_allowed(account: str) -> None:
    key = session_env_var(account)
    if os.getenv(key, "").strip():
        raise TgError(f"账号 {account} 由环境变量 {key} 固定，请用另一个账号名登录。")


def login_snapshot(account: str) -> dict:
    """记录发起登录时的文件版本，旧配置仅在内存中参与身份核对。"""
    ensure_login_allowed(account)
    try:
        raw = _account_file(account).read_bytes()
    except FileNotFoundError:
        legacy = (_settings().get(session_env_var(account)) or "").strip()
        return {"version": "env-" + hashlib.sha256(legacy.encode()).hexdigest(), "legacy": legacy}
    snapshot = {"version": hashlib.sha256(raw).hexdigest()}
    try:
        record = json.loads(raw)
    except ValueError:
        record = None
    if record == {}:
        return snapshot
    if isinstance(record, dict) and type(record.get("user_id")) is int:
        snapshot["user_id"] = record["user_id"]
    else:
        snapshot["unknown"] = True
    return snapshot


class DuplicateAccount(TgError):
    """批量登录时发现相同的 Telegram 身份。"""


def save_login(account: str, session: str, user, snapshot: dict) -> None:
    if not session or not user:
        raise TgError("无法确认登录身份，请重新登录。")
    expected = snapshot.get("user_id")
    if expected is not None and user.id != expected:
        raise TgError(
            f"账号 {account} 已绑定 Telegram ID {expected}，本次登录 ID 为 {user.id}。"
            f"请使用新标签，或确认替换后执行 tg login --account {account} --replace-account。"
        )
    record = {"session": session, "user_id": user.id, "username": user.username}
    # 不同批次可能同时登录同一身份，串行完成去重和写入。
    identity_lock = batch_lock() if snapshot.get("batch") else nullcontext()
    with account_lock(account), identity_lock:
        if login_snapshot(account)["version"] != snapshot["version"]:
            raise TgError(f"登录期间账号 {account} 已发生变化，请重新核对后再登录。")
        if snapshot.get("batch"):
            for row in list_accounts()["accounts"]:
                if row.get("user_id") == user.id:
                    raise DuplicateAccount(f"同一账号已绑定到 {row['account']}，已跳过。")
        write_atomic(_account_file(account), json.dumps(record, ensure_ascii=False))


def clear_login(account: str, session: str) -> None:
    if os.getenv(session_env_var(account), "").strip():
        return
    # 空记录遮蔽已注销的旧配置，避免下次又加载旧会话。
    with account_lock(account):
        if _record(account).get("session") == session:
            write_atomic(_account_file(account), "{}")


def load_session(account: str | None = None) -> str:
    label = select_account(account)
    session = _record(label).get("session")
    if not session:
        raise TgError(f"账号 {label} 尚未登录。", f"tg login --web --account {label}", code=2)
    return session


def list_accounts() -> dict:
    settings = _settings()
    labels = {"default"}
    for key in set(settings) | set(os.environ):
        if key.startswith(_PREFIX + "_"):
            label = key[len(_PREFIX) + 1 :]
            if re.fullmatch(r"\w[\w-]{0,63}", label):
                labels.add(normalize_account(label))
    for path in (STATE_DIR / "accounts").glob("account-*.json"):
        labels.add(path.stem.removeprefix("account-"))
    current = select_account()
    rows = []
    for label in sorted(labels):
        try:
            record = _record(label, settings)
        except (TgError, OSError) as exc:
            message = str(exc) if isinstance(exc, TgError) else "无法读取会话文件，请检查文件权限。"
            rows.append({"account": label, "current": label == current, "error": message})
            continue
        if record.get("session"):
            rows.append(
                {
                    "account": label,
                    "current": label == current,
                    "user_id": record.get("user_id"),
                    "username": record.get("username"),
                    "external": bool(record.get("external")),
                }
            )
    return {"current": current, "accounts": rows}


def set_default(account: str) -> None:
    write_atomic(_DEFAULT, normalize_account(account))
