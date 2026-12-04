"""物品与背包解析。

把 Minecraft 26.3 的 ``ItemStack`` 线上编码解析成结构化数据。核心难点是
``DataComponentPatch``：每种数据组件有各自的编码，必须逐个正确「跳过」，
否则列表里后续物品会全部错位。

设计取舍：
- 覆盖真实生存物品上常见的组件（耐久、工具、属性修饰、附魔、食物、装备、
  自定义名、lore、染料等）；
- 对少数极复杂且罕见的组件（如方块谓词、书籍内容、玩家档案等）抛
  ``ItemParseError``，由调用方降级处理（不崩溃、标记该包解析不完整）；
- 单格更新包（container_set_slot / set_player_inventory）里物品是最后一个
  字段，可用 ``parse_item_stack_head`` 只读 count/item_id 而不必解析组件。
"""

from __future__ import annotations

from .buffer import PacketBuffer

__all__ = [
    "ItemParseError",
    "Registries",
    "parse_item_stack",
    "parse_item_stack_head",
    "skip_nbt",
]


class ItemParseError(Exception):
    """遇到无法跳过的数据组件或损坏的物品编码。"""


# ---------------------------------------------------------------------- NBT 跳过
def skip_nbt(buf: PacketBuffer) -> None:
    """跳过网络 NBT（未命名根标签）。"""
    tag = buf.read_u8()
    if tag == 0:
        return
    _skip_payload(buf, tag)


def _skip_payload(buf: PacketBuffer, tag: int) -> None:
    if tag == 1:      # byte
        buf.skip(1)
    elif tag == 2:    # short
        buf.skip(2)
    elif tag == 3:    # int
        buf.skip(4)
    elif tag == 4:    # long
        buf.skip(8)
    elif tag == 5:    # float
        buf.skip(4)
    elif tag == 6:    # double
        buf.skip(8)
    elif tag == 7:    # byte array
        buf.skip(max(0, buf.read_i32()))
    elif tag == 8:    # string
        buf.skip(buf.read_u16())
    elif tag == 9:    # list
        element = buf.read_u8()
        length = buf.read_i32()
        for _ in range(max(0, length)):
            _skip_payload(buf, element)
    elif tag == 10:   # compound
        while True:
            child = buf.read_u8()
            if child == 0:
                break
            buf.skip(buf.read_u16())  # 子标签名
            _skip_payload(buf, child)
    elif tag == 11:   # int array
        buf.skip(4 * max(0, buf.read_i32()))
    elif tag == 12:   # long array
        buf.skip(8 * max(0, buf.read_i32()))
    else:
        raise ItemParseError(f"未知 NBT 标签类型: {tag}")


# ---------------------------------------------------------------------- 注册表
# ``data_component_type`` 是内置注册表，服务端不会通过网络下发它的 id→名字，
# 因此这里内置一份按注册顺序排列的表（取自 26.3 的 DataComponents.java）。
DATA_COMPONENT_TYPES = [
    "custom_data",
    "max_stack_size",
    "max_damage",
    "damage",
    "unbreakable",
    "use_effects",
    "custom_name",
    "minimum_attack_charge",
    "damage_type",
    "item_name",
    "item_model",
    "lore",
    "rarity",
    "enchantments",
    "can_place_on",
    "can_break",
    "attribute_modifiers",
    "custom_model_data",
    "tooltip_display",
    "repair_cost",
    "creative_slot_lock",
    "enchantment_glint_override",
    "intangible_projectile",
    "food",
    "consumable",
    "use_remainder",
    "use_cooldown",
    "damage_resistant",
    "tool",
    "weapon",
    "attack_range",
    "enchantable",
    "equippable",
    "repairable",
    "glider",
    "tooltip_style",
    "death_protection",
    "blocks_attacks",
    "piercing_weapon",
    "kinetic_weapon",
    "attack_animation",
    "interact_animation",
    "additional_trade_cost",
    "block_transformer",
    "villager_food",
    "stored_enchantments",
    "dye",
    "dyed_color",
    "map_id",
    "map_decorations",
    "map_post_processing",
    "charged_projectiles",
    "bundle_contents",
    "potion_contents",
    "potion_duration_scale",
    "suspicious_stew_effects",
    "writable_book_content",
    "written_book_content",
    "trim",
    "debug_stick_state",
    "entity_data",
    "bucket_entity_data",
    "block_entity_data",
    "instrument",
    "provides_trim_material",
    "ominous_bottle_amplifier",
    "jukebox_playable",
    "provides_banner_patterns",
    "recipes",
    "lodestone_tracker",
    "firework_explosion",
    "fireworks",
    "profile",
    "note_block_sound",
    "banner_patterns",
    "base_color",
    "pot_decorations",
    "container",
    "block_state",
    "bees",
    "sulfur_cube_content",
    "lock",
    "container_loot",
    "break_sound",
    "compostable",
    "cooking_fuel",
    "brewing_fuel",
    "mob_visibility",
    "villager/variant",
    "wolf/variant",
    "wolf/sound_variant",
    "wolf/collar",
    "fox/variant",
    "salmon/size",
    "parrot/variant",
    "tropical_fish/pattern",
    "tropical_fish/base_color",
    "tropical_fish/pattern_color",
    "mooshroom/variant",
    "rabbit/variant",
    "pig/variant",
    "pig/sound_variant",
    "cow/variant",
    "cow/sound_variant",
    "chicken/variant",
    "chicken/sound_variant",
    "zombie_nautilus/variant",
    "frog/variant",
    "horse/variant",
    "painting/variant",
    "llama/variant",
    "axolotl/variant",
    "cat/variant",
    "cat/sound_variant",
    "cat/collar",
    "sheep/color",
    "shulker/color",
    "provides_pottery_pattern",
    "sign_text_front",
    "sign_text_back",
    "waxed",
    "cushion/color",
]

_BUILTIN_COMPONENTS = {index: name for index, name in enumerate(DATA_COMPONENT_TYPES)}


class Registries:
    """保存配置阶段下发的 ``registry_data``，把数字 id 映射回标识符。"""

    def __init__(self) -> None:
        # registry 标识符（如 "minecraft:item"）-> {id: 名字}
        self._maps: dict[str, dict[int, str]] = {}

    def set(self, registry_key: str, names: list[str]) -> None:
        self._maps[registry_key] = {index: name for index, name in enumerate(names)}

    def name_of(self, registry_key: str, id: int) -> str | None:
        return self._maps.get(registry_key, {}).get(id)

    def item_name(self, id: int) -> str | None:
        return self.name_of("minecraft:item", id)

    def component_name(self, id: int) -> str | None:
        name = self.name_of("minecraft:data_component_type", id)
        if name is not None:
            return name
        builtin = _BUILTIN_COMPONENTS.get(id)
        return f"minecraft:{builtin}" if builtin else None

    def entity_type_name(self, id: int) -> str | None:
        return self.name_of("minecraft:entity_type", id)


# ---------------------------------------------------------------------- 基础跳过器
def _v(buf: PacketBuffer, regs: Registries) -> None:
    pass  # Unit：零字节


def _varint(buf: PacketBuffer, regs: Registries) -> None:
    buf.read_varint()


def _float(buf: PacketBuffer, regs: Registries) -> None:
    buf.skip(4)


def _int(buf: PacketBuffer, regs: Registries) -> None:
    buf.skip(4)


def _double(buf: PacketBuffer, regs: Registries) -> None:
    buf.skip(8)


def _bool(buf: PacketBuffer, regs: Registries) -> None:
    buf.skip(1)


def _string(buf: PacketBuffer, regs: Registries) -> None:
    buf.skip(buf.read_varint())


def _component(buf: PacketBuffer, regs: Registries) -> None:
    skip_nbt(buf)


def _nbt(buf: PacketBuffer, regs: Registries) -> None:
    skip_nbt(buf)  # CompoundTag（CustomData / TypedEntityData 的数据段）


def _holder(buf: PacketBuffer, regs: Registries) -> None:
    buf.read_varint()  # holderRegistry / registry：纯 varint


def _holder_direct(buf: PacketBuffer, regs: Registries) -> None:
    """holder(registry, DIRECT)：varint 为 0 时内联直接值。"""
    raw = buf.read_varint()
    if raw == 0:
        # SoundEvent.DIRECT = Identifier + Optional<Float>
        _string(buf, regs)
        if buf.read_bool():
            buf.skip(4)


def _holder_set(buf: PacketBuffer, regs: Registries) -> None:
    count = buf.read_varint() - 1
    if count == -1:  # 命名标签集合
        buf.skip(buf.read_varint())
    else:
        for _ in range(max(0, count)):
            buf.read_varint()


def _seq(*fns):
    def run(buf: PacketBuffer, regs: Registries) -> None:
        for fn in fns:
            fn(buf, regs)

    return run


def _repeat(fn, n: int):
    def run(buf: PacketBuffer, regs: Registries) -> None:
        for _ in range(n):
            fn(buf, regs)

    return run


def _list_of(fn):
    def run(buf: PacketBuffer, regs: Registries) -> None:
        count = buf.read_varint()
        for _ in range(max(0, count)):
            fn(buf, regs)

    return run


def _optional(fn):
    def run(buf: PacketBuffer, regs: Registries) -> None:
        if buf.read_bool():
            fn(buf, regs)

    return run


def _map_of(key_fn, value_fn):
    def run(buf: PacketBuffer, regs: Registries) -> None:
        count = buf.read_varint()
        for _ in range(max(0, count)):
            key_fn(buf, regs)
            value_fn(buf, regs)

    return run


# ---------------------------------------------------------------------- 复合子结构
def _mob_effect_details(buf: PacketBuffer, regs: Registries) -> None:
    # amplifier, duration, ambient, showParticles, showIcon, optional(递归自身)
    _varint(buf, regs)
    _varint(buf, regs)
    _bool(buf, regs)
    _bool(buf, regs)
    _bool(buf, regs)
    if buf.read_bool():
        _mob_effect_details(buf, regs)


def _mob_effect_instance(buf: PacketBuffer, regs: Registries) -> None:
    _holder(buf, regs)  # MobEffect
    _mob_effect_details(buf, regs)


def _consume_effect(buf: PacketBuffer, regs: Registries) -> None:
    # 按 ConsumeEffect.Type 注册顺序（0..4）分派
    kind = buf.read_varint()
    if kind == 0:      # apply_effects: list<MobEffectInstance> + float
        _list_of(_mob_effect_instance)(buf, regs)
        _float(buf, regs)
    elif kind == 1:    # remove_effects: holderSet<MobEffect>
        _holder_set(buf, regs)
    elif kind == 2:    # clear_all_effects
        pass
    elif kind == 3:    # teleport_randomly: float + bool
        _float(buf, regs)
        _bool(buf, regs)
    elif kind == 4:    # play_sound: SoundEvent
        _holder_direct(buf, regs)
    else:
        raise ItemParseError(f"未知 ConsumeEffect 类型: {kind}")


def _tool_rule(buf: PacketBuffer, regs: Registries) -> None:
    _holder_set(buf, regs)          # blocks
    _optional(_float)(buf, regs)    # speed
    _optional(_bool)(buf, regs)     # correctForDrops


def _attribute_modifier_entry(buf: PacketBuffer, regs: Registries) -> None:
    _holder(buf, regs)              # attribute
    _string(buf, regs)              # modifier id
    _double(buf, regs)              # amount
    _varint(buf, regs)              # operation
    _varint(buf, regs)              # EquipmentSlotGroup
    display = buf.read_varint()     # Display.Type：2 == OVERRIDE 带一个 Component
    if display == 2:
        _component(buf, regs)


def _item_template(buf: PacketBuffer, regs: Registries) -> None:
    _holder(buf, regs)   # Item
    _varint(buf, regs)   # count
    _skip_patch(buf, regs)


def _firework_explosion(buf: PacketBuffer, regs: Registries) -> None:
    _varint(buf, regs)          # shape
    _list_of(_int)(buf, regs)   # colors
    _list_of(_int)(buf, regs)   # fade colors
    _bool(buf, regs)            # trail
    _bool(buf, regs)            # twinkle


# ---------------------------------------------------------------------- 组件表
# 键为去掉命名空间后的组件名（如 "max_stack_size"）。
_COMPONENTS: dict[str, object] = {
    # 纯 varint
    "max_stack_size": _varint,
    "max_damage": _varint,
    "damage": _varint,
    "repair_cost": _varint,
    "additional_trade_cost": _varint,
    "ominous_bottle_amplifier": _varint,
    "villager_food": _varint,
    "enchantable": _varint,
    "map_id": _varint,
    "map_post_processing": _varint,
    "rarity": _varint,
    "dye": _varint,
    "base_color": _varint,
    "sheep/color": _varint,
    "shulker/color": _varint,
    "cat/collar": _varint,
    "wolf/collar": _varint,
    "cushion/color": _varint,
    "tropical_fish/base_color": _varint,
    "tropical_fish/pattern_color": _varint,
    # Unit
    "unbreakable": _v,
    "creative_slot_lock": _v,
    "glider": _v,
    "waxed": _v,
    # 布尔 / 浮点 / 整型
    "enchantment_glint_override": _bool,
    "minimum_attack_charge": _float,
    "potion_duration_scale": _float,
    "dyed_color": _int,
    # 文本组件（NBT 编码）
    "custom_name": _component,
    "item_name": _component,
    "lore": _list_of(_component),
    # 标识符字符串
    "item_model": _string,
    "note_block_sound": _string,
    "tooltip_style": _string,
    # holder（纯 varint）
    "damage_type": _holder,
    "instrument": _holder,
    "provides_trim_material": _holder,
    "provides_pottery_pattern": _holder,
    "jukebox_playable": _holder,
    "block_transformer": _holder,
    "break_sound": _holder,
    # holderSet
    "damage_resistant": _holder_set,
    "repairable": _holder_set,
    "provides_banner_patterns": _holder_set,
    # 简单复合
    "use_effects": _seq(_bool, _bool, _float),
    "use_cooldown": _seq(_float, _optional(_string)),
    "food": _seq(_varint, _float, _bool),
    "weapon": _seq(_varint, _float),
    "attack_range": _repeat(_float, 5),
    "tooltip_display": _seq(_bool, _list_of(_varint)),
    "custom_model_data": _seq(_list_of(_float), _list_of(_bool), _list_of(_string), _list_of(_int)),
    "trim": _seq(_holder, _holder),
    "attack_animation": _seq(_varint, _varint),
    "interact_animation": _seq(_varint, _varint),
    "piercing_weapon": _seq(_bool, _bool, _optional(_holder_direct), _optional(_holder_direct)),
    "mob_visibility": _seq(_holder_set, _float),
    # 附魔表：map<Enchantment, level>
    "enchantments": _map_of(_holder, _varint),
    "stored_enchantments": _map_of(_holder, _varint),
    # 复杂但常见
    "tool": _seq(_list_of(_tool_rule), _float, _varint, _bool),
    "attribute_modifiers": _list_of(_attribute_modifier_entry),
    "equippable": _seq(
        _varint,                     # EquipmentSlot
        _holder_direct,              # equip sound
        _optional(_string),          # assetId (ResourceKey -> Identifier)
        _optional(_string),          # cameraOverlay
        _optional(_holder_set),      # allowedEntities
        _bool, _bool, _bool, _bool, _bool,
        _holder_direct,              # shearing sound
    ),
    "consumable": _seq(_float, _varint, _holder_direct, _bool, _list_of(_consume_effect)),
    "death_protection": _list_of(_consume_effect),
    "potion_contents": _seq(
        _optional(_holder),          # potion
        _optional(_int),             # customColor
        _list_of(_mob_effect_instance),
        _optional(_string),          # customName? (ByteBufCodecs.STRING_UTF8 optional 结尾)
    ),
    "suspicious_stew_effects": _list_of(_seq(_holder, _varint)),
    "banner_patterns": _list_of(_seq(_holder, _varint)),
    # 嵌套物品
    "use_remainder": _item_template,
    "sulfur_cube_content": _item_template,
    "charged_projectiles": _list_of(_item_template),
    "bundle_contents": _list_of(_item_template),
    "container": _list_of(_optional(_item_template)),
    "pot_decorations": _seq(_optional(_item_template), _optional(_item_template),
                            _optional(_item_template), _optional(_item_template)),
    # 方块状态表
    "block_state": _map_of(_string, _string),
    # NBT / 实体数据
    "custom_data": _nbt,
    "bucket_entity_data": _nbt,
    "entity_data": _seq(_varint, _nbt),
    "block_entity_data": _seq(_varint, _nbt),
    "bees": _list_of(_seq(_varint, _nbt, _varint, _varint)),
    "lodestone_tracker": _seq(_optional(_seq(_string, _double)), _bool),
    # 烟花
    "firework_explosion": _firework_explosion,
    "fireworks": _seq(_varint, _list_of(_firework_explosion)),
    # 告示牌文本
    "sign_text_front": _seq(_repeat(_component, 4), _optional(_repeat(_component, 4)), _varint),
    "sign_text_back": _seq(_repeat(_component, 4), _optional(_repeat(_component, 4)), _varint),
    # 生物变体（全部 holderRegistry）
    "villager/variant": _holder,
    "wolf/variant": _holder,
    "wolf/sound_variant": _holder,
    "fox/variant": _holder,
    "salmon/size": _holder,
    "parrot/variant": _holder,
    "tropical_fish/pattern": _holder,
    "mooshroom/variant": _holder,
    "rabbit/variant": _holder,
    "pig/variant": _holder,
    "pig/sound_variant": _holder,
    "cow/variant": _holder,
    "cow/sound_variant": _holder,
    "chicken/variant": _holder,
    "chicken/sound_variant": _holder,
    "zombie_nautilus/variant": _holder,
    "frog/variant": _holder,
    "horse/variant": _holder,
    "painting/variant": _holder,
    "llama/variant": _holder,
    "axolotl/variant": _holder,
    "cat/variant": _holder,
    "cat/sound_variant": _holder,
}


def _normalize(name: str | None, fallback_id: int) -> str:
    if not name:
        return f"#{fallback_id}"
    return name.split(":", 1)[1] if ":" in name else name


def _skip_patch(buf: PacketBuffer, regs: Registries) -> list[str]:
    """跳过 DataComponentPatch，返回出现过的组件名列表。"""
    positive = buf.read_varint()
    negative = buf.read_varint()
    names: list[str] = []
    for _ in range(max(0, positive)):
        component_id = buf.read_varint()
        key = _normalize(regs.component_name(component_id), component_id)
        skip = _COMPONENTS.get(key)
        names.append(key)
        if skip is None:
            raise ItemParseError(f"未知数据组件: {key}")
        skip(buf, regs)  # type: ignore[operator]
    for _ in range(max(0, negative)):
        component_id = buf.read_varint()
        names.append("!" + _normalize(regs.component_name(component_id), component_id))
    return names


# ---------------------------------------------------------------------- 对外接口
def parse_item_stack(buf: PacketBuffer, regs: Registries) -> dict | None:
    """严格解析一个 ItemStack（用于 container_set_content 的物品列表）。"""
    count = buf.read_varint()
    if count <= 0:
        return None
    item_id = buf.read_varint()
    components = _skip_patch(buf, regs)
    return {
        "item_id": item_id,
        "item_name": regs.item_name(item_id),
        "count": count,
        "components": components,
    }


def parse_item_stack_head(buf: PacketBuffer) -> dict | None:
    """只读 count/item_id（物品是包内最后一个字段时用），不解析组件。"""
    count = buf.read_varint()
    if count <= 0:
        return None
    item_id = buf.read_varint()
    return {"item_id": item_id, "count": count}
