# mcpseudo — 无界面 Minecraft 客户端 / 远程控制 Bot

纯 Python（协议 777 / Minecraft 26.3）实现的无图形界面 Minecraft 玩家客户端。
服务器看到的就是一个普通玩家，可用于自动化、挂机、远程控制等场景。

支持：离线 / 第三方 Yggdrasil（LittleSkin 等）/ 微软正版三种账号登录，
加密握手、压缩、心跳、进服、聊天、移动、挖掘放置、背包与实体读取均已实现。

---

## 1. 环境要求

- Python **3.10+**
- **开箱即用**：发布包已内置纯 Python 依赖到 `vendor/`（`mcauth3` 及其依赖），
  `python ms_login.py` 会自动从 `vendor/` 加载，**无需 pip install**。
- 如需自行安装依赖（例如从源码跑、或想用更新的版本）才执行：

```bash
pip install -r requirements.txt
```

> **性能提示**：AES/CFB8 默认用纯 Python 实现（约 30~40 KB/s）。进大服时配置阶段
> 数据较多，可能出现进服慢/超时。建议安装原生加速库（**自动生效，无需改代码**）：
> `pip install pycryptodome`（或 `pip install cryptography`）。
> 也可用 `python ms_connect.py --debug` 查看卡在哪一步、`--timeout 120` 放宽超时。

## 2. 目录说明

| 文件 | 说明 |
|---|---|
| `mcpseudo/` | 客户端库（Bot / 协议 / 加密 / 物品解析 / 控制服务等） |
| `vendor/` | 内置的纯 Python 依赖（开箱即用，免 pip install） |
| `example.py` | 最小示例：进服后每秒发一条 hello |
| `remote.py` | 入口：登录 + 启动 TCP 控制服务（默认 12345） |
| `test_client.py` | 最小 TCP 控制客户端（演示发指令、收回执） |
| `ms_login.py` | 微软正版设备码登录（生成 `msauth.json`） |
| `ms_connect.py` | 用正版令牌进服测试 |
| `auth.example.json` | 配置模板（复制为 `auth.json` 使用） |

## 3. 配置（`auth.json`）

复制模板后修改：

```bash
copy auth.example.json auth.json     # Windows
```

```json
{
  "host": "服务器地址",
  "port": 25565,
  "command_whitelist": ["允许私聊控制 bot 的玩家名"],
  "auth": { "username": "邮箱", "password": "密码", "base": "https://littleskin.cn/api/yggdrasil" }
}
```

三种登录方式：
- **离线服**：删除整个 `"auth"` 字段。
- **LittleSkin / 第三方 Yggdrasil**：填写 `auth` 的 `username/password/base`。
- **微软正版**：`auth.json` 不需要 `auth`；改为先运行 `python ms_login.py` 生成 `msauth.json`，再用 `python remote.py --ms`。

## 4. 快速开始

```bash
# 1) 简单示例：进服并发 hello
python example.py

# 2) 远程控制（LittleSkin/离线账号）
python remote.py                 # 监听 0.0.0.0:12345

# 3) 远程控制（微软正版账号）
python ms_login.py               # 首次：浏览器输设备码授权；之后可 --refresh 静默续期
python remote.py --ms

# 4) 另一台机器/程序作为控制端连接
python test_client.py
```

## 5. 远程控制协议（端口 12345）

TCP、**一行一个 JSON**，每行回一条 JSON 回执：`{"id":.., "ok":true, "result":{...}}` / `{"ok":false,"error":"..."}`。

指令（`op`）：

| op | 参数 | 作用 |
|---|---|---|
| `state` | – | 连接状态、坐标、朝向、血量、维度等 |
| `look` | `yaw,pitch` | 设置朝向 |
| `look_at` | `x,y,z` | 看向某点 |
| `move_to` | `x,y,z` | 走到坐标（带阻挡检测） |
| `stop` | – | 中止移动 |
| `select_slot` | `slot`(0-8) | 切换快捷栏 |
| `use_item` | `hand?` | 右键 |
| `use_item_on` | `x,y,z,face?` | 右键方块 |
| `interact` | `entity_id,hand?` | 右键实体 |
| `attack` | `entity_id` | 左键实体 |
| `swing` | – | 左键空挥 |
| `break_block` | `x,y,z,face?,duration?` | 挖掘方块 |
| `get_inventory` | – | 背包快照 |
| `get_entities` | – | 附近实体（按距离） |
| `chat` | `message` | 发言 |
| `command` | `command` | 执行命令（不带 `/`） |
| `disconnect` | – | 退出游戏 |

## 6. 游戏内私聊指令

白名单（`command_whitelist`）玩家用 `/msg <bot名> <指令>` 控制 bot，bot 会私聊回执：

`jump`、`goto x y z`、`face yaw pitch` / `face x y z`、`use`、`slot N`、`offhand`、`say 文本`、`stop`、`state`。

## 7. 安全须知

- `auth.json`、`msauth.json` 含**账号密码 / 令牌**，切勿提交或分发给他人（已加入 `.gitignore`）。
- 分发时只发 `dist/` 里生成的发布包（已自动剔除凭据文件）。

## 8. 打包发布

```powershell
powershell -ExecutionPolicy Bypass -File build_release.ps1
```

会生成 `dist/mcpseudo-release-<版本>-<日期>.zip`，自动**排除**：`auth.json`、`msauth.json`、
`参考源码/`、`.trae/`、`.screenshots/`、`__pycache__/`、`*.pyc`、`*.log`。

**分发流程：**
1. 运行打包脚本，得到 zip；
2. 把 zip 发给用户；
3. 用户解压 → `pip install -r requirements.txt`；
4. 复制 `auth.example.json` 为 `auth.json`，填好服务器与账号；
5. `python remote.py`（或 `--ms`）启动，`test_client.py` 联调。
