import math
from config import SKILL_ENERGY_MAX, SKILL_GAIN_HIT
from skills import emit
from skills.common import apply_damage, knockback
from rules import aim

def strike(arena, p, players, now):
    stats = p.stats
    aim_mods = emit(arena, "aim", p, {"range": stats["range"]}, now=now)
    reach = aim_mods["range"]
    candidates = []
    for other in players:
        if other.team == p.team or not other.hp or now < other.shield_until:
            continue
        squared = (other.x - p.x) ** 2 + (other.y - p.y) ** 2
        if squared <= reach ** 2 and aim.in_cone(p, other.x, other.y, reach):
            candidates.append((squared, other))
    candidates.sort(key=lambda item: item[0])
    nearest = candidates[0][1] if candidates else None
    dist = math.sqrt(candidates[0][0]) if candidates else 0
    mods = emit(arena, "attack", p,
                {"cooldown": stats["cooldown"], "damage": stats["damage"]},
                now=now, target=nearest, distance=dist, reach=reach)
    mods["max_targets"] = aim_mods.get("max_targets", 1)
    mods["extra_target_ratio"] = aim_mods.get("extra_target_ratio", .7)
    p.cooldown = now + mods["cooldown"]
    angle = aim.angle(p)
    # scale 作为渲染标记：1=命中，2=落空；伤害判定仍只看上面的 nearest。
    # 末尾的 reach 让光效长度对齐真实判定距离——光效够不到人却掉血，玩家会以为是 bug。
    arena.effect("attack", now, p.x, p.y-17, p.role, angle, 1 if nearest else 2, .68, reach)
    if mods.get("max_targets", 1) > 1:
        arena.effect("pierce", now, p.x, p.y-17, p.role, angle, reach, .4)
    # 场景道具的攻击判定独立于角色命中：身边站着对手时也应该能砸箱子。
    handled = False
    for rule in arena.features:
        on_attack = getattr(rule, "on_attack", None)
        if on_attack and on_attack(arena, p, now):
            handled = True
            break
    if nearest is None:
        emit(arena, "miss", p, {}, now=now, reach=reach)
        if not handled:
            arena.event("miss", player=p.name, range=round(reach, 1))
        return
    # 蓄势被动提供的击退
    push = mods.get("knockback", 0)
    if push:
        knockback(nearest, nearest.x - p.x, nearest.y - p.y, push)
    # 命中才回能：空挥不给能量。否则"对着空气连按"就是最快的大招充能方式，
    # 技能的重要性会被稀释成"谁点得快谁有大招"。
    p.energy = min(SKILL_ENERGY_MAX, p.energy + SKILL_GAIN_HIT)
    chosen = [other for _, other in candidates[:mods.get("max_targets", 1)]]
    raw = mods["damage"] + p.bonus_damage + p.form_bonus
    extra = mods.get("extra_hits", 0)
    second_ratio = mods.get("extra_hit_ratio", .5)
    other_ratio = mods.get("extra_target_ratio", .7)
    for index, target in enumerate(chosen):
        target_ratio = 1 if index == 0 else other_ratio
        for hit in range(1 + extra):
            if target.hp <= 0 or p.hp <= 0:
                break
            ratio = target_ratio * (1 if hit == 0 else second_ratio)
            damage = int(round(emit(arena, "taken", target,
                                    {"damage": raw * ratio},
                                    now=now, attacker=p)["damage"]))
            apply_damage(arena, p, target, damage, now)
            # 命中爆点沿受击方向拉伸；伤害越高爆点越大，生命更短（更脆、更有力）。
            arena.effect("hit", now, target.x, target.y - 25, p.role,
                         math.atan2(target.y - p.y, target.x - p.x),
                         min(1.6, .85 + damage / 55.0), .42)
            emit(arena, "hit", p, {}, now=now, target=target)
            for rule in arena.features:
                on_hit = getattr(rule, "on_hit", None)
                if on_hit:
                    on_hit(arena, p, target, now)
            if target.hp == 0:
                emit(arena, "kill", p, {}, now=now, victim=target)
    arena.event("hit", player=p.name, target=nearest.name, distance=round(dist, 1),
                hp=nearest.hp, score=p.score)
