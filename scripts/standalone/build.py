"""在目标系统上冻结入口、生成压缩包并检查解压后的内容。"""

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADMIN = ROOT / "src" / "tgcli" / "admin"
SKILL = ROOT / "skills" / "telegram-agent"
SUFFIX = ".exe" if os.name == "nt" else ""


def native_target() -> str:
    system = {"win32": "windows", "linux": "linux", "darwin": "macos"}[sys.platform]
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}
    return f"{system}-{arch[platform.machine().lower()]}"


def freeze(work: Path, name: str) -> Path:
    # 在临时目录中生成 spec、缓存和运行库，只把安装包及校验文件交给发布流程。
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onedir",
            "--name=tg",
            "--noupx",
            "--python-option=X utf8",
            f"--paths={SKILL / 'scripts'}",
            f"--add-data={ADMIN}{os.pathsep}tgcli/admin",
            "--copy-metadata=mcp",
            "--collect-data=jsonschema_specifications",
            "--collect-submodules=uvicorn",
            "--hidden-import=anyio._backends._asyncio",
            str(Path(__file__).resolve().with_name("entry.py")),
        ],
        cwd=work,
        check=True,
    )
    bundle = (work / "dist" / "tg").rename(work / name)
    # 四个入口共享 _internal，使用独立文件名让子进程也能识别启动命令。
    for command in ("tg-mcp", "tg-api", "tg-skill"):
        shutil.copy2(bundle / f"tg{SUFFIX}", bundle / f"{command}{SUFFIX}")
    shutil.copy2(ROOT / "LICENSE", bundle)
    shutil.copy2(ROOT / "docs" / "standalone.md", bundle / "README.md")
    return bundle


def bundle_skill(bundle: Path) -> None:
    # 共用仓库里的技能规则和示例，只替换安装包中的启动方式。
    guide = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    guide = re.sub(
        r"^需要 Python .*scripts/telegram\.py.*$",
        "运行 PATH 中的 tg-skill。它自动调用同目录的 tg，支持 TG_CONFIG_FILE。",
        guide,
        flags=re.MULTILINE,
    )
    guide = guide.replace("python <技能目录>/scripts/telegram.py", "tg-skill")
    target = bundle / "skills" / SKILL.name
    (target / "agents").mkdir(parents=True)
    (target / "SKILL.md").write_text(guide, encoding="utf-8")
    shutil.copy2(SKILL / "agents" / "openai.yaml", target / "agents")


def smoke_check(archive: Path, name: str, release: str, work: Path) -> None:
    # 在包外执行，隔离开发环境中的 tg、Python 和账号配置。
    unpacked = work / "unpacked"
    shutil.unpack_archive(archive, unpacked)
    bundle = unpacked / name
    env = {**os.environ, "PATH": str(unpacked), "TG_CONFIG_FILE": str(unpacked / "check.env")}

    def run(command: str, *args: str) -> str:
        result = subprocess.run(
            [bundle / f"{command}{SUFFIX}", *args],
            cwd=unpacked,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            encoding="utf-8",
            check=True,
        )
        return result.stdout.strip()

    for command in ("tg", "tg-skill"):
        if run(command, "--version") != f"tg {release}":
            raise RuntimeError(f"{command} 版本与项目版本 {release} 不一致。")
    for command, marker in (
        ("tg", "--account"),
        ("tg-mcp", "--transport"),
        ("tg-api", "tg-api"),
        ("tg-skill", "--account"),
    ):
        if marker not in run(command, "--help"):
            raise RuntimeError(f"{command} 帮助缺少 {marker}。")

    guide = (bundle / "skills" / SKILL.name / "SKILL.md").read_text(encoding="utf-8")
    if "scripts/telegram.py" in guide or "tg-skill " not in guide:
        raise RuntimeError("请核对 SKILL.md 中的独立启动命令。")

    assets = bundle / "_internal" / "tgcli" / "admin"
    for command in ("tg", "tg-mcp"):
        if not assets.samefile(run(command, "--internal-web", "--asset-dir")):
            raise RuntimeError(f"{command} 未使用包内管理员网页资源。")
    for source in ADMIN.rglob("*"):
        if source.is_file():
            data = (assets / source.relative_to(ADMIN)).read_bytes()
            if not data or data != source.read_bytes():
                raise RuntimeError(f"管理员网页资源异常：{source.name}")
    print(f"{name} 版本、入口和管理员网页资源检查通过。")


def main() -> None:
    release = version("telegram-agentcli")
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        tag = os.environ["GITHUB_REF_NAME"]
        if tag != f"v{release}":
            raise RuntimeError(f"发布标签 {tag} 与项目版本 v{release} 不一致。")
    name = f"telegram-agentcli-{release}-{native_target()}"
    output = ROOT / "dist" / "standalone"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        bundle = freeze(work, name)
        bundle_skill(bundle)
        # Unix 的 tar 包保留可执行权限和运行库的符号链接。
        archive_format = "zip" if os.name == "nt" else "gztar"
        archive = Path(shutil.make_archive(str(output / name), archive_format, work, name))
        smoke_check(archive, name, release, work)

    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    checksum = output / f"{archive.name}.sha256"
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")


if __name__ == "__main__":
    # Windows 的重定向输出可能使用 cp1252，构建日志统一用 UTF-8 输出中文。
    sys.stdout.reconfigure(encoding="utf-8")
    main()
