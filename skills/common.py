"""技能共享的伤害、位移与目标筛选工具。"""
import math
from config import WIDTH, HEIGHT, REJOIN_DELAY, SKILL_ENERGY_MAX, SKILL_GAIN_TAKEN

def clamp(value, low, high):
    return max(low, min(high, value))

def apply_damage(arena, attacker, victim, amount, now):
    """护盾优先承伤，返回（实际伤害, 是否击倒）。"""
    # 破甲（娜琳铁膝）：在这里统一放大，普攻和技能走的是同一条路，
    # 才不会出现"技能说破甲了、普攻却没变"的割裂。
    if getattr(victim, "vuln_until", 0) > now:
        amount = int(round(amount * (1 + getattr(victim, "vuln_factor", 0.0))))
    absorbed = min(victim.barrier, amount)
    if absorbed:
        victim.barrier -= absorbed
        arena.effect("barrier", now, victim.x, victim.y - 24, victim.role)
    actual = amount - absorbed
    victim.hp = max(0, victim.hp - actual)
    victim.energy = min(SKILL_ENERGY_MAX, victim.energy + SKILL_GAIN_TAKEN)
    killed = victim.hp == 0
    # 训练场：统计对每个目标的伤害，供实时面板展示；假人不计击杀分。
    if getattr(arena, "mode", None) == "training" and hasattr(arena, "train_stats"):
        arena.track_damage(attacker, victim, actual, amount, now)
    if killed:
        # 规则层的击倒钩子：孙悟空的「队友阵亡」就靠这一下记账。
        for rule in getattr(arena, "features", ()):
            on_kill = getattr(rule, "on_kill", None)
            if on_kill:
                on_kill(arena, attacker, victim, now)
        if getattr(victim, "is_dummy", False):
            # 假人立即满血复活，方便连续测试
            victim.hp = victim.max_hp
        else:
            victim.revive_at = now + REJOIN_DELAY
            if attacker.team in arena.team_scores:
                attacker.score += 1
                arena.team_scores[attacker.team] += 1
    return actual, killed

def knockback(victim, dx, dy, distance):
    norm = math.hypot(dx, dy) or 1
    victim.x = clamp(victim.x + dx / norm * distance, 70, WIDTH - 70)
    victim.y = clamp(victim.y + dy / norm * distance, 54, HEIGHT - 44)

def in_path(sx, sy, fx, fy, length, x, y, width=55):
    """判断目标是否落在从起点沿朝向延伸的冲刺路径上。"""
    dx, dy = x - sx, y - sy
    along = dx * fx + dy * fy
    if along < -width or along > length + width:
        return False
    return abs(dx * fy - dy * fx) <= width

def targets(arena, p, now, radius, cx=None, cy=None, squash=1.0):
    """圈内的敌对目标。

    squash < 1 时按透视压扁判定：实际范围是 ellipse(radius, radius*squash)。
    画面上画的是压扁的椭圆（地面圆），判定也必须压扁——否则站在光效外面
    的人会掉血，玩家只会觉得是 bug。
    """
    ox = p.x if cx is None else cx
    oy = p.y if cy is None else cy
    inv = 1.0 / squash if squash else 1.0
    for other in arena.players.values():
        if other is p or other.team == p.team or not other.hp or now < other.shield_until:
            continue
        if math.hypot(other.x - ox, (other.y - oy) * inv) <= radius:
            yield other

def announce(arena, p, skill_tuning, hits):
    arena.event("skill", player=p.name, skill=skill_tuning["active"],
                target="、".join(hits) if hits else "空")
