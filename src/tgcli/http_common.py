"""本机 HTTP 服务共用的鉴权与端口参数。"""

import argparse
import secrets


def header_authorized(scope, expected: bytes) -> bool:
    for key, value in scope.get("headers", []):
        if key.lower() != b"authorization":
            continue
        parts = value.strip().split(None, 1)
        if (
            len(parts) == 2
            and parts[0].lower() == b"bearer"
            and secrets.compare_digest(parts[1].strip(), expected)
        ):
            return True
    return False


def port_arg(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("端口必须是整数") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 1-65535 之间")
    return port
