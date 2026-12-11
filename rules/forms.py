"""孙悟空形态的解锁条件。

「能量满按 R 就能升阶」太廉价，所以第 7 个角色加了一道闸门：能量满只是前提，
还要在战斗中达成对应条件才能升下一阶。

    0 → 1   队友阵亡
    1 → 4   被打到残血，再回血到三分之一
    4 → 5   攒够 10 个训练室
    5 → 6   在战斗中闪避 81 次攻击

后两条的计数来源（训练室道具、闪避判定）分别在后续 PR 里补；这里先把闸门、
计数位和提示事件立起来，条件本身照常生效，前端也能照常提示差在哪。
"""
from config import (FORM_ROLE, FORM_NAMES, FORM_UNLOCK, FORM_LOW_HP_RATIO,
                    FORM_BREAK_HP_RATIO, FORM_TRAINING_ROOMS, FORM_DODGE_COUNT)


def condition_ready(arena, p):
    """当前这一阶的解锁条件是否达成（只看条件，不看能量）。"""
    kind = FORM_UNLOCK[p.form]
    if kind == "teammate":
        return p.form_teammate_fell
    if kind == "low_hp":
        return p.form_damaged and p.hp >= p.max_hp * FORM_BREAK_HP_RATIO
    if kind == "training":
        return p.train_rooms >= FORM_TRAINING_ROOMS
    return p.dodge_count >= FORM_DODGE_COUNT


class FormRule:
    key = "goku_forms"

    def reset(self, now):
        # 解锁进度挂在 Player 上，跟着 spawn() 一起重置，规则自己不留状态。
        return

    def on_kill(self, arena, attacker, victim, now):
        """队友倒下是「超赛1」的钥匙：在伤害结算的那一刻记账。

        不能放到 tick 里轮询血量——教学/对战里倒地的人同一帧就被复活了，
        tick 根本看不到 hp == 0 的中间态。
        """
        if getattr(victim, "is_dummy", False):
            return
        for p in arena.players.values():
            if (p.role == FORM_ROLE and p.id != victim.id
                    and p.team == victim.team and not p.is_dummy):
                if not p.form_teammate_fell:
                    p.form_teammate_fell = True
                    arena.event("form_progress", player=p.name, form=p.form + 1,
                                form_name=FORM_NAMES[p.form + 1], reason="队友阵亡")

    def tick(self, arena, now):
        if arena.mode == "training":
            # 训练场没有队友，也没法安心挨到残血；条件无从达成，变身放行，方便试形态。
            return
        players = [p for p in arena.players.values() if not p.is_dummy]
        for p in players:
            if p.role != FORM_ROLE or not p.hp or p.form >= len(FORM_NAMES) - 1:
                p.form_ready = False
                continue
            if p.hp <= p.max_hp * FORM_LOW_HP_RATIO and not p.form_damaged:
                p.form_damaged = True
                if FORM_UNLOCK[p.form] == "low_hp":
                    arena.event("form_low", player=p.name, form=p.form + 1,
                                form_name=FORM_NAMES[p.form + 1])
            ready = condition_ready(arena, p)
            if ready and not p.form_ready:
                arena.event("form_ready", player=p.name, form=p.form + 1,
                            form_name=FORM_NAMES[p.form + 1])
                arena.effect("burst", now, p.x, p.y - 20, p.role, 0, .75, .5)
            p.form_ready = ready

    def snapshot(self, now=None):
        # 解锁进度挂在每个玩家身上，规则本身没有场上实体可看。
        return {}
