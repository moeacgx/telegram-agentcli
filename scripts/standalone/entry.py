"""独立安装包的命令入口。"""

import os
import sys
from pathlib import Path


def main():
    executable = Path(sys.executable)
    command = executable.stem.lower()
    args = sys.argv[1:]

    # CLI 和 MCP 都用当前可执行文件拉起网页子进程，任务参数由网页入口读取。
    if command in {"tg", "tg-mcp"} and args[:1] == ["--internal-web"]:
        from tgcli.web import ASSETS, main as web_main

        # 构建时从冻结进程读取实际资源目录，无需启动服务或创建登录任务。
        if args[1:] == ["--asset-dir"]:
            print(ASSETS)
            return 0
        return web_main()

    if command == "tg-mcp":
        from tgcli import mcp_server

        return mcp_server.main()

    if command == "tg-api":
        from tgcli import folder_api

        return folder_api.main()

    if command == "tg-skill":
        # 让技能脚本通过 shutil.which 找到同一安装包里的 tg。
        os.environ["PATH"] = str(executable.parent) + os.pathsep + os.environ.get("PATH", "")
        if os.name == "nt":
            os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
        import telegram

        return telegram.main(args)

    from tgcli import cli

    return cli.main(args)


if __name__ == "__main__":
    sys.exit(main())
