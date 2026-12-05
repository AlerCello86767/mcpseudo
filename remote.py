"""远程控制入口：登录游戏并启动 TCP 控制服务端。

用法::

    python remote.py                 # 用 auth.json 的账号连接 auth.json 的服务器，监听 12345
    python remote.py --ms            # 用 msauth.json 的微软正版账号登录（走 Mojang 会话服）
    python remote.py --port 12345    # 指定控制端口
    python remote.py --host 0.0.0.0  # 指定监听地址（默认 0.0.0.0，局域网可连）

然后用 test_client.py 或任意 TCP 客户端（一行一个 JSON）发指令。
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from mcpseudo import Bot, ControlServer
from mcpseudo.auth import MOJANG_SESSION_ROOT, load_auth_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Minecraft 远程控制服务端")
    parser.add_argument("--config", default="auth.json", help="服务器/账号配置（默认 auth.json）")
    parser.add_argument("--host", default="0.0.0.0", help="控制服务监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=12345, help="控制服务监听端口（默认 12345）")
    parser.add_argument("--timeout", type=float, default=60.0, help="进服超时秒数（纯 Python 加密较慢，可调大）")
    parser.add_argument(
        "--ms",
        action="store_true",
        help="使用 msauth.json 的微软正版账号登录（走 Mojang 官方会话服）",
    )
    parser.add_argument("--ms-file", default="msauth.json", help="微软令牌文件（默认 msauth.json）")
    parser.add_argument(
        "--whitelist",
        default="",
        help="允许私聊发指令的白名单玩家，逗号分隔（默认读取配置 command_whitelist）",
    )
    parser.add_argument(
        "--no-chat-log",
        action="store_true",
        help="关闭聊天打印（默认会打印收到的所有聊天/私聊原文，便于查看 /msg 格式）",
    )
    args = parser.parse_args()

    cfg = load_auth_config(args.config)

    if args.ms:
        with open(args.ms_file, "r", encoding="utf-8") as f:
            ms = json.load(f)
        auth_cfg = {
            "access_token": ms["access_token"],
            "profile": ms["profile"],
            "session_server": MOJANG_SESSION_ROOT,
        }
        print(f"[remote] 使用微软正版账号: {ms['profile'].get('name')}", flush=True)
    else:
        auth_cfg = cfg.get("auth")

    raw_whitelist = args.whitelist or ",".join(cfg.get("command_whitelist") or [])
    whitelist = {name.strip() for name in raw_whitelist.split(",") if name.strip()}
    bot = Bot(
        cfg["host"],
        cfg["port"],
        auth=auth_cfg,
        command_whitelist=whitelist,
        log_chat=not args.no_chat_log,
    )
    print(f"[remote] 连接 {cfg['host']}:{cfg['port']} ...", flush=True)
    print(f"[remote] 私聊指令白名单: {sorted(whitelist) or '（空，已禁用）'}", flush=True)
    print(f"[remote] 聊天打印: {'开' if not args.no_chat_log else '关'}", flush=True)
    try:
        bot.connect(timeout=args.timeout)
    except Exception as exc:  # noqa: BLE001 - 打印后退出，便于排查
        print(f"[remote] 连接失败: {exc}", file=sys.stderr, flush=True)
        return 1

    print(
        f"[remote] 已进入游戏: {bot.dimension} {bot.position} 模式={bot.game_mode}",
        flush=True,
    )

    server = ControlServer(bot, host=args.host, port=args.port)
    try:
        server.start()
        print("[remote] 控制服务已启动，Ctrl+C 退出", flush=True)
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[remote] 正在退出 ...", flush=True)
    finally:
        server.stop()
        bot.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
