"""最小 TCP 控制客户端：演示向 12345 端口发指令并接收回执。

用法::

    python test_client.py '{"op":"state"}'
    python test_client.py '{"op":"look","yaw":90,"pitch":0}' '{"op":"get_inventory"}'
    python test_client.py            # 不带参数时跑内置演示序列
"""

from __future__ import annotations

import json
import socket
import sys

HOST = "127.0.0.1"
PORT = 12345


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
    commands = sys.argv[1:]
    if not commands:
        commands = [
            '{"op":"state"}',
            '{"op":"get_inventory"}',
            '{"op":"get_entities"}',
            '{"op":"look","yaw":90,"pitch":0}',
            '{"op":"use_item"}',
        ]

    with socket.create_connection((HOST, PORT), timeout=10) as sock:
        for raw in commands:
            request = json.loads(raw)
            reply = send(sock, request)
            print("→", json.dumps(request, ensure_ascii=False))
            print("←", json.dumps(reply, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
