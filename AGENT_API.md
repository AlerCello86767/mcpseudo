# AI Agent 控制接口说明

本文档描述如何把 `mcpseudo` 机器人暴露给 AI agent（LLM / 自动化脚本 / MCP 工具）。

设计目标是 **观察 → 决策 → 动作 → 观察** 的闭环：

```
AI Agent  ──TCP 换行 JSON──▶  ControlServer (端口 12345)  ──▶  Bot  ──▶  Minecraft 服务器
          ◀── 一行 JSON 回执 ──
```

- **观察**：`observe` 拿全量快照，`events` / `wait_event` 拿增量事件。
- **动作**：`move_to` / `look` / `use_item` / `chat` 等。
- **并发**：只读指令和 `stop` 不占用执行锁，所以 agent 可以在 `move_to` 执行期间继续观察、随时中止。

---

## 1. 启动

```bash
# 1) 正版账号进服 + 启动控制服务（监听 0.0.0.0:12345）
python remote.py --ms

# 2) 或使用 LittleSkin / 离线账号（auth.json）
python remote.py --port 12345

# 3) 交互式命令行客户端
python test_client.py 127.0.0.1 12345
```

控制服务启动后会打印 `[control] 监听 0.0.0.0:12345`。

---

## 2. 传输协议

TCP 长连接，**一行一个 JSON**（`\n` 结尾），一问一答。

请求：

```json
{"id": 1, "op": "move_to", "x": 10, "y": 64, "z": 0}
```

回执：

```json
{"id": 1, "ok": true, "result": {"reached": true, "position": [9.8, 64.0, 0.1], "distance": 0.22}}
```

失败：

```json
{"id": 1, "ok": false, "error": "KeyError: 'x'"}
```

- `id` 可选，原样回传，便于多请求复用同一连接时匹配。
- 未知操作返回 `{"ok": false, "error": "ValueError: 未知操作: xxx"}`。

---

## 3. 观察接口

### 3.1 `observe` —— 全量快照（推荐入口）

```json
{"op": "observe"}
```

回执示例：

```json
{
  "connected": true,
  "time": 1765250000.123,
  "self": {
    "username": "AgentBot",
    "uuid": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
    "entity_id": 1234,
    "position": [8.231, 112.0, 8.715],
    "yaw": 90.0,
    "pitch": 0.0,
    "on_ground": true,
    "health": 20.0,
    "food": 20,
    "saturation": 5.0,
    "game_mode": 0,
    "dimension": "minecraft:overworld",
    "held_slot": 0
  },
  "players": [
    {
      "uuid": "11111111-2222-3333-4444-555555555555",
      "name": "AlerCello86767",
      "game_mode": 0,
      "latency": 42,
      "listed": true,
      "display_name": null,
      "position": [7.6, 112.0, 8.3],
      "distance": 0.8
    }
  ],
  "entities": [
    {"id": 1533, "uuid": "...", "type": "minecraft:zombie", "position": [7.591, 112.0, 8.3], "distance": 0.9}
  ],
  "inventory": {
    "slots": {"0": {"item": "minecraft:diamond_sword", "item_id": 900, "count": 1}},
    "complete": true,
    "errors": []
  },
  "container": {"open": false},
  "recent_chat": [
    {"seq": 37, "time": 1765249999.5, "text": "你好", "sender": "AlerCello86767"}
  ],
  "event_cursor": 38
}
```

说明：

- `position` 只保留 3 位小数；`distance` 是与 bot 的距离。
- `players` 来自 Tab 列表；只有该玩家实体在附近时才有 `position` / `distance`。
- `entities` 里玩家实体会带 `"type": "player"` 和 `"name"`。
- `recent_chat` 是最近 10 条聊天事件（含系统消息和私聊）。
- `event_cursor` 是当前事件序号，传给之后的 `events` / `wait_event` 即可只取新事件。

### 3.2 `state` —— 轻量自身状态

```json
{"op": "state"}
```

字段与 `observe.self` 一致，外加 `connected`。适合高频轮询（不扫描实体/背包）。

### 3.3 `get_players` —— 玩家列表

```json
{"op": "get_players"}
```

返回 `{"players": [...]}`，元素结构同 `observe.players`。

### 3.4 `get_entities` —— 附近实体

```json
{"op": "get_entities"}
```

返回按距离升序的实体数组：`id`（服务端实体 id，用于 `attack` / `interact`）、`uuid`、`type`、`position`、`distance`。

### 3.5 `get_inventory` —— 背包

```json
{"op": "get_inventory"}
```

```json
{"slots": {"0": {"item": "minecraft:stone", "item_id": 1, "count": 64}}, "complete": true, "errors": []}
```

槽位编号：`0-8` 快捷栏，`9-35` 主背包，`36-39` 盔甲，`40` 副手（以服务端 `set_player_inventory` 为准）。

### 3.6 `get_container` —— 打开的容器

```json
{"op": "get_container"}
```

关闭时：

```json
{"open": false}
```

打开时：

```json
{
  "open": true,
  "id": 119,
  "type": 3,
  "title": "传送菜单",
  "size": 72,
  "state_id": 1,
  "occupied": 2,
  "slots": {
    "4": {"item": 1391, "item_id": 1391, "count": 1, "components": []},
    "22": {"item": 82, "item_id": 82, "count": 1, "components": []}
  },
  "complete": true,
  "errors": []
}
```

> 物品名显示为数字 id 是服务端不下发内置注册表导致的，属正常现象。

---

## 4. 事件流

### 4.1 `events` —— 增量读取（不消费）

```json
{"op": "events", "since": 0, "limit": 100, "types": ["chat", "player_join"]}
```

| 参数 | 说明 |
| --- | --- |
| `since` | 只返回 `seq > since` 的事件，默认 `0` |
| `limit` | 最多返回条数，默认 `100` |
| `types` | 可选，事件类型数组或逗号分隔字符串，如 `"chat,player_join"` |

回执：

```json
{
  "events": [
    {"seq": 12, "time": 1765250001.5, "type": "chat", "text": "你好", "data": {"sender": "AlerCello86767"}}
  ],
  "cursor": 12,
  "dropped": false
}
```

- **可重复读**：不会像 `poll_events` 那样清空，多个客户端/agent 可各自用不同游标读。
- 环形缓冲保留最近 **512** 条。
- `dropped=true` 表示 `since` 太旧、旧事件已被覆盖，应改用 `observe` 重建状态。

### 4.2 `wait_event` —— 阻塞等待

```json
{"op": "wait_event", "since": 12, "timeout": 5, "types": ["chat"]}
```

有事件立即返回；超时返回空 `events`（`cursor` 仍是最新序号）。`timeout` 默认 `10` 秒，传 `null` 表示无限等待。

连接断开时会额外返回 `"closed": true`，agent 应结束循环。

### 4.3 事件类型

| type | 触发时机 | 关键字段 |
| --- | --- | --- |
| `chat` | 任意聊天（系统/玩家/私聊） | `text`、`data.sender`、`data.overlay` / `disguised` / `player_chat` |
| `player_join` | 玩家加入 Tab 列表 | `data.name`、`data.uuid` |
| `player_update` | 玩家信息变化（延迟、模式、显示名） | `data.*` |
| `player_leave` | 玩家退出 | `data.name`、`data.uuid` |
| `health` | 血量/饥饿变化 | `data.health`、`data.food` |
| `respawn` | 重生/换维度 | `data.dimension`、`data.game_mode` |
| `game_mode` | 游戏模式变化 | `data.game_mode` |
| `container_open` | 打开了容器界面 | `text`（标题）、`data.id`、`data.type` |
| `level_load_start` | 开始加载新维度 | — |
| `configuration_done` | 配置阶段完成 | — |

---

## 5. 动作接口

| op | 参数 | 说明 |
| --- | --- | --- |
| `look` | `yaw`, `pitch` | 设置朝向（度，yaw 0=南，90=西） |
| `look_at` | `x`, `y`, `z` | 看向世界坐标 |
| `move_to` | `x`, `y`, `z`, `step?`, `auto_jump?` | 闭环步行到坐标，返回 `reached` / `position` / `distance` |
| `stop` | — | 中止正在进行的移动（立即生效） |
| `select_slot` | `slot` (0-8) | 切换快捷栏 |
| `use_item` | `hand?` (0=主手,1=副手) | 右键使用 |
| `use_item_on` | `x`, `y`, `z`, `face?`, `hand?` | 右键方块 |
| `interact` | `entity_id`, `hand?` | 右键实体（打开菜单/上马） |
| `attack` | `entity_id` | 左键实体 |
| `swing` | — | 空挥 |
| `break_block` | `x`, `y`, `z`, `face?`, `duration?` | 挖方块（生存模式按 `duration` 等待） |
| `click_slot` | `slot`, `button?`, `mode?` | 点击容器槽位（`0`=左键 `1`=Shift `2`=交换 `4`=丢弃） |
| `enter_main_city` | `entity_id?`, `slot?` | 一键：找传送 NPC → 开菜单 → 点按钮 |
| `chat` | `message` | 发送聊天 |
| `command` | `command` | 执行命令（不带 `/`，如 `list`） |
| `disconnect` | — | 退出游戏 |

### `move_to` 说明

- 默认 `step=0.28`（每 tick 前进距离），`auto_jump=true`（遇 1 格高障碍自动跳）。
- 返回 `reached`：是否在容差内到达（水平 0.35 格、垂直 1.25 格）。
- 被墙/悬崖挡住且跳跃重试 3 次仍失败会返回 `reached: false`，此时 `position` 是最后被服务端接受的位置。
- 这是「碰撞反馈 + 单跳越障」的实用移动，不是 A* 网格寻路（无绕障碍能力）。

### `enter_main_city` 说明

封装了「进服 → 右键实体 1533 打开传送菜单 → 点击指定槽位 → 等待传送」的完整链路，适合作为 agent 的宏观动作。

---

## 6. Agent 主循环示例

```python
import json, socket

sock = socket.create_connection(("127.0.0.1", 12345), timeout=10)
buf = b""
req_id = 0

def call(op, **kwargs):
    global buf, req_id
    req_id += 1
    payload = {"id": req_id, "op": op, **kwargs}
    sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode())
    while b"\n" not in buf:
        chunk = sock.recv(65536)
        if not chunk:
            raise ConnectionError("控制服务已关闭")
        buf += chunk
    line, buf = buf.split(b"\n", 1)
    return json.loads(line)

snapshot = call("observe")["result"]
cursor = snapshot["event_cursor"]

while True:
    # 1) 拉取新事件（最多等 2 秒）
    ev = call("wait_event", since=cursor, timeout=2)["result"]
    cursor = ev["cursor"]
    for event in ev["events"]:
        print("事件:", event["type"], event["text"])

    # 2) 观察当前状态
    state = call("observe")["result"]
    me = state["self"]

    # 3) 决策（这里用最简单的规则，实际交给 LLM）
    if me["health"] < 10:
        call("chat", message="血量危险，撤退")
        break

    # 4) 行动：靠近最近的玩家
    others = [p for p in state["players"] if p.get("position") and p["uuid"] != me["uuid"]]
    if others:
        target = others[0]["position"]
        result = call("move_to", x=target[0], y=target[1], z=target[2])["result"]
        print("移动结果:", result)
```

---

## 7. Function Calling 工具定义建议

把下面几个 op 映射成 LLM 工具即可（其余按需补充）：

```json
[
  {
    "name": "observe_world",
    "description": "获取机器人自身状态、附近玩家/实体、背包、打开的容器和最近聊天。每次决策前都应调用。",
    "parameters": {"type": "object", "properties": {}}
  },
  {
    "name": "read_events",
    "description": "增量读取自上次游标以来的新事件（聊天、玩家进出、掉血等）。",
    "parameters": {
      "type": "object",
      "properties": {
        "since": {"type": "integer", "description": "上次返回的 cursor"},
        "types": {"type": "array", "items": {"type": "string"}, "description": "可选事件类型过滤"}
      },
      "required": ["since"]
    }
  },
  {
    "name": "move_to",
    "description": "步行到指定坐标；返回 reached 表示是否到达。",
    "parameters": {
      "type": "object",
      "properties": {
        "x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"},
        "auto_jump": {"type": "boolean", "description": "是否自动跳过 1 格高障碍，默认 true"}
      },
      "required": ["x", "y", "z"]
    }
  },
  {
    "name": "use_entity",
    "description": "对实体右键（打开菜单、交互）或左键（攻击），entity_id 来自 observe 的 entities。",
    "parameters": {
      "type": "object",
      "properties": {
        "entity_id": {"type": "integer"},
        "action": {"type": "string", "enum": ["interact", "attack"]}
      },
      "required": ["entity_id", "action"]
    }
  },
  {
    "name": "chat",
    "description": "在游戏内发送一条聊天消息。",
    "parameters": {
      "type": "object",
      "properties": {"message": {"type": "string", "maxLength": 256}},
      "required": ["message"]
    }
  },
  {
    "name": "stop",
    "description": "立即中止当前移动。",
    "parameters": {"type": "object", "properties": {}}
  }
]
```

---

## 8. 已知限制

1. **移动是碰撞反馈式，不是 A***：只能直线走 + 一跳越障，遇到 2 格以上障碍、沟壑或需要绕路时返回 `reached: false`。
2. **其他玩家的位置不连续更新**：目前只在实体生成/传送包时刷新，不处理逐 tick 的实体相对移动包，长距离跟随时位置会滞后。
3. **物品名可能是数字 id**：`minecraft:item` 等内置注册表服务端不下发。
4. **容器点击依赖 `state_id`**：服务端会校验，交互期间如收到新的 `container_set_content` 需重新 `get_container` 再点击。
5. **纯 Python 加密较慢**：首次进服建议 `--timeout 90`；装 `cryptography` / `pycryptodome` 后自动加速。
6. **单连接串行执行动作**：动作类指令共用一把锁，同一时刻只执行一个；但观察类指令并发不阻塞。
