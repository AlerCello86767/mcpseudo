"""微软正版账号登录（设备码流程），把令牌与档案保存到 msauth.json。

用法::

    python ms_login.py            # 首次：浏览器打开链接、输入设备码完成授权
    python ms_login.py --refresh  # 之后：用已保存的 refresh_token 静默续期

保存内容::
    {"access_token": "...", "refresh_token": "...", "profile": {"id": "...", "name": "..."}}
"""

from __future__ import annotations

import json
import os
import sys

# 优先使用随包内置的依赖（vendor/），实现开箱即用、无需 pip install
_VENDOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor")
if os.path.isdir(_VENDOR) and _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

from mcauth3 import MCMSA

TOKEN_FILE = "msauth.json"


def main() -> int:
    auth = MCMSA()
    if "--refresh" in sys.argv:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            refresh_token = json.load(f)["refresh_token"]
        print("[ms] 使用 refresh_token 静默续期 ...", flush=True)
        result = auth.refresh_auth(refresh_token)
    else:
        device = auth.start_auth()
        print("[ms] 请打开浏览器访问：", device["verification_uri"], flush=True)
        print("[ms] 输入设备码：", device["user_code"], flush=True)
        print(f"[ms] 设备码 {device['expires_in'] // 60} 分钟内有效，等待授权 ...", flush=True)
        result = auth.finish_auth(device)

    payload = {
        "access_token": result["tokens"]["minecraft_access_token"],
        "refresh_token": result["tokens"]["microsoft_refresh_token"],
        "profile": {"id": result["profile"]["id"], "name": result["profile"]["name"]},
    }
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("[ms] 已保存 msauth.json，玩家:", payload["profile"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
