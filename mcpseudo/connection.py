"""底层连接：负责分帧、压缩、加密与数据包收发。"""

from __future__ import annotations

import socket
import struct
import threading
import zlib

from . import protocol
from .buffer import PacketBuffer, decode_varint, encode_varint
from .crypto import CFB8Cipher


class ConnectionClosed(ConnectionError):
    pass


class Connection:
    def __init__(self, host: str, port: int, connect_timeout: float = 10.0) -> None:
        self.host = host
        self.port = port
        self._connect_timeout = connect_timeout
        self._socket: socket.socket | None = None
        self._send_lock = threading.Lock()
        self._compression_threshold = -1
        self._encryptor: CFB8Cipher | None = None
        self._decryptor: CFB8Cipher | None = None
        self._closed = False

    # ------------------------------------------------------------------ 生命周期
    @property
    def closed(self) -> bool:
        return self._closed

    def connect(self) -> None:
        self._socket = socket.create_connection(
            (self.host, self.port), timeout=self._connect_timeout
        )
        self._socket.settimeout(None)
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def close(self) -> None:
        self._closed = True
        if self._socket is not None:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

    # ------------------------------------------------------------------ 加密/压缩
    def enable_compression(self, threshold: int) -> None:
        self._compression_threshold = threshold

    def enable_encryption(self, shared_secret: bytes) -> None:
        self._encryptor = CFB8Cipher(shared_secret)
        self._decryptor = CFB8Cipher(shared_secret)

    # ------------------------------------------------------------------ 发送
    def send(self, packet_id: int, payload: bytes = b"") -> None:
        packet = encode_varint(packet_id) + payload
        frame = self._pack_frame(packet)
        with self._send_lock:
            self._send_all(self._maybe_encrypt(frame))

    def _pack_frame(self, packet: bytes) -> bytes:
        if self._compression_threshold >= 0:
            if len(packet) >= self._compression_threshold:
                data = zlib.compress(packet)
                body = encode_varint(len(packet)) + data
            else:
                body = b"\x00" + packet
        else:
            body = packet
        return encode_varint(len(body)) + body

    def _maybe_encrypt(self, data: bytes) -> bytes:
        return self._encryptor.encrypt(data) if self._encryptor else data

    def _send_all(self, data: bytes) -> None:
        if self._socket is None:
            raise ConnectionClosed("连接已关闭")
        try:
            self._socket.sendall(data)
        except OSError as exc:
            raise ConnectionClosed(f"发送失败: {exc}") from exc

    # ------------------------------------------------------------------ 接收
    def recv(self) -> tuple[int, PacketBuffer]:
        packet = self._read_frame()
        packet_id, offset = decode_varint(packet, 0)
        return packet_id, PacketBuffer(packet[offset:])

    def _read_frame(self) -> bytes:
        length = self._read_varint_stream()
        if length <= 0 or length > 8 * 1024 * 1024:
            raise ValueError(f"非法数据包长度: {length}")
        body = self._read_exact(length)
        if self._compression_threshold >= 0:
            data_length, offset = decode_varint(body, 0)
            data = body[offset:]
            if data_length != 0:
                data = zlib.decompress(data)
                if len(data) != data_length:
                    raise ValueError("解压后长度与声明不一致")
            return data
        return body

    def _read_varint_stream(self) -> int:
        num = 0
        shift = 0
        while True:
            b = self._read_exact(1)[0]
            num |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
            if shift > 35:
                raise ValueError("VarInt 过长")
        return num

    def _read_exact(self, count: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < count:
            try:
                chunk = self._raw_recv(count - len(chunks))
            except socket.timeout:
                raise
            except OSError as exc:
                raise ConnectionClosed(f"连接中断: {exc}") from exc
            if not chunk:
                raise ConnectionClosed("服务器关闭了连接")
            chunks += chunk
        return bytes(chunks)

    def _raw_recv(self, count: int) -> bytes:
        if self._socket is None:
            raise ConnectionClosed("连接已关闭")
        data = self._socket.recv(count)
        if data and self._decryptor:
            data = self._decryptor.decrypt(data)
        return data


# ---------------------------------------------------------------------- 状态查询
def ping_server(
    host: str,
    port: int = 25565,
    protocol_version: int = protocol.PROTOCOL_VERSION,
    timeout: float = 5.0,
) -> dict:
    """发送状态查询（Server List Ping），返回服务器返回的 JSON。"""
    import json

    sock = socket.create_connection((host, port), timeout=timeout)
    try:
        host_bytes = host.encode("utf-8")
        payload = (
            b"\x00"
            + encode_varint(protocol_version)
            + encode_varint(len(host_bytes))
            + host_bytes
            + struct.pack(">H", port)
            + b"\x01"
        )
        sock.sendall(encode_varint(len(payload)) + payload)
        sock.sendall(encode_varint(1) + b"\x00")

        def read_varint() -> int:
            num = 0
            shift = 0
            while True:
                b = sock.recv(1)[0]
                num |= (b & 0x7F) << shift
                if not b & 0x80:
                    return num
                shift += 7

        length = read_varint()
        data = b""
        while len(data) < length:
            data += sock.recv(length - len(data))
        offset = 0
        _, offset = decode_varint(data, offset)
        text_length, offset = decode_varint(data, offset)
        return json.loads(data[offset:offset + text_length].decode("utf-8"))
    finally:
        sock.close()
