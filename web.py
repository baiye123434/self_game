"""HTTP 路由、教师鉴权与多对局访问规则。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json, secrets, socket, time, unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from config import (ROLES, ROLE_STATS, MAX_PLAYERS, MATCH_SECONDS, MODE_LABELS,
                    TEAMS, TEAM_CAPACITY, TRAINING_DEFAULTS, DUEL_TEAM_SIZE, DUEL_TOTAL,
                    DUEL_ROUNDS, DUEL_WIN_ROUNDS, DUEL_REVIVES_PER_ROUND, DUEL_PICK_SECONDS,
                    DUEL_ROOM_DEFAULTS, DUEL_BOT_LEVELS, DUEL_ROOM_CODE_LEN,
                    TEACHER_USER, TEACHER_PASSWORD, apply_role_stats, DEFAULT_ROLE_STATS,
                    SKILL_ENERGY_MAX, SKILL_GAIN_HIT, SKILL_GAIN_TAKEN, SKILL_GAIN_PER_SEC,
                    ITEM_ENERGY)
from room import json_bytes
from accounts import normalize
from skills import info as skill_info
ROOT = Path(__file__).resolve().parent

DUEL_INFO = {
    "teamSize": DUEL_TEAM_SIZE, "total": DUEL_TOTAL, "rounds": DUEL_ROUNDS,
    "winRounds": DUEL_WIN_ROUNDS, "revives": DUEL_REVIVES_PER_ROUND,
    "pickSeconds": DUEL_PICK_SECONDS,
    "roomDefaults": DUEL_ROOM_DEFAULTS,
    "botLevels": {key: value["label"] for key, value in DUEL_BOT_LEVELS.items()},
}


class ArenaServer(ThreadingHTTPServer):
    request_queue_size = 128

    def server_bind(self):
        # Windows 的地址复用可能让两个进程同时监听一个端口。
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def detect_ipv4():
    try:
        candidates = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except socket.gaierror:
        return []
    return sorted({item[4][0] for item in candidates
                   if not item[4][0].startswith(("127.", "169.254."))})


def handler_class(hub, addresses):
    files = {
        # 学生拿到的是 http://ip:port/ 这个地址，所以根路径给大厅（账号登录 + 3v3 匹配）。
        # 课堂练习页挪到 /play，从大厅顶部「课堂练习」进入。
        "/": ("home.html", "text/html; charset=utf-8"),
        "/home": ("home.html", "text/html; charset=utf-8"),
        "/play": ("game.html", "text/html; charset=utf-8"),
        "/teacher": ("game.html", "text/html; charset=utf-8"),
        "/screen": ("screen.html", "text/html; charset=utf-8"),
        "/login": ("login.html", "text/html; charset=utf-8"),
        "/home.js": ("home.js", "text/javascript; charset=utf-8"),
        "/home.css": ("home.css", "text/css; charset=utf-8"),
        "/screen.js": ("screen.js", "text/javascript; charset=utf-8"),
        "/login.js": ("login.js", "text/javascript; charset=utf-8"),
        "/feature_views.js": ("feature_views.js", "text/javascript; charset=utf-8"),
        "/attack_frames.js": ("attack_frames.js", "text/javascript; charset=utf-8"),
        "/anim_review": ("anim_review.html", "text/html; charset=utf-8"),
        "/anim_preview": ("anim_preview.html", "text/html; charset=utf-8"),
        "/fx_grid": ("fx_grid.html", "text/html; charset=utf-8"),
        "/spin_lab": ("spin_lab.html", "text/html; charset=utf-8"),
        "/spin3_lab": ("spin3_lab.html", "text/html; charset=utf-8"),
        "/pace_lab": ("pace_lab.html", "text/html; charset=utf-8"),
        "/atk_lab": ("atk_lab.html", "text/html; charset=utf-8"),
        "/atk_cand": ("atk_candidates.html", "text/html; charset=utf-8"),
        "/atk_cand.js": ("atk_cand.js", "text/javascript; charset=utf-8"),
        "/net.js": ("net.js", "text/javascript; charset=utf-8"),
        "/render.js": ("render.js", "text/javascript; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
        "/game.js": ("game.js", "text/javascript; charset=utf-8"),
        "/assets/arena.jpg": ("assets/arena.jpg", "image/jpeg"),
        **{f"/assets/fighter-{i}.png": (f"assets/fighter-{i}.png", "image/png") for i in range(7)},
        **{f"/assets/fighter-6-form{n}.png": (f"assets/fighter-6-form{n}.png", "image/png")
           for n in range(1, 7)},
        **{f"/assets/anim/{role}/{act}/{i:02d}.png": (f"assets/anim/{role}/{act}/{i:02d}.png", "image/png")
           for role in ("liang", "adi", "jaden", "luna", "huomian", "nalin", "goku",
                        "goku-f1", "goku-f2", "goku-f3", "goku-f4", "goku-f5", "goku-f6")
           for act, n in (("attack", 12), ("move", 8)) for i in range(n)},
        **{f"/assets/anim/{role}/{sheet}.png": (f"assets/anim/{role}/{sheet}.png", "image/png")
           for role in ("liang", "adi", "jaden", "luna", "huomian", "nalin", "goku",
                        "goku-f1", "goku-f2", "goku-f3", "goku-f4", "goku-f5", "goku-f6")
           for sheet in ("attack_sheet", "move_sheet")},
    }
    static = {url: ((ROOT / relative).read_bytes(), mime)
              for url, (relative, mime) in files.items()
              if (ROOT / relative).exists()}
    local_names = {"127.0.0.1", "localhost", *detect_ipv4(), *addresses}
    teachers_only = {"/api/log", "/api/mode", "/api/room", "/api/clear",
                     "/api/training", "/api/logout", "/api/admin/accounts",
                     "/api/admin/account/history", "/api/admin/account",
                     "/api/admin/roles"}
    sessions = set()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            self.request.settimeout(9)
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            super().setup()

        def log_message(self, *_):
            pass

        def available(self, path):
            host = self.headers.get("Host", "").lower()
            port = self.server.server_port
            accepted = {f"{name}:{port}" for name in local_names}
            if port == 80:
                accepted |= local_names
            if host not in accepted:
                self.reply(400, {"error": "请使用电脑打印的房间地址。"})
                return False
            return True

        def teacher_ok(self):
            cookie = self.headers.get("Cookie", "")
            for part in cookie.split(";"):
                key, _, value = part.strip().partition("=")
                if key == "teacher_session" and value in sessions:
                    return True
            return False

        def require_teacher(self, path):
            if path in teachers_only and not self.teacher_ok():
                self.reply(403, {"error": "请先登录教师后台。"})
                return False
            return True

        def reply(self, status, data, media="application/json; charset=utf-8", cookie=None):
            payload = data if isinstance(data, bytes) else json_bytes(data)
            try:
                self.send_response(status)
                self.send_header("Content-Type", media)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(payload)
            except (ConnectionError, TimeoutError):
                self.close_connection = True

        def do_GET(self):
            parts = urlsplit(self.path)
            path = parts.path
            query = parse_qs(parts.query)
            if not self.available(path):
                return
            if path == "/teacher" and not self.teacher_ok():
                self.reply(200, *static["/login"])
                return
            if not self.require_teacher(path):
                return
            if path in static:
                self.reply(200, *static[path])
            elif path == "/api/state":
                token = (query.get("token") or [""])[0]
                match_id = (query.get("match") or [""])[0]
                with hub.lock:
                    self.reply(200, hub.state(token or None, match_id or None))
            elif path == "/api/log":
                with hub.lock:
                    self.reply(200, {"events": hub.events()})
            elif path == "/api/matches":
                with hub.lock:
                    self.reply(200, {"matches": hub.matches_view()})
            elif path == "/api/info":
                self.reply(200, {"roles": ROLES, "stats": ROLE_STATS, "skills": skill_info(),
                                 "limit": MAX_PLAYERS, "round": MATCH_SECONDS, "teams": TEAMS,
                                 "teamCapacity": TEAM_CAPACITY, "trainingDefaults": TRAINING_DEFAULTS,
                                 "duel": DUEL_INFO,
                                 # 能量经济与道具充能：核对页要按同一份数字画图，
                                 # 不然页面写一套、服务端跑另一套。
                                 "energy": {"max": SKILL_ENERGY_MAX, "hit": SKILL_GAIN_HIT,
                                            "taken": SKILL_GAIN_TAKEN,
                                            "perSec": SKILL_GAIN_PER_SEC,
                                            "items": ITEM_ENERGY}})
            elif path == "/api/admin/accounts":
                with hub.lock:
                    online = sorted(hub.online_uids())
                    accounts = hub.accounts.list_accounts(online)
                self.reply(200, {"accounts": accounts, "online": online})
            elif path == "/api/admin/account/history":
                uid = (query.get("uid") or [""])[0]
                self.reply(200, {"history": hub.accounts.history_view(uid)})
            elif path == "/api/admin/roles":
                self.reply(200, {"stats": [dict(row) for row in ROLE_STATS]})
            elif path == "/api/room":
                self.reply(200, {"urls": [f"http://{ip}:{self.server.server_port}/" for ip in addresses]})
            elif path == "/api/duel":
                token = (query.get("token") or [""])[0]
                with hub.lock:
                    if not token or not hub.valid_token(token):
                        self.reply(200, {"valid": False})
                    else:
                        self.reply(200, hub.duel_view(token, time.monotonic()))
            elif path == "/api/account":
                atoken = (query.get("atoken") or [""])[0]
                uid = hub.accounts.uid_for(atoken)
                if not uid:
                    self.reply(200, {"authed": False})
                    return
                with hub.lock:
                    online = sorted(hub.online_uids())
                self.reply(200, {
                    "authed": True,
                    "account": hub.accounts.account_view(uid),
                    "friends": hub.accounts.friends_view(uid, online),
                    "invites": hub.accounts.invites_view(uid),
                    "requests": hub.accounts.friend_requests_view(uid),
                    "sent_requests": hub.accounts.sent_requests_view(uid),
                    "online": online,
                })
            else:
                self.reply(404, {"error": "服务器已响应，路径不存在。"})

        def read_request(self):
            n = int(self.headers.get("Content-Length", 0))
            if not 1 <= n <= 4096 or self.headers.get_content_type() != "application/json":
                self.close_connection = True
                raise ValueError("请发送大小不超过 4096 字节的 JSON。")
            decoded = json.loads(self.rfile.read(n))
            if not isinstance(decoded, dict):
                raise ValueError("请求必须是 JSON 对象。")
            return decoded

        def do_POST(self):
            path = self.path
            if not self.available(path):
                self.close_connection = True
                return
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", "").lower():
                self.close_connection = True
                self.reply(403, {"error": "请从擂台页面打开。"})
                return
            if not self.require_teacher(path):
                self.close_connection = True
                return
            known = {"/api/login", "/api/logout", "/api/join", "/api/input", "/api/leave",
                     "/api/mode", "/api/clear", "/api/training", "/api/duel_join",
                     "/api/duel_action", "/api/duel_rematch",
                     "/api/account/register", "/api/account/login", "/api/account/logout",
                     "/api/account/friend", "/api/account/friend/search",
                     "/api/account/friend/request", "/api/account/friend/accept",
                     "/api/account/friend/decline", "/api/account/friend/cancel",
                     "/api/account/invite", "/api/account/invite/dismiss",
                     "/api/admin/account", "/api/admin/roles"}
            if path not in known:
                self.close_connection = True
                self.reply(404, {"error": "找不到这个接口。"})
                return
            try:
                body = self.read_request()
                now = time.monotonic()
                if path == "/api/login":
                    user = body.get("username")
                    password = body.get("password")
                    if user != TEACHER_USER or password != TEACHER_PASSWORD:
                        self.reply(401, {"error": "账号或密码错误。"})
                        return
                    session = secrets.token_urlsafe(24)
                    sessions.add(session)
                    self.reply(200, {"ok": True},
                               cookie=f"teacher_session={session}; Path=/; HttpOnly; SameSite=Lax")
                    return
                if path == "/api/logout":
                    sessions.clear()
                    self.reply(200, {"ok": True},
                               cookie="teacher_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")
                    return
                # ---------- 教师后台：账号管理 ----------
                if path == "/api/admin/account":
                    action = body.get("action")
                    uid = body.get("uid")
                    if not isinstance(uid, str):
                        raise ValueError("账号 UID 无效。")
                    if action == "reset":
                        hub.accounts.reset_password(uid, body.get("password"))
                        self.reply(200, {"ok": True, "uid": uid})
                    elif action == "delete":
                        with hub.lock:
                            seats = [token for token, member in hub.lobby.duel.lobby.items()
                                     if getattr(member, "uid", "") == uid]
                            result = hub.accounts.delete_account(uid)
                            for token in seats:
                                hub.lobby.duel.leave(token)
                                hub.token_arena.pop(token, None)
                        self.reply(200, {"ok": True, "deleted": result})
                    else:
                        raise ValueError("账号操作无效。")
                    return
                # ---------- 教师后台：角色数据 ----------
                if path == "/api/admin/roles":
                    rows = list(DEFAULT_ROLE_STATS) if body.get("reset") else body.get("stats")
                    try:
                        stats = apply_role_stats(rows)
                    except OSError as exc:
                        raise ValueError("角色数据写入失败：" + str(exc))
                    self.reply(200, {"stats": stats})
                    return
                # ---------- 玩家账号 ----------
                if path == "/api/account/register":
                    name = body.get("name")
                    uid, atoken = hub.accounts.register(name, body.get("password"))
                    with hub.lock:
                        online = sorted(hub.online_uids())
                    self.reply(200, {"uid": uid, "atoken": atoken,
                                     "account": hub.accounts.account_view(uid),
                                     "friends": [], "invites": [],
                                     "requests": [], "sent_requests": [],
                                     "online": online})
                    return
                if path == "/api/account/login":
                    uid, atoken = hub.accounts.login(body.get("name"), body.get("password"))
                    with hub.lock:
                        online = sorted(hub.online_uids())
                    self.reply(200, {"uid": uid, "atoken": atoken,
                                     "account": hub.accounts.account_view(uid),
                                     "friends": hub.accounts.friends_view(uid, online),
                                     "invites": hub.accounts.invites_view(uid),
                                     "requests": hub.accounts.friend_requests_view(uid),
                                     "sent_requests": hub.accounts.sent_requests_view(uid),
                                     "online": online})
                    return
                if path == "/api/account/logout":
                    hub.accounts.logout(body.get("atoken"))
                    self.reply(200, {"ok": True})
                    return
                atoken = body.get("atoken")
                uid = hub.accounts.uid_for(atoken)
                account_paths = {"/api/account/friend", "/api/account/friend/search",
                                 "/api/account/friend/request", "/api/account/friend/accept",
                                 "/api/account/friend/decline", "/api/account/friend/cancel",
                                 "/api/account/invite", "/api/account/invite/dismiss"}
                if path in account_paths and not uid:
                    self.reply(401, {"error": "账号登录已失效，请重新登录。"})
                    return
                if path == "/api/account/friend/search":
                    candidate = hub.accounts.lookup_friend(uid, body.get("target"))
                    with hub.lock:
                        candidate["online"] = candidate["uid"] in hub.online_uids()
                    self.reply(200, {"ok": True, "candidate": candidate})
                    return
                if path == "/api/account/friend":
                    action = body.get("action")
                    if action == "add":
                        req = hub.accounts.request_friend(uid, body.get("target"))
                    elif action == "remove":
                        req = hub.accounts.remove_friend(uid, body.get("target"))
                    else:
                        raise ValueError("好友操作无效。")
                    with hub.lock:
                        online = sorted(hub.online_uids())
                    self.reply(200, {"request": req,
                                     "friends": hub.accounts.friends_view(uid, online)})
                    return
                if path == "/api/account/friend/request":
                    req = hub.accounts.request_friend(uid, body.get("target"))
                    self.reply(200, {"ok": True, "request": req})
                    return
                if path == "/api/account/friend/accept":
                    req = hub.accounts.accept_friend_request(uid, body.get("id"))
                    self.reply(200, {"ok": True, "friend": req["friend"]})
                    return
                if path == "/api/account/friend/decline":
                    hub.accounts.decline_friend_request(uid, body.get("id"))
                    self.reply(200, {"ok": True})
                    return
                if path == "/api/account/friend/cancel":
                    hub.accounts.cancel_friend_request(uid, body.get("id"))
                    self.reply(200, {"ok": True})
                    return
                if path == "/api/account/invite":
                    target = body.get("target")
                    target_uid = hub.accounts.resolve(target)
                    with hub.lock:
                        online = hub.online_uids()
                        if not target_uid or target_uid not in online:
                            raise ValueError("好友当前不在线，无法邀请。")
                        # 用邀请人的 uid 反查其当前大厅席位，取队伍或房间码。
                        source = next((m for m in hub.lobby.duel.lobby.values()
                                       if m.uid == uid and not m.bot), None)
                        if not source:
                            raise ValueError("请先打开决斗大厅加入队伍或创建房间，再邀请好友。")
                        code = body.get("code") or (source.room or source.squad)
                        kind = "room" if source.room else "squad"
                        if not code:
                            raise ValueError("你还没有队伍或房间，请先创建。")
                    hub.accounts.invite(uid, target_uid, code.upper(), kind,
                                        body.get("message", ""))
                    self.reply(200, {"ok": True, "message": "已邀请 " + hub.accounts.users[target_uid]["name"]})
                    return
                if path == "/api/account/invite/dismiss":
                    hub.accounts.dismiss_invite(uid, body.get("id"))
                    self.reply(200, {"ok": True})
                    return
                if path == "/api/duel_join":
                    uid = hub.accounts.uid_for(body.get("atoken"))
                    if not uid:
                        raise PermissionError("请先登录账号，再进入决斗大厅。")
                    room = body.get("room", "")
                    if room:
                        room = unicodedata.normalize("NFKC", str(room).strip()).upper()
                        if len(room) != DUEL_ROOM_CODE_LEN or not room.isalnum():
                            raise ValueError("房间邀请码为 6 位字母或数字。")
                    # 大厅名称始终取登录账号名，忽略请求体里的 name，避免冒用其它昵称。
                    with hub.lock:
                        user = hub.accounts.users.get(uid)
                        if not user:
                            raise PermissionError("请先登录账号，再进入决斗大厅。")
                        name = user["name"]
                        token, pid = hub.duel_join(name, now, room, uid)
                    self.reply(200, {"token": token, "id": pid, "name": name})
                    return
                if path == "/api/duel_action":
                    token = body.get("token")
                    action = body.get("action")
                    if not isinstance(token, str) or not isinstance(action, str):
                        raise ValueError("请求参数无效。")
                    with hub.lock:
                        if not hub.valid_token(token):
                            status, payload = 401, {"error": "大厅席位已失效，请重新进入。"}
                        elif action in {"join_squad", "join_room"}:
                            code = body.get("code")
                            if not isinstance(code, str) or not code.isalnum():
                                raise ValueError("邀请码格式无效。")
                            hub.duel_action(token, action, now, code=code.upper())
                            status, payload = 200, hub.duel_view(token, now)
                        elif action in {"remove_bot", "move_seat"}:
                            seat = body.get("seat")
                            if not isinstance(seat, str):
                                raise ValueError("席位参数无效。")
                            kwargs = {"seat": seat}
                            if action == "move_seat":
                                side = body.get("side")
                                if type(side) is not int or side not in (1, 2):
                                    raise ValueError("队伍参数无效。")
                                kwargs["side"] = side
                            hub.duel_action(token, action, now, **kwargs)
                            status, payload = 200, hub.duel_view(token, now)
                        elif action == "configure":
                            config = body.get("config")
                            if not isinstance(config, dict):
                                raise ValueError("规则参数格式无效。")
                            hub.duel_action(token, action, now, config=config)
                            status, payload = 200, hub.duel_view(token, now)
                        elif action == "pick":
                            hub.duel_action(token, action, now, role=body.get("role"))
                            status, payload = 200, hub.duel_view(token, now)
                        else:
                            hub.duel_action(token, action, now)
                            status, payload = 200, hub.duel_view(token, now)
                    self.reply(status, payload)
                    return
                if path == "/api/duel_rematch":
                    token = body.get("token")
                    if not isinstance(token, str) or not hub.valid_token(token):
                        status, payload = 401, {"error": "大厅席位已失效，请重新进入。"}
                    else:
                        with hub.lock:
                            status, payload = 200, hub.duel_rematch(token, now)
                    self.reply(status, payload)
                    return
                with hub.lock:
                    if path == "/api/join":
                        name = body.get("name")
                        name = unicodedata.normalize("NFKC", name.strip()) if isinstance(name, str) else ""
                        role = body.get("role")
                        if not 1 <= len(name) <= 9 or not all(c.isalnum() or c in "-_" for c in name):
                            raise ValueError("昵称限 1–9 个中英文字符、数字或短横线、下划线。")
                        if type(role) is not int or not 0 <= role < len(ROLES):
                            raise ValueError("请先选择角色。")
                        team = body.get("team")
                        if type(team) is not int or team not in TEAMS:
                            raise ValueError("请选择小组。")
                        token, player_id = hub.lobby.join(name, role, now, team)
                        status, payload = 200, {"token": token, "id": player_id, "name": name}
                    elif path == "/api/mode":
                        mode = body.get("mode")
                        if not isinstance(mode, str) or mode not in MODE_LABELS:
                            raise ValueError("未知的教学阶段。")
                        hub.set_mode(mode, now)
                        status, payload = 200, hub.state()
                    elif path == "/api/clear":
                        hub.clear_events()
                        status, payload = 200, {"cleared": True}
                    elif path == "/api/training":
                        hub.configure_training(body, now)
                        status, payload = 200, hub.state()
                    else:
                        token = body.get("token")
                        if not isinstance(token, str) or not hub.valid_token(token):
                            status, payload = 401, {"error": "席位已释放，请重新加入。"}
                        elif path == "/api/leave":
                            hub.leave(token, now, "主动退出")
                            status, payload = 200, {"left": True}
                        else:
                            seq, dx, dy, attack = (body.get(k) for k in ("seq", "dx", "dy", "attack"))
                            dash = body.get("dash", False)
                            skill = body.get("skill", False)
                            ascend = body.get("ascend", False)
                            if (type(seq) is not int or not 1 <= seq < 2**53
                                or any(type(v) is not int or abs(v) > 1 for v in (dx, dy))
                                or type(attack) is not bool or type(dash) is not bool
                                or type(skill) is not bool
                                or type(ascend) is not bool):
                                raise ValueError("输入编号或方向无效。")
                            hub.submit(token, seq, dx, dy, attack, now,
                                       dash=dash, skill=skill, ascend=ascend)
                            status, payload = 200, hub.state(token)
                self.reply(status, payload)
            except (json.JSONDecodeError, UnicodeError):
                self.reply(400, {"error": "请求不是有效的 UTF-8 JSON。"})
            except ValueError as exc:
                self.reply(400, {"error": str(exc)})
            except PermissionError as exc:
                self.reply(401, {"error": str(exc)})
            except TimeoutError:
                self.close_connection = True

    return Handler
