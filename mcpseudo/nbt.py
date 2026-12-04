"""极简 NBT 读取器（仅用于解析聊天/断开原因等网络 NBT）。"""

from __future__ import annotations

import struct
from typing import Any

from .buffer import PacketBuffer
from .lang import translate_component

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class NbtReader:
    def __init__(self, buf: PacketBuffer) -> None:
        self._buf = buf

    def read_root(self) -> Any:
        """读取网络 NBT 的根标签（无根名）。"""
        tag_type = self._buf.read_u8()
        if tag_type == TAG_END:
            return None
        return self._read_payload(tag_type)

    def _read_payload(self, tag_type: int) -> Any:
        buf = self._buf
        if tag_type == TAG_BYTE:
            return buf.read_i8()
        if tag_type == TAG_SHORT:
            return buf.read_i16()
        if tag_type == TAG_INT:
            return buf.read_i32()
        if tag_type == TAG_LONG:
            return buf.read_i64()
        if tag_type == TAG_FLOAT:
            return buf.read_f32()
        if tag_type == TAG_DOUBLE:
            return buf.read_f64()
        if tag_type == TAG_BYTE_ARRAY:
            length = buf.read_i32()
            return list(buf.read(length))
        if tag_type == TAG_STRING:
            return _read_nbt_string(buf)
        if tag_type == TAG_LIST:
            element_type = buf.read_u8()
            length = buf.read_i32()
            return [self._read_payload(element_type) for _ in range(max(0, length))]
        if tag_type == TAG_COMPOUND:
            result: dict[str, Any] = {}
            while True:
                child_type = buf.read_u8()
                if child_type == TAG_END:
                    break
                name = _read_nbt_string(buf)
                result[name] = self._read_payload(child_type)
            return result
        if tag_type == TAG_INT_ARRAY:
            length = buf.read_i32()
            return list(struct.unpack(f">{length}i", buf.read(4 * length))) if length > 0 else []
        if tag_type == TAG_LONG_ARRAY:
            length = buf.read_i32()
            return list(struct.unpack(f">{length}q", buf.read(8 * length))) if length > 0 else []
        raise ValueError(f"未知 NBT 标签类型: {tag_type}")


def _read_nbt_string(buf: PacketBuffer) -> str:
    """NBT 字符串使用 2 字节无符号长度，而不是协议 VarInt。"""
    length = buf.read_u16()
    return buf.read(length).decode("utf-8", "replace")


def read_nbt(buf: PacketBuffer) -> Any:
    return NbtReader(buf).read_root()


def component_to_text(component: Any, translations: dict[str, str] | None = None) -> str:
    """把聊天组件（字符串或 NBT 结构）转成可读文本。

    ``translations`` 为翻译表时，translate 组件会被解析成对应语言的文本；
    否则只输出原始翻译键（与未加载语言资源时的行为一致）。
    """

    def render(node: Any) -> str:
        if node is None:
            return ""
        if isinstance(node, str):
            return node
        if isinstance(node, (int, float, bool)):
            return str(node)
        if isinstance(node, list):
            return "".join(render(item) for item in node)
        if isinstance(node, dict):
            parts: list[str] = []
            if "text" in node:
                parts.append(str(node["text"]))
            elif "translate" in node:
                parts.append(
                    translate_component(
                        str(node["translate"]),
                        node.get("with") or [],
                        translations,
                        node.get("fallback"),
                        render,
                    )
                )
            elif "" in node:
                # DFU 把纯标量（数字/字符串）组件存在空键 "" 下，例如 {"": 2}
                parts.append(render(node[""]))
            elif "score" in node:
                score = node["score"]
                if isinstance(score, dict):
                    parts.append(str(score.get("value", "")))
            elif "selector" in node:
                parts.append(str(node["selector"]))
            elif "keybind" in node:
                parts.append(str(node["keybind"]))
            elif "nbt" in node:
                parts.append(str(node["nbt"]))
            elif "object" in node:
                parts.append(str(node["object"]))
            for extra in node.get("extra") or []:
                parts.append(render(extra))
            return "".join(parts)
        return str(node)

    return render(component)
