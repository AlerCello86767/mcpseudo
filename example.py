"""mcpseudo 示例：从 auth.json 读取服务器地址与 LittleSkin 登录信息后连接。

auth.json 已加入 .gitignore，不会被提交进仓库。
离线服可删除 auth.json 里的 "auth" 字段；按 Ctrl+C 退出。
"""

import time

from mcpseudo import Bot
from mcpseudo.auth import load_auth_config

cfg = load_auth_config("auth.json")

with Bot(cfg["host"], cfg["port"], auth=cfg.get("auth")) as bot:
    print("已进入游戏:", bot.dimension, bot.game_mode, "坐标:", bot.position)
    bot.on("chat", lambda event: print("[聊天]", event.text))

    print("每 1 秒发送一次 hello，按 Ctrl+C 退出")
    try:
        while True:
            try:
                bot.chat("hello")
            except Exception as exc:  # 单条发送失败不中断循环
                print("[发送失败]", exc)
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n已退出")
