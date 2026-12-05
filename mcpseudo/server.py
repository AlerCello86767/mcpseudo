"""TCP 远程控制服务端。

外部程序通过 TCP 连接发送「一行一个 JSON」指令控制 Bot，服务器每行回一条
JSON 回执。所有操作串行执行（一把锁），避免多指令并发发包冲突；``stop``
指令不走锁，可随时中止正在进行的移动。

请求格式::

    {"id": 1, "op": "look", "yaw": 90, "pitch": 0}
    {"op": "move_to", "x": 10, "y": 64, "z": 0}
    {"op": "get_inventory"}

回执格式::

    {"id": 1, "ok": true, "result": {...}}
    {"id": 2, "ok": false, "error": "KeyError: 'yaw'"}
"""

from __future__ import annotations

import json
import socket
import threading
import time

from .bot import Bot

__all__ = ["ControlServer"]


class ControlServer:
    def __init__(self, bot: Bot, host: str = "0.0.0.0", port: int = 12345, logger=print) -> None:
        self.bot = bot
        self.host = host
        self.port = port
        self._log = logger
        self._sock: socket.socket | None = None
        self._running = False
        self._thread: threading.Thread | None = None
        self._op_lock = threading.Lock()
        self._clients: list[socket.socket] = []

    # ------------------------------------------------------------------ 生命周期
    def start(self) -> "ControlServer":
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.host, self.port))
        server.listen(8)
        self._sock = server
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, name="mcbot-control", daemon=True)
        self._thread.start()
        self._log(f"[control] 监听 {self.host}:{self.port}")
        return self

    def serve_forever(self) -> None:
        if not self._running:
            self.start()
        try:
            while self._running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self) -> None:
        self._running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        for conn in list(self._clients):
            try:
                conn.close()
            except OSError:
                pass
        self._clients.clear()
        self._log("[control] 已停止")

    # ------------------------------------------------------------------ 连接处理
    def _accept_loop(self) -> None:
        while self._running and self._sock is not None:
            try:
                conn, addr = self._sock.accept()
            except OSError:
                break
            self._clients.append(conn)
            self._log(f"[control] 客户端接入 {addr[0]}:{addr[1]}")
            threading.Thread(
                target=self._client_loop, args=(conn, addr), name="mcbot-control-client", daemon=True
            ).start()

    def _client_loop(self, conn: socket.socket, addr) -> None:
        buffer = b""
        try:
            while self._running:
                data = conn.recv(65536)
                if not data:
                    break
                buffer += data
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    reply = self._handle_line(line)
                    conn.sendall((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if conn in self._clients:
                self._clients.remove(conn)
            self._log(f"[control] 客户端断开 {addr[0]}:{addr[1]}")

    def _handle_line(self, line: bytes) -> dict:
        try:
            request = json.loads(line.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001 - 明确回传任何解析错误
            return {"id": None, "ok": False, "error": f"无效 JSON: {exc}"}
        if not isinstance(request, dict):
            return {"id": None, "ok": False, "error": "请求必须是 JSON 对象"}
        request_id = request.get("id")
        try:
            result = self._dispatch(request)
            return {"id": request_id, "ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - 明确回传任何执行错误
            return {"id": request_id, "ok": False, "error": f"{type(exc).__name__}: {exc}"}

    # ------------------------------------------------------------------ 指令分派
    # 只读 / 无需独占的指令：不持 _op_lock，避免 move_to 执行期间被阻塞。
    # AI agent 需要边移动边观察，这里的并发读很关键。
    _CONCURRENT_OPS = frozenset(
        {
            "stop", "state", "observe", "events", "wait_event", "get_players",
            "get_inventory", "get_container", "get_entities", "disconnect",
        }
    )

    def _dispatch(self, request: dict) -> dict:
        op = request.get("op")
        if op == "stop":
            self.bot.stop_move()
            return {"stopped": True}
        if op in self._CONCURRENT_OPS:
            return self._run(op, request)
        with self._op_lock:
            return self._run(op, request)

    def _run(self, op, request: dict) -> dict:  # noqa: C901 - 指令分派，分支天然较多
        bot = self.bot
        if op == "state":
            return self._state()
        if op == "observe":
            return bot.observe()
        if op == "get_players":
            return {"players": bot.get_players()}
        if op == "events":
            return bot.get_events(
                since=int(request.get("since", 0)),
                limit=int(request.get("limit", 100)),
                types=self._parse_types(request.get("types")),
            )
        if op == "wait_event":
            timeout = request.get("timeout", 10.0)
            return bot.wait_event(
                since=int(request.get("since", 0)),
                timeout=None if timeout is None else float(timeout),
                types=self._parse_types(request.get("types")),
            )
        if op == "look":
            bot.look(float(request["yaw"]), float(request["pitch"]))
            return {"yaw": bot.yaw, "pitch": bot.pitch}
        if op == "look_at":
            bot.look_at(float(request["x"]), float(request["y"]), float(request["z"]))
            return {"yaw": bot.yaw, "pitch": bot.pitch}
        if op == "move_to":
            tx, ty, tz = float(request["x"]), float(request["y"]), float(request["z"])
            auto_jump = request.get("auto_jump", True)
            if isinstance(auto_jump, str):  # 兼容 "false" / "0" 这类字符串输入
                auto_jump = auto_jump.strip().lower() not in ("0", "false", "no", "off")
            reached = bot.move_to(
                tx,
                ty,
                tz,
                step=float(request.get("step", 0.28)),
                auto_jump=bool(auto_jump),
            )
            px, py, pz = bot.position
            distance = ((tx - px) ** 2 + (ty - py) ** 2 + (tz - pz) ** 2) ** 0.5
            return {"reached": reached, "position": list(bot.position), "distance": round(distance, 3)}
        if op == "select_slot":
            bot.select_slot(int(request["slot"]))
            return {"held_slot": bot.held_slot}
        if op == "use_item":
            bot.use_item(int(request.get("hand", 0)))
            return {"used": True}
        if op == "use_item_on":
            pos = (int(request["x"]), int(request["y"]), int(request["z"]))
            bot.place_block(pos, request.get("face", "up"), int(request.get("hand", 0)))
            return {"placed": True, "position": list(pos)}
        if op == "interact":
            bot.interact(int(request["entity_id"]), int(request.get("hand", 0)))
            return {"interacted": True, "entity_id": int(request["entity_id"])}
        if op == "attack":
            bot.attack(int(request["entity_id"]))
            return {"attacked": True, "entity_id": int(request["entity_id"])}
        if op == "swing":
            bot.swing()
            return {"swung": True}
        if op == "break_block":
            pos = (int(request["x"]), int(request["y"]), int(request["z"]))
            bot.break_block(pos, request.get("face", "up"), duration=float(request.get("duration", 0.2)))
            return {"broken": True, "position": list(pos)}
        if op == "get_inventory":
            return bot.get_inventory()
        if op == "get_container":
            return bot.get_container()
        if op == "click_slot":
            bot.click_slot(
                int(request["slot"]), int(request.get("button", 0)), int(request.get("mode", 0))
            )
            return {"clicked": int(request["slot"])}
        if op == "enter_main_city":
            entity_id = request.get("entity_id")
            ok = bot.enter_main_city(
                entity_id=int(entity_id) if entity_id is not None else None,
                menu_slot=int(request.get("slot", 4)),
            )
            return {"success": ok, "position": list(bot.position)}
        if op == "get_entities":
            return bot.get_entities()
        if op == "chat":
            bot.chat(str(request["message"]))
            return {"sent": True}
        if op == "command":
            bot.command(str(request["command"]))
            return {"sent": True}
        if op == "disconnect":
            bot.disconnect()
            return {"disconnected": True}
        raise ValueError(f"未知操作: {op}")

    @staticmethod
    def _parse_types(raw) -> list[str] | None:
        """事件类型过滤：接受列表、逗号分隔字符串或 None。"""
        if raw is None:
            return None
        if isinstance(raw, str):
            items = [part.strip() for part in raw.split(",")]
        elif isinstance(raw, (list, tuple)):
            items = [str(part).strip() for part in raw]
        else:
            raise ValueError("types 必须是数组或逗号分隔字符串")
        items = [item for item in items if item]
        return items or None

    def _state(self) -> dict:
        bot = self.bot
        return {
            "connected": bot.connected,
            "username": bot.username,
            "uuid": str(bot.uuid),
            "position": [round(v, 3) for v in bot.position],
            "yaw": round(bot.yaw, 3),
            "pitch": round(bot.pitch, 3),
            "on_ground": bot.on_ground,
            "health": bot.health,
            "food": bot.food,
            "saturation": round(bot.saturation, 3),
            "dimension": bot.dimension,
            "game_mode": bot.game_mode,
            "held_slot": bot.held_slot,
            "entity_id": bot.entity_id,
        }
