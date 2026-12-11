"""扩展示例：随机箱子与武器。学生通常从这里开始。

节奏调慢后普攻更珍贵，所以箱子刷新更密、武器加成更重，且拾取直接充能：
抢箱子 → 拿攻击加成 + 攒大招，道具争夺因此成为整局的主线。
"""
import math
import random
from config import (CRATE_INTERVAL, CRATE_LIMIT, CRATE_FIRST, CRATE_HP,
                    CRATE_WEAPON_BONUS, CRATE_WEAPON_LIFE, ITEM_ENERGY,
                    SKILL_ENERGY_MAX)
from rules import aim

class CrateRule:
    key = "crates"
    limit = CRATE_LIMIT
    interval = CRATE_INTERVAL
    weapon_bonus = CRATE_WEAPON_BONUS

    def __init__(self, rng=None):
        self.rng = rng or random.Random()
        self.reset(0)

    def reset(self, now):
        self.items = []
        self.next_spawn = now + CRATE_FIRST

    def tick(self, arena, now):
        if now >= self.next_spawn:
            self.next_spawn = now + self.interval
            if sum(item["type"] == "crate" for item in self.items) < self.limit:
                for _ in range(12):
                    x, y = self.rng.randint(220,1380), self.rng.randint(150,670)
                    neighbors = [*[(p.x,p.y) for p in arena.players.values()],
                                 *[(item["x"],item["y"]) for item in self.items]]
                    if all(math.hypot(x-a,y-b) >= 75 for a,b in neighbors):
                        self.items.append({"type":"crate","x":x,"y":y,"hp":CRATE_HP})
                        break
        keep = []
        for item in self.items:
            if item["type"] != "weapon":
                keep.append(item)
                continue
            if now >= item["expires"]:
                continue
            # 武器加成到期要收回，否则捡过一次就永远捡不了第二把。
            for p in arena.players.values():
                if p.bonus_damage and now >= p.bonus_until:
                    p.bonus_damage = 0
            near = [(math.hypot(p.x-item["x"],p.y-item["y"]),p.id,p)
                    for p in arena.players.values() if p.hp and not p.bonus_damage]
            if near and min(near)[0] <= 38:
                p = min(near)[2]
                p.bonus_damage = self.weapon_bonus
                p.bonus_until = now + CRATE_WEAPON_LIFE
                gain = min(ITEM_ENERGY["weapon"], SKILL_ENERGY_MAX - p.energy)
                p.energy = min(SKILL_ENERGY_MAX, p.energy + ITEM_ENERGY["weapon"])
                # 最后一参带本次充能值：前端在拾取点飘一个「+N 能量」，
                # 玩家才会把"捡东西"和"放大招"联系起来。
                arena.effect("pickup", now, item["x"], item["y"], p.role,
                             0, 1, .68, gain)
                arena.event("pickup",player=p.name,bonus=self.weapon_bonus,energy=gain)
            else:
                keep.append(item)
        self.items = keep

    def on_attack(self, arena, player, now):
        reach = player.stats["range"]
        near = [item for item in self.items if item["type"]=="crate"
                and aim.in_cone(player, item["x"], item["y"], reach)]
        if not near:
            return False
        item = min(near,key=lambda x:math.hypot(player.x-x["x"],player.y-x["y"]))
        item["hp"] -= 1
        if item["hp"] <= 0:
            arena.effect("crate", now, item["x"], item["y"], player.role)
            item.update(type="weapon",expires=now+CRATE_WEAPON_LIFE)
            arena.event("crate",player=player.name)
        return True

    def snapshot(self, now=0):
        result = []
        for item in self.items:
            row = {k:v for k,v in item.items() if k!="expires"}
            if item["type"] == "weapon":
                row["life"] = max(0, min(1, (item["expires"]-now)/CRATE_WEAPON_LIFE))
            result.append(row)
        return result
