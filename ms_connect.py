"""用已保存的微软正版令牌连接服务器，验证「正版账号进服」链路。

用法::

    python ms_connect.py                 # 用 auth.json 里的 host/port 作为目标
    python ms_connect.py <host> <port>   # 指定目标服务器

前置：先运行 ``python ms_login.py`` 生成 msauth.json。
"""

from __future__ import annotations

import json
import sys

from mcpseudo import Bot
from mcpseudo.auth import MOJANG_SESSION_ROOT, load_auth_config


def main() -> int:
    config = load_auth_config("auth.json")
    host = config["host"]
    port = config["port"]
    if len(sys.argv) >= 2:
        host = sys.argv[1]
    if len(sys.argv) >= 3:
        port = int(sys.argv[2])

    with open("msauth.json", "r", encoding="utf-8") as f:
        ms = json.load(f)

    auth_cfg = {
        "access_token": ms["access_token"],
        "profile": ms["profile"],
        "session_server": MOJANG_SESSION_ROOT,  # 用 Mojang 官方会话服
    }
    print(
        f"[ms] 目标 {host}:{port}  玩家 {ms['profile']['name']} (id={ms['profile']['id']})",
        flush=True,
    )
    bot = Bot(host, port, auth=auth_cfg)
    try:
        bot.connect(timeout=30)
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
