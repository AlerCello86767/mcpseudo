"""纯 Python 实现的 Minecraft 登录加密所需算法。

包含：
- AES-128 分组加密（仅加密方向，用于 CFB8 密钥流）
- AES/CFB8 流加密（Minecraft 连接加密）
- RSA PKCS#1 v1.5 公钥加密（用于加密共享密钥）
- Minecraft 会话服务器哈希
"""

from __future__ import annotations

import hashlib
import os

SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)

RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(value: int) -> int:
    value <<= 1
    if value & 0x100:
        value ^= 0x11B
    return value & 0xFF


def _mul(a: int, b: int) -> int:
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        a = _xtime(a)
        b >>= 1
    return result


# 预计算表：SubBytes 用 C 级 translate，MixColumns 用查表（避免逐位 _mul 循环）
SBOX_TABLE = bytes(SBOX)
MUL2 = bytes(_xtime(v) for v in range(256))
MUL3 = bytes((_xtime(v) ^ v) for v in range(256))


class AES128:
    def __init__(self, key: bytes) -> None:
        if len(key) != 16:
            raise ValueError("AES-128 需要 16 字节密钥")
        words = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
        for i in range(4, 44):
            temp = words[i - 1][:]
            if i % 4 == 0:
                temp = temp[1:] + temp[:1]
                temp = [SBOX[b] for b in temp]
                temp[0] ^= RCON[i // 4 - 1]
            words.append([words[i - 4][j] ^ temp[j] for j in range(4)])
        self._round_keys: list[int] = []
        for word in words:
            self._round_keys.extend(word)

    def encrypt_block(self, block: bytes) -> bytes:
        state = bytearray(block)
        self._add_round_key(state, 0)
        for rnd in range(1, 10):
            state[:] = state.translate(SBOX_TABLE)
            self._shift_rows(state)
            self._mix_columns(state)
            self._add_round_key(state, rnd)
        state[:] = state.translate(SBOX_TABLE)
        self._shift_rows(state)
        self._add_round_key(state, 10)
        return bytes(state)

    def _add_round_key(self, state: bytearray, rnd: int) -> None:
        offset = rnd * 16
        for i in range(16):
            state[i] ^= self._round_keys[offset + i]

    @staticmethod
    def _shift_rows(state: bytearray) -> None:
        for row in range(1, 4):
            values = [state[4 * col + row] for col in range(4)]
            for col in range(4):
                state[4 * col + row] = values[(col + row) % 4]

    @staticmethod
    def _mix_columns(state: bytearray) -> None:
        for col in range(4):
            i = 4 * col
            a0, a1, a2, a3 = state[i], state[i + 1], state[i + 2], state[i + 3]
            state[i] = MUL2[a0] ^ MUL3[a1] ^ a2 ^ a3
            state[i + 1] = a0 ^ MUL2[a1] ^ MUL3[a2] ^ a3
            state[i + 2] = a0 ^ a1 ^ MUL2[a2] ^ MUL3[a3]
            state[i + 3] = MUL3[a0] ^ a1 ^ a2 ^ MUL2[a3]


class CFB8Cipher:
    """AES/CFB8；加密与解密各用一个实例（IV 都等于密钥）。"""

    def __init__(self, key: bytes) -> None:
        if len(key) != 16:
            raise ValueError("连接密钥必须为 16 字节")
        self._aes = AES128(key)
        self._shift_register = bytearray(key)

    def _keystream_byte(self) -> int:
        return self._aes.encrypt_block(bytes(self._shift_register))[0]

    def encrypt(self, data: bytes) -> bytes:
        out = bytearray()
        for plain in data:
            cipher = plain ^ self._keystream_byte()
            self._shift_register = self._shift_register[1:] + bytes((cipher,))
            out.append(cipher)
        return bytes(out)

    def decrypt(self, data: bytes) -> bytes:
        out = bytearray()
        for cipher in data:
            plain = cipher ^ self._keystream_byte()
            self._shift_register = self._shift_register[1:] + bytes((cipher,))
            out.append(plain)
        return bytes(out)


class _CryptographyCFB8:
    """基于 cryptography（OpenSSL）的 AES/CFB8，C 实现，速度远快于纯 Python。"""

    def __init__(self, key: bytes) -> None:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        cipher = Cipher(algorithms.AES(key), modes.CFB8(key))
        self._enc = cipher.encryptor()
        self._dec = cipher.decryptor()

    def encrypt(self, data: bytes) -> bytes:
        return self._enc.update(data)

    def decrypt(self, data: bytes) -> bytes:
        return self._dec.update(data)


class _PyCryptodomeCFB8:
    """基于 pycryptodome 的 AES/CFB8（segment_size=8），C 实现。"""

    def __init__(self, key: bytes) -> None:
        from Crypto.Cipher import AES

        self._cipher = AES.new(key, AES.MODE_CFB, iv=key, segment_size=8)

    def encrypt(self, data: bytes) -> bytes:
        return self._cipher.encrypt(data)

    def decrypt(self, data: bytes) -> bytes:
        return self._cipher.decrypt(data)


def new_cfb8(key: bytes):
    """创建 AES/CFB8 加解密器：优先原生库（cryptography / pycryptodome），否则纯 Python。"""
    try:
        return _CryptographyCFB8(key)
    except Exception:
        pass
    try:
        return _PyCryptodomeCFB8(key)
    except Exception:
        pass
    return CFB8Cipher(key)


def cfb8_backend_name() -> str:
    """返回当前可用的 AES/CFB8 后端名（用于日志/诊断）。"""
    try:
        _CryptographyCFB8(b"\x00" * 16)
        return "cryptography"
    except Exception:
        pass
    try:
        _PyCryptodomeCFB8(b"\x00" * 16)
        return "pycryptodome"
    except Exception:
        pass
    return "pure-python"


class EncryptionError(Exception):
    pass


def _read_der_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if offset + 2 > len(data):
        raise EncryptionError("DER 数据不完整")
    tag = data[offset]
    offset += 1
    length = data[offset]
    offset += 1
    if length & 0x80:
        count = length & 0x7F
        if count == 0 or offset + count > len(data):
            raise EncryptionError("DER 长度非法")
        length = int.from_bytes(data[offset:offset + count], "big")
        offset += count
    end = offset + length
    if end > len(data):
        raise EncryptionError("DER 长度超出范围")
    return tag, data[offset:end], end


def parse_rsa_public_key(der: bytes) -> tuple[int, int]:
    """解析 X.509 SubjectPublicKeyInfo，返回 (n, e)。"""
    tag, body, _ = _read_der_tlv(der, 0)
    if tag != 0x30:
        raise EncryptionError("不是 SEQUENCE 结构")
    # AlgorithmIdentifier
    _, _, offset = _read_der_tlv(body, 0)
    tag, bit_string, _ = _read_der_tlv(body, offset)
    if tag != 0x03 or not bit_string:
        raise EncryptionError("缺少 BIT STRING 公钥")
    tag, rsa_seq, _ = _read_der_tlv(bit_string[1:], 0)
    if tag != 0x30:
        raise EncryptionError("RSA 公钥结构非法")
    tag, modulus, offset = _read_der_tlv(rsa_seq, 0)
    tag2, exponent, _ = _read_der_tlv(rsa_seq, offset)
    if tag != 0x02 or tag2 != 0x02:
        raise EncryptionError("RSA 参数类型非法")
    return int.from_bytes(modulus, "big"), int.from_bytes(exponent, "big")


def rsa_pkcs1_encrypt(public_key_der: bytes, message: bytes) -> bytes:
    n, e = parse_rsa_public_key(public_key_der)
    size = (n.bit_length() + 7) // 8
    if len(message) > size - 11:
        raise EncryptionError("待加密数据过长")
    padding_length = size - len(message) - 3
    padding = bytearray()
    while len(padding) < padding_length:
        byte = os.urandom(1)[0]
        if byte != 0:
            padding.append(byte)
    encoded = b"\x00\x02" + bytes(padding) + b"\x00" + message
    cipher = pow(int.from_bytes(encoded, "big"), e, n)
    return cipher.to_bytes(size, "big")


def minecraft_server_hash(server_id: str, shared_secret: bytes, public_key: bytes) -> str:
    digest = hashlib.sha1(server_id.encode("utf-8") + shared_secret + public_key).digest()
    value = int.from_bytes(digest, "big", signed=True)
    return format(value, "x")
