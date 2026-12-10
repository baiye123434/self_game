"""六个角色的主动技能。释放成功返回 True，由 room 扣除能量。

每个技能除了"伤害/范围"之外都带一条专属机制：
崩（梁）、减速＋加重（阿迪）、重拳（杰登）、旋劲＋甩开（露娜）、连锁增伤（火面）、破甲（娜琳）。
机制都写在技能自己身上，不往通用伤害管线上加特例——只有破甲是全局增益，
所以它落在 apply_damage 里（普攻和技能都得吃到），其余都在本文件内闭环。
"""
from config import WIDTH, HEIGHT, SKILL_TUNING as T
from rules import aim
from skills.common import clamp, apply_damage, knockback, targets, in_path, announce

class BurstDash:
    """梁小岚：沿朝向分三段突进，每一段都独立结算伤害。

    机制「崩」：三段判定都落在同一个人身上时，收势追加一记重击并眩晕——
    逼着玩家把三段都打进同一个人的位置，而不是蹭两下换目标。

    注意：三段是 26/33/42 三记寸劲，不能对目标去重。若"同一人只算一次"，
    这套技能最多打出 26＋34 = 60，配置里写着的 101 点段伤害永远砸不满。
    所以每段都结算，同时把击退方向改成沿突进方向"往前顶"
    （burst_knockback < burst_step），人才不会被自己弹飞、后面的段落空。
    """
    def cast(self, arena, p, now):
        fx, fy = aim.vector(p)
        p.skill_state["burst_dir"] = (fx, fy)
        p.skill_state["burst_hits"] = []
        p.skill_state["burst_count"] = {}
        p.burst_hit.clear()
        p.burst_left = len(T[0]["burst_damage"])
        p.burst_next = now + T[0]["burst_interval"]
        self.advance(arena, p, now, 0)
        p.burst_left -= 1
        announce(arena, p, T[0], list(dict.fromkeys(p.skill_state.get("burst_hits", []))))
        return True

    def on_tick(self, arena, p, result, now, **_):
        if p.burst_left <= 0 or now < p.burst_next:
            return
        index = len(T[0]["burst_damage"]) - p.burst_left
        self.advance(arena, p, now, index)
        p.burst_left -= 1
        p.burst_next = now + T[0]["burst_interval"]

    def advance(self, arena, p, now, index):
        cfg = T[0]
        steps = cfg["burst_damage"]
        fx, fy = p.skill_state.get("burst_dir", (1, 0))
        p.x = clamp(p.x + fx * cfg["burst_step"], 70, WIDTH - 70)
        p.y = clamp(p.y + fy * cfg["burst_step"], 54, HEIGHT - 44)
        # 判定命中段数（不是伤害次数）：同一个 id 每段 +1，用来判断"三段是否都压在他身上"。
        # 顺便留一份 id → 玩家 的映射：房间的 players 是按 token 存的，用 id 取不到人。
        counts = p.skill_state.setdefault("burst_count", {})
        live = {}
        for other in targets(arena, p, now, cfg["burst_radius"]):
            counts[other.id] = counts.get(other.id, 0) + 1
            live[other.id] = other
            # 每段独立结算 —— 「崩」的前提是打满三段，前提得先真的按三段扣血。
            apply_damage(arena, p, other, steps[index], now)
            # 沿突进方向把人顶出去，而不是往回弹：顶住才追得上下一段。
            knockback(other, fx, fy, cfg["burst_knockback"])
            if other.id not in p.burst_hit:      # 这份名单只用于播报，不参与伤害判定
                p.burst_hit.add(other.id)
                p.skill_state["burst_hits"].append(other.name)
            arena.effect("hit", now, other.x, other.y - 25, p.role,
                         aim.angle(p), 1 + .25 * index, .42)
        # scale 用段序编码（1/2/3），前端据此让三段冲击波逐段增强。
        arena.effect("skill_burst", now, p.x, p.y - 14, p.role,
                     aim.angle(p), index + 1, .5)
        if index == len(steps) - 1:
            self.finish(arena, p, now, counts, len(steps), live)

    def finish(self, arena, p, now, counts, need, live):
        """收势「崩」：三段都命中的目标再吃一记重击。"""
        cfg = T[0]
        for pid, hits in counts.items():
            other = live.get(pid)
            if other is None or hits < need or not other.hp:
                continue
            apply_damage(arena, p, other, cfg["burst_finish"], now)
            other.stunned_until = now + cfg["burst_finish_stun"]
            other.dx = other.dy = 0
            knockback(other, other.x - p.x or 1, other.y - p.y or 0,
                      cfg["burst_finish_knock"])
            arena.effect("hit", now, other.x, other.y - 25, p.role, aim.angle(p), 1.9, .5)
            arena.effect("skill_finish", now, other.x, other.y - 22, p.role,
                         aim.angle(p), 1.0, .55)
            p.skill_state["burst_hits"].append(other.name + "·崩")

class Stomp:
    """阿迪：原地留下持续震波区，区内按节奏造成伤害，首次进入附眩晕。

    机制「地裂」：区内减速 40%，而且同一片震波每结算一次伤害就加重 15%（最多 +45%）——
    赖在圈里会越掉越快，所以它是个"赶人走"的技能，不是纯伤害。
    """
    def cast(self, arena, p, now):
        p.zone_x, p.zone_y = p.x, p.y
        p.zone_until = now + T[1]["zone_duration"]
        p.zone_next = now  # 立刻结算第一次
        p.zone_hit.clear()
        p.skill_state["zone_pulses"] = 0
        arena.effect("skill_stomp", now, p.x, p.y + 2, p.role, 0, T[1]["stomp_radius"], 1.0)
        self.pulse(arena, p, now)
        announce(arena, p, T[1], ["震波区"])
        return True

    def on_tick(self, arena, p, result, now, **_):
        if now >= p.zone_until or now < p.zone_next:
            return
        p.zone_next = now + T[1]["stomp_interval"]
        self.pulse(arena, p, now)

    def pulse(self, arena, p, now):
        if now > p.zone_until:
            return
        cfg = T[1]
        pulses = p.skill_state.get("zone_pulses", 0)
        ramp = 1 + cfg["zone_ramp"] * min(cfg["zone_ramp_max"], pulses)
        damage = int(round(cfg["stomp_damage"] * ramp))
        p.skill_state["zone_pulses"] = pulses + 1
        for other in targets(arena, p, now, cfg["stomp_radius"], p.zone_x, p.zone_y):
            apply_damage(arena, p, other, damage, now)
            arena.effect("zone_hit", now, other.x, other.y - 20, p.role, 0, damage)
            other.slow_until = now + cfg["stomp_slow_duration"]
            other.slow_factor = 1 - cfg["stomp_slow"]
            if other.id not in p.zone_hit:
                p.zone_hit.add(other.id)  # 眩晕每个目标只触发一次
                other.stunned_until = now + cfg["stomp_stun"]
                other.dx = other.dy = 0

class Rush:
    """杰登：短时攻速爆发，每次攻击追加一次连击。

    机制「重拳」：技能期间每累计 4 次命中，那一拳伤害翻倍并把人打飞——
    连打不是"一直轻轻点"，而是有节奏的重音。
    """
    def cast(self, arena, p, now):
        p.skill_active_until = now + T[2]["rush_duration"]
        p.skill_state["rush_hits"] = 0
        announce(arena, p, T[2], ["自身"])
        return True

    def on_attack(self, arena, p, result, now, target=None, **_):
        if now < p.skill_active_until:
            cfg = T[2]
            result["cooldown"] = cfg["rush_cooldown"]
            result["damage"] *= cfg["rush_damage"]
            result["extra_hits"] = cfg["rush_extra_hits"]
            result["extra_hit_ratio"] = cfg["rush_second_ratio"]
            hits = p.skill_state.get("rush_hits", 0) + 1
            p.skill_state["rush_hits"] = hits
            if hits % cfg["rush_finisher"] == 0:
                result["damage"] *= cfg["rush_finisher_scale"]
                result["knockback"] = cfg["rush_finisher_knock"]
                if target is not None:
                    arena.effect("skill_finish", now, target.x, target.y - 22, p.role,
                                 aim.angle(p), 1.0, .5)

class Spin:
    """露娜：连转三圈，每圈一个独立回合（一圈一次范围判定）。

    机制「旋劲」：同一目标被踢中的次数越多，本技能后续命中越疼（每层 +15%，最多 3 层）；
    旋转结束时把圈内的人向外甩开——圈是"推土机"，不是"站在里面挨打"。
    """
    def cast(self, arena, p, now):
        cfg = T[3]
        p.spin_until = now + cfg["spin_duration"]
        p.spin_next = now + cfg["spin_interval"]
        p.spin_hits.clear()
        # 前端据此画"身体在转"的刃光：剩余时间归零时正好转完 spin_whirls 圈。
        p.skill_active_until = p.spin_until
        p.skill_state["spin_released"] = False
        p.skill_state["spin_whirl"] = 0
        self.pulse(arena, p, now)
        announce(arena, p, cfg, ["自身"])
        return True

    def on_tick(self, arena, p, result, now, **_):
        if not p.skill_state.get("spin_released", True) and now >= p.spin_until:
            self.release(arena, p, now)
        if now >= p.spin_until or now < p.spin_next:
            return
        p.spin_next = now + T[3]["spin_interval"]
        self.pulse(arena, p, now)

    def pulse(self, arena, p, now):
        cfg = T[3]
        # 第几圈：光效按圈序加厚加亮，玩家能数得出"一、二、三"。
        whirl = min(cfg["spin_whirls"], p.skill_state.get("spin_whirl", 0) + 1)
        p.skill_state["spin_whirl"] = whirl
        # 光效是压扁的地面圆，圆心就是脚下（p.y），判定必须与它同形同心。
        # 寿命比 spin_interval 短 0.1 秒：两圈之间留一拍空白，三圈才数得开。
        arena.effect("skill_spin", now, p.x, p.y, p.role, 0,
                     cfg["spin_radius"], cfg["spin_interval"] - .1, whirl)
        for other in targets(arena, p, now, cfg["spin_radius"], squash=cfg["spin_squash"]):
            count = p.spin_hits.get(other.id, 0)
            if count >= cfg["spin_max_hits"]:
                continue
            p.spin_hits[other.id] = count + 1
            stack = min(cfg["spin_stack_max"], count)
            damage = int(round(cfg["spin_damage"] * (1 + cfg["spin_stack"] * stack)))
            apply_damage(arena, p, other, damage, now)
            arena.effect("hit", now, other.x, other.y - 25, p.role, 0, .95, .42)

    def release(self, arena, p, now):
        """收势：把圈里的人向外甩出去。"""
        p.skill_state["spin_released"] = True
        cfg = T[3]
        arena.effect("spin_release", now, p.x, p.y, p.role, 0, cfg["spin_radius"], .5)
        for other in targets(arena, p, now, cfg["spin_radius"], squash=cfg["spin_squash"]):
            knockback(other, other.x - p.x or 1, other.y - p.y or 0, cfg["spin_release"])

class Charge:
    """火面：突进撞击，每撞一人获得护盾。

    机制「连锁」：一次撞到多人时，第二个人吃 +40%、第三个人吃 +80%——
    撞得越准越值钱，鼓励挑人堆里撞而不是撞落单的。
    """
    def cast(self, arena, p, now):
        cfg = T[4]
        fx, fy = aim.vector(p)
        start_x, start_y = p.x, p.y
        p.x = clamp(p.x + fx * cfg["charge_distance"], 70, WIDTH - 70)
        p.y = clamp(p.y + fy * cfg["charge_distance"], 54, HEIGHT - 44)
        angle = aim.angle(p)
        arena.effect("skill_charge", now, (start_x + p.x) / 2, (start_y + p.y) / 2 - 12,
                     p.role, angle, cfg["charge_distance"], .9)
        # 释放即获得基础护盾，撞到人再额外叠加，均受上限与持续时间约束。
        p.barrier = min(cfg["shield_max"], p.barrier + cfg["base_shield"])
        p.barrier_until = now + cfg["shield_duration"]
        arena.effect("shield_gain", now, p.x, p.y - 22, p.role)
        hits = []
        for other in arena.players.values():
            if (other is p or other.team == p.team or not other.hp
                    or now < other.shield_until):
                continue
            if not in_path(start_x, start_y, fx, fy, cfg["charge_distance"], other.x, other.y):
                continue
            chain = 1 + cfg["charge_chain"] * min(cfg["charge_chain_max"], len(hits))
            apply_damage(arena, p, other, int(round(cfg["charge_damage"] * chain)), now)
            other.stunned_until = now + cfg["charge_stun"]
            other.dx = other.dy = 0
            knockback(other, other.x - p.x or fx, other.y - p.y or fy, cfg["charge_knockback"])
            p.barrier = min(cfg["shield_max"], p.barrier + cfg["charge_shield"])
            p.barrier_until = now + cfg["shield_duration"]
            hits.append(other.name)
        if hits:
            arena.effect("shield_gain", now, p.x, p.y - 22, p.role)
        announce(arena, p, T[4], hits)
        return True

class Knee:
    """娜琳：长手穿刺，同时命中正面直线上多个目标。

    机制「破甲」：命中使目标 2.5 秒内受到的伤害 +18%（apply_damage 统一放大）——
    技能本身不是最高伤害，但它让接下来那几脚全都更疼。
    """
    def cast(self, arena, p, now):
        p.skill_active_until = now + T[5]["knee_duration"]
        announce(arena, p, T[5], ["自身"])
        return True

    def on_aim(self, arena, p, result, now, **_):
        if now < p.skill_active_until:
            result["range"] *= T[5]["knee_range"]
            result["max_targets"] = T[5]["knee_targets"]
            result["extra_target_ratio"] = T[5]["knee_extra_ratio"]

    def on_attack(self, arena, p, result, now, **_):
        if now < p.skill_active_until:
            result["cooldown"] *= T[5]["knee_cooldown"]

    def on_hit(self, arena, p, result, now, target=None, **_):
        if now < p.skill_active_until and target is not None:
            target.vuln_until = now + T[5]["knee_vuln_duration"]
            target.vuln_factor = T[5]["knee_vuln"]
            arena.effect("vuln", now, target.x, target.y - 24, p.role, 0, 1.0, .5)

ACTIVES = (BurstDash(), Stomp(), Rush(), Spin(), Charge(), Knee())

# 孙悟空：极简版先复用「三段寸劲」的实现
ACTIVES = ACTIVES + (BurstDash(),)
