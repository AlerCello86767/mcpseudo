"""Yggdrasil 认证客户端（兼容 LittleSkin / Blessing Skin / Mojang 旧接口）。

LittleSkin 默认基址：https://littleskin.cn/api/yggdrasil
端点遵循标准 Yggdrasil 规范：
  POST {base}/authserver/authenticate   账号密码登录
  POST {base}/authserver/refresh        刷新 access_token
  POST {base}/sessionserver/session/minecraft/join   通知会话服“加入某服务器”

仅依赖标准库，无第三方包。
"""

from __future__ import annotations

import json
import uuid
import urllib.error
import urllib.request
from pathlib import Path

__all__ = [
    "AuthError",
    "DEFAULT_BASE_URL",
    "authenticate",
    "refresh",
    "join",
    "normalize_profile_id",
    "load_auth_config",
]

DEFAULT_BASE_URL = "https://littleskin.cn/api/yggdrasil"
DEFAULT_TIMEOUT = 10.0

# Mojang 官方会话服（正版微软账号 join/hasJoined 用）。
MOJANG_SESSION_ROOT = "https://sessionserver.mojang.com/session/minecraft"


class AuthError(Exception):
    """认证失败（账号密码错误、令牌失效、加入被拒等）。"""


def _post_json(url: str, payload: dict, timeout: float) -> dict | None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "mcpseudo"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            if not body:
                return None
            return json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            detail = ""
        parsed = {}
        if detail:
            try:
                parsed = json.loads(detail)
            except json.JSONDecodeError:
                parsed = {"raw": detail}
        raise AuthError(f"HTTP {exc.code} {parsed.get('errorMessage') or parsed.get('error') or detail[:200]}")
    except urllib.error.URLError as exc:
        raise AuthError(f"网络错误: {exc.reason}")


def normalize_profile_id(profile_id: str) -> uuid.UUID:
    """把 Yggdrasil 返回的 32 位无连字符 hex（或带连字符）转成 uuid.UUID。"""
    return uuid.UUID(profile_id)


def _pick_profile(resp: dict) -> dict:
    prof = resp.get("selectedProfile")
    if not prof:
        avail = resp.get("availableProfiles") or []
        if not avail:
            raise AuthError("账号没有可用角色（请先在皮肤站创建角色）")
        prof = avail[0]
    if "id" not in prof or "name" not in prof:
        raise AuthError(f"认证返回缺少角色信息: {prof}")
    return {"id": prof["id"], "name": prof["name"]}


def authenticate(
    base: str,
    username: str,
    password: str,
    client_token: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """用账号密码登录，返回 {"access_token","client_token","profile":{"id","name"}}。"""
    if client_token is None:
        client_token = uuid.uuid4().hex
    resp = _post_json(
        base.rstrip("/") + "/authserver/authenticate",
        {
            "username": username,
            "password": password,
            "clientToken": client_token,
            "agent": {"name": "Minecraft", "version": 1},
        },
        timeout,
    )
    if not resp or "accessToken" not in resp:
        raise AuthError("认证响应缺少 accessToken")
    return {
        "access_token": resp["accessToken"],
        "client_token": resp.get("clientToken", client_token),
        "profile": _pick_profile(resp),
    }


def refresh(
    base: str,
    access_token: str,
    client_token: str | None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """刷新 access_token，返回同 authenticate 的结构。"""
    payload = {"accessToken": access_token}
    if client_token:
        payload["clientToken"] = client_token
    resp = _post_json(base.rstrip("/") + "/authserver/refresh", payload, timeout)
    if not resp or "accessToken" not in resp:
        raise AuthError("刷新令牌失败：响应缺少 accessToken")
    return {
        "access_token": resp["accessToken"],
        "client_token": resp.get("clientToken", client_token),
        "profile": _pick_profile(resp),
    }


def join(
    base: str,
    access_token: str,
    profile_id: str,
    server_id: str,
    timeout: float = DEFAULT_TIMEOUT,
    session_root: str | None = None,
) -> None:
    """通知会话服客户端要加入某服务器。成功返回 None，失败抛 AuthError。

    ``session_root`` 为完整会话根路径（到 ``/session/minecraft`` 为止）：
      - 提供时：``POST {session_root}/join``（正版用 ``auth.MOJANG_SESSION_ROOT``）
      - 省略时：``POST {base}/sessionserver/session/minecraft/join``（LittleSkin 等）
    """
    if session_root:
        url = session_root.rstrip("/") + "/join"
    else:
        url = base.rstrip("/") + "/sessionserver/session/minecraft/join"
    _post_json(
        url,
        {"accessToken": access_token, "selectedProfile": profile_id, "serverId": server_id},
        timeout,
    )


def load_auth_config(path: str = "auth.json") -> dict:
    """从 JSON 文件读取连接/认证配置。

    文件结构示例::

        {
          "host": "127.0.0.1",
          "port": 25565,
          "auth": { "username": "...", "password": "...", "base": "..." }
        }

    省略 ``auth`` 时按离线模式连接。该文件通常加入 .gitignore 避免泄露凭据。
    """
    p = Path(path)
    if not p.exists():
        raise AuthError(
            f"找不到配置文件 {p}。请复制 auth.example.json 为 auth.json 并填写账号密码。"
        )
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)
