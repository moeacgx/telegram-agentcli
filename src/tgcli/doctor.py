"""按账号区分本地会话、连接配置和 Telegram 在线授权。"""

import asyncio

from . import agent_output, config, policy
from .client import run_with_client
from .output import TgError, json_pp

_MESSAGES = {
    "no_session": "没有本地会话",
    "local_error": "本地会话文件损坏或无法读取",
    "invalid_session": "本地会话格式无效",
    "config_error": "请检查 API 和代理配置",
    "network_error": "无法连接代理或 Telegram",
    "timeout": "连接或在线授权核对超时",
    "session_expired": "在线授权已失效，请重新登录",
    "permission_denied": "无权诊断该账号",
    "rate_limited": "Telegram 限流，请稍后重试",
    "server_error": "Telegram 服务暂时不可用",
    "telegram_error": "Telegram 拒绝了诊断请求",
    "diagnosis_error": "无法完成诊断",
}


def _failure(label: str, code: str, *, retry_after: int | None = None) -> dict:
    error = {
        "code": code,
        "retryable": code in {"network_error", "timeout", "rate_limited", "server_error"},
    }
    if code == "rate_limited" and retry_after is not None:
        error["retry_after"] = retry_after
    return {
        "account": label,
        "local": code not in {"no_session", "local_error"},
        # 未能联网或尚未核实身份时，不能把未知状态报成授权失效。
        "authorized": False if code == "session_expired" else None,
        "status": "error",
        "error": error,
    }


async def _authorized(label: str, session: str, values: dict) -> bool:
    async with run_with_client(
        None,
        account=label,
        session=session,
        connection=values,
        connection_retries=0,
        request_retries=0,
        raise_last_call_error=True,
        auto_reconnect=False,
        flood_sleep_threshold=0,
    ) as client:
        return bool(await client.get_me())


async def _diagnose_one(label: str) -> dict:
    try:
        session = config.load_session(label)
    except TgError as exc:
        return _failure(label, "no_session" if exc.kind == "no_session" else "local_error")
    except (OSError, UnicodeError):
        return _failure(label, "local_error")

    try:
        values = config.connection_values()
        timeout = config.proxy_timeout(values)
    except (TgError, OSError, UnicodeError):
        return _failure(label, "config_error")

    try:
        # 连接超时之外给在线身份核对留出固定时间，单个账号不会阻塞整批。
        authorized = await asyncio.wait_for(
            _authorized(label, session, values), timeout=timeout + 10
        )
    except Exception as exc:
        error = agent_output.classify(exc)
        code = error["code"] if error["code"] in _MESSAGES else "diagnosis_error"
        return _failure(label, code, retry_after=error.get("retry_after"))
    if not authorized:
        return _failure(label, "session_expired")
    return {"account": label, "local": True, "authorized": True, "status": "ok"}


async def diagnose(account: str | None = None, all_accounts: bool = False) -> dict:
    if all_accounts:
        if account is not None:
            raise TgError("--account 和 --all 只能选择一个。", code=2)
        rows = policy.visible_accounts(config.list_accounts())["accounts"]
        labels = [row["account"] for row in rows]
    else:
        label = config.select_account(account)
        policy.check_account(label)
        labels = [label]
    return {"accounts": [await _diagnose_one(label) for label in labels]}


async def cmd_doctor(args) -> None:
    result = await diagnose(args.account, args.all_accounts)
    if args.json:
        print(json_pp(result))
        return
    if not result["accounts"]:
        print("当前没有可诊断的账号。")
    for row in result["accounts"]:
        local = "有本地会话" if row["local"] else "无可用本地会话"
        error = row.get("error")
        state = _MESSAGES[error["code"]] if error else "在线授权有效"
        if error and "retry_after" in error:
            state = f"Telegram 限流，请在 {error['retry_after']} 秒后重试"
        print(f"{row['account']}　{local}　{state}")


def setup(sub, common) -> None:
    parser = sub.add_parser("doctor", parents=[common], help="检查本地会话、配置和在线授权")
    parser.add_argument("--all", dest="all_accounts", action="store_true", help="检查全部可见账号")
    parser.set_defaults(func=cmd_doctor)
