"""无头 Minecraft 客户端（Bot）。

用法示例::

    from mcpseudo import Bot

    bot = Bot("127.0.0.1", 25565, username="PyBot")
    bot.connect()
    bot.command("list")
    bot.chat("hello from python")
    bot.move_to(0, 64, 0)
    bot.disconnect()

所有玩家行为都以服务端数据包形式发送，服务端会把它当作正常客户端。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from . import auth
from . import items
from . import protocol
from .buffer import PacketBuffer
from .connection import Connection, ConnectionClosed
from .crypto import minecraft_server_hash, rsa_pkcs1_encrypt
from .lang import load_language
from .nbt import component_to_text, read_nbt

__all__ = ["Bot", "BotError", "LoginFailed", "Disconnected", "Event"]


class BotError(Exception):
    pass


class LoginFailed(BotError):
    pass


class Disconnected(BotError):
    pass


@dataclass
class Event:
    type: str
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)


def offline_uuid(name: str) -> uuid.UUID:
    """与 Java UUID.nameUUIDFromBytes("OfflinePlayer:" + name) 一致。"""
    digest = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    digest[6] = (digest[6] & 0x0F) | 0x30
    digest[8] = (digest[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(digest))


class Bot:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 25565,
        username: str = "PyBot",
        *,
        protocol_version: int = protocol.PROTOCOL_VERSION,
        auto_respawn: bool = True,
        auto_keep_alive: bool = True,
        language: str = "zh_cn",
        view_distance: int = 10,
        debug: bool = False,
        auth: dict | None = None,
        command_whitelist: set[str] | None = None,
        log_chat: bool = False,
    ) -> None:
        if not 1 <= len(username) <= 16:
            raise ValueError("用户名长度必须为 1-16 个字符")
        self.host = host
        self.port = port
        self.username = username
        self.uuid = offline_uuid(username)
        self.protocol_version = protocol_version
        self.auto_respawn = auto_respawn
        self.auto_keep_alive = auto_keep_alive
        self.language = language
        self.view_distance = view_distance
        self.debug = debug
        self._translations = self._load_translations()

        self._connection = Connection(host, port)
        self._state = protocol.STATE_HANDSHAKE

        # 玩家状态
        self.entity_id = 0
        self.position: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self.yaw = 0.0
        self.pitch = 0.0
        self.on_ground = True
        self.game_mode = protocol.GAME_MODE_SURVIVAL
        self.dimension = "minecraft:overworld"
        self.health = 20.0
        self.food = 20
        self.saturation = 5.0
        self.held_slot = 0
        self.server_brand: str | None = None
        self.enforces_secure_chat = False
        self.disconnect_reason: str | None = None

        # 世界/背包/实体跟踪
        self._registries = items.Registries()
        self.inventory: dict[int, dict] = {}
        self.inventory_complete = True
        self._inventory_errors: list[dict] = []
        self.entities: dict[int, dict] = {}
        # 玩家列表（Tab 列表）：uuid 字符串 → {name, game_mode, latency, listed, display_name}
        self.players: dict[str, dict] = {}
        self._move_stop = threading.Event()
        # 服务端位置纠正跟踪：服务端会用 player.move 复算碰撞，穿进方块时
        # 会发 ClientboundPlayerPosition 把我们拉回上一个合法位置。
        self._position_epoch = 0
        self._last_correction: tuple[float, float, float] | None = None
        self._last_position_sent = 0.0

        # 打开的容器（箱子等）界面内容
        self.open_container: dict | None = None
        self.container_items: dict[int, dict] = {}
        self.container_size = 0
        self.container_state_id = 0
        self.container_complete = True
        self._container_errors: list[dict] = []

        # 游戏内私聊指令白名单（玩家名小写）
        self.command_whitelist = {name.lower() for name in (command_whitelist or ())}
        # 是否把所有收到的聊天信息打印到 stdout（调试 /msg 格式用）
        self.log_chat = log_chat

        # Yggdrasil 认证（LittleSkin 等）；None 表示离线模式
        self._auth_config = auth
        self._auth_base: str | None = None
        self._session_server: str | None = None
        self._access_token: str | None = None
        self._client_token: str | None = None
        self._auth_profile: dict | None = None

        # 内部状态
        self._ready = False
        self._play_login_received = False
        self._teleport_acked = False
        self._chunks_received = False
        self._respawn_requested = False
        self._sequence = 0
        self._input_flags = 0
        self._running = False
        self._reader: threading.Thread | None = None
        self._ticker: threading.Thread | None = None
        self._error: BaseException | None = None
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._events: list[Event] = []
        self._listeners: dict[str, list[Callable[[Event], None]]] = {}
        # 事件环形缓冲：供外部（AI agent）按 seq 游标增量拉取，可多客户端重复读
        self._event_seq = 0
        self._event_log: deque[dict] = deque(maxlen=512)

    # ================================================================== 连接
    def connect(self, timeout: float = 60.0) -> "Bot":
        """完成握手、登录、配置阶段，直到进入游戏并落地。"""
        self._connection.connect()
        self._running = True
        if self._auth_config is not None:
            self._ensure_authenticated()
        self._send_handshake()
        self._state = protocol.STATE_LOGIN
        self._send_login_start()
        self._reader = threading.Thread(target=self._read_loop, name="mcbot-reader", daemon=True)
        self._reader.start()
        self._ticker = threading.Thread(target=self._tick_loop, name="mcbot-ticker", daemon=True)
        self._ticker.start()
        self._wait_until_ready(timeout)
        return self

    def disconnect(self, reason: str = "client disconnect") -> None:
        self._running = False
        self._connection.close()
        with self._cond:
            self._cond.notify_all()

    def close(self) -> None:
        self.disconnect()

    def __enter__(self) -> "Bot":
        return self.connect()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.disconnect()

    @property
    def connected(self) -> bool:
        return self._running and not self._connection.closed

    @property
    def error(self) -> BaseException | None:
        return self._error

    def _load_translations(self) -> dict[str, str]:
        table = load_language(self.language)
        if not table and self.language.lower() != "en_us":
            table = load_language("en_us")
        return table

    def set_language(self, code: str) -> None:
        """切换聊天翻译语言（如 ``zh_cn`` / ``en_us``），缺失时回退 en_us。"""
        self.language = code
        self._translations = self._load_translations()
        if self._state in (protocol.STATE_CONFIGURATION, protocol.STATE_PLAY):
            self._send_client_information()

    def _wait_until_ready(self, timeout: float) -> None:
        deadline = time.time() + timeout
        with self._cond:
            while not self._ready:
                if self._error is not None:
                    raise self._error
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise TimeoutError("连接超时：未能在限定时间内进入游戏")
                self._cond.wait(remaining)

    def _ensure_authenticated(self) -> None:
        """根据 _auth_config 登录 Yggdrasil（LittleSkin 等），填充 access_token / 角色信息。"""
        cfg = self._auth_config or {}
        self._auth_base = cfg.get("base", auth.DEFAULT_BASE_URL)
        self._session_server = cfg.get("session_server")
        if "access_token" in cfg:
            self._access_token = cfg["access_token"]
            self._client_token = cfg.get("client_token")
            prof = cfg.get("profile")
            if not prof or "id" not in prof or "name" not in prof:
                raise BotError("auth 配置缺少 profile（需含 id/name）")
            self._auth_profile = {"id": str(prof["id"]), "name": prof["name"]}
        else:
            if "username" not in cfg or "password" not in cfg:
                raise BotError("auth 配置需要 username/password，或直接提供 access_token+profile")
            result = auth.authenticate(
                self._auth_base, cfg["username"], cfg["password"], cfg.get("client_token")
            )
            self._access_token = result["access_token"]
            self._client_token = result["client_token"]
            self._auth_profile = result["profile"]
        # 用认证得到的真实角色覆盖用户名 / UUID（后续 hello 包会带上）
        self.username = self._auth_profile["name"]
        self.uuid = auth.normalize_profile_id(self._auth_profile["id"])

    # ================================================================== 登录流程
    def _send_handshake(self) -> None:
        buf = PacketBuffer()
        buf.write_varint(self.protocol_version)
        buf.write_string(self.host, 255)
        buf.write_u16(self.port)
        buf.write_varint(protocol.CLIENT_INTENT_LOGIN)
        self._connection.send(protocol.HANDSHAKE_SERVERBOUND_HANDSHAKE, buf.data)

    def _send_login_start(self) -> None:
        buf = PacketBuffer()
        buf.write_string(self.username, 16)
        buf.write_uuid(self.uuid)
        self._connection.send(protocol.LOGIN_SERVERBOUND["hello"], buf.data)

    def _handle_hello(self, buf: PacketBuffer) -> None:
        server_id = buf.read_string(20)
        public_key = buf.read_byte_array()
        challenge = buf.read_byte_array()
        should_authenticate = buf.read_bool()
        secret = _random_bytes(16)
        self._server_hash = minecraft_server_hash(server_id, secret, public_key)
        if should_authenticate:
            if not self._access_token or not self._auth_profile:
                raise LoginFailed(
                    "服务器开启正版验证（online-mode=true）。请在构造 Bot 时传入 "
                    "auth={...} 配置 LittleSkin 或其他 Yggdrasil 账号，或连接 offline-mode 服务器。"
                )
            self._join_session()
        encrypted_secret = rsa_pkcs1_encrypt(public_key, secret)
        encrypted_challenge = rsa_pkcs1_encrypt(public_key, challenge)

        out = PacketBuffer()
        out.write_byte_array(encrypted_secret)
        out.write_byte_array(encrypted_challenge)
        self._connection.send(protocol.LOGIN_SERVERBOUND["key"], out.data)
        self._connection.enable_encryption(secret)

    def _join_session(self) -> None:
        """通知会话服客户端加入本服务器（online-mode 必需）。

        正版（access_token+profile）直接用 Mojang 会话服；若提供账号密码（Yggdrasil）
        且令牌失效，则刷新一次后重试。
        """
        cfg = self._auth_config or {}
        can_refresh = bool(cfg.get("username") and cfg.get("password"))
        try:
            self._do_join()
            return
        except auth.AuthError as exc:
            if not can_refresh:
                raise LoginFailed(
                    f"会话认证失败（正版令牌可能已过期，请重新登录获取 access_token）: {exc}"
                ) from exc
        result = auth.refresh(self._auth_base, self._access_token, self._client_token)
        self._access_token = result["access_token"]
        self._client_token = result["client_token"]
        self._auth_profile = result["profile"]
        self.username = self._auth_profile["name"]
        self.uuid = auth.normalize_profile_id(self._auth_profile["id"])
        try:
            self._do_join()
        except auth.AuthError as exc:
            raise LoginFailed(f"会话认证失败：{exc}") from exc

    def _do_join(self) -> None:
        auth.join(
            self._auth_base,
            self._access_token,
            self._auth_profile["id"],
            self._server_hash,
            session_root=self._session_server,
        )

    # ================================================================== 收包循环
    def _read_loop(self) -> None:
        while self._running:
            try:
                packet_id, buf = self._connection.recv()
            except ConnectionClosed as exc:
                if self._running:
                    self._fail(Disconnected(str(exc) or "连接已断开"))
                break
            except OSError as exc:
                if self._running:
                    self._fail(Disconnected(f"网络错误: {exc}"))
                break
            except Exception as exc:  # 解码失败等
                self._fail(exc)
                break
            if self.debug:
                import sys

                print(f"[mcbot] state={self._state} packet=0x{packet_id:02X} len={len(buf.data)}", file=sys.stderr)
            try:
                self._handle_packet(packet_id, buf)
            except (LoginFailed, Disconnected) as exc:
                self._fail(exc)
                break
            except Exception as exc:
                self._fail(BotError(f"处理数据包 0x{packet_id:02X} 失败: {exc}"))
                break

    def _tick_loop(self) -> None:
        """以 20 TPS 发送 ClientTickEnd；服务端依靠它重置“本 tick 已收到位置”标记。"""
        while self._running:
            if self._state == protocol.STATE_PLAY and self._play_login_received:
                try:
                    self._send("client_tick_end", b"")
                except Exception:
                    break
            time.sleep(0.05)

    def _fail(self, exc: BaseException) -> None:
        if self.debug:
            import sys
            import traceback

            print(f"[mcbot] 连接失败: {exc!r}", file=sys.stderr)
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
        with self._cond:
            if self._error is None:
                self._error = exc
            self._running = False
            self._cond.notify_all()
        self._connection.close()

    def _handle_packet(self, packet_id: int, buf: PacketBuffer) -> None:
        if self._state == protocol.STATE_LOGIN:
            self._handle_login(packet_id, buf)
        elif self._state == protocol.STATE_CONFIGURATION:
            self._handle_configuration(packet_id, buf)
        elif self._state == protocol.STATE_PLAY:
            self._handle_play(packet_id, buf)

    # ================================================================== 登录阶段
    def _handle_login(self, packet_id: int, buf: PacketBuffer) -> None:
        ids = protocol.LOGIN_CLIENTBOUND
        if packet_id == ids["disconnect"]:
            raw = buf.read_string(262144)
            reason = _json_component_to_text(raw, self._translations)
            if "not_whitelisted" in reason:
                reason += "（服务器启用了白名单，请在控制台执行 whitelist add " + self.username + "）"
            raise LoginFailed(f"服务器拒绝登录: {reason}")
        if packet_id == ids["hello"]:
            self._handle_hello(buf)
            return
        if packet_id == ids["login_compression"]:
            self._connection.enable_compression(buf.read_varint())
            return
        if packet_id == ids["login_finished"]:
            profile = _read_game_profile(buf)
            session_id = buf.read_uuid()
            self.uuid = profile["id"]
            self.username = profile["name"]
            self._session_id = session_id
            self._connection.send(protocol.LOGIN_SERVERBOUND["login_acknowledged"], b"")
            self._state = protocol.STATE_CONFIGURATION
            self._send_client_information()
            return
        if packet_id == ids["custom_query"]:
            transaction_id = buf.read_varint()
            buf.read_identifier()
            out = PacketBuffer().write_varint(transaction_id).write_bool(False)
            self._connection.send(protocol.LOGIN_SERVERBOUND["custom_query_answer"], out.data)
            return
        if packet_id == ids["cookie_request"]:
            key = buf.read_identifier()
            self._reply_cookie(key)
            return
        # 其他包忽略

    # ================================================================== 配置阶段
    def _handle_configuration(self, packet_id: int, buf: PacketBuffer) -> None:
        ids = protocol.CONFIG_CLIENTBOUND
        if packet_id == ids["disconnect"]:
            reason = component_to_text(read_nbt(buf), self._translations)
            self.disconnect_reason = reason
            raise Disconnected(f"服务器断开连接: {reason}")
        if packet_id == ids["keep_alive"]:
            if self.auto_keep_alive:
                self._connection.send(
                    protocol.CONFIG_SERVERBOUND["keep_alive"], PacketBuffer().write_i64(buf.read_i64()).data
                )
            return
        if packet_id == ids["ping"]:
            self._connection.send(
                protocol.CONFIG_SERVERBOUND["pong"], PacketBuffer().write_i32(buf.read_i32()).data
            )
            return
        if packet_id == ids["select_known_packs"]:
            count = buf.read_varint()
            for _ in range(max(0, count)):
                buf.read_string()
                buf.read_string()
                buf.read_string()
            # 不声明任何已知数据包，让服务器下发完整注册表
            self._connection.send(
                protocol.CONFIG_SERVERBOUND["select_known_packs"], PacketBuffer().write_varint(0).data
            )
            return
        if packet_id == ids["resource_pack_push"]:
            self._handle_resource_pack_push(buf)
            return
        if packet_id == ids["resource_pack_pop"]:
            return
        if packet_id == ids["code_of_conduct"]:
            self._code_of_conduct = buf.read_string()
            self._connection.send(protocol.CONFIG_SERVERBOUND["accept_code_of_conduct"], b"")
            return
        if packet_id == ids["cookie_request"]:
            self._reply_cookie(buf.read_identifier())
            return
        if packet_id == ids["registry_data"]:
            self._handle_registry_data(buf)
            return
        if packet_id == ids["finish_configuration"]:
            self._connection.send(protocol.CONFIG_SERVERBOUND["finish_configuration"], b"")
            self._state = protocol.STATE_PLAY
            self._emit(Event("configuration_done"))
            return
        if packet_id == ids["reset_chat"]:
            return
        # registry_data / update_tags 等直接忽略

    # ================================================================== 游戏阶段
    def _handle_play(self, packet_id: int, buf: PacketBuffer) -> None:
        ids = protocol.PLAY_CLIENTBOUND

        if packet_id == ids["keep_alive"]:
            if self.auto_keep_alive:
                self._send("keep_alive", PacketBuffer().write_i64(buf.read_i64()).data)
            return

        if packet_id == ids["ping"]:
            self._send("pong", PacketBuffer().write_i32(buf.read_i32()).data)
            return

        if packet_id == ids["resource_pack_push"]:
            self._handle_resource_pack_push(buf)
            return
        if packet_id == ids["resource_pack_pop"]:
            return

        if packet_id == ids["container_set_content"]:
            self._handle_container_content(buf)
            return
        if packet_id == ids["open_screen"]:
            self._handle_open_screen(buf)
            return
        if packet_id == ids["container_close"]:
            self._handle_container_close(buf)
            return
        if packet_id == ids["container_set_slot"]:
            self._handle_container_slot(buf)
            return
        if packet_id == ids["set_player_inventory"]:
            self._handle_set_player_inventory(buf)
            return
        if packet_id == ids["add_entity"]:
            self._handle_add_entity(buf)
            return
        if packet_id == ids["remove_entities"]:
            self._handle_remove_entities(buf)
            return
        if packet_id == ids["teleport_entity"]:
            self._handle_teleport_entity(buf)
            return
        if packet_id == ids["player_info_update"]:
            self._handle_player_info_update(buf)
            return
        if packet_id == ids["player_info_remove"]:
            self._handle_player_info_remove(buf)
            return

        if packet_id == ids["player_position"]:
            self._handle_position(buf)
            return

        if packet_id == ids["login"]:
            self._handle_play_login(buf)
            return

        if packet_id == ids["chunk_batch_finished"]:
            buf.read_varint()  # 批次大小
            self._chunks_received = True
            self._send("chunk_batch_received", PacketBuffer().write_f32(10.0).data)
            return

        if packet_id == ids["set_health"]:
            self.health = buf.read_f32()
            self.food = buf.read_varint()
            self.saturation = buf.read_f32()
            self._emit(Event("health", data={"health": self.health, "food": self.food}))
            if self.health <= 0 and self.auto_respawn and not self._respawn_requested:
                self._respawn_requested = True
                self._send("client_command", PacketBuffer().write_varint(protocol.CLIENT_COMMAND_PERFORM_RESPAWN).data)
            return

        if packet_id == ids["system_chat"]:
            node = read_nbt(buf)
            text = component_to_text(node, self._translations)
            overlay = buf.read_bool()
            self._emit(Event("chat", text=text, data={"overlay": overlay}))
            self._print_chat("system", text, raw=node)
            self._handle_incoming_text(node, text)
            return

        if packet_id == ids["disguised_chat"]:
            self._handle_disguised_chat(buf)
            return

        if packet_id == ids["player_chat"]:
            self._handle_player_chat(buf)
            return

        if packet_id == ids["disconnect"]:
            reason = component_to_text(read_nbt(buf), self._translations)
            self.disconnect_reason = reason
            raise Disconnected(f"服务器断开连接: {reason}")

        if packet_id == ids["game_event"]:
            event_type = buf.read_u8()
            value = buf.read_f32()
            if event_type == 3:
                self.game_mode = int(value)
                self._emit(Event("game_mode", data={"game_mode": self.game_mode}))
            elif event_type == 13:
                self._emit(Event("level_load_start"))
            return

        if packet_id == ids["set_held_slot"]:
            self.held_slot = buf.read_varint()
            return

        if packet_id == ids["respawn"]:
            info = self._read_spawn_info(buf)
            buf.read_i8()  # dataToKeep
            self.game_mode = info["game_mode"]
            self.dimension = info["dimension"]
            self._respawn_requested = False
            self._emit(Event("respawn", data=info))
            return

        if packet_id == ids["start_configuration"]:
            self._send("configuration_acknowledged", b"")
            self._state = protocol.STATE_CONFIGURATION
            self._send_client_information()
            return

    def _handle_position(self, buf: PacketBuffer) -> None:
        teleport_id = buf.read_varint()
        x, y, z = buf.read_f64(), buf.read_f64(), buf.read_f64()
        buf.read_f64(), buf.read_f64(), buf.read_f64()  # 速度增量
        yaw, pitch = buf.read_f32(), buf.read_f32()
        relatives = buf.read_i32()

        if relatives & protocol.RELATIVE_X:
            x += self.position[0]
        if relatives & protocol.RELATIVE_Y:
            y += self.position[1]
        if relatives & protocol.RELATIVE_Z:
            z += self.position[2]
        if relatives & protocol.RELATIVE_Y_ROT:
            yaw += self.yaw
        if relatives & protocol.RELATIVE_X_ROT:
            pitch += self.pitch
            pitch = max(-90.0, min(90.0, pitch))

        previous = self.position
        self.position = (x, y, z)
        self.yaw = yaw % 360.0
        self.pitch = pitch
        # 服务端认为我们的位置不合法（穿墙/悬空/移动过快）时的纠正回拉。
        if (x, y, z) != previous:
            self._position_epoch += 1
            self._last_correction = (x, y, z)

        out = PacketBuffer()
        out.write_varint(teleport_id)
        out.write_f64(x).write_f64(y).write_f64(z)
        out.write_f32(self.yaw).write_f32(self.pitch)
        self._send("accept_teleportation", out.data)

        if not self._teleport_acked:
            self._teleport_acked = True
            self._maybe_join_done()

    def _handle_play_login(self, buf: PacketBuffer) -> None:
        self.entity_id = buf.read_i32()
        self.hardcore = buf.read_bool()
        level_count = buf.read_varint()
        levels = [buf.read_identifier() for _ in range(max(0, level_count))]
        self.levels = levels
        self.max_players = buf.read_varint()
        self.chunk_radius = buf.read_varint()
        self.simulation_distance = buf.read_varint()
        self.reduced_debug_info = buf.read_bool()
        self.show_death_screen = buf.read_bool()
        self.do_limited_crafting = buf.read_bool()
        info = self._read_spawn_info(buf)
        self.dimension = info["dimension"]
        self.game_mode = info["game_mode"]
        self.online_mode = buf.read_bool()
        self.enforces_secure_chat = buf.read_bool()
        self._play_login_received = True

        # 告知服务器客户端已完成资源加载，解锁交互行为
        self._send("player_loaded", b"")
        self._emit(
            Event(
                "join",
                data={
                    "entity_id": self.entity_id,
                    "dimension": self.dimension,
                    "game_mode": self.game_mode,
                    "levels": levels,
                },
            )
        )
        self._maybe_join_done()

    def _maybe_join_done(self) -> None:
        if self._play_login_received and self._teleport_acked:
            with self._cond:
                self._ready = True
                self._cond.notify_all()

    @staticmethod
    def _read_spawn_info(buf: PacketBuffer) -> dict[str, Any]:
        dimension_type = buf.read_varint()
        dimension = buf.read_identifier()
        seed = buf.read_i64()
        game_mode = buf.read_varint()
        previous_mode = buf.read_varint()
        previous_game_mode = None if previous_mode == 0 else previous_mode - 1
        is_debug = buf.read_bool()
        is_flat = buf.read_bool()
        has_death = buf.read_bool()
        last_death = None
        if has_death:
            death_dimension = buf.read_identifier()
            death_pos = buf.read_block_pos()
            last_death = {"dimension": death_dimension, "position": death_pos}
        portal_cooldown = buf.read_varint()
        sea_level = buf.read_varint()
        return {
            "dimension_type": dimension_type,
            "dimension": dimension,
            "seed": seed,
            "game_mode": game_mode,
            "previous_game_mode": previous_game_mode,
            "is_debug": is_debug,
            "is_flat": is_flat,
            "last_death": last_death,
            "portal_cooldown": portal_cooldown,
            "sea_level": sea_level,
        }

    # ================================================================== 发包工具
    def _serverbound_table(self) -> dict[str, int]:
        if self._state == protocol.STATE_LOGIN:
            return protocol.LOGIN_SERVERBOUND
        if self._state == protocol.STATE_CONFIGURATION:
            return protocol.CONFIG_SERVERBOUND
        return protocol.PLAY_SERVERBOUND

    def _send(self, name: str, payload: bytes = b"") -> None:
        packet_id = self._serverbound_table()[name]
        self._connection.send(packet_id, payload)

    def _send_client_information(self) -> None:
        buf = PacketBuffer()
        buf.write_string(self.language, 16)
        buf.write_i8(self.view_distance)
        buf.write_varint(0)     # 聊天可见性: 全部
        buf.write_bool(True)    # 聊天颜色
        buf.write_u8(0)         # 模型自定义
        buf.write_varint(1)     # 主手: 右
        buf.write_bool(False)   # 文本过滤
        buf.write_bool(True)    # 允许被列入玩家列表
        buf.write_varint(0)     # 粒子: 全部
        self._send("client_information", buf.data)

    def _reply_cookie(self, key: str) -> None:
        out = PacketBuffer().write_identifier(key).write_bool(False)
        self._send("cookie_response", out.data)

    def _handle_resource_pack_push(self, buf: PacketBuffer) -> None:
        """回应服务端资源包推送：先 ACCEPTED 再 SUCCESSFULLY_LOADED。

        配置阶段服务端把资源包推送作为一个 ConfigurationTask，只有收到终端
        响应（isTerminal，即非 ACCEPTED / 非 DOWNLOADED）才会继续下发
        finish_configuration；不回复会导致 keep_alive 空转至连接超时。
        这里不实际下载资源包，直接告知服务端“已加载”以解锁流程。
        """
        pack_id = buf.read_uuid()
        self._send("resource_pack", PacketBuffer().write_uuid(pack_id).write_varint(3).data)  # ACCEPTED
        self._send("resource_pack", PacketBuffer().write_uuid(pack_id).write_varint(0).data)  # SUCCESSFULLY_LOADED

    def _handle_registry_data(self, buf: PacketBuffer) -> None:
        """解析配置阶段下发的注册表，建立 id→名字 映射（物品名、组件名、实体名）。"""
        registry_key = buf.read_identifier()
        count = buf.read_varint()
        names: list[str] = []
        for _ in range(max(0, count)):
            names.append(buf.read_identifier())
            if buf.read_bool():
                items.skip_nbt(buf)
        self._registries.set(registry_key, names)

    def _handle_container_content(self, buf: PacketBuffer) -> None:
        container_id = buf.read_varint()
        state_id = buf.read_varint()
        count = buf.read_varint()
        parsed: dict[int, dict] = {}
        error: dict | None = None
        try:
            for index in range(max(0, count)):
                stack = items.parse_item_stack(buf, self._registries)
                if stack is not None:
                    parsed[index] = stack
            items.parse_item_stack(buf, self._registries)  # carriedItem
            if buf.remaining() != 0:
                raise items.ItemParseError(f"包尾残留 {buf.remaining()} 字节（组件解析可能失配）")
        except Exception as exc:  # noqa: BLE001 - 解析失败只降级，绝不让收包循环崩溃
            error = {"error": f"{type(exc).__name__}: {exc}"}
        if container_id == 0:  # 玩家自身背包
            with self._lock:
                if error is None:
                    self.inventory = parsed
                    self.inventory_complete = True
                    self._inventory_errors = []
                else:
                    self.inventory.update(parsed)
                    self.inventory_complete = False
                    self._inventory_errors = [error]
        else:  # 打开的容器（箱子等）
            with self._lock:
                if self.open_container is None:
                    self.open_container = {"id": container_id, "type": None, "title": None}
                self.container_state_id = state_id
                self.container_size = count
                self.container_items = parsed
                self.container_complete = error is None
                self._container_errors = [] if error is None else [error]

    def _handle_open_screen(self, buf: PacketBuffer) -> None:
        container_id = buf.read_varint()
        menu_type = buf.read_varint()
        title = component_to_text(read_nbt(buf), self._translations)
        with self._lock:
            self.open_container = {"id": container_id, "type": menu_type, "title": title}
            self.container_items = {}
            self.container_size = 0
            self.container_complete = True
            self._container_errors = []
        self._emit(Event("container_open", text=title, data={"id": container_id, "type": menu_type}))

    def _handle_container_close(self, buf: PacketBuffer) -> None:
        container_id = buf.read_varint()
        with self._lock:
            if self.open_container is not None and self.open_container.get("id") == container_id:
                self.open_container = None

    def _store_slot(self, slot: int, buf: PacketBuffer) -> None:
        head = items.parse_item_stack_head(buf)
        with self._lock:
            if head is None:
                self.inventory.pop(slot, None)
            else:
                head["item_name"] = self._registries.item_name(head["item_id"])
                self.inventory[slot] = head

    def _handle_container_slot(self, buf: PacketBuffer) -> None:
        container_id = buf.read_varint()
        state_id = buf.read_varint()
        slot = buf.read_i16()
        if container_id == 0:
            self._store_slot(slot, buf)
            return
        # 已打开容器内的单格更新
        head = items.parse_item_stack_head(buf)
        with self._lock:
            self.container_state_id = state_id
            if head is None:
                self.container_items.pop(slot, None)
            else:
                head["item_name"] = self._registries.item_name(head["item_id"])
                self.container_items[slot] = head

    def _handle_set_player_inventory(self, buf: PacketBuffer) -> None:
        slot = buf.read_varint()
        self._store_slot(slot, buf)

    def _handle_add_entity(self, buf: PacketBuffer) -> None:
        entity_id = buf.read_varint()
        entity_uuid = str(buf.read_uuid())  # 玩家实体的 UUID 与玩家列表一致，可用于关联名字
        type_id = buf.read_varint()
        x, y, z = buf.read_f64(), buf.read_f64(), buf.read_f64()
        with self._lock:
            self.entities[entity_id] = {
                "id": entity_id,
                "uuid": entity_uuid,
                "type_id": type_id,
                "type_name": self._registries.entity_type_name(type_id),
                "x": x,
                "y": y,
                "z": z,
            }

    def _handle_remove_entities(self, buf: PacketBuffer) -> None:
        count = buf.read_varint()
        with self._lock:
            for _ in range(max(0, count)):
                self.entities.pop(buf.read_varint(), None)

    def _handle_teleport_entity(self, buf: PacketBuffer) -> None:
        entity_id = buf.read_varint()
        x, y, z = buf.read_f64(), buf.read_f64(), buf.read_f64()
        with self._lock:
            entity = self.entities.get(entity_id)
            if entity is not None:
                entity["x"], entity["y"], entity["z"] = x, y, z

    def _handle_player_info_update(self, buf: PacketBuffer) -> None:
        """解析 Tab 玩家列表更新（0x47）。

        actions 是 8 个枚举的固定位集（1 字节），随后是 entry 列表；
        每个 entry 按 actions 的顺序依次读取对应字段。
        """
        mask = buf.read_u8()
        actions = [index for index in range(8) if mask & (1 << index)]
        count = buf.read_varint()
        new_players: list[dict] = []
        updated: list[dict] = []
        for _ in range(max(0, count)):
            uid = str(buf.read_uuid())
            with self._lock:
                entry = self.players.get(uid)
                is_new = entry is None
                if is_new:
                    entry = {"uuid": uid, "name": None, "game_mode": None,
                             "latency": 0, "listed": False, "display_name": None}
                    self.players[uid] = entry
            for action in actions:
                if action == 0:  # ADD_PLAYER：名字 + 皮肤属性
                    entry["name"] = buf.read_string(16)
                    for _prop in range(max(0, buf.read_varint())):
                        buf.read_string(64)       # property name
                        buf.read_string(32767)    # property value
                        if buf.read_bool():
                            buf.read_string(1024)  # signature
                elif action == 1:  # INITIALIZE_CHAT：签名会话（我们不需要内容）
                    if buf.read_bool():
                        buf.skip(16)                    # session UUID
                        buf.read_i64()                  # expiresAt
                        buf.skip(buf.read_varint())     # 公钥
                        buf.skip(buf.read_varint())     # 签名
                elif action == 2:  # UPDATE_GAME_MODE
                    entry["game_mode"] = buf.read_varint()
                elif action == 3:  # UPDATE_LISTED
                    entry["listed"] = buf.read_bool()
                elif action == 4:  # UPDATE_LATENCY
                    entry["latency"] = buf.read_varint()
                elif action == 5:  # UPDATE_DISPLAY_NAME
                    if buf.read_bool():
                        entry["display_name"] = component_to_text(read_nbt(buf), self._translations)
                elif action == 6:  # UPDATE_LIST_ORDER
                    buf.read_varint()
                elif action == 7:  # UPDATE_HAT
                    buf.read_bool()
            with self._lock:
                snapshot = dict(entry)
            if is_new:
                new_players.append(snapshot)
            else:
                updated.append(snapshot)
        for snapshot in new_players:
            self._emit(Event("player_join", text=snapshot.get("name") or snapshot["uuid"], data=snapshot))
        for snapshot in updated:
            self._emit(Event("player_update", text=snapshot.get("name") or snapshot["uuid"], data=snapshot))

    def _handle_player_info_remove(self, buf: PacketBuffer) -> None:
        count = buf.read_varint()
        removed: list[dict] = []
        with self._lock:
            for _ in range(max(0, count)):
                uid = str(buf.read_uuid())
                entry = self.players.pop(uid, None)
                if entry is not None:
                    removed.append(entry)
        for entry in removed:
            self._emit(Event("player_leave", text=entry.get("name") or entry["uuid"], data=entry))

    def _next_sequence(self) -> int:
        with self._lock:
            self._sequence = (self._sequence + 1) & 0x7FFFFFFF
            return self._sequence

    # ================================================================== 事件
    def on(self, event_type: str, callback: Callable[[Event], None]) -> None:
        self._listeners.setdefault(event_type, []).append(callback)

    def _emit(self, event: Event) -> None:
        with self._cond:
            self._events.append(event)
            self._event_seq += 1
            self._event_log.append(
                {
                    "seq": self._event_seq,
                    "time": round(time.time(), 3),
                    "type": event.type,
                    "text": event.text,
                    "data": event.data,
                }
            )
            self._cond.notify_all()
        for callback in list(self._listeners.get(event.type, ())):
            try:
                callback(event)
            except Exception:
                pass

    # ================================================================== 私聊指令
    def _print_chat(self, kind: str, text: str, sender: str | None = None, raw: Any = None) -> None:
        if not self.log_chat:
            return
        line = f"[chat][{kind}]"
        if sender is not None:
            line += f" sender={sender!r}"
        line += f" text={text!r}"
        if raw is not None:
            rendered = repr(raw)
            line += f" raw={rendered[:400]}"
        print(line, flush=True)

    def _handle_disguised_chat(self, buf: PacketBuffer) -> None:
        """/msg 等非签名聊天通常走这个包：message + chatType(内含发送者名字)。"""
        message = read_nbt(buf)
        message_text = component_to_text(message, self._translations)
        buf.read_varint()  # ChatType holder id
        name = read_nbt(buf)
        sender = component_to_text(name, self._translations).strip()
        if buf.read_bool():
            read_nbt(buf)  # optional targetName
        self._emit(Event("chat", text=message_text, data={"disguised": True, "sender": sender}))
        self._print_chat("disguised", message_text, sender=sender, raw=message)
        self._maybe_run_command(sender, message_text)

    def _handle_player_chat(self, buf: PacketBuffer) -> None:
        """公共玩家聊天（签名聊天）。只解析到明文内容，剩余字段忽略。"""
        buf.read_varint()          # globalIndex
        sender_uuid = buf.read_uuid()
        buf.read_varint()          # index
        if buf.read_bool():        # Optional<MessageSignature>
            buf.skip(256)
        content = buf.read_string(256)  # SignedMessageBody.Packed.content
        self._emit(Event("chat", text=content, data={"player_chat": True, "sender": str(sender_uuid)}))
        self._print_chat("player", content, sender=str(sender_uuid))

    def _handle_incoming_text(self, node: Any, plain: str) -> None:
        """从系统聊天里识别「私聊消息」，命中白名单则解析为指令并异步执行。"""
        sender, message = _extract_whisper(node, plain, self._translations)
        self._maybe_run_command(sender, message)

    def _maybe_run_command(self, sender: str | None, message: str | None) -> None:
        if not self.command_whitelist or sender is None or message is None:
            return
        if sender.lower() not in self.command_whitelist:
            return
        threading.Thread(
            target=self._run_chat_command, args=(sender, message), name="mcbot-cmd", daemon=True
        ).start()

    def _run_chat_command(self, sender: str, raw: str) -> None:
        token = raw.strip()
        if token[:1] in ("!", ".", "#"):
            token = token[1:].strip()
        if not token:
            return
        parts = token.split()
        command = parts[0].lower()
        args = parts[1:]
        try:
            reply = self._dispatch_chat_command(command, args)
        except Exception as exc:  # noqa: BLE001 - 回传错误给发起者
            reply = f"错误: {exc}"
        if reply:
            self._whisper(sender, reply)

    def _dispatch_chat_command(self, command: str, args: list[str]) -> str:
        if command == "say":
            self.chat(" ".join(args)[:256])
            return "ok"
        if command == "jump":
            self.jump()
            return "ok"
        if command in ("goto", "tp"):
            x, y, z = (float(a) for a in args[:3])
            return "到达" if self.move_to(x, y, z) else "被阻挡，未到达"
        if command == "face":
            nums = [float(a) for a in args]
            if len(nums) >= 3:
                self.look_at(nums[0], nums[1], nums[2])
            elif len(nums) == 2:
                self.look(nums[0], nums[1])
            else:
                raise ValueError("用法: face <yaw> <pitch> 或 face <x> <y> <z>")
            return "ok"
        if command == "use":
            self.use_item()
            return "ok"
        if command in ("slot", "hotbar"):
            self.select_slot(int(args[0]))
            return f"手持栏={self.held_slot}"
        if command in ("offhand", "swap"):
            self.swap_offhand()
            return "ok"
        if command == "stop":
            self.stop_move()
            return "ok"
        if command == "state":
            x, y, z = self.position
            return (
                f"pos=({x:.1f},{y:.1f},{z:.1f}) yaw={self.yaw:.0f} "
                f"pitch={self.pitch:.0f} hp={self.health:.0f} food={self.food}"
            )
        raise ValueError(f"未知指令: {command}（可用: say/jump/goto/face/use/slot/offhand/stop/state）")

    def _whisper(self, target: str, text: str) -> None:
        if target.lower() == self.username.lower():
            return  # 不对自己发私聊，避免自回复死循环
        try:
            self.command(f"msg {target} {text[:200]}")
        except Exception:
            pass

    def poll_events(self) -> list[Event]:
        with self._cond:
            events = self._events
            self._events = []
            return events

    def wait_for(self, event_type: str | None = None, timeout: float | None = None) -> Event:
        deadline = None if timeout is None else time.time() + timeout
        with self._cond:
            while True:
                for index, event in enumerate(self._events):
                    if event_type is None or event.type == event_type:
                        return self._events.pop(index)
                if deadline is not None and time.time() >= deadline:
                    raise TimeoutError(f"等待事件 {event_type or '*'} 超时")
                if self._error is not None and not self._running:
                    raise self._error
                remaining = None if deadline is None else max(0.0, deadline - time.time())
                self._cond.wait(remaining if remaining is not None else 1.0)

    # ================================================================== 玩家行为
    def chat(self, message: str) -> None:
        """发送聊天消息（离线服务器要求 enforce-secure-profile=false）。"""
        if len(message) > 256:
            raise ValueError("聊天消息超过 256 字符")
        if self.enforces_secure_chat:
            raise BotError(
                "服务器启用了 enforce-secure-profile=true，未签名聊天会被服务器断开；"
                "请改用 command() 执行命令，或在服务端关闭该选项。"
            )
        buf = PacketBuffer()
        buf.write_string(message, 256)
        buf.write_i64(int(time.time() * 1000))
        buf.write_i64(0)
        buf.write_bool(False)      # 无签名
        buf.write_varint(0)        # last seen offset
        buf.write(b"\x00\x00\x00")  # 20 位 bitset
        buf.write_u8(0)            # checksum 忽略
        self._send("chat", buf.data)

    def command(self, command: str) -> None:
        """执行命令（不需要斜杠，例如 command("list")）。"""
        if command.startswith("/"):
            command = command[1:]
        self._send("chat_command", PacketBuffer().write_string(command, 32500).data)

    def send_message(self, message: str) -> None:
        """以 / 开头当作命令，否则当作聊天。"""
        if message.startswith("/"):
            self.command(message)
        else:
            self.chat(message)

    def look(self, yaw: float, pitch: float) -> None:
        self.yaw = yaw % 360.0
        self.pitch = max(-90.0, min(90.0, pitch))
        buf = PacketBuffer()
        buf.write_f32(self.yaw).write_f32(self.pitch)
        buf.write_u8(1 if self.on_ground else 0)
        self._send("move_player_rot", buf.data)

    def look_at(self, x: float, y: float, z: float) -> None:
        dx = x - self.position[0]
        dy = y - self.position[1]
        dz = z - self.position[2]
        horizontal = (dx * dx + dz * dz) ** 0.5
        yaw = _degrees(_atan2(-dx, dz))
        pitch = -_degrees(_atan2(dy, horizontal))
        self.look(yaw, pitch)

    def teleport(self, x: float, y: float, z: float) -> None:
        """直接发送位置（未开启作弊时可能被服务器拉回）。"""
        self.position = (x, y, z)
        self._send_position()

    def move_to(
        self,
        x: float,
        y: float,
        z: float,
        *,
        step: float = 0.28,
        interval: float = 0.06,
        look_at: bool = True,
        settle: float = 1.5,
        auto_jump: bool = True,
        max_stuck: int = 3,
        tolerance: float = 0.35,
    ) -> bool:
        """按小步长闭环移动到目标坐标，返回是否到达。

        与旧版「开环插值」不同，这里利用服务端的碰撞复算做反馈：
        ``ServerGamePacketListenerImpl.handlePlayerPositionChange`` 会先
        ``player.move()`` 再比较残差，残差 >0.0625（即 0.25 格）就发
        ``ClientboundPlayerPosition`` 把我们拉回；收到这种纠正说明前方
        被方块挡住。

        被挡住且 ``auto_jump=True`` 时，会尝试一次向前跳跃越过 1 格高的
        台阶；连续 ``max_stuck`` 次仍过不去则返回 ``False``，并把
        ``self.position`` 留在服务端最后接受的位置。

        ``settle`` 为进服后等待首批区块加载的最长秒数；``tolerance`` 为
        水平到达判定半径；``interval`` 是每步最小间隔（服务端一 tick
        只接受一个带坐标的移动包，故不得小于 0.06）。
        """
        # 进服后等首批区块到达，降低瞬间移动被判异常的概率
        if settle > 0 and not self._chunks_received:
            deadline = time.time() + settle
            while not self._chunks_received and time.time() < deadline and self.connected:
                time.sleep(0.05)
        if look_at:
            self.look_at(x, y, z)
        self._move_stop.clear()

        sx, sy, sz = self.position
        distance = ((x - sx) ** 2 + (y - sy) ** 2 + (z - sz) ** 2) ** 0.5
        # 名义速度 ≈ step/interval；给 3 倍余量再兜底 5 秒，防止死循环
        deadline = time.time() + 3.0 * distance / max(0.05, step / interval) + 5.0

        last_epoch = self._position_epoch
        intended = self.position
        stuck = 0
        vertical_locked = False  # 被地面/台阶修正过高度后，不再强行插值 y

        while time.time() < deadline:
            if not self.connected:
                raise Disconnected("移动过程中连接已断开")
            if self._move_stop.is_set():
                return False

            # 上一包是否被服务端拉回（1 tick 后纠正基本已到达 reader 线程）
            if self._position_epoch != last_epoch:
                actual = self.position
                last_epoch = self._position_epoch
                back = ((actual[0] - intended[0]) ** 2 + (actual[2] - intended[2]) ** 2) ** 0.5
                if back > max(0.1, step * 0.4):
                    stuck += 1
                    if auto_jump and stuck <= max_stuck:
                        self._hop_forward(x - actual[0], z - actual[2])
                        last_epoch = self._position_epoch
                        intended = self.position
                        continue
                    if stuck > max_stuck:
                        return False
                else:
                    stuck = 0
                    if abs(actual[1] - intended[1]) > 0.3:
                        # 只被竖直方向修正：说明踩到了地面/台阶，采纳服务端高度
                        vertical_locked = True

            cx, cy, cz = self.position
            dx, dz = x - cx, z - cz
            horiz = (dx * dx + dz * dz) ** 0.5
            vert = y - cy
            if horiz <= tolerance and abs(vert) <= 1.25:
                return True
            if horiz <= tolerance and vertical_locked:
                # 水平已到位，但高度差被地形锁死（不能飞/不能挖），不再空转
                return False

            if horiz > 1e-6:
                move = min(step, horiz)
                nx = cx + dx / horiz * move
                nz = cz + dz / horiz * move
            else:
                nx, nz = cx, cz
            if vertical_locked or abs(vert) <= 0.05:
                ny = cy
            else:
                # 每步最多升降 0.4 格，避免一步穿过整层方块
                ny = cy + max(-0.4, min(0.4, vert))
            self.on_ground = ny <= cy + 1e-6
            intended = (nx, ny, nz)
            self.position = intended
            self._send_position()
            if interval > 0.06:
                time.sleep(interval - 0.06)
        return False

    def _hop_forward(self, dx: float, dz: float, *, height: float = 1.25, advance: float = 0.5) -> None:
        """朝 (dx, dz) 方向跳一步：上升 1.25 格后落到「起跳点 +1 格」。

        服务端在 ``onGround && !isOnGround && movedUpwards`` 时会调用
        ``player.jumpFromGround()``；我们发送的 y 增量才是真正的位移。
        若前方没有台阶，最后 1 格的抬升会被服务端按地面碰撞修正，下一轮
        ``move_to`` 会采纳修正后的高度，不会卡死。
        """
        horiz = (dx * dx + dz * dz) ** 0.5
        if horiz <= 1e-6:
            self.jump(height)
            return
        ux, uz = dx / horiz, dz / horiz
        x0, y0, z0 = self.position
        n = 4
        self.on_ground = False
        # 上升段
        for i in range(1, n + 1):
            t = i / n
            if self._move_stop.is_set():
                break
            self.position = (x0 + ux * advance * 0.5 * t, y0 + height * t, z0 + uz * advance * 0.5 * t)
            self._send_position()
        # 下降段：落到起跳点上方 1 格
        for i in range(1, n + 1):
            t = i / n
            if self._move_stop.is_set():
                break
            self.position = (
                x0 + ux * advance * (0.5 + 0.5 * t),
                y0 + height + (1.0 - height) * t,
                z0 + uz * advance * (0.5 + 0.5 * t),
            )
            self._send_position()
        self.on_ground = True

    def _send_position(self) -> None:
        # 服务端每个 tick 只允许一个“带坐标”的移动包；且坐标含 NaN/Inf 会被判非法移动。
        import math

        x, y, z = self.position
        if not all(math.isfinite(v) for v in (x, y, z, self.yaw, self.pitch)):
            return  # 非法数值：直接不发，避免被踢
        now = time.monotonic()
        last = self._last_position_sent
        interval = 0.06  # ≥50ms（一 tick），相对服务端 tick 留出安全余量
        if now - last < interval:
            time.sleep(interval - (now - last))
        self._last_position_sent = time.monotonic()
        buf = PacketBuffer()
        buf.write_f64(x).write_f64(y).write_f64(z)
        buf.write_f32(self.yaw).write_f32(self.pitch)
        buf.write_u8(1 if self.on_ground else 0)
        self._send("move_player_pos_rot", buf.data)

    def swing(self) -> None:
        """挥手（左键空挥）。"""
        self._send("punch", b"")

    def attack(self, entity_id: int) -> None:
        self._send("attack", PacketBuffer().write_varint(entity_id).data)

    def interact(self, entity_id: int, hand: int = protocol.HAND_MAIN, sneaking: bool = False) -> None:
        buf = PacketBuffer()
        buf.write_varint(entity_id)
        buf.write_varint(hand)
        buf.write_u8(0)  # LpVec3 零向量：按 LpVec3.write，接近 0 时只写 1 字节 0x00
        buf.write_bool(sneaking)  # usingSecondaryAction = 是否潜行
        self._send("interact", buf.data)

    def use_item(self, hand: int = protocol.HAND_MAIN) -> None:
        buf = PacketBuffer()
        buf.write_varint(hand)
        buf.write_varint(self._next_sequence())
        buf.write_f32(self.yaw)
        buf.write_f32(self.pitch)
        self._send("use_item", buf.data)

    def place_block(
        self,
        pos: tuple[int, int, int],
        face: str = "up",
        hand: int = protocol.HAND_MAIN,
        cursor: tuple[float, float, float] = (0.5, 0.5, 0.5),
        inside: bool = False,
        world_border: bool = False,
    ) -> None:
        if face not in protocol.FACES:
            raise ValueError(f"未知方块面: {face}")
        buf = PacketBuffer()
        buf.write_varint(hand)
        buf.write_block_pos(pos)
        buf.write_varint(protocol.FACES[face])
        buf.write_f32(cursor[0]).write_f32(cursor[1]).write_f32(cursor[2])
        buf.write_bool(inside)
        buf.write_bool(world_border)
        buf.write_varint(self._next_sequence())
        self._send("use_item_on", buf.data)

    def break_block(
        self,
        pos: tuple[int, int, int],
        face: str = "up",
        *,
        duration: float = 0.2,
        creative: bool | None = None,
    ) -> None:
        """挖掘方块；创造模式几乎瞬间完成，生存模式按 duration 等待。"""
        if face not in protocol.FACES:
            raise ValueError(f"未知方块面: {face}")
        direction = protocol.FACES[face]
        sequence = self._next_sequence()
        self._send(
            "player_action",
            PacketBuffer()
            .write_varint(protocol.ACTION_START_DESTROY_BLOCK)
            .write_block_pos(pos)
            .write_u8(direction)
            .write_varint(sequence)
            .data,
        )
        is_creative = self.game_mode == protocol.GAME_MODE_CREATIVE if creative is None else creative
        if not is_creative:
            time.sleep(duration)
        self._send(
            "player_action",
            PacketBuffer()
            .write_varint(protocol.ACTION_STOP_DESTROY_BLOCK)
            .write_block_pos(pos)
            .write_u8(direction)
            .write_varint(self._next_sequence())
            .data,
        )

    def drop_item(self, all_items: bool = False) -> None:
        action = protocol.ACTION_DROP_ALL_ITEMS if all_items else protocol.ACTION_DROP_ITEM
        self._send(
            "player_action",
            PacketBuffer()
            .write_varint(action)
            .write_block_pos((0, 0, 0))
            .write_u8(protocol.FACES["down"])
            .write_varint(0)
            .data,
        )

    def select_slot(self, slot: int) -> None:
        if not 0 <= slot <= 8:
            raise ValueError("快捷栏槽位必须为 0-8")
        self.held_slot = slot
        self._send("set_carried_item", PacketBuffer().write_i16(slot).data)

    def swap_offhand(self) -> None:
        """切换主手/副手物品（F 键）。"""
        self._send(
            "player_action",
            PacketBuffer()
            .write_varint(protocol.ACTION_SWAP_ITEM_WITH_OFFHAND)
            .write_block_pos((0, 0, 0))
            .write_u8(protocol.FACES["down"])
            .write_varint(self._next_sequence())
            .data,
        )

    def jump(self, height: float = 1.25, interval: float = 0.06) -> None:
        """原地跳跃：发送一条上→下的位置弧线，不改变朝向。

        ``_send_position`` 已按 0.06s（一 tick）限速，这里不再重复 sleep。
        """
        x, y, z = self.position
        steps = max(2, int(height / 0.25))
        rise = [y + height * i / steps for i in range(1, steps + 1)]
        fall = [y + height * i / steps for i in range(steps - 1, -1, -1)]
        self.on_ground = False
        for py in rise + fall:
            self.position = (x, py, z)
            self._send_position()
        self.position = (x, y, z)
        self.on_ground = True
        self._send_position()

    def set_input(
        self,
        *,
        forward: bool = False,
        backward: bool = False,
        left: bool = False,
        right: bool = False,
        jump: bool = False,
        sneak: bool = False,
        sprint: bool = False,
    ) -> None:
        """发送玩家输入标志（潜行/疾跑等状态由服务端据此更新）。"""
        flags = 0
        flags |= 1 if forward else 0
        flags |= 2 if backward else 0
        flags |= 4 if left else 0
        flags |= 8 if right else 0
        flags |= 16 if jump else 0
        flags |= 32 if sneak else 0
        flags |= 64 if sprint else 0
        self._input_flags = flags
        self._send("player_input", PacketBuffer().write_u8(flags).data)

    def sneak(self, enabled: bool = True) -> None:
        flags = self._input_flags
        self._input_flags = (flags | 32) if enabled else (flags & ~32)
        self._send("player_input", PacketBuffer().write_u8(self._input_flags).data)

    def sprint(self, enabled: bool = True) -> None:
        flags = self._input_flags
        self._input_flags = (flags | 64) if enabled else (flags & ~64)
        self._send("player_input", PacketBuffer().write_u8(self._input_flags).data)
        action = (
            protocol.PLAYER_COMMAND_START_SPRINTING if enabled
            else protocol.PLAYER_COMMAND_STOP_SPRINTING
        )
        self._send(
            "player_command",
            PacketBuffer().write_varint(self.entity_id).write_varint(action).write_varint(0).data,
        )

    def respawn(self) -> None:
        self._respawn_requested = True
        self._send("client_command", PacketBuffer().write_varint(protocol.CLIENT_COMMAND_PERFORM_RESPAWN).data)

    def request_stats(self) -> None:
        self._send("client_command", PacketBuffer().write_varint(protocol.CLIENT_COMMAND_REQUEST_STATS).data)

    # ================================================================== 状态查询
    def stop_move(self) -> None:
        """请求中止正在进行的 move_to（下一个移动步前生效）。"""
        self._move_stop.set()

    def get_inventory(self) -> dict:
        """返回玩家背包快照：``{slots: {slot: {item, item_id, count}}, complete, errors}``。"""
        with self._lock:
            slots: dict[int, dict] = {}
            for slot, stack in self.inventory.items():
                if not stack:
                    continue
                slots[slot] = {
                    "item": stack.get("item_name") or stack.get("item_id"),
                    "item_id": stack.get("item_id"),
                    "count": stack.get("count"),
                }
            return {
                "slots": slots,
                "complete": self.inventory_complete,
                "errors": list(self._inventory_errors),
            }

    def get_container(self) -> dict:
        """返回当前打开的容器（箱子等）内容；未打开时 ``{"open": False}``。"""
        with self._lock:
            if self.open_container is None:
                return {"open": False}
            slots: dict[int, dict] = {}
            for slot, stack in self.container_items.items():
                if not stack:
                    continue
                slots[slot] = {
                    "item": stack.get("item_name") or stack.get("item_id"),
                    "item_id": stack.get("item_id"),
                    "count": stack.get("count"),
                    "components": stack.get("components") or [],
                }
            return {
                "open": True,
                "id": self.open_container.get("id"),
                "type": self.open_container.get("type"),
                "title": self.open_container.get("title"),
                "size": self.container_size,
                "state_id": self.container_state_id,
                "occupied": len(slots),
                "slots": slots,
                "complete": self.container_complete,
                "errors": list(self._container_errors),
            }

    def click_slot(self, slot: int, button: int = 0, mode: int = 0) -> None:
        """点击当前打开容器的一个槽位。

        mode: 0=PICKUP(左键取/放), 1=QUICK_MOVE(Shift), 2=SWAP, 4=THROW 等。
        """
        container_id = self.open_container.get("id") if self.open_container else 0
        buf = PacketBuffer()
        buf.write_varint(container_id)
        buf.write_varint(self.container_state_id)
        buf.write_i16(slot)
        buf.write_i8(button)
        buf.write_varint(mode)
        buf.write_varint(0)      # changedSlots：空（不预测变更）
        buf.write_bool(False)    # carriedItem = HashedStack.EMPTY（bool false）
        self._send("container_click", buf.data)

    def enter_main_city(
        self,
        *,
        entity_id: int | None = None,
        entity_pos: tuple[float, float, float] = (7.591, 112.0, 8.3),
        menu_slot: int = 4,
        open_timeout: float = 10.0,
        teleport_timeout: float = 6.0,
        retries: int = 5,
    ) -> bool:
        """一键进主城：定位传送菜单 NPC → 右键打开菜单 → 点击 menu_slot 按钮 → 传送。

        需先 ``connect()``。返回是否成功（检测到坐标明显变化即视为已传送）。
        ``entity_id`` 指定则用之，否则在 ``entity_pos`` 附近找（优先 type 159）。
        """
        # 1) 定位 NPC
        target = None
        if entity_id is not None:
            target = next((e for e in self.get_entities() if e["id"] == entity_id), None)
        if target is None:
            def _d2(e):
                ex, _, ez = e["position"]
                return (ex - entity_pos[0]) ** 2 + (ez - entity_pos[2]) ** 2

            near = sorted((e for e in self.get_entities() if _d2(e) <= 9.0), key=_d2)
            target = next((e for e in near if e.get("type") == 159), near[0] if near else None)
        if target is None:
            return False

        # 2) 靠近并面向
        ex, ey, ez = target["position"]
        if ((ex - self.position[0]) ** 2 + (ez - self.position[2]) ** 2) ** 0.5 > 2.5:
            self.move_to(ex, ey, ez)
        self.look_at(ex, ey + 1.0, ez)
        time.sleep(0.2)

        # 3) 打开菜单
        start = list(self.position)
        self.interact(target["id"])
        deadline = time.time() + open_timeout
        while time.time() < deadline:
            if self.get_container().get("open"):
                break
            if not self.connected:
                return False
            time.sleep(0.2)
        else:
            return False

        # 4) 点击按钮，重试直到传送
        for _ in range(max(1, retries)):
            cont = self.get_container()
            if not cont.get("open"):  # 菜单被关了就重新打开
                self.interact(target["id"])
                time.sleep(1.2)
            self.click_slot(menu_slot, 0, 0)
            tele_deadline = time.time() + teleport_timeout
            while time.time() < tele_deadline:
                time.sleep(0.4)
                if not self.connected:
                    return False
                if ((self.position[0] - start[0]) ** 2
                        + (self.position[1] - start[1]) ** 2
                        + (self.position[2] - start[2]) ** 2) ** 0.5 > 2.0:
                    return True
        return False

    def get_entities(self) -> list[dict]:
        """返回附近已知实体（按与自身距离升序）。玩家实体附带名字。"""
        with self._lock:
            px, py, pz = self.position
            result = []
            for entity in self.entities.values():
                dx = entity["x"] - px
                dy = entity["y"] - py
                dz = entity["z"] - pz
                item = {
                    "id": entity["id"],
                    "uuid": entity.get("uuid"),
                    "type": entity.get("type_name") or entity.get("type_id"),
                    "position": [round(entity["x"], 3), round(entity["y"], 3), round(entity["z"], 3)],
                    "distance": round((dx * dx + dy * dy + dz * dz) ** 0.5, 3),
                }
                player = self.players.get(entity.get("uuid") or "")
                if player and player.get("name"):
                    item["name"] = player["name"]
                    item["type"] = "player"
                result.append(item)
            result.sort(key=lambda e: e["distance"])
            return result

    # ================================================================== 对外观察接口（供 AI agent）
    def get_players(self) -> list[dict]:
        """返回 Tab 列表中的玩家（含位置关联，如果该玩家实体在附近）。"""
        with self._lock:
            players = [dict(entry) for entry in self.players.values()]
        positions = {e["uuid"]: e for e in self.get_entities() if e.get("uuid")}
        result = []
        for entry in players:
            item = dict(entry)
            entity = positions.get(entry["uuid"])
            if entity:
                item["position"] = entity["position"]
                item["distance"] = entity["distance"]
            result.append(item)
        result.sort(key=lambda p: (p.get("distance") is None, p.get("distance") or 0.0, p.get("name") or ""))
        return result

    def get_events(
        self,
        since: int = 0,
        limit: int = 100,
        types: list[str] | tuple[str, ...] | None = None,
    ) -> dict:
        """按游标 ``since`` 增量读取事件（可重复读，不消费）。

        返回 ``{"events": [...], "cursor": 最新序号, "dropped": 是否已丢事件}``。
        ``dropped=True`` 表示 ``since`` 太旧，环形缓冲已覆盖，agent 应改用
        ``observe`` 重建状态。
        """
        wanted = set(types) if types else None
        with self._cond:
            cursor = self._event_seq
            oldest = self._event_log[0]["seq"] if self._event_log else cursor + 1
            events = [
                event
                for event in self._event_log
                if event["seq"] > since and (wanted is None or event["type"] in wanted)
            ]
        dropped = since < oldest - 1
        return {"events": events[: max(0, limit)], "cursor": cursor, "dropped": dropped}

    def wait_event(
        self,
        since: int = 0,
        timeout: float | None = None,
        types: list[str] | tuple[str, ...] | None = None,
    ) -> dict:
        """阻塞等待 ``seq > since`` 的事件，最多 ``timeout`` 秒。

        超时或连接断开时返回空 ``events``，调用方可用 ``cursor`` 判断进度。
        与 ``poll_events`` 不同，这里不消费事件，多个 agent 可各自读。
        """
        wanted = set(types) if types else None
        deadline = None if timeout is None else time.time() + timeout
        with self._cond:
            while True:
                oldest = self._event_log[0]["seq"] if self._event_log else self._event_seq + 1
                events = [
                    event
                    for event in self._event_log
                    if event["seq"] > since and (wanted is None or event["type"] in wanted)
                ]
                if events:
                    return {"events": events, "cursor": self._event_seq, "dropped": since < oldest - 1}
                if not self.connected:
                    return {"events": [], "cursor": self._event_seq, "dropped": False, "closed": True}
                remaining = None if deadline is None else deadline - time.time()
                if remaining is not None and remaining <= 0:
                    return {"events": [], "cursor": self._event_seq, "dropped": False}
                self._cond.wait(remaining)

    def observe(self) -> dict:
        """一次性返回完整观察快照，供 AI agent 做决策。

        包含自身状态、附近实体、玩家列表、背包、打开的容器、最近聊天，
        以及事件游标（后续用 ``events`` 增量拉取）。
        """
        with self._lock:
            self_state = {
                "username": self.username,
                "uuid": str(self.uuid),
                "entity_id": self.entity_id,
                "position": [round(v, 3) for v in self.position],
                "yaw": round(self.yaw, 3),
                "pitch": round(self.pitch, 3),
                "on_ground": self.on_ground,
                "health": self.health,
                "food": self.food,
                "saturation": round(self.saturation, 3),
                "game_mode": self.game_mode,
                "dimension": self.dimension,
                "held_slot": self.held_slot,
            }
            cursor = self._event_seq
            recent_chat = [
                {"seq": event["seq"], "time": event["time"], "text": event["text"],
                 "sender": (event["data"] or {}).get("sender")}
                for event in self._event_log
                if event["type"] == "chat"
            ][-10:]
        return {
            "connected": self.connected,
            "time": round(time.time(), 3),
            "self": self_state,
            "players": self.get_players(),
            "entities": self.get_entities(),
            "inventory": self.get_inventory(),
            "container": self.get_container(),
            "recent_chat": recent_chat,
            "event_cursor": cursor,
        }

    def status(self, timeout: float = 5.0) -> dict:
        from .connection import ping_server

        return ping_server(self.host, self.port, self.protocol_version, timeout)

    def __repr__(self) -> str:
        return (
            f"<Bot {self.username} {self.host}:{self.port} "
            f"pos={self.position} mode={protocol.GAME_MODE_NAMES.get(self.game_mode, self.game_mode)}>"
        )


# ---------------------------------------------------------------------- 辅助
def _random_bytes(count: int) -> bytes:
    import os

    return os.urandom(count)


def _read_game_profile(buf: PacketBuffer) -> dict[str, Any]:
    profile_id = buf.read_uuid()
    name = buf.read_string(16)
    property_count = buf.read_varint()
    properties = []
    for _ in range(max(0, property_count)):
        prop_name = buf.read_string(64)
        prop_value = buf.read_string(32767)
        signature = buf.read_string(1024) if buf.read_bool() else None
        properties.append({"name": prop_name, "value": prop_value, "signature": signature})
    return {"id": profile_id, "name": name, "properties": properties}


def _json_component_to_text(raw: str, translations: dict[str, str] | None = None) -> str:
    try:
        return component_to_text(json.loads(raw), translations)
    except (json.JSONDecodeError, TypeError):
        return raw


def _extract_whisper(
    node: Any, plain: str, translations: dict[str, str] | None = None
) -> tuple[str | None, str | None]:
    """从系统聊天节点中提取「私聊发送者 + 内容」。

    优先解析原版翻译键 commands.message.display.incoming（with=[发送者, 内容]）；
    否则回退到中英文纯文本形式（会先去掉 § 颜色码）。
    """
    if isinstance(node, dict):
        key = node.get("translate")
        if isinstance(key, str) and "message.display.incoming" in key:
            args = node.get("with") or []
            if len(args) >= 2:
                sender = _strip_codes(component_to_text(args[0], translations)).strip()
                message = _strip_codes(component_to_text(args[1], translations))
                return sender, message
    clean = _strip_codes(plain)
    separators = (
        " whispers to you: ",
        " whisper to you: ",
        "whispers to you: ",
        "悄悄地对你说：",
        "悄悄对你说：",
        "悄悄地对你说:",
        "悄悄对你说:",
        "悄悄地对你说 ",
        "悄悄对你说 ",
        "对你说：",
        "对你说:",
    )
    for sep in separators:
        if sep in clean:
            sender, message = clean.split(sep, 1)
            return _clean_sender(sender), message.strip()
    match = re.match(r"^(.+?)\s*(?:->|=>|→|\u2192)\s*(?:你|you)\s*[:：]\s*(.*)$", clean, re.IGNORECASE)
    if match:
        return _clean_sender(match.group(1)), match.group(2).strip()
    match = re.match(r"^\[?私聊\]?\s*(.+?)\s*[:：]\s*(.*)$", clean)
    if match:
        return _clean_sender(match.group(1)), match.group(2).strip()
    return None, None


_MC_CODE = re.compile(r"\u00a7.")


def _strip_codes(text: str | None) -> str:
    return _MC_CODE.sub("", text) if text else ""


def _clean_sender(text: str) -> str:
    return text.strip().strip("[]【】()（）<> \t")


def _degrees(radians: float) -> float:
    return radians * 180.0 / 3.141592653589793


def _atan2(y: float, x: float) -> float:
    import math

    return math.atan2(y, x)
