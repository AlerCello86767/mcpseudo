"""mcpseudo —— 无头 Minecraft Java 版客户端库。

支持协议版本 777（Minecraft 26.3），通过标准玩家协议连接服务器，
在无图形界面、无原版客户端的情况下执行聊天、移动、挖掘、放置等玩家行为。

快速开始::

    from mcpseudo import Bot

    bot = Bot("127.0.0.1", 25565, username="PyBot")
    bot.connect()
    bot.command("list")          # 执行 /list
    bot.chat("hello")            # 发送聊天
    bot.move_to(0, 64, 0)        # 小步移动
    bot.break_block((10, 64, 0))
    bot.place_block((10, 65, 0))
    for event in bot.poll_events():
        print(event.type, event.text)
    bot.disconnect()

注意：本库实现的是“协议层客户端”，服务器看到的就是一个普通玩家。
正版验证（online-mode=true）服务器可通过构造参数 auth={...} 接入
LittleSkin 等兼容 Yggdrasil 的认证站；离线服务器直接连接即可。
"""

from . import auth, protocol
from .auth import AuthError
from .bot import Bot, BotError, Disconnected, Event, LoginFailed, offline_uuid
from .connection import Connection, ping_server
from .buffer import PacketBuffer
from .server import ControlServer

__version__ = "0.1.0"

__all__ = [
    "Bot",
    "Event",
    "BotError",
    "LoginFailed",
    "Disconnected",
    "AuthError",
    "Connection",
    "ControlServer",
    "PacketBuffer",
    "ping_server",
    "offline_uuid",
    "protocol",
    "auth",
]
