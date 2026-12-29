"""使用已安装的 tg 命令，默认将交互操作交给一次性网页。"""

import json
import os
import shutil
import subprocess
import sys
import time


def problem(machine, message, code, **data):
    if not machine:
        sys.exit(message)
    error = {"code": code, "message": message, "retryable": False, **data}
    print(json.dumps({"version": 1, "status": "error", "error": error}, ensure_ascii=False))
    return 1


def wait_for_page(tg, task_id, machine=False):
    started = time.monotonic()
    deadline = started + 600
    command = [tg, "--agent", "task-status", task_id]
    if machine:
        command.append("--json-v1")
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                encoding="utf-8",
                timeout=min(remaining, 30),
                check=False,
            )
        except subprocess.TimeoutExpired:
            break
        if result.returncode:
            if result.stdout:
                print(result.stdout, end="")
            return result.returncode
        payload = json.loads(result.stdout)
        task = payload["data"] if machine else payload
        if task.get("operation") == "login_batch":
            # 预留五分钟打开链接、三十分钟逐个授权和一分钟提交收尾。
            deadline = started + 2160
        if task["status"] not in {"pending", "processing"}:
            print(json.dumps(payload, ensure_ascii=False))
            return 0 if task["status"] == "completed" else 1
        time.sleep(2)
    if machine:
        return problem(
            True, "等待超时，请用原任务编号核对结果。", "write_unknown", task_id=task_id
        )
    print(json.dumps({
        "task_id": task_id,
        "status": "unknown",
        "message": "等待超时，请用原任务编号查询并核对 Telegram 实际状态，避免重复提交。",
    }, ensure_ascii=False))
    return 1


def main(args):
    boundary = args.index("--") if "--" in args else len(args)
    machine = "--json-v1" in args[:boundary]
    if machine and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in args[:boundary] if a != "--json-v1"] + args[boundary:]
    tg = shutil.which("tg")
    if not tg:
        return problem(machine, "请先安装 telegram-agentcli，确保能找到 tg。", "config_error")
    if args[:1] == ["wait"]:
        if len(args) != 2:
            entry = "tg-skill" if getattr(sys, "frozen", False) else "telegram.py"
            return problem(machine, f"用法：{entry} wait <任务编号>", "invalid_request")
        return wait_for_page(tg, args[1], machine)
    # 与 tg 同时支持命令前、命令后的 --account。
    position = 0
    if args[:1] == ["--account"]:
        position = 2
    elif args and args[0].startswith("--account="):
        position = 1
    command = args[position] if len(args) > position else None
    modes = {
        "login": {"--web", "--qr", "--phone"},
        "transfer-owner": {"--web", "--dry-run", "--confirm", "--2fa-stdin"},
    }
    if command in modes:
        flags = {arg.split("=", 1)[0] for arg in args[position + 1 :]}
        if not modes[command].intersection(flags):
            args.insert(position + 1, "--web")
    options = ["--agent"]
    if machine:
        options.append("--json-v1")
    return subprocess.call([tg, *options, *args])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
