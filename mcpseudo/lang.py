"""Minecraft 语言文件加载与翻译键格式化。

翻译表来自客户端资源包 assets/minecraft/lang/<code>.json。库内至少内置
``en_us``（所有版本的权威回退），其它语言可按需放入 ``mcpseudo/lang/`` 目录。
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache

__all__ = ["load_language", "format_translation", "translate_component"]

_LANG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lang")

# Java String.format 风格: %s / %d / %1$s / %1$d / %%
# 所有占位符统一按字符串替换（参数在调用前已字符串化）。
_FORMAT_RE = re.compile(r"%(?:(\d+)\$)?([a-zA-Z])|(%%)")


@lru_cache(maxsize=None)
def load_language(code: str | None) -> dict[str, str]:
    """加载语言表，找不到时返回空 dict（调用方应回退 en_us）。"""
    if not code:
        code = "en_us"
    candidates = [code.lower()]
    if "_" in code:
        candidates.append(code.split("_", 1)[0].lower())
    for name in candidates:
        path = os.path.join(_LANG_DIR, f"{name}.json")
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items()}
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def format_translation(template: str, args: list[str]) -> str:
    """把 ``%s`` / ``%1$s`` 等占位符替换成 args，``%%`` -> ``%``。"""
    if not args:
        return template.replace("%%", "%")
    parts: list[str] = []
    last = 0
    seq = 0
    for match in _FORMAT_RE.finditer(template):
        parts.append(template[last:match.start()])
        last = match.end()
        if match.group(3) == "%%":
            parts.append("%")
        elif match.group(1):  # %1$s 定位参数
            index = int(match.group(1)) - 1
            parts.append(str(args[index]) if 0 <= index < len(args) else match.group(0))
        else:  # %s 顺序参数
            if seq < len(args):
                parts.append(str(args[seq]))
                seq += 1
            else:
                parts.append(match.group(0))
    parts.append(template[last:])
    return "".join(parts)


def translate_component(
    key: str,
    raw_args: list,
    translations: dict[str, str] | None,
    fallback: str | None,
    render,
) -> str:
    """解析一个 translate 组件。

    ``render`` 是把任意子组件转成文本的函数（用于递归解析 with 参数）。
    """
    args = [render(arg) for arg in (raw_args or [])]
    template = None
    if translations:
        template = translations.get(key)
    if template is None:
        template = fallback or key
    return format_translation(template, args)
