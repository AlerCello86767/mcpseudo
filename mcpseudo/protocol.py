"""Minecraft Java 版协议常量（协议版本 777 / Minecraft 26.3）。

包 ID 与字段布局直接取自对应版本反编译源码（net/minecraft/network/protocol）。
"""

from __future__ import annotations

PROTOCOL_VERSION = 777
MINECRAFT_VERSION = "26.3"

STATE_HANDSHAKE = 0
STATE_STATUS = 1
STATE_LOGIN = 2
STATE_CONFIGURATION = 3
STATE_PLAY = 4

# 握手 / 状态查询
HANDSHAKE_SERVERBOUND_HANDSHAKE = 0x00
STATUS_SERVERBOUND_REQUEST = 0x00
STATUS_SERVERBOUND_PING = 0x01
STATUS_CLIENTBOUND_RESPONSE = 0x00
STATUS_CLIENTBOUND_PONG = 0x01

CLIENT_INTENT_STATUS = 1
CLIENT_INTENT_LOGIN = 2
CLIENT_INTENT_TRANSFER = 3

# ---------------------------------------------------------------- 登录
LOGIN_CLIENTBOUND = {
    "disconnect": 0x00,
    "hello": 0x01,
    "login_finished": 0x02,
    "login_compression": 0x03,
    "custom_query": 0x04,
    "cookie_request": 0x05,
}

LOGIN_SERVERBOUND = {
    "hello": 0x00,
    "key": 0x01,
    "custom_query_answer": 0x02,
    "login_acknowledged": 0x03,
    "cookie_response": 0x04,
}

# ---------------------------------------------------------------- 配置
CONFIG_CLIENTBOUND = {
    "cookie_request": 0x00,
    "custom_payload": 0x01,
    "disconnect": 0x02,
    "finish_configuration": 0x03,
    "keep_alive": 0x04,
    "ping": 0x05,
    "reset_chat": 0x06,
    "registry_data": 0x07,
    "resource_pack_pop": 0x08,
    "resource_pack_push": 0x09,
    "post_effects": 0x0A,
    "store_cookie": 0x0B,
    "transfer": 0x0C,
    "update_enabled_features": 0x0D,
    "update_tags": 0x0E,
    "select_known_packs": 0x0F,
    "custom_report_details": 0x10,
    "server_links": 0x11,
    "clear_dialog": 0x12,
    "show_dialog": 0x13,
    "code_of_conduct": 0x14,
}

CONFIG_SERVERBOUND = {
    "client_information": 0x00,
    "cookie_response": 0x01,
    "custom_payload": 0x02,
    "finish_configuration": 0x03,
    "keep_alive": 0x04,
    "pong": 0x05,
    "resource_pack": 0x06,
    "select_known_packs": 0x07,
    "custom_click_action": 0x08,
    "accept_code_of_conduct": 0x09,
}

# ---------------------------------------------------------------- 游戏
PLAY_CLIENTBOUND = {
    "bundle": 0x00,
    "add_entity": 0x01,
    "animate": 0x02,
    "award_stats": 0x03,
    "block_changed_ack": 0x04,
    "block_destruction": 0x05,
    "block_entity_data": 0x06,
    "block_event": 0x07,
    "block_update": 0x08,
    "boss_event": 0x09,
    "change_difficulty": 0x0A,
    "chunk_batch_finished": 0x0B,
    "chunk_batch_start": 0x0C,
    "chunks_biomes": 0x0D,
    "clear_titles": 0x0E,
    "command_suggestions": 0x0F,
    "commands": 0x10,
    "container_close": 0x11,
    "container_set_content": 0x12,
    "container_set_data": 0x13,
    "container_set_slot": 0x14,
    "cookie_request": 0x15,
    "cooldown": 0x16,
    "custom_chat_completions": 0x17,
    "custom_payload": 0x18,
    "damage_event": 0x19,
    "debug_block_value": 0x1A,
    "debug_chunk_value": 0x1B,
    "debug_entity_value": 0x1C,
    "debug_event": 0x1D,
    "debug_sample": 0x1E,
    "delete_chat": 0x1F,
    "disconnect": 0x20,
    "disguised_chat": 0x21,
    "entity_event": 0x22,
    "entity_position_sync": 0x23,
    "explode": 0x24,
    "add_transient_block": 0x25,
    "forget_level_chunk": 0x26,
    "game_event": 0x27,
    "game_rule_values": 0x28,
    "game_test_highlight_pos": 0x29,
    "mount_screen_open": 0x2A,
    "hurt_animation": 0x2B,
    "initialize_border": 0x2C,
    "keep_alive": 0x2D,
    "level_chunk_with_light": 0x2E,
    "level_event": 0x2F,
    "level_particles": 0x30,
    "light_update": 0x31,
    "login": 0x32,
    "low_disk_space_warning": 0x33,
    "map_item_data": 0x34,
    "merchant_offers": 0x35,
    "move_entity_pos": 0x36,
    "move_entity_pos_rot": 0x37,
    "move_minecart_along_track": 0x38,
    "move_entity_rot": 0x39,
    "move_vehicle": 0x3A,
    "open_book": 0x3B,
    "open_screen": 0x3C,
    "open_sign_editor": 0x3D,
    "ping": 0x3E,
    "pong_response": 0x3F,
    "place_ghost_recipe": 0x40,
    "player_abilities": 0x41,
    "player_chat": 0x42,
    "player_combat_end": 0x43,
    "player_combat_enter": 0x44,
    "player_combat_kill": 0x45,
    "player_info_remove": 0x46,
    "player_info_update": 0x47,
    "player_look_at": 0x48,
    "player_position": 0x49,
    "player_rotation": 0x4A,
    "recipe_book_add": 0x4B,
    "recipe_book_remove": 0x4C,
    "recipe_book_settings": 0x4D,
    "remove_entities": 0x4E,
    "remove_mob_effect": 0x4F,
    "reset_score": 0x50,
    "resource_pack_pop": 0x51,
    "resource_pack_push": 0x52,
    "post_effects": 0x53,
    "respawn": 0x54,
    "rotate_head": 0x55,
    "section_blocks_update": 0x56,
    "select_advancements_tab": 0x57,
    "server_data": 0x58,
    "set_action_bar_text": 0x59,
    "set_border_center": 0x5A,
    "set_border_lerp_size": 0x5B,
    "set_border_size": 0x5C,
    "set_border_warning_delay": 0x5D,
    "set_border_warning_distance": 0x5E,
    "set_camera": 0x5F,
    "set_chunk_cache_center": 0x60,
    "set_chunk_cache_radius": 0x61,
    "set_cursor_item": 0x62,
    "set_default_spawn_position": 0x63,
    "set_display_objective": 0x64,
    "set_entity_data": 0x65,
    "set_entity_link": 0x66,
    "set_entity_motion": 0x67,
    "set_equipment": 0x68,
    "set_experience": 0x69,
    "set_health": 0x6A,
    "set_held_slot": 0x6B,
    "set_objective": 0x6C,
    "set_passengers": 0x6D,
    "set_player_inventory": 0x6E,
    "set_player_team": 0x6F,
    "set_score": 0x70,
    "set_simulation_distance": 0x71,
    "set_subtitle_text": 0x72,
    "set_time": 0x73,
    "set_title_text": 0x74,
    "set_titles_animation": 0x75,
    "sound_entity": 0x76,
    "sound": 0x77,
    "start_configuration": 0x78,
    "stop_sound": 0x79,
    "store_cookie": 0x7A,
    "swing_animation": 0x7B,
    "system_chat": 0x7C,
    "tab_list": 0x7D,
    "tag_query": 0x7E,
    "take_item_entity": 0x7F,
    "teleport_entity": 0x80,
    "test_instance_block_status": 0x81,
    "ticking_state": 0x82,
    "ticking_step": 0x83,
    "transfer": 0x84,
    "update_advancements": 0x85,
    "update_attributes": 0x86,
    "update_mob_effect": 0x87,
    "update_recipes": 0x88,
    "update_tags": 0x89,
    "projectile_power": 0x8A,
    "custom_report_details": 0x8B,
    "server_links": 0x8C,
    "waypoint": 0x8D,
    "clear_dialog": 0x8E,
    "show_dialog": 0x8F,
}

PLAY_SERVERBOUND = {
    "accept_teleportation": 0x00,
    "attack": 0x01,
    "block_entity_tag_query": 0x02,
    "bundle_item_selected": 0x03,
    "change_difficulty": 0x04,
    "change_game_mode": 0x05,
    "chat_ack": 0x06,
    "chat_command": 0x07,
    "chat_command_signed": 0x08,
    "chat": 0x09,
    "chat_session_update": 0x0A,
    "chunk_batch_received": 0x0B,
    "client_command": 0x0C,
    "client_tick_end": 0x0D,
    "client_information": 0x0E,
    "command_suggestion": 0x0F,
    "configuration_acknowledged": 0x10,
    "container_button_click": 0x11,
    "container_click": 0x12,
    "container_close": 0x13,
    "container_slot_state_changed": 0x14,
    "cookie_response": 0x15,
    "custom_payload": 0x16,
    "debug_subscription_request": 0x17,
    "edit_book": 0x18,
    "entity_tag_query": 0x19,
    "interact": 0x1A,
    "jigsaw_generate": 0x1B,
    "keep_alive": 0x1C,
    "lock_difficulty": 0x1D,
    "move_player_pos": 0x1E,
    "move_player_pos_rot": 0x1F,
    "move_player_rot": 0x20,
    "move_player_status_only": 0x21,
    "move_vehicle": 0x22,
    "paddle_boat": 0x23,
    "pick_item_from_block": 0x24,
    "pick_item_from_entity": 0x25,
    "ping_request": 0x26,
    "place_recipe": 0x27,
    "player_abilities": 0x28,
    "player_action": 0x29,
    "player_command": 0x2A,
    "player_input": 0x2B,
    "player_loaded": 0x2C,
    "pong": 0x2D,
    "punch": 0x2E,
    "recipe_book_change_settings": 0x2F,
    "recipe_book_seen_recipe": 0x30,
    "rename_item": 0x31,
    "resource_pack": 0x32,
    "seen_advancements": 0x33,
    "select_trade": 0x34,
    "set_beacon": 0x35,
    "set_carried_item": 0x36,
    "set_command_block": 0x37,
    "set_command_minecart": 0x38,
    "set_creative_mode_slot": 0x39,
    "set_game_rule": 0x3A,
    "set_jigsaw_block": 0x3B,
    "set_structure_block": 0x3C,
    "set_test_block": 0x3D,
    "sign_update": 0x3E,
    "spectator_action": 0x3F,
    "teleport_to_entity": 0x40,
    "test_instance_block_action": 0x41,
    "use_item_on": 0x42,
    "use_item": 0x43,
    "custom_click_action": 0x44,
}

# 游戏模式
GAME_MODE_SURVIVAL = 0
GAME_MODE_CREATIVE = 1
GAME_MODE_ADVENTURE = 2
GAME_MODE_SPECTATOR = 3

GAME_MODE_NAMES = {
    GAME_MODE_SURVIVAL: "survival",
    GAME_MODE_CREATIVE: "creative",
    GAME_MODE_ADVENTURE: "adventure",
    GAME_MODE_SPECTATOR: "spectator",
}

# 交互手
HAND_MAIN = 0
HAND_OFF = 1

# 方块面（Direction.get3DDataValue）
FACES = {
    "down": 0,
    "up": 1,
    "north": 2,
    "south": 3,
    "west": 4,
    "east": 5,
}

# ServerboundPlayerActionPacket.Action
ACTION_START_DESTROY_BLOCK = 0
ACTION_CHANGE_DESTROY_DIRECTION = 1
ACTION_ABORT_DESTROY_BLOCK = 2
ACTION_STOP_DESTROY_BLOCK = 3
ACTION_DROP_ALL_ITEMS = 4
ACTION_DROP_ITEM = 5
ACTION_RELEASE_USE_ITEM = 6
ACTION_SWAP_ITEM_WITH_OFFHAND = 7
ACTION_STAB = 8

# ServerboundClientCommandPacket.Action
CLIENT_COMMAND_PERFORM_RESPAWN = 0
CLIENT_COMMAND_REQUEST_STATS = 1

# ServerboundPlayerCommandPacket.Action（26.3 起潜行改由 PlayerInput 表示）
PLAYER_COMMAND_STOP_SLEEPING = 0
PLAYER_COMMAND_START_SPRINTING = 1
PLAYER_COMMAND_STOP_SPRINTING = 2
PLAYER_COMMAND_START_RIDING_JUMP = 3
PLAYER_COMMAND_STOP_RIDING_JUMP = 4
PLAYER_COMMAND_OPEN_INVENTORY = 5
PLAYER_COMMAND_START_FALL_FLYING = 6

# Relative 位标志
RELATIVE_X = 1 << 0
RELATIVE_Y = 1 << 1
RELATIVE_Z = 1 << 2
RELATIVE_Y_ROT = 1 << 3
RELATIVE_X_ROT = 1 << 4
RELATIVE_DELTA_X = 1 << 5
RELATIVE_DELTA_Y = 1 << 6
RELATIVE_DELTA_Z = 1 << 7
RELATIVE_ROTATE_DELTA = 1 << 8
