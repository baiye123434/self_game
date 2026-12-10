"""多对局调度：大厅单独一个 Arena，每场决斗使用独立 Arena。

token -> Arena 的映射是路由核心：选角阶段绑定对局实例后，输入、快照、
结算都只落在自己的战场里，因此多个房间可以同时开战。
"""
import copy, secrets, threading, time

from room import Arena
from rules.features import make_features
from accounts import AccountStore
from config import DUEL_LOBBY_TIMEOUT, ROLES, DUEL_TEAM_NAMES


class MultiArena:
    def __init__(self, features=None, accounts=None):
        self.features = tuple(features) if features is not None else tuple(make_features())
        self.lock = threading.RLock()
        self.lobby = Arena(self.features)
        self.matches = {}          # match_id -> Arena
        self.finished_at = {}      # match_id -> 结束时间
        self.recorded = set()      # 已写入对战记录的 match_id
        self.token_arena = {}      # token -> Arena
        self.room_arena = {}       # 房间码 -> Arena
        self.accounts = accounts or AccountStore()
        self.serial = 0

    # ---------- 路由 ----------
    def arena_for(self, token):
        return self.token_arena.get(token, self.lobby)

    def state(self, token=None, match_id=None):
        if match_id and match_id in self.matches:
            return self.matches[match_id]._payload
        if token:
            return self.arena_for(token)._payload
        return self.lobby._payload

    def submit(self, token, seq, dx, dy, attack, now, dash=False, skill=False, ascend=False):
        self.arena_for(token).submit(token, seq, dx, dy, attack, now,
                                     dash=dash, skill=skill, ascend=ascend)

    def leave(self, token, now, reason):
        arena = self.arena_for(token)
        if arena is not self.lobby:
            self._finish_token(token, now)
            return
        arena.leave(token, now, reason)
        self.token_arena.pop(token, None)

    # ---------- 决斗大厅与房间 ----------
    def duel_join(self, name, now, room="", uid=""):
        token, pid = self.lobby.duel_join(name, now, room, uid)
        self.token_arena[token] = self.lobby
        return token, pid

    def online_uids(self, now=None):
        """在线 = 有活跃大厅席位且心跳未超时；战斗中通过 token 映射回大厅成员。"""
        now = time.monotonic() if now is None else now
        result = set()
        for token, member in self.lobby.duel.lobby.items():
            if not member.uid or member.bot:
                continue
            if now - member.seen > DUEL_LOBBY_TIMEOUT:
                continue
            result.add(member.uid)
        for token, arena in self.token_arena.items():
            if arena is self.lobby:
                continue
            member = self.lobby.duel.lobby.get(token)
            if member and member.uid and now - member.seen <= DUEL_LOBBY_TIMEOUT:
                result.add(member.uid)
        return result

    def duel_view(self, token, now):
        self.lobby.duel.touch(token, now)
        arena = self.arena_for(token)
        if arena is self.lobby:
            view = self.lobby.duel.result_view(token, now)
        else:
            view = arena.duel.result_view(token, now)
            # 房间视图仍由大厅维护，回大厅后才能继续管理席位。
            room = self.lobby.duel.room_view(token)
            view["room"] = room
        return {"valid": True, **view}

    def valid_token(self, token):
        return (token in self.lobby.players or token in self.lobby.duel.lobby
                or token in self.token_arena)

    def duel_action(self, token, action, now, **kwargs):
        arena = self.arena_for(token)
        if action == "start_room":
            match = self.lobby.duel.start_room(token, now)
            self._promote(match)
            return self.duel_view(token, now)
        if action == "pick":
            ready = arena.duel.pick(token, kwargs.get("role"))
            if ready:
                arena.duel_start(now)
            return self.duel_view(token, now)
        if action == "leave" and arena is not self.lobby:
            self._finish_token(token, now)
            return self.duel_view(token, now)
        return arena.duel_action(token, action, now, **kwargs)

    def duel_rematch(self, token, now):
        arena = self.arena_for(token)
        if arena is self.lobby:
            self.lobby.duel_rematch(token, now)
        else:
            match_id = self._match_id(arena)
            if match_id:
                # 子战场的 abort() 会清空 duel.match；先记住自定义房间码，
                # 否则 finish_match 找不到房间，大厅会一直显示“对局进行中”。
                custom = (arena.duel.match or {}).get("custom")
                arena.duel_rematch(token, now)
                self.finish_match(match_id, custom=custom)
        self.token_arena[token] = self.lobby
        self.lobby.duel.touch(token, now)
        return self.duel_view(token, now)

    # ---------- 对局生命周期 ----------
    def _promote(self, match):
        """把大厅里刚形成的对局提升为独立战场，并释放大厅匹配状态。"""
        if not match:
            return None
        self.serial += 1
        match_id = "m" + format(self.serial, "06d") + secrets.token_urlsafe(4)
        child = Arena(self.features)
        tokens = list(match.get("red", [])) + list(match.get("blue", []))
        child.duel.lobby = {t: copy.copy(self.lobby.duel.lobby[t]) for t in tokens
                            if t in self.lobby.duel.lobby}
        child.duel.match = match
        child.duel.phase = match.get("phase", "picking")
        child.duel.serial = self.lobby.duel.serial
        child.mode = "duel"
        child.finished = False
        child.ends_at = None
        child.publish(time.monotonic())
        self.matches[match_id] = child
        for token in tokens:
            self.token_arena[token] = child
        code = match.get("custom")
        if code:
            self.room_arena[code] = child
        # 大厅继续接收剩余玩家匹配，不占用全局 match。
        self.lobby.duel.match = dict()
        self.lobby.duel.phase = "lobby"
        return match_id

    def _match_id(self, arena):
        return next((mid for mid, item in self.matches.items() if item is arena), None)

    def _tokens_of(self, arena):
        return [token for token, item in self.token_arena.items() if item is arena]

    def _finish_token(self, token, now):
        match_id = self._match_id(self.arena_for(token))
        if match_id:
            self.finish_match(match_id)
        else:
            self.token_arena[token] = self.lobby
        self.lobby.duel.touch(token, now)

    def finish_match(self, match_id, custom=None):
        child = self.matches.pop(match_id, None)
        if not child:
            return
        match = child.duel.match or {}
        code = custom or match.get("custom")
        if code and code in self.lobby.duel.rooms:
            self.lobby.duel.rooms[code]["started"] = False
            self.room_arena.pop(code, None)
        for token in self._tokens_of(child):
            self.token_arena[token] = self.lobby
            member = self.lobby.duel.lobby.get(token)
            if member:
                member.ready = False
                member.seen = time.monotonic()
        self.finished_at.pop(match_id, None)

    # ---------- 对战记录 ----------
    def record_results(self, match_id, arena):
        """对局结束时为每位已登录选手写入一条战绩。"""
        if match_id in self.recorded:
            return
        self.recorded.add(match_id)
        m = arena.duel.match or {}
        winner = m.get("winner")
        if not winner:
            return
        red, blue = m.get("red", []), m.get("blue", [])
        wins = m.get("wins", {})
        cfg = m.get("config", {})
        picks = m.get("picks", {})
        for token in red + blue:
            member = arena.duel.lobby.get(token) or self.lobby.duel.lobby.get(token)
            if not member or not member.uid or member.bot:
                continue
            side = 1 if token in red else 2
            role_idx = picks.get(token)
            role = ROLES[role_idx][0] if isinstance(role_idx, int) and 0 <= role_idx < len(ROLES) else "—"
            self.accounts.record_match(
                member.uid, "win" if side == winner else "lose",
                DUEL_TEAM_NAMES.get(side, str(side)), role,
                [wins.get(1, 0), wins.get(2, 0)],
                cfg.get("rounds", 0), "duel", bool(m.get("custom")))

    # ---------- 模拟与列表 ----------
    def step(self, now, dt):
        self.lobby.step(now, dt)
        # 快速匹配由大厅 tick 直接生成 match，在这里统一提升为独立战场。
        if self.lobby.duel.match:
            self._promote(self.lobby.duel.match)
        for match_id, arena in list(self.matches.items()):
            arena.step(now, dt)
            if arena.duel.phase == "over":
                self.record_results(match_id, arena)
                end = self.finished_at.setdefault(match_id, now)
                if now - end >= 3.5:
                    self.finish_match(match_id)
            elif arena.duel.phase == "lobby" and not arena.duel.match:
                # 选角超时后该战场已无对局，立即回收。
                self.finish_match(match_id)

    def matches_view(self):
        result = []
        for match_id, arena in self.matches.items():
            m = arena.duel.match or {}
            result.append({
                "id": match_id,
                "phase": arena.duel.phase,
                "battle_phase": m.get("phase", ""),
                "round": m.get("round", 0),
                "rounds": m.get("config", {}).get("rounds", 0),
                "wins": dict(m.get("wins", {})),
                "custom": m.get("custom"),
                "players": [p.name for p in arena.duel_players.values()],
            })
        return result

    def events(self):
        rows = list(self.lobby.log)
        for arena in self.matches.values():
            rows.extend(arena.log)
        return sorted(rows, key=lambda e: e.get("id", 0), reverse=True)[:120]

    # ---------- 教师台兼容接口 ----------
    def set_mode(self, mode, now):
        self.lobby.set_mode(mode, now)

    def clear_events(self):
        self.lobby.log.clear()
        for arena in self.matches.values():
            arena.log.clear()

    def configure_training(self, body, now):
        self.lobby.configure_training(body, now)
