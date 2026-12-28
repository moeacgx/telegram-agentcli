"""使用已安装的 tg 命令，默认将交互操作交给一次性网页。"""

import json
import os
import shutil
import subprocess
import sys
import time


def wait_for_page(tg, task_id):
    started = time.monotonic()
    deadline = started + 600
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            result = subprocess.run(
                [tg, "task-status", task_id],
                stdout=subprocess.PIPE,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                encoding="utf-8",
                timeout=min(remaining, 30),
                check=False,
            )
        except subprocess.TimeoutExpired:
            break
        if result.returncode:
            return result.returncode
        task = json.loads(result.stdout)
        if task.get("operation") == "login_batch":
            # 预留五分钟打开链接、三十分钟逐个授权和一分钟提交收尾。
            deadline = started + 2160
        if task["status"] not in {"pending", "processing"}:
            print(json.dumps(task, ensure_ascii=False))
            return 0 if task["status"] == "completed" else 1
        time.sleep(2)
    print(json.dumps({
        "task_id": task_id,
        "status": "unknown",
        "message": "等待超时，请用原任务编号查询并核对 Telegram 实际状态，避免重复提交。",
    }, ensure_ascii=False))
    return 1


def main(args):
    tg = shutil.which("tg")
    if not tg:
        sys.exit("请先安装 telegram-agentcli，并确保 tg 在 PATH 中。")
    if args[:1] == ["wait"]:
        if len(args) != 2:
            sys.exit("用法：telegram.py wait <任务编号>")
        return wait_for_page(tg, args[1])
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
    return subprocess.call([tg, *args])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
