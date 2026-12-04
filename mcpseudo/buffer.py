"""MySQL 数据包缓冲区：实现 Minecraft 协议用到的所有基础类型读写。"""

from __future__ import annotations

import struct
import uuid

UINT64_MASK = (1 << 64) - 1


class BufferUnderflow(EOFError):
    pass


class PacketBuffer:
    """可读可写的字节缓冲区（Minecraft 协议用大端序）。"""

    __slots__ = ("_data", "_pos")

    def __init__(self, data: bytes = b"", pos: int = 0) -> None:
        self._data = bytearray(data)
        self._pos = pos

    # ------------------------------------------------------------------ 基础
    @property
    def data(self) -> bytes:
        return bytes(self._data)

    def remaining(self) -> int:
        return len(self._data) - self._pos

    def eof(self) -> bool:
        return self.remaining() <= 0

    def read(self, n: int) -> bytes:
        if n < 0:
            raise ValueError("n must be >= 0")
        end = self._pos + n
        if end > len(self._data):
            raise BufferUnderflow(f"需要 {n} 字节，但只剩 {self.remaining()} 字节")
        out = bytes(self._data[self._pos:end])
        self._pos = end
        return out

    def skip(self, n: int) -> None:
        self.read(n)

    def write(self, data: bytes) -> "PacketBuffer":
        self._data += data
        return self

    # ------------------------------------------------------------------ 整数
    def read_u8(self) -> int:
        return self.read(1)[0]

    def read_i8(self) -> int:
        return struct.unpack(">b", self.read(1))[0]

    def read_bool(self) -> bool:
        return self.read_u8() != 0

    def read_u16(self) -> int:
        return struct.unpack(">H", self.read(2))[0]

    def read_i16(self) -> int:
        return struct.unpack(">h", self.read(2))[0]

    def read_u32(self) -> int:
        return struct.unpack(">I", self.read(4))[0]

    def read_i32(self) -> int:
        return struct.unpack(">i", self.read(4))[0]

    def read_i64(self) -> int:
        return struct.unpack(">q", self.read(8))[0]

    def read_f32(self) -> float:
        return struct.unpack(">f", self.read(4))[0]

    def read_f64(self) -> float:
        return struct.unpack(">d", self.read(8))[0]

    def read_varint(self) -> int:
        num = 0
        shift = 0
        while True:
            b = self.read_u8()
            num |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
            if shift > 35:
                raise ValueError("VarInt 过长")
        # 转成有符号 32 位
        num &= 0xFFFFFFFF
        if num >= 1 << 31:
            num -= 1 << 32
        return num

    def read_varlong(self) -> int:
        num = 0
        shift = 0
        while True:
            b = self.read_u8()
            num |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
            if shift > 70:
                raise ValueError("VarLong 过长")
        num &= UINT64_MASK
        if num >= 1 << 63:
            num -= 1 << 64
        return num

    def read_uuid(self) -> uuid.UUID:
        return uuid.UUID(bytes=self.read(16))

    def read_string(self, max_length: int = 32767) -> str:
        length = self.read_varint()
        if length < 0 or length > max_length * 4:
            raise ValueError(f"字符串长度非法: {length}")
        return self.read(length).decode("utf-8", "replace")

    def read_identifier(self) -> str:
        return self.read_string(32767)

    # ------------------------------------------------------------------ 复合
    def read_byte_array(self) -> bytes:
        return self.read(self.read_varint())

    def read_block_pos(self) -> tuple[int, int, int]:
        return unpack_block_pos(self.read_i64())

    def read_vec3(self) -> tuple[float, float, float]:
        return self.read_f64(), self.read_f64(), self.read_f64()

    # ------------------------------------------------------------------ 写入
    def write_u8(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">B", value & 0xFF))

    def write_i8(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">b", value))

    def write_bool(self, value: bool) -> "PacketBuffer":
        return self.write_u8(1 if value else 0)

    def write_u16(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">H", value & 0xFFFF))

    def write_i16(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">h", value))

    def write_i32(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">i", value))

    def write_i64(self, value: int) -> "PacketBuffer":
        return self.write(struct.pack(">q", value))

    def write_f32(self, value: float) -> "PacketBuffer":
        return self.write(struct.pack(">f", value))

    def write_f64(self, value: float) -> "PacketBuffer":
        return self.write(struct.pack(">d", value))

    def write_varint(self, value: int) -> "PacketBuffer":
        value &= 0xFFFFFFFF
        while True:
            b = value & 0x7F
            value >>= 7
            if value:
                self.write_u8(b | 0x80)
            else:
                self.write_u8(b)
                return self

    def write_string(self, value: str, max_length: int = 32767) -> "PacketBuffer":
        raw = value.encode("utf-8")
        if len(value) > max_length:
            raise ValueError(f"字符串超过长度上限 {max_length}")
        self.write_varint(len(raw))
        return self.write(raw)

    def write_identifier(self, value: str) -> "PacketBuffer":
        return self.write_string(value)

    def write_uuid(self, value: uuid.UUID) -> "PacketBuffer":
        return self.write(value.bytes)

    def write_byte_array(self, value: bytes) -> "PacketBuffer":
        self.write_varint(len(value))
        return self.write(value)

    def write_block_pos(self, pos: tuple[int, int, int]) -> "PacketBuffer":
        return self.write_i64(pack_block_pos(*pos))

    def write_vec3(self, vec: tuple[float, float, float]) -> "PacketBuffer":
        return self.write_f64(vec[0]).write_f64(vec[1]).write_f64(vec[2])


def pack_block_pos(x: int, y: int, z: int) -> int:
    value = ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 0xFFF)
    if value >= 1 << 63:
        value -= 1 << 64
    return value


def unpack_block_pos(value: int) -> tuple[int, int, int]:
    value &= UINT64_MASK
    x = value >> 38
    z = (value >> 12) & 0x3FFFFFF
    y = value & 0xFFF
    if x >= 1 << 25:
        x -= 1 << 26
    if z >= 1 << 25:
        z -= 1 << 26
    if y >= 1 << 11:
        y -= 1 << 12
    return x, y, z


def encode_varint(value: int) -> bytes:
    return PacketBuffer().write_varint(value).data


def decode_varint(data: bytes, offset: int = 0) -> tuple[int, int]:
    """返回 (值, 新的偏移)。"""
    num = 0
    shift = 0
    index = offset
    while True:
        b = data[index]
        index += 1
        num |= (b & 0x7F) << shift
        if not b & 0x80:
            break
        shift += 7
    num &= 0xFFFFFFFF
    if num >= 1 << 31:
        num -= 1 << 32
    return num, index
