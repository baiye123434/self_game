"""六个角色的被动技能。每个 handler 可修改 result 中的修正值。"""
from config import SKILL_TUNING as T, SKILL_ENERGY_MAX
from skills.common import apply_damage

class GuardedFist:
    def on_dash(self, arena, p, result, now, **_):
        p.skill_state["guard_until"] = now + T[0]["guard_window"]

    def on_attack(self, arena, p, result, now, **_):
        if p.skill_state.get("guard_until", 0) > now:
            result["damage"] *= 1 + T[0]["guard_bonus"]
            p.skill_state["guard_until"] = 0
            p.skill_state["guard_energy"] = True

    def on_hit(self, arena, p, result, now, target=None, **_):
        if target is not None and p.skill_state.pop("guard_energy", False):
            p.energy = min(SKILL_ENERGY_MAX, p.energy + T[0]["guard_energy"])

    def on_miss(self, arena, p, result, now, **_):
        p.skill_state.pop("guard_energy", None)

class ChargeStrike:
    def on_tick(self, arena, p, result, now, **_):
        if (not p.skill_state.get("charged")
                and now - p.skill_state.get("idle_since", now) >= T[1]["charge_time"]):
            p.skill_state["charged"] = True

    def on_attack(self, arena, p, result, now, **_):
        if p.skill_state.get("charged"):
            result["damage"] *= 1 + T[1]["charge_bonus"]
            result["knockback"] = T[1]["charge_knockback"]
            p.skill_state["charged"] = False
        p.skill_state["idle_since"] = now

class ComboFists:
    def on_attack(self, arena, p, result, now, target=None, **_):
        if target is None:
            return
        state = p.skill_state
        if state.get("combo_target") == target.id:
            state["combo_streak"] = min(T[2]["streak_max"], state.get("combo_streak", 0) + 1)
        else:
            state["combo_target"] = target.id
            state["combo_streak"] = 1
        result["damage"] *= 1 + T[2]["streak_step"] * state["combo_streak"]
        if "cooldown" in result:
            result["cooldown"] *= 1 - T[2]["streak_cdr"] * state["combo_streak"]

class Whirlwind:
    def on_aim(self, arena, p, result, now, **_):
        layers = min(T[3]["miss_max"], p.skill_state.get("miss_streak", 0))
        result["range"] *= 1 + T[3]["miss_step"] * layers

    def on_tick(self, arena, p, result, now, **_):
        layers = min(T[3]["miss_max"], p.skill_state.get("miss_streak", 0))
        p.skill_speed = 1 + T[3]["miss_speed"] * layers

    def on_miss(self, arena, p, result, now, **_):
        p.skill_state["miss_streak"] = min(T[3]["miss_max"], p.skill_state.get("miss_streak", 0) + 1)

    def on_attack(self, arena, p, result, now, target=None, **_):
        if target is not None:
            p.skill_state["miss_streak"] = 0

class ToughSkin:
    def on_taken(self, arena, p, result, now, attacker=None, **_):
        if p.hp < p.max_hp * T[4]["tough_threshold"] and attacker is not None:
            result["damage"] *= 1 - T[4]["tough_reduction"]
            reflect = int(round(result["damage"] * T[4]["tough_reflect"]))
            if reflect:
                apply_damage(arena, p, attacker, reflect, now)
                arena.effect("reflect", now, attacker.x, attacker.y - 25, p.role)

class EdgeKick:
    def on_attack(self, arena, p, result, now, target=None, distance=0, reach=0, **_):
        if target is not None and reach and distance >= reach * T[5]["edge_ratio"]:
            result["damage"] *= 1 + T[5]["edge_bonus"]
            p.skill_state["edge_hit"] = True

    def on_hit(self, arena, p, result, now, target=None, **_):
        if target is not None and p.skill_state.pop("edge_hit", False):
            target.slow_until = now + T[5]["slow_duration"]
            target.slow_factor = T[5]["slow_factor"]

    def on_miss(self, arena, p, result, now, **_):
        p.skill_state.pop("edge_hit", None)

PASSIVES = (GuardedFist(), ChargeStrike(), ComboFists(), Whirlwind(), ToughSkin(), EdgeKick())

# 孙悟空：极简版先复用「以柔克刚」的实现
PASSIVES = PASSIVES + (GuardedFist(),)
