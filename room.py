"""房间、游戏循环与用于渲染的状态。"""
from collections import deque
import json, math, random, secrets, threading, time
from config import (WIDTH, HEIGHT, MAX_PLAYERS, TEAM_CAPACITY, TEAMS, ROLES, MODE_LABELS,
    MATCH_SECONDS, PLAYER_TIMEOUT, SKILL_ENERGY_MAX, SKILL_GAIN_PER_SEC, ROLE_STATS,
    FORM_ROLE, FORM_NAMES, FORM_UNLOCK, FORM_UNLOCK_LABELS,
    TRAINING_DEFAULTS, DUEL_TOTAL, DUEL_SPAWNS, DUEL_REVIVES_PER_ROUND, DUEL_REVIVE_DELAY,
    DUEL_ROUNDS, DUEL_WIN_ROUNDS, DUEL_ROUND_BREAK, DUEL_TEAM_NAMES,
    DUEL_ROOM_DEFAULTS, DUEL_BOT_LEVELS)
from player import Player
from rules.combat import strike
from rules.forms import condition_ready
from skills import emit, cast
from skills.common import apply_damage, clamp
from duel import DuelState

def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class Arena:
    """在持有 lock 时读取和更新状态。测试可传入固定时钟。"""
    def __init__(self, features=()):
        self.features = tuple(features)
        self.team_scores = {}
        self.lock = threading.Lock()
        self.players = {}
        self.serial = self.revision = self.event_id = 0
        self.mode = "join"
        self.ends_at = None
        self.finished = False
        self.results = []
        self.effects = []
        self.log = deque(maxlen=60)
        self.training = dict(TRAINING_DEFAULTS)  # 训练场实时配置（倍率与开关）
        self.dummy = None                        # 训练假人（Player 实例，team=0）
        self.train_stats = {}                    # player_id -> 伤害统计
        self.duel = DuelState()                  # 3v3 决斗大厅/匹配/选角状态
        self.duel_players = {}                   # 决斗对局里 token -> Player（与 players 同一实例）
        self._payload = b""
        self.publish(time.monotonic())

    # ---------- 训练场 ----------
    def configure_training(self, patch, now):
        """教师在线调参：只接受已知键，倍率限定范围，实时重建假人与玩家属性。"""
        numbers = {"hp": (.1, 5), "damage": (.1, 5), "speed": (.2, 3),
                   "cooldown": (.1, 3), "dummy_hp": (1, 2000)}
        for key, value in patch.items():
            if key in numbers:
                low, high = numbers[key]
                if type(value) not in (int, float) or not low <= value <= high:
                    raise ValueError("训练参数 " + key + " 超出范围。")
            elif key == "dummy_role":
                if type(value) is not int or not 0 <= value < len(ROLES):
                    raise ValueError("假人角色无效。")
            elif key in {"dummy_move", "dummy_attack", "infinite_energy", "no_cooldown"}:
                if type(value) is not bool:
                    raise ValueError("训练开关必须是布尔值。")
            else:
                raise ValueError("未知的训练参数：" + key)
        self.training.update(patch)
        if self.mode == "training":
            self.apply_training_stats()
            self.setup_dummy(now, reset=True)
        self.event("training", config=dict(self.training))
        self.publish(now)

    def apply_training_stats(self):
        """把倍率乘进每个玩家的独立 stats 副本，绝不改动全局 ROLE_STATS。"""
        for p in self.players.values():
            if p.is_dummy:
                continue
            base = ROLE_STATS[p.role]
            p.stats = {**base,
                       "hp": max(1, round(base["hp"] * self.training["hp"])),
                       "damage": max(1, round(base["damage"] * self.training["damage"])),
                       "speed": round(base["speed"] * self.training["speed"], 2),
                       "range": base["range"],
                       "dash": round(base["dash"] * self.training["speed"], 2),
                       "cooldown": round(base["cooldown"] * self.training["cooldown"], 3),
                       "dash_cooldown": round(base["dash_cooldown"] * self.training["cooldown"], 3)}
            p.max_hp = p.stats["hp"]
            p.hp = min(p.hp, p.max_hp) or p.max_hp

    def restore_stats(self):
        for p in self.players.values():
            if not p.is_dummy:
                p.stats = ROLE_STATS[p.role]
                p.max_hp = p.stats["hp"]

    def setup_dummy(self, now, reset=False):
        """按当前配置创建或重置假人；假人 team=0，不会被计入任何小组。"""
        role = self.training["dummy_role"]
        if self.dummy is None:
            self.dummy = Player(0, "训练假人", role, 0, now, team=0, is_dummy=True)
            self.players["__dummy__"] = self.dummy
        dummy = self.dummy
        dummy.role = role
        dummy.stats = ROLE_STATS[role]
        dummy.max_hp = self.training["dummy_hp"]
        dummy.x, dummy.y = WIDTH * .62, HEIGHT * .5
        dummy.facing = -1
        dummy.last_direction = (-1, 0)
        dummy.dx = dummy.dy = 0
        dummy.hp = dummy.max_hp
        dummy.revive_at = 0
        dummy.shield_until = 0
        dummy.stunned_until = 0
        dummy.barrier = 0
        dummy.energy = 0
        dummy.cooldown = now
        dummy.dash_ready_at = now
        dummy.skill_active_until = 0
        dummy.skill_state.clear()
        dummy.bonus_damage = 0
        if reset:
            dummy.role = role
        self.effect("spawn", now, dummy.x, dummy.y, role)

    def clear_dummy(self):
        if self.dummy is not None:
            self.players.pop("__dummy__", None)
            self.dummy = None

    def track_damage(self, attacker, victim, actual, raw, now):
        """按攻击者记录每个目标的伤害、暴击与最近 3 秒 DPS。"""
        entry = self.train_stats.setdefault(attacker.id, {})
        totals = entry.setdefault("totals", {})
        key = victim.name
        stat = totals.setdefault(key, {"damage": 0, "hits": 0, "crit": 0, "samples": []})
        stat["damage"] += actual
        stat["hits"] += 1
        if raw > actual:
            stat["crit"] += 1
        stat["samples"] = [(t, d) for t, d in stat["samples"] if now - t <= 3]
        stat["samples"].append((now, actual))
        entry["total"] = entry.get("total", 0) + actual

    def training_tick(self, now, dt):
        """假人巡逻与还手；只在训练场模式运行。"""
        dummy = self.dummy
        if dummy is None:
            return
        if not dummy.hp:
            dummy.hp = dummy.max_hp
            self.effect("spawn", now, dummy.x, dummy.y, dummy.role)
        if self.training["dummy_move"]:
            dummy.phase = getattr(dummy, "phase", 0) + dt
            dummy.x = clamp(WIDTH * .62 + math.sin(dummy.phase * 1.1) * 180, 120, WIDTH - 120)
            dummy.y = clamp(HEIGHT * .5 + math.cos(dummy.phase * .8) * 90, 90, HEIGHT - 100)
        if self.training["dummy_attack"] and now >= getattr(dummy, "attack_at", 0):
            dummy.attack_at = now + 1.4
            for p in list(self.players.values()):
                if p.is_dummy or not p.hp or now < p.shield_until:
                    continue
                if math.hypot(p.x - dummy.x, p.y - dummy.y) <= 170:
                    apply_damage(self, dummy, p, 9, now)
                    self.effect("hit", now, p.x, p.y - 25, dummy.role)
                    break

    # ---------- 3v3 决斗 ----------
    def duel_join(self, name, now, room="", uid=""):
        """进入决斗大厅；可带房间邀请码直接加入自定义房间。"""
        if self.mode == "duel" and self.duel.match:
            raise ValueError("对局进行中，请稍后再进大厅。")
        token, member = self.duel.join(name, now, uid=uid)
        if room:
            try:
                self.duel.join_room(token, room)
            except ValueError:
                self.duel.leave(token)
                raise
        # 首次进入决斗大厅即切换到决斗循环，确保匹配/选角超时能被 step 驱动。
        if self.mode != "duel":
            self.mode = "duel"
            self.finished = False
            self.ends_at = None
        self.event("duel_join", player=name)
        self.publish(now)
        return token, member.id

    def duel_action(self, token, action, now, **kwargs):
        """大厅里的组队/匹配/选角动作。"""
        d = self.duel
        if action == "touch":
            if not d.touch(token, now):
                raise ValueError("大厅席位已失效，请重新进入。")
        elif action == "join_squad":
            d.touch(token, now)
            d.join_squad(token, kwargs.get("code", ""))
        elif action == "queue":
            d.touch(token, now)
            d.queue(token, now)
        elif action == "unqueue":
            d.touch(token, now)
            d.unqueue(token)
        elif action == "leave":
            d.leave(token)
        elif action == "create_room":
            d.create_room(token)
        elif action == "join_room":
            d.join_room(token, kwargs.get("code", ""))
        elif action == "leave_room":
            d.leave_room(token)
        elif action == "add_bot":
            d.add_bot(token)
        elif action == "remove_bot":
            d.remove_bot(token, kwargs.get("seat", ""))
        elif action == "move_seat":
            d.move_seat(token, kwargs.get("seat", ""), kwargs.get("side", 0))
        elif action == "configure":
            d.configure_room(token, kwargs.get("config"))
        elif action == "start_room":
            d.start_room(token, now)
        elif action == "pick":
            # 选角在 lock 内，但此时服务端已经开始对局循环。
            ready = d.pick(token, kwargs.get("role"))
            if ready:
                self.duel_start(now)
        else:
            raise ValueError("未知的决斗操作。")
        self.publish(now)

    def duel_tick(self, now, dt):
        """驱动大厅匹配、选角超时、回合战斗与结算。由 step 在 duel 模式下调用。"""
        d = self.duel
        d.expire(now)
        if d.phase == "lobby":
            match = d.try_match(now)
            if match:
                self.event("duel_matched", red=len(match["red"]), blue=len(match["blue"]))
            self.publish(now)
            return
        if d.phase == "picking":
            if now >= d.match["pick_deadline"]:
                self.event("duel_pick_timeout")
                d.abort()
                self.duel_clear_players()
            self.publish(now)
            return
        self.duel_battle(now, dt)

    def duel_start(self, now):
        """6 人全部选角完成：创建战斗实体、分队摆位、进入第一个回合。"""
        d = self.duel
        m = d.match
        if not m or d.phase != "picking":
            return
        cfg = m.get("config") or DUEL_ROOM_DEFAULTS
        self.duel_clear_players()
        slot = {1: 0, 2: 0}
        for side, tokens in ((1, m["red"]), (2, m["blue"])):
            for token in tokens:
                member = d.lobby.get(token)
                if not member:
                    continue
                role = m["picks"].get(token, 0)
                index = slot[side]
                slot[side] += 1
                x, y = DUEL_SPAWNS[side][index % len(DUEL_SPAWNS[side])]
                p = Player(member.id, member.name, role, self._free_slot(), now, team=side)
                base = ROLE_STATS[role]
                p.stats = {**base,
                           "hp": max(1, round(base["hp"] * cfg.get("hp", 1.0))),
                           "damage": max(1, round(base["damage"] * cfg.get("damage", 1.0))),
                           "speed": round(base["speed"] * cfg.get("speed", 1.0), 2),
                           "dash": round(base["dash"] * cfg.get("speed", 1.0), 2)}
                p.max_hp = p.stats["hp"]
                p.hp = p.max_hp
                p.spawn(now)
                p.x, p.y = x, y
                p.facing = 1 if side == 1 else -1
                p.last_direction = (p.facing, 0)
                p.shield_until = 0
                self.players[token] = p
                self.duel_players[token] = p
                m["revives"][p.id] = cfg.get("revives", DUEL_REVIVES_PER_ROUND)
        d.phase = "fighting"
        self.mode = "duel"
        self.finished = False
        self.ends_at = None
        self.effects.clear()
        self.event("duel_start")
        self.duel_begin_round(now, first=True)

    def _free_slot(self):
        used = {p.slot for p in self.players.values()}
        return next(i for i in range(MAX_PLAYERS) if i not in used)

    def duel_clear_players(self):
        for token in self.duel_players:
            self.players.pop(token, None)
        self.duel_players.clear()

    def duel_begin_round(self, now, first=False):
        """新回合：满血、站回己方出生点、保留能量、清除其余正负属性。"""
        d = self.duel
        m = d.match
        m["round"] += 1
        m["phase"] = "fighting"
        m["down"].clear()
        revives = (m.get("config") or DUEL_ROOM_DEFAULTS).get("revives", DUEL_REVIVES_PER_ROUND)
        side_index = {1: 0, 2: 0}
        for token, p in list(self.duel_players.items()):
            side = p.team
            index = side_index[side]
            side_index[side] += 1
            x, y = DUEL_SPAWNS[side][index % len(DUEL_SPAWNS[side])]
            self.duel_reset_player(p, now, x, y)
            m["revives"][p.id] = revives
            self.effect("spawn", now, p.x, p.y, p.role)
        # 每回合重新刷新场地道具，避免上一回合残留或永远不会刷新的问题。
        for rule in self.features:
            rule.reset(now)
        self.event("duel_round", round=m["round"])

    def duel_reset_player(self, p, now, x, y):
        """保留 energy，清除其它增益/减益/技能状态并复位站位。"""
        energy = p.energy
        p.spawn(now)
        p.energy = energy
        p.x, p.y = x, y
        p.facing = 1 if p.team == 1 else -1
        p.last_direction = (p.facing, 0)
        p.shield_until = 0
        p.dx = p.dy = 0
        p.attack = p.dash = p.skill = False

    def duel_respawn(self, p, now):
        """回合内复活：与 duel_reset_player 一致（保留能量、清除正负属性）。"""
        side_index = {1: 0, 2: 0}
        for other in self.duel_players.values():
            if other is p:
                continue
            side_index[other.team] += 1 if other.hp else 0
        index = side_index[p.team]
        x, y = DUEL_SPAWNS[p.team][index % len(DUEL_SPAWNS[p.team])]
        self.duel_reset_player(p, now, x, y)
        self.effect("spawn", now, p.x, p.y, p.role)
        self.event("duel_revive", player=p.name)

    def duel_team_can_fight(self, side):
        """一队还能继续战斗 = 有人活着，或有人倒地但仍有复活机会。"""
        m = self.duel.match
        for p in self.duel_players.values():
            if p.team != side:
                continue
            if p.hp > 0 or m["revives"].get(p.id, 0) > 0:
                return True
        return False

    def bot_tick(self, now, dt):
        """智能人机：按房间配置的难度生成寻敌、攻击、技能与闪避输入。"""
        d = self.duel
        m = d.match
        if not m or m.get("phase") != "fighting":
            return
        cfg = m.get("config") or DUEL_ROOM_DEFAULTS
        params = DUEL_BOT_LEVELS.get(cfg.get("bot_level", "normal"),
                                     DUEL_BOT_LEVELS["normal"])
        for token, p in self.duel_players.items():
            member = d.lobby.get(token)
            if not member or not member.bot or not p.hp:
                continue
            if now < getattr(p, "bot_next", 0.0):
                continue
            p.bot_next = now + params["reaction"]
            p.seen = now
            enemies = [q for q in self.duel_players.values()
                       if q.team != p.team and q.hp and now >= q.shield_until]
            if not enemies:
                enemies = [q for q in self.duel_players.values()
                           if q.team != p.team and q.hp]
            if not enemies:
                p.dx = p.dy = 0
                p.attack = p.dash = p.skill = False
                continue
            target = min(enemies, key=lambda q: math.hypot(q.x - p.x, q.y - p.y))
            vx, vy = target.x - p.x, target.y - p.y
            distance = math.hypot(vx, vy) or 1.0
            ux, uy = vx / distance, vy / distance
            if (p.hp < p.max_hp * .45 and now >= p.dash_ready_at
                    and random.random() < params["dodge"]):
                p.dx, p.dy = -ux, -uy
                p.dash, p.attack = True, False
            else:
                p.dash = False
                if distance > p.stats["range"] * .88:
                    drift = (1 - params["accuracy"]) * .8
                    p.dx, p.dy = ux - uy * drift, uy + ux * drift
                    p.attack = False
                else:
                    p.dx = p.dy = 0
                    p.attack = True
            p.skill = bool(p.energy >= SKILL_ENERGY_MAX
                           and random.random() < params["skill_chance"])
            if random.random() < params["accuracy"]:
                aim_x, aim_y = ux, uy
            else:
                offset = math.radians(random.randint(-45, 45))
                aim_x = ux * math.cos(offset) - uy * math.sin(offset)
                aim_y = ux * math.sin(offset) + uy * math.cos(offset)
            p.last_direction = (aim_x, aim_y)
            p.facing = 1 if aim_x >= 0 else -1

    def duel_battle(self, now, dt):
        """决斗回合战斗：复用移动/攻击/技能，但复活与胜负按回合制处理。"""
        d = self.duel
        m = d.match
        if m["phase"] == "over":
            self.publish(now)
            return
        if m["phase"] == "round_break":
            if now >= m["break_until"]:
                self.duel_begin_round(now)
            self.publish(now)
            return

        players = list(self.duel_players.values())
        cfg = m.get("config") or DUEL_ROOM_DEFAULTS
        self.bot_tick(now, dt)
        # 能量自然回复；护盾到期清理。
        for p in players:
            p.energy = min(SKILL_ENERGY_MAX,
                           p.energy + SKILL_GAIN_PER_SEC * cfg.get("energy", 1.0) * dt)
            if now >= p.barrier_until:
                p.barrier = 0
            if p.hp:
                emit(self, "tick", p, {}, now=now)
        # 移动、闪避。
        for p in players:
            if p.hp and now < p.stunned_until:
                p.dx = p.dy = 0
                p.attack = p.dash = p.skill = False
                continue
            if not p.hp:
                p.attack = p.dash = p.skill = False
                continue
            dx, dy = (p.dx, p.dy) if now - p.seen < .65 else (0, 0)
            magnitude = max(1.0, math.hypot(dx, dy))
            if dx or dy:
                p.last_direction = (dx, dy)
            if dx:
                p.facing = 1 if dx > 0 else -1
            speed = p.stats["speed"] * (p.speed_boost if now < p.boost_until else 1.0) * p.skill_speed
            if now < p.slow_until:
                speed *= p.slow_factor
            shift_x = dx * speed * dt / magnitude
            shift_y = dy * speed * dt / magnitude
            dashing, p.dash = p.dash, False
            if dashing and now >= p.dash_ready_at:
                ddx, ddy = p.last_direction
                dmag = math.hypot(ddx, ddy) or 1
                shift_x += ddx * p.stats["dash"] / dmag
                shift_y += ddy * p.stats["dash"] / dmag
                p.dash_ready_at = now + p.stats["dash_cooldown"]
                self.effect("dash", now, p.x, p.y-12, p.role, math.atan2(ddy, ddx))
                self.event("dash", player=p.name, dx=ddx, dy=ddy)
                emit(self, "dash", p, {}, now=now)
            p.x = max(70, min(WIDTH - 70, p.x + shift_x))
            p.y = max(54, min(HEIGHT - 44, p.y + shift_y))
        # 攻击与技能。
        for p in players:
            pressed, p.attack = p.attack, False
            if pressed and p.hp and now >= p.cooldown:
                strike(self, p, players, now)
        for p in players:
            pressed, p.skill = p.skill, False
            if (pressed and p.hp and now >= p.stunned_until
                    and p.energy >= SKILL_ENERGY_MAX):
                if cast(self, p, now):
                    p.energy = 0
        # 变身：能量满 + 解锁条件达成，按一次升一阶并清空能量。
        for p in players:
            want, p.ascend = p.ascend, False
            if want:
                self.ascend_step(p, now)
        # 场景道具与连击计时：决斗模式和教学战斗共用同一套机制。
        for rule in self.features:
            rule.tick(self, now)
        # 死亡处理：有复活机会则延时复活，否则保持出局。
        for p in players:
            if p.hp > 0:
                m["down"].pop(p.id, None)
                continue
            if m["revives"].get(p.id, 0) <= 0:
                continue
            if p.id not in m["down"]:
                m["down"][p.id] = now
                continue
            if now - m["down"][p.id] >= DUEL_REVIVE_DELAY:
                m["revives"][p.id] = 0
                m["down"].pop(p.id, None)
                self.duel_respawn(p, now)
        # 回合胜负：一方全员倒地且都无法复活。
        red_alive = self.duel_team_can_fight(1)
        blue_alive = self.duel_team_can_fight(2)
        if not red_alive or not blue_alive:
            winner = 2 if not red_alive else 1
            m["wins"][winner] = m["wins"].get(winner, 0) + 1
            self.event("duel_round_end", round=m["round"], winner=winner)
            if (m["wins"][winner] >= cfg.get("win_rounds", DUEL_WIN_ROUNDS)
                    or m["round"] >= cfg.get("rounds", DUEL_ROUNDS)):
                m["phase"] = "over"
                m["winner"] = winner
                d.phase = "over"
                self.finished = True
                self.event("duel_over", winner=winner)
            else:
                m["phase"] = "round_break"
                m["break_until"] = now + DUEL_ROUND_BREAK
        self.publish(now)

    def duel_rematch(self, token, now):
        """对局结束后回到大厅，重新开放匹配。"""
        d = self.duel
        if d.phase not in ("over", "lobby"):
            raise ValueError("对局尚未结束。")
        self.duel_clear_players()
        d.abort()
        self.mode = "duel"
        self.finished = False
        self.ends_at = None
        member = d.lobby.get(token)
        if member:
            member.ready = False
            member.seen = now
        self.event("duel_rematch")
        self.publish(now)

    def event(self, kind, **data):
        self.event_id += 1
        self.log.appendleft({"id": self.event_id, "kind": kind, **data})

    def effect(self, kind, now, x, y, role, angle=0, scale=1, life=.68, reach=0):
        # reach 只对攻击类光效有意义：渲染端用它把光效长度对齐到真实判定距离。
        self.effects.append((kind, now, round(x), round(y), role,
                             round(angle, 2), round(scale, 2), round(life, 2),
                             round(reach, 1)))

    def expire(self, now):
        for token, participant in list(self.players.items()):
            if participant.is_dummy or token in self.duel_players:
                continue
            if now - participant.seen >= PLAYER_TIMEOUT:
                self.leave(token, now, "超时")

    def join(self, name, role, now, team):
        if team not in TEAMS:
            raise ValueError("请选择小组。")
        self.expire(now)
        if sum(p.team == team for p in self.players.values()) >= TEAM_CAPACITY:
            raise ValueError("这一组已满。")
        if len(self.players) >= MAX_PLAYERS:
            raise ValueError("房间已有 30 人，可以打开观战页。")
        if any(p.name.casefold() == name.casefold() for p in self.players.values()):
            raise ValueError("这个昵称已经在场，请换一个。")
        used = {p.slot for p in self.players.values()}
        slot = next(i for i in range(MAX_PLAYERS) if i not in used)
        self.serial += 1
        token = secrets.token_urlsafe(18)
        p = Player(self.serial, name, role, slot, now)
        p.team = team
        p.spawn(now)
        if not self.finished:
            self.team_scores.setdefault(team, 0)
        self.players[token] = p
        if self.mode == "training":
            self.apply_training_stats()
        self.effect("spawn", now, p.x, p.y, role)
        self.event("join", player=name, player_id=p.id, role=ROLES[role][0], team=team)
        self.publish(now)
        return token, p.id

    def leave(self, token, now, reason):
        p = self.players.pop(token)
        if p.hp:
            self.effect("leave", now, p.x, p.y, p.role)
        self.event("leave", player=p.name, player_id=p.id, reason=reason)
        self.publish(now)

    def submit(self, token, seq, dx, dy, attack, now, dash=False, skill=False, ascend=False):
        p = self.players[token]
        p.seen = now
        if seq <= p.seq:
            return
        p.seq = seq
        was_moving = (p.dx, p.dy) != (dx, dy)
        p.dx, p.dy = dx, dy
        p.attack = p.attack or attack
        p.dash = p.dash or dash
        p.skill = p.skill or skill
        p.ascend = p.ascend or ascend
        if was_moving and (dx or dy) and self.mode != "join" and not self.finished:
            self.event("move", player=p.name, dx=dx, dy=dy, seq=seq)

    def set_mode(self, mode, now):
        leaving_training = self.mode == "training"
        self.clear_dummy()
        if leaving_training:
            self.restore_stats()
        self.mode = mode
        self.finished = False
        self.results = []
        self.ends_at = now + MATCH_SECONDS if mode == "match" else None
        self.effects.clear()
        if mode in {"combat", "match"}:
            self.team_scores = {p.team: 0 for p in self.players.values()}
        for rule in self.features:
            rule.reset(now)
        for p in self.players.values():
            p.dx, p.dy, p.attack, p.dash, p.skill = 0, 0, False, False, False
            if mode in {"combat", "match", "training"}:
                p.score = 0
                p.spawn(now)
                self.effect("spawn", now, p.x, p.y, p.role)
        if mode == "training":
            self.train_stats.clear()
            self.apply_training_stats()
            self.setup_dummy(now)
        self.event("mode", label=MODE_LABELS[mode])
        self.publish(now)

    def step(self, now, dt):
        self.expire(now)
        self.effects = [e for e in self.effects if now - e[1] < e[7]]
        if self.mode == "duel":
            self.duel_tick(now, dt)
            return
        if self.ends_at is not None and not self.finished and now >= self.ends_at:
            self.finished = True
            self.results = sorted(
                [[p.name, p.role, p.score] for p in self.players.values()], key=lambda e: -e[2])
            self.event("round_end")
        if self.mode == "join" or self.finished:
            for p in self.players.values():
                p.attack = p.dash = p.skill = False
            self.publish(now)
            return
        players = list(self.players.values())
        combat = self.mode in {"combat", "match", "training"}
        training = self.mode == "training"
        if training:
            self.training_tick(now, dt)
        for p in players:
            if p.is_dummy:
                continue
            if training and self.training["infinite_energy"]:
                p.energy = SKILL_ENERGY_MAX
            else:
                p.energy = min(SKILL_ENERGY_MAX, p.energy + SKILL_GAIN_PER_SEC * dt)
            if now >= p.barrier_until:
                p.barrier = 0
            if p.hp:
                emit(self, "tick", p, {}, now=now)
        for p in players:
            if p.is_dummy:
                continue
            if not p.hp:
                if now < p.revive_at:
                    p.attack = p.dash = False
                    continue
                p.spawn(now)
                if training:
                    p.hp = min(p.hp, p.max_hp)
                emit(self, "respawn", p, {}, now=now)
                self.effect("spawn", now, p.x, p.y, p.role)
            if now < p.stunned_until:
                p.dx = p.dy = 0
                p.attack = p.dash = p.skill = False
                continue
            dx, dy = (p.dx, p.dy) if now - p.seen < .65 else (0, 0)
            magnitude = max(1.0, math.hypot(dx, dy))
            if dx or dy:
                p.last_direction = (dx, dy)
            if dx:
                p.facing = 1 if dx > 0 else -1
            speed = p.stats["speed"] * (p.speed_boost if now < p.boost_until else 1.0) * p.skill_speed
            if now < p.slow_until:
                speed *= p.slow_factor
            shift_x = dx * speed * dt / magnitude
            shift_y = dy * speed * dt / magnitude
            dashing, p.dash = p.dash, False
            if combat and dashing and now >= p.dash_ready_at:
                dash_x, dash_y = p.last_direction
                dash_magnitude = math.hypot(dash_x, dash_y)
                shift_x += dash_x * p.stats["dash"] / dash_magnitude
                shift_y += dash_y * p.stats["dash"] / dash_magnitude
                p.dash_ready_at = now + p.stats["dash_cooldown"]
                self.effect("dash", now, p.x, p.y-12, p.role, math.atan2(dash_y, dash_x))
                self.event("dash", player=p.name, dx=dash_x, dy=dash_y)
                emit(self, "dash", p, {}, now=now)
            p.x = max(70, min(WIDTH - 70, p.x + shift_x))
            p.y = max(54, min(HEIGHT - 44, p.y + shift_y))
        for p in players:
            if p.is_dummy:
                continue
            pressed, p.attack = p.attack, False
            # no_cooldown 只应该是"允许无视冷却出招"，而不是"出招后把冷却清零"。
            # 旧写法在 strike 之后执行 p.cooldown = now，等于每一击都把刚设好的冷却抹掉，
            # 连按就能每帧打一次——这才是"冷却好像没生效"的真正原因。
            endless = training and self.training["no_cooldown"]
            if pressed and p.hp and combat and (endless or now >= p.cooldown):
                strike(self, p, players, now)
                if endless:
                    p.cooldown = now
        for p in players:
            if p.is_dummy:
                continue
            pressed, p.skill = p.skill, False
            if (pressed and p.hp and combat and not self.finished
                    and now >= p.stunned_until and p.energy >= SKILL_ENERGY_MAX):
                if cast(self, p, now):
                    p.energy = 0
        # 变身：能量满 + 解锁条件达成，按一次升一阶（教学/对战/训练场）。
        for p in players:
            if p.is_dummy:
                continue
            want, p.ascend = p.ascend, False
            if want and combat and not self.finished:
                self.ascend_step(p, now)
        if combat:
            for rule in self.features:
                rule.tick(self, now)
        self.publish(now)

    def ascend_step(self, p, now):
        """孙悟空升一阶：能量满只是前提，还要解锁条件达成。

        条件没达成不消耗能量，只记一条提示，让玩家知道差在哪；
        训练场没有队友、也难稳稳挨到残血，条件无从达成，直接放行方便试形态。
        """
        if p.role != FORM_ROLE or not p.hp or p.form >= len(FORM_NAMES) - 1:
            return False
        if p.energy < SKILL_ENERGY_MAX:
            return False
        # 条件现算一次：按下 R 的这一帧，条件可能刚达成、规则还没 tick 到。
        if not (p.form_ready or condition_ready(self, p) or self.mode == "training"):
            self.event("ascend_blocked", player=p.name, form=p.form + 1,
                       hint=FORM_UNLOCK_LABELS.get(FORM_UNLOCK[p.form], ""))
            return False
        p.form += 1
        p.energy = 0
        p.form_ready = False
        p.form_damaged = False
        self.effect("burst", now, p.x, p.y - 20, p.role, 0, 1.0, .55)
        self.event("ascend", player=p.name, form=p.form, form_name=FORM_NAMES[p.form])
        return True

    def publish(self, now):
        self.revision += 1
        # 状态表只发渲染当前画面需要的字段。
        roster = [[p.id, p.name, p.role, round(p.x), round(p.y), p.hp, p.score,
                   p.facing, int(now < p.shield_until), p.team, p.bonus_damage,
                   p.max_hp, p.combo, round(p.energy), int(now < p.stunned_until),
                   int(now < p.skill_active_until), int(now < p.boost_until),
                   p.last_direction[0], p.last_direction[1],
                   round(max(0, p.skill_active_until - now), 1),
                   p.barrier, round(max(0, p.barrier_until - now), 1),
                   round(max(0, p.slow_until - now), 1),
                   # 攻击冷却就绪度 0..1：1 表示可以立刻出手。前端据此画冷却细条，
                   # 否则连按的人根本看不出自己在等冷却。
                   round(max(0, min(1, 1 - (p.cooldown - now) / max(.01, p.stats["cooldown"]))), 2),
                   p.form
                   ] for p in self.players.values()]
        effects = [[kind, round(now-stamp,3), x, y, role, angle, scale, life, reach]
                   for kind, stamp, x, y, role, angle, scale, life, reach in self.effects]
        training_stats = []
        for player_id, entry in sorted(self.train_stats.items()):
            targets = entry.get("totals", {})
            dps = round(sum(d for t, d in
                            [s for stat in targets.values() for s in stat["samples"]]
                            if now - t <= 3) / 3, 1)
            training_stats.append([player_id, entry.get("total", 0),
                                   sum(s["hits"] for s in targets.values()), dps])
        duel_view = None
        if self.mode == "duel":
            m = self.duel.match
            duel_view = {
                "phase": self.duel.phase,
                "round": m.get("round", 0),
                "rounds": m.get("config", {}).get("rounds", DUEL_ROUNDS),
                "win_rounds": m.get("config", {}).get("win_rounds", DUEL_WIN_ROUNDS),
                "wins": m.get("wins", {1: 0, 2: 0}),
                "custom": m.get("custom"),
                "winner": m.get("winner"),
                "battle_phase": m.get("phase", ""),
                "pick_deadline": round(max(0, m.get("pick_deadline", 0) - now), 1),
                "revives": {str(pid): left for pid, left in m.get("revives", {}).items()},
                "pick_count": len(m.get("picks", {})),
            }
        team_rows = ([[team, DUEL_TEAM_NAMES[team], score] for team, score in self.duel.match.get("wins", {}).items()]
                     if self.mode == "duel" and self.duel.match else
                     [[team, TEAMS[team], score] for team, score in self.team_scores.items()])
        self._payload = json_bytes({
            "rev": self.revision, "mode": self.mode, "players": roster, "fx": effects,
            "training": {"config": dict(self.training), "stats": training_stats} if self.mode == "training" else None,
            "duel": duel_view,
            "finished": self.finished,
            "results": self.results,
            "teams": sorted(team_rows, key=lambda x:(-x[2],x[0])),
            "features": {rule.key: rule.snapshot(now) for rule in self.features},
            "zones": [[round(p.zone_x), round(p.zone_y),
                       round(max(0, p.zone_until - now), 2), p.role]
                      for p in self.players.values() if now < p.zone_until],
            "seconds": None if self.ends_at is None else max(0, math.ceil(self.ends_at-now)),
        })


