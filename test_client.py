"""交互式 TCP 控制客户端。

连接远程控制服务（默认 127.0.0.1:12345），在命令行里逐条输入指令并即时看回执。

用法::

    python test_client.py                 # 连 127.0.0.1:12345
    python test_client.py 192.168.1.10 12345

输入说明：
- 简写指令：``state`` / ``move_to 10 64 0`` / ``look 90 0`` / ``chat 你好`` …
- 任何以 ``{`` 开头的输入按原始 JSON 发送，例如 ``{"op":"look","yaw":90,"pitch":0}``
- ``help`` 查看指令表；``quit`` / ``exit`` / ``q`` 退出
"""

from __future__ import annotations

import json
import socket
import sys

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 12345

# op -> 位置参数列表（按顺序）
PARAMS = {
    "state": [],
    "observe": [],
    "get_players": [],
    "events": ["since", "limit"],
    "wait_event": ["since", "timeout"],
    "look": ["yaw", "pitch"],
    "look_at": ["x", "y", "z"],
    "move_to": ["x", "y", "z", "step"],
    "stop": [],
    "select_slot": ["slot"],
    "use_item": ["hand"],
    "use_item_on": ["x", "y", "z", "face", "hand"],
    "interact": ["entity_id", "hand"],
    "attack": ["entity_id"],
    "swing": [],
    "break_block": ["x", "y", "z", "face", "duration"],
    "get_inventory": [],
    "get_container": [],
    "click_slot": ["slot", "button", "mode"],
    "enter_main_city": [],
    "get_entities": [],
    "chat": ["message"],
    "command": ["command"],
    "disconnect": [],
}

HELP = """\
可用指令（简写或原始 JSON 均可）：
  state                         查看状态
  observe                       完整观察快照（自身/玩家/实体/背包/最近聊天）
  get_players                   查看 Tab 玩家列表
  events [since] [limit]        按游标增量读事件（不消费）
  wait_event [since] [timeout]  阻塞等待新事件
  look <yaw> <pitch>            设置朝向
  look_at <x> <y> <z>           看向某点
  move_to <x> <y> <z> [step]    走到坐标（step 默认 0.28）
  stop                          停止移动
  select_slot <0-8>             切换快捷栏
  use_item [hand]               右键
  use_item_on <x> <y> <z> [face] [hand]   右键方块
  interact <entity_id> [hand]   右键实体
  attack <entity_id>            左键实体
  swing                         空挥
  break_block <x> <y> <z> [face] [duration]  挖掘方块
  get_inventory                 查看背包
  get_container                 查看已打开容器（箱子）内容
  click_slot <slot> [button] [mode]  点击容器槽位（mode 0=左键/1=Shift/2=交换/4=丢弃）
  enter_main_city               一键进主城（点传送菜单 NPC→按钮）
  get_entities                  查看附近实体
  chat <文本...>                 发言
  command <命令...>              执行命令（不带 /）
  disconnect                    让 bot 退出游戏
  <原始JSON>                     例如 {"op":"look","yaw":90,"pitch":0}
  help / quit                   帮助 / 退出
"""


def build_request(line: str) -> dict | None:
    """把一行输入转成请求 dict；空行返回 None。"""
    text = line.strip()
    if not text:
        return None
    if text.startswith("{"):
        return json.loads(text)  # 原始 JSON
    parts = text.split()
    op = parts[0]
    args = parts[1:]
    spec = PARAMS.get(op)
    if spec is None:
        raise ValueError(f"未知指令: {op}（输入 help 查看）")
    request: dict = {"op": op}
    if op in ("chat", "command"):
        if args:
            request[spec[0]] = " ".join(args)
    else:
        for name, value in zip(spec, args):
            request[name] = value
    return request


def send(sock: socket.socket, request: dict) -> dict:
    sock.sendall((json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8"))
    buffer = b""
    while b"\n" not in buffer:
        data = sock.recv(65536)
        if not data:
            raise ConnectionError("服务端已关闭连接")
        buffer += data
    line = buffer.split(b"\n", 1)[0]
    return json.loads(line.decode("utf-8"))


def main() -> int:
    host = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_HOST
    port = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_PORT
    try:
        sock = socket.create_connection((host, port), timeout=10)
    except OSError as exc:
        print(f"连接 {host}:{port} 失败: {exc}")
        return 1

    print(f"已连接 {host}:{port}（输入 help 查看指令，quit 退出）")
    try:
        while True:
            try:
                line = input("mcbot> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if line.strip().lower() in ("quit", "exit", "q"):
                break
            if line.strip().lower() in ("help", "?", "h"):
                print(HELP)
                continue
            try:
                request = build_request(line)
            except (ValueError, json.JSONDecodeError) as exc:
                print(f"输入错误: {exc}")
                continue
            if request is None:
                continue
            try:
                reply = send(sock, request)
            except (OSError, ConnectionError) as exc:
                print(f"发送失败/连接断开: {exc}")
                break
            print(json.dumps(reply, ensure_ascii=False))
    finally:
        sock.close()
        print("已断开")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
