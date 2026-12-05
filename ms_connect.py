"""用已保存的微软正版令牌连接服务器，验证「正版账号进服」链路。

用法::

    python ms_connect.py                     # 用 auth.json 里的 host/port
    python ms_connect.py <host> <port>       # 指定目标服务器
    python ms_connect.py --timeout 120       # 纯 Python 加密较慢时可调大
    python ms_connect.py --debug             # 打印收发包流，排查卡在哪一步

前置：先运行 ``python ms_login.py`` 生成 msauth.json。
"""

from __future__ import annotations

import argparse
import json

from mcpseudo import Bot
from mcpseudo.auth import MOJANG_SESSION_ROOT, load_auth_config
from mcpseudo.crypto import cfb8_backend_name


def main() -> int:
    parser = argparse.ArgumentParser(description="用正版令牌进服测试")
    parser.add_argument("host", nargs="?", help="目标地址（默认取 auth.json）")
    parser.add_argument("port", nargs="?", type=int, help="目标端口（默认取 auth.json）")
    parser.add_argument("--timeout", type=float, default=60.0, help="进服超时秒数")
    parser.add_argument("--debug", action="store_true", help="打印收发包流")
    args = parser.parse_args()

    config = load_auth_config("auth.json")
    host = args.host or config["host"]
    port = args.port or config["port"]

    with open("msauth.json", "r", encoding="utf-8") as f:
        ms = json.load(f)

    auth_cfg = {
        "access_token": ms["access_token"],
        "profile": ms["profile"],
        "session_server": MOJANG_SESSION_ROOT,
    }
    print(f"[ms] AES/CFB8 后端: {cfb8_backend_name()}", flush=True)
    print(
        f"[ms] 目标 {host}:{port}  玩家 {ms['profile']['name']} (id={ms['profile']['id']})",
        flush=True,
    )
    bot = Bot(host, port, auth=auth_cfg, debug=args.debug)
    try:
        bot.connect(timeout=args.timeout)
    except Exception as exc:  # noqa: BLE001 - 打印失败原因便于判断
        print(f"[ms] 进服失败: {type(exc).__name__}: {exc}", flush=True)
        print(f"[ms] disconnect_reason: {bot.disconnect_reason}", flush=True)
        return 1

    print(
        f"[ms] 进服成功: {bot.username} uuid={bot.uuid} "
        f"dim={bot.dimension} pos={bot.position} mode={bot.game_mode}",
        flush=True,
    )
    bot.disconnect()
    print("[ms] 已正常断开", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
