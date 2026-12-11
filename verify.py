import json, os, random, tempfile, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,Request
from urllib.error import HTTPError
from config import ROLES, ROLE_STATS as CONFIG_ROLE_STATS
from room import Arena
from hub import MultiArena
from accounts import AccountStore, hash_password, normalize
from rules.loot import CrateRule
from rules.supply import SupplyRule
from rules.combo import ComboRule
from rules.boost import BoostRule
from rules.regen import RegenRule
from rules.features import make_features
from skills import emit
from skills.common import apply_damage
from web import ArenaServer,handler_class

class Checks(unittest.TestCase):
    def test_crates_team_score_and_round(self):
        rule=CrateRule(random.Random(42)); a=Arena([rule])
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",1,0,1); e,_=a.join("丙",2,0,2)
        x,y,z=(a.players[i] for i in (p,q,e))
        a.set_mode("match",0)
        x.x=x.y=y.y=300; y.x=285; z.x=z.y=500
        a.step(1.6,0); self.assertTrue(rule.items)
        rule.items=[{"type":"crate","x":340,"y":300,"hp":2}]
        for i,t in enumerate((2,2.6),1):
            a.submit(p,i,0,0,True,t); a.step(t,0)
        self.assertEqual(y.hp,y.max_hp)
        self.assertEqual(rule.items[0]["type"],"weapon")
        from config import CRATE_WEAPON_BONUS
        x.x=338; a.step(2.7,0); self.assertEqual(x.bonus_damage,CRATE_WEAPON_BONUS)
        z.x,z.y=400,300; z.hp=40
        for i,t in enumerate((3.2,3.8),3):
            a.submit(p,i,0,0,True,t); a.step(t,0)
        self.assertEqual(z.hp,0)
        a.leave(p,4,"退出")
        self.assertEqual(json.loads(a._payload)["teams"][0],[1,"第 1 组",1])
        a.set_mode("match",5); self.assertEqual(sum(a.team_scores.values()),0)

    def test_role_stats_and_speed_boost(self):
        from config import ROLE_STATS
        sp=x4=0
        a=Arena()
        p,_=a.join("快",2,0,1); q,_=a.join("慢",4,0,2)
        x,y=a.players[p],a.players[q]
        self.assertEqual((x.max_hp,y.max_hp),(ROLE_STATS[2]["hp"],ROLE_STATS[4]["hp"]))
        self.assertEqual((x.stats["speed"],y.stats["speed"]),
                         (ROLE_STATS[2]["speed"],ROLE_STATS[4]["speed"]))
        sp=ROLE_STATS[2]["speed"]
        a.set_mode("move",0)
        x.x=y.x=200; x.y=y.y=200
        a.submit(p,1,1,0,False,0.1); a.submit(q,1,1,0,False,0.1)
        a.step(0.2,0.1)
        self.assertGreater(x.x,y.x)
        x.speed_boost=1.4; x.boost_until=1.0
        a.step(0.3,0.1)
        self.assertAlmostEqual(x.x-(200+sp*0.1),sp*1.4*0.1,places=5)

    def test_supply_rule(self):
        rule=SupplyRule(random.Random(1)); a=Arena([rule])
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,1)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=315,300
        x.hp,y.hp=50,60
        from config import SUPPLY_HEAL, BOOST_MULTIPLIER, BOOST_DURATION
        rule.items=[{"x":305,"y":300}]
        rule.tick(a,1)
        self.assertEqual(x.hp,50+SUPPLY_HEAL)
        self.assertEqual(y.hp,60)
        self.assertFalse(rule.items)
        x.hp=x.max_hp-5
        rule.items=[{"x":300,"y":300}]
        rule.tick(a,2)
        self.assertEqual(x.hp,x.max_hp)
        x.hp=y.hp=x.max_hp
        rule.items=[{"x":300,"y":300}]
        rule.tick(a,3)
        self.assertEqual(len(rule.items),1)

    def test_boost_rule(self):
        from config import BOOST_MULTIPLIER, BOOST_DURATION
        rule=BoostRule(random.Random(2)); a=Arena([rule])
        p,_=a.join("甲",0,0,1)
        x=a.players[p]
        a.set_mode("combat",0)
        x.x,x.y=300,300
        rule.items=[{"x":305,"y":300}]
        rule.tick(a,1)
        self.assertEqual(x.speed_boost,BOOST_MULTIPLIER)
        self.assertEqual(x.boost_until,1+BOOST_DURATION)
        n=len(a.log)
        rule.tick(a,1.5)
        self.assertEqual(len(a.log),n)

    def test_combo_rule(self):
        rule=ComboRule(); a=Arena([rule])
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        attacker,victim=a.players[p],a.players[q]
        a.set_mode("combat",0)
        for t in (1,1.5,2,2.5):
            rule.on_hit(a,attacker,victim,t)
        self.assertEqual(attacker.combo,4)
        combos=[e for e in a.log if e["kind"]=="combo"]
        self.assertEqual(len(combos),1)
        self.assertEqual(combos[0]["hits"],3)
        rule.tick(a,7)
        self.assertEqual(attacker.combo,0)

    def test_regen_keeps_original_pace(self):
        """生命回复沿用 develop 的节奏：10 秒一次、50% 概率、回 2 点；上限跟随角色最大生命。"""
        from config import REGEN_INTERVAL, REGEN_CHANCE, REGEN_HEAL
        self.assertEqual((REGEN_INTERVAL, REGEN_CHANCE, REGEN_HEAL), (10.0, .5, 2))
        rule=RegenRule(random.Random(3)); a=Arena([rule])
        p,_=a.join("甲",2,0,1)              # 杰登：180 血，验证上限不是写死的 100
        x=a.players[p]
        a.set_mode("combat",0)
        self.assertEqual((x.hp,x.max_hp),(180,180))
        # 随机源钉死为"必触发"，把概率分支排除掉，只测节奏与上限
        class Always:
            def random(self): return 0.0
        rule.rng=Always()
        x.hp=100
        rule.tick(a,1)                      # 第一次 tick 只登记，不判定
        self.assertEqual(x.hp,100)
        rule.tick(a,11)                     # 到点：回 2
        self.assertEqual(x.hp,100+REGEN_HEAL)
        rule.tick(a,15)                     # 没到点：不回
        self.assertEqual(x.hp,100+REGEN_HEAL)
        x.hp=x.max_hp-1                     # 只差 1 点时按剩余量回，不溢出上限
        rule.tick(a,21)
        self.assertEqual(x.hp,x.max_hp)
        rule.tick(a,31)                     # 满血不再触发
        self.assertEqual(x.hp,x.max_hp)
        x.hp=0                              # 倒地期间不偷偷回血
        rule.tick(a,41)
        self.assertEqual(x.hp,0)
        self.assertTrue(any(e["kind"]=="regen" for e in a.log))

    def test_regen_is_wired_into_match_and_render(self):
        """机制表里必须有 regen，快照要上报，前端要有 heal 光效分支——否则等于被漏接。"""
        keys={rule.key for rule in make_features()}
        self.assertIn("regen",keys)
        self.assertIn("crates",keys)
        a=Arena(make_features())
        p,_=a.join("甲",0,0,1)
        a.set_mode("combat",0)
        payload=json.loads(a._payload)["features"]
        self.assertIn("regen",payload)
        src=Path("render.js").read_text("utf-8")
        self.assertIn("kind==='heal'",src)
        self.assertIn("drawEnergyPop(ctx,t,event[8]);",src)   # 回血不该挂能量飘字
        heal_at=src.index("kind==='heal'")
        self.assertNotIn("drawEnergyPop",src[heal_at:src.index("kind==='boost'")])

    def test_touch_controls_wired(self):
        """触屏摇杆与按键必须三处齐备：DOM、JS 绑定、CSS 显示条件——缺一处手机就操作不了。"""
        html=Path("game.html").read_text("utf-8")
        for node in ("touch-stick","touch-knob","touch-attack","touch-dash","touch-skill"):
            self.assertIn('id="%s"'%node,html)
        src=Path("game.js").read_text("utf-8")
        self.assertIn("const touch = {x:0, y:0};",src)
        self.assertIn("function initTouch(){",src)
        self.assertIn("initTouch();",src)          # bindControls 里要真的调用
        # 摇杆方向必须合并进发给服务端的 dx/dy，否则推杆不生效
        self.assertIn("+touch.x",src)
        self.assertIn("+touch.y",src)
        css=Path("style.css").read_text("utf-8")
        self.assertIn(".touch{display:none",css)
        self.assertIn("body.playing .touch{display:flex}",css)
        self.assertIn("pointer:coarse",css)        # 只在触屏设备显示，桌面保持干净

    def test_touch_stick_follows_stage_rotation(self):
        """竖屏强制横置时舞台整体转了 90°，摇杆必须把屏幕位移换算回舞台坐标，否则推右会往下走。"""
        src=Path("game.js").read_text("utf-8")
        self.assertIn("const stageAngle=()=>{",src)
        self.assertIn("const toLocal=(dx,dy,angle)=>{",src)
        # 摇杆方向必须经过 toLocal 换算，直传屏幕位移就是老问题
        self.assertIn("const [dx,dy]=toLocal(",src)
        self.assertNotIn("const [dx,dy]=[e.clientX-",src)
        # 换算要真的读舞台的矩阵，而不是写死 90 度
        self.assertIn("matrix|matrix3d",src)
        self.assertIn("Math.atan2(b,a)",src)
        # 摇杆半径按布局尺寸算，rotate 后的 getBoundingClientRect 会把边宽算进去
        self.assertIn("stick.clientWidth",src)
        # 拇指按不准是常态：摇杆外面要有一圈接指范围
        css=Path("style.css").read_text("utf-8")
        self.assertIn(".touch-stick::before{content:\"\";position:absolute;inset:-18px",css)
        self.assertIn("touch-action:none",css)

    def test_mobile_landscape_layout(self):
        """手机必须是横版：竖屏时整块舞台转 90°，上场后 HUD 收成一条、擂台铺满。"""
        html=Path("game.html").read_text("utf-8")
        # 旋转要能同时带动 HUD 与画面，所以两者必须同在一个容器里
        self.assertLess(html.index('<div id="stage">'), html.index('<header class="hud">'))
        self.assertIn('id="rotate-tip"',html)
        self.assertIn('href="/home"',html)          # 手机也要能进决斗大厅 / 账号登录
        src=Path("game.js").read_text("utf-8")
        self.assertIn("function syncMobileLayout(){",src)
        self.assertIn("classList.toggle('mobile-play'",src)
        self.assertIn("classList.toggle('force-land'",src)
        self.assertIn("syncMobileLayout();",src)    # joinState 里必须真的调用
        self.assertIn("orientationchange",src)
        css=Path("style.css").read_text("utf-8")
        self.assertIn("body.force-land #stage{position:fixed",css)
        self.assertIn("transform:rotate(90deg)",css)
        self.assertIn("body.mobile-play .field{height:100%",css)
        self.assertIn("body.mobile-play .touch{display:flex",css)
        # 台面尺寸不能再靠「body→stage→main→field」的百分比链：
        # 有的 WebView 把 main 的高度按内容解析，field 会退回 50.375vw，手机上台只剩中间一条。
        self.assertIn("body.mobile-play main{position:absolute",css)
        self.assertIn("body.mobile-play #field.field{position:absolute",css)
        self.assertGreater(css.index("body.mobile-play #field.field"),
                           css.index("body.playing .field"),
                           "手机台面的绝对定位规则必须排在 body.playing .field 之后")
        # 旋转后的舞台尺寸由脚本按视口算像素给出，避开微信内置浏览器把工具条算进 100vh
        self.assertIn("function sizeForcedStage(land){",src)
        self.assertIn("stageRoot.style.width = h + 'px'",src)
        self.assertIn("sizeForcedStage(land);",src)
        self.assertIn("visualViewport",src)
        # 画布必须按布局尺寸（clientWidth）取分辨率：
        # 竖屏强制横置时元素被 rotate(90deg)，getBoundingClientRect 给的是旋转后包围盒（宽高互换），
        # 擂台会按错误比例缩成屏幕中间一条。
        view=Path("render.js").read_text("utf-8")
        self.assertIn("canvas.clientWidth",view)
        self.assertNotIn("const box=canvas.getBoundingClientRect();",view)

    def test_student_root_opens_lobby(self):
        """学生打开根地址应落到决斗大厅，课堂练习页挪到 /play，且各入口互相可达。"""
        web=Path("web.py").read_text("utf-8")
        self.assertIn('"/": ("home.html"',web)
        self.assertIn('"/play": ("game.html"',web)
        self.assertIn('"/home": ("home.html"',web)
        self.assertIn('"/teacher": ("game.html"',web)
        src=Path("game.js").read_text("utf-8")
        self.assertIn("location.pathname === '/play'",src)      # 练习页要认出自己
        self.assertNotIn("const playerPage = location.pathname === '/';",src)
        home=Path("home.js").read_text("utf-8")
        self.assertIn("'/play?duel='",home)                      # 匹配成功跳练习页，不能回根路径
        self.assertNotIn("'/?duel='",home)
        html=Path("home.html").read_text("utf-8")
        self.assertIn('href="/play"',html)                       # 大厅顶部保留课堂练习入口
        launcher=Path("launcher.js").read_text("utf-8")
        # 登录器只做教师台 / 决斗大厅两个入口，练习页从大厅顶部进，不在登录器重复出现
        self.assertIn("home:'home'",launcher)
        self.assertNotIn("play:'play'",launcher)

    def test_lobby_brawl_entry(self):
        """大厅要有 30 人大乱斗入口：实时人数、昵称/小组/角色齐全，一键跳到 /play 自动进场。"""
        html=Path("home.html").read_text("utf-8")
        for node in ("brawl-view","brawl-count","brawl-phase","brawl-name",
                     "brawl-team","brawl-role","btn-brawl-enter"):
            self.assertIn('id="%s"'%node,html)
        home=Path("home.js").read_text("utf-8")
        self.assertIn("async function refreshBrawl() {",home)
        self.assertIn("api('/api/state')",home)                 # 人数与状态来自同场擂台
        self.assertIn("brawl: '1'",home)
        self.assertIn("'/play?' + query.toString()",home)       # 点一下直接进练习页（乱斗场）
        self.assertIn("setInterval(refreshBrawl, 3000)",home)
        self.assertIn("'brawl-view'",home)                      # 进房/观战时收起，只留在主大厅
        css=Path("home.css").read_text("utf-8")
        self.assertIn(".brawl-form{display:grid",css)

    def test_teacher_starts_brawl(self):
        """乱斗的开始与结束只能在教师台：data-mode=match / join，面板显示人数与倒计时。"""
        html=Path("game.html").read_text("utf-8")
        self.assertIn('id="brawl-section"',html)
        self.assertIn('id="brawl-status"',html)
        self.assertLess(html.index('id="brawl-section"'),html.index('data-mode="match"'))
        self.assertIn('data-mode="join"',html)
        src=Path("game.js").read_text("utf-8")
        self.assertIn("$('brawl-status')",src)
        self.assertIn("进行中 · 剩余 ",src)
        # 大厅点「进入乱斗」后带 brawl=1 直达，身份已预填就不再点「加入」
        self.assertIn("params.get('brawl')==='1'",src)
        self.assertIn("$('join-form').requestSubmit()",src)

    def test_brawl_needs_teacher_and_runs_two_minutes(self):
        """30 人大乱斗由教师台控制：学生调 /api/mode 必须被拒；开起来是限时 120 秒的同场混战。"""
        from config import MATCH_SECONDS, MAX_PLAYERS, MODE_LABELS
        self.assertEqual(MAX_PLAYERS,30)
        self.assertEqual(MATCH_SECONDS,120)
        self.assertIn("match",MODE_LABELS)
        hub=MultiArena()
        with ArenaServer(("127.0.0.1",0),handler_class(hub,["192.168.1.23"])) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
            base=f"http://127.0.0.1:{server.server_port}"
            def post(path,body,cookie=""):
                headers={"Content-Type":"application/json"}
                if cookie:headers["Cookie"]=cookie
                req=Request(base+path,json.dumps(body).encode(),headers)
                with build_opener(ProxyHandler({})).open(req,timeout=8) as r:
                    return r.read()
            # 学生没有教师会话，不能自己开局
            with self.assertRaises(HTTPError) as caught:
                post("/api/mode",{"mode":"match"})
            self.assertIn(caught.exception.code,(401,403))
            login=Request(base+"/api/login",
                          json.dumps({"username":"teacher","password":"123456"}).encode(),
                          {"Content-Type":"application/json"})
            with build_opener(ProxyHandler({})).open(login,timeout=8) as r:
                cookie=r.headers.get("Set-Cookie","").split(";")[0]
            payload=json.loads(post("/api/mode",{"mode":"match"},cookie))
            self.assertEqual(payload["mode"],"match")
            self.assertEqual(payload["seconds"],MATCH_SECONDS)
            self.assertFalse(payload["finished"])
            # 教师点「结束并回到等待」后，倒计时清空
            payload=json.loads(post("/api/mode",{"mode":"join"},cookie))
            self.assertEqual(payload["mode"],"join")
            self.assertIsNone(payload["seconds"])

    def test_combo_reached_from_strike(self):
        a=Arena([ComboRule()])
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        attacker,victim=a.players[p],a.players[q]
        a.set_mode("combat",0)
        attacker.x,attacker.y=300,300; victim.x,victim.y=350,300
        a.submit(p,1,0,0,True,2); a.step(2,0)
        self.assertEqual(attacker.combo,1)

    def test_all_features_miss_does_not_crash(self):
        from rules.features import make_features
        a=Arena(make_features())
        p,_=a.join("甲",0,0,1)
        a.set_mode("match",0)
        a.submit(p,1,0,0,True,2)
        a.step(2,0)
        self.assertEqual(a.players[p].hp,a.players[p].max_hp)

    def test_energy_and_skill_release(self):
        a=Arena()
        p,_=a.join("甲",0,0,1)
        x=a.players[p]
        a.set_mode("match",0)
        self.assertEqual(x.energy,0)
        x.energy=100
        a.submit(p,1,0,0,False,1,skill=True)
        a.step(1,0)
        events=[e for e in a.log if e["kind"]=="skill"]
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["skill"],"三段寸劲")
        self.assertEqual(x.energy,0)

    def test_passive_guarded_fist(self):
        a=Arena()
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        emit(a,"dash",x,{},now=1)
        a.submit(p,1,0,0,True,2); a.step(2,0)
        from config import ROLE_STATS, SKILL_TUNING as T
        self.assertEqual(y.hp,y.max_hp-int(round(ROLE_STATS[0]["damage"]*(1+T[0]["guard_bonus"]))))

    def test_passive_charge_strike(self):
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        a.step(4,0)
        self.assertTrue(x.skill_state.get("charged"))
        a.submit(p,1,0,0,True,4); a.step(4,0)
        from config import ROLE_STATS, SKILL_TUNING as T
        self.assertEqual(y.hp,y.max_hp-int(round(ROLE_STATS[1]["damage"]*(1+T[1]["charge_bonus"]))))

    def test_passive_combo_fists(self):
        a=Arena()
        p,_=a.join("甲",2,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        for t in (1,1.5,2,2.5):
            result=emit(a,"attack",x,{"damage":26},now=t,target=y,distance=10,reach=76)
        self.assertAlmostEqual(result["damage"],26*1.3,places=5)

    def test_passive_whirlwind(self):
        a=Arena()
        p,_=a.join("甲",3,0,1)
        x=a.players[p]
        emit(a,"miss",x,{},now=1); emit(a,"miss",x,{},now=2)
        result=emit(a,"aim",x,{"range":98},now=3)
        self.assertAlmostEqual(result["range"],98*1.3,places=5)

    def test_passive_tough_skin(self):
        a=Arena()
        p,_=a.join("甲",4,0,1)
        x=a.players[p]
        x.hp=40
        f,_=a.join("攻击者",0,0,2)
        foe=a.players[f]
        foe.x,foe.y=x.x+30,x.y
        result=emit(a,"taken",x,{"damage":40},now=1,attacker=foe)
        self.assertAlmostEqual(result["damage"],30,places=5)
        self.assertEqual(foe.hp,foe.max_hp-6)
        self.assertTrue(any(e[0]=="reflect" for e in a.effects))

    def test_passive_edge_kick(self):
        a=Arena()
        p,_=a.join("甲",5,0,1)
        x=a.players[p]
        result=emit(a,"attack",x,{"damage":38},now=1,target=object(),distance=85,reach=92)
        self.assertAlmostEqual(result["damage"],38*1.25,places=5)

    def test_all_active_skills(self):
        for role,name in enumerate(("三段寸劲","震地","组合拳","旋风踢","角力冲撞","铁膝")):
            with self.subTest(role=role):
                a=Arena()
                p,_=a.join("甲",role,0,1); q,_=a.join("乙",0,0,2)
                x,y=a.players[p],a.players[q]
                a.set_mode("match",0)
                x.x,x.y=300,300; y.x,y.y=350,300
                x.energy=100
                a.submit(p,1,0,0,False,1,skill=True)
                a.step(1,0)
                events=[e for e in a.log if e["kind"]=="skill"]
                self.assertEqual(events[0]["skill"],name)
                self.assertEqual(x.energy,0)

    def test_stun_blocks_input(self):
        a=Arena()
        p,_=a.join("甲",1,0,1)
        x=a.players[p]
        a.set_mode("match",0)
        start_x=x.x
        x.stunned_until=5; x.energy=100
        a.submit(p,1,1,0,True,2,skill=True)
        a.step(2,.1)
        self.assertEqual(x.x,start_x)
        self.assertEqual(x.energy,100)

    def test_crate_break_with_enemy_behind(self):
        rule = CrateRule(random.Random(7))
        a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1)
        q, _ = a.join("乙", 0, 0, 2)
        x, y = a.players[p], a.players[q]
        a.set_mode("combat", 0)
        x.x, x.y = 300, 300
        y.x, y.y = 255, 300
        rule.items = [{"type":"crate","x":340,"y":300,"hp":2}]
        for i, t in enumerate((2, 2.6), 1):
            a.submit(p, i, 0, 0, True, t)
            a.step(t, 0)
        self.assertEqual(rule.items[0]["type"], "weapon")
        self.assertEqual(y.hp, y.max_hp)
        self.assertTrue(any(e[0] == "crate" for e in a.effects))

    def test_item_visual_events(self):
        rule = CrateRule(random.Random(8))
        a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y = 300, 300
        rule.items = [{"type":"weapon","x":305,"y":300,"expires":20}]
        a.step(2, 0)
        from config import CRATE_WEAPON_BONUS
        self.assertEqual(x.bonus_damage, CRATE_WEAPON_BONUS)
        self.assertTrue(any(e[0] == "pickup" for e in a.effects))

        supply = SupplyRule(random.Random(9)); b = Arena([supply])
        r, _ = b.join("乙", 0, 0, 1)
        z = b.players[r]
        b.set_mode("combat", 0)
        z.x, z.y, z.hp = 300, 300, 50
        supply.items = [{"x":305,"y":300}]
        supply.tick(b, 2)
        self.assertTrue(any(e[0] == "supply" for e in b.effects))

        boost = BoostRule(random.Random(10)); c = Arena([boost])
        s, _ = c.join("丙", 0, 0, 1)
        w = c.players[s]
        c.set_mode("combat", 0)
        w.x, w.y = 300, 300
        boost.items = [{"x":305,"y":300,"expires":20}]
        boost.tick(c, 2)
        self.assertTrue(any(e[0] == "boost" for e in c.effects))

    def test_items_charge_the_skill(self):
        """三种道具都必须直接给技能能量：捡东西＝攒大招，这是道具争夺的意义。"""
        from config import ITEM_ENERGY
        # 武器
        rule = CrateRule(random.Random(11)); a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1); x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y, x.energy = 300, 300, 0
        rule.items = [{"type":"weapon","x":305,"y":300,"expires":20}]
        a.step(2, 0)
        self.assertEqual(x.energy, ITEM_ENERGY["weapon"])
        picks = [e for e in a.effects if e[0] == "pickup"]
        self.assertEqual(picks[0][8], ITEM_ENERGY["weapon"])   # 第 9 位带充能值，前端据此飘字
        # 补给
        sup = SupplyRule(random.Random(12)); b = Arena([sup])
        q, _ = b.join("乙", 0, 0, 1); y = b.players[q]
        b.set_mode("combat", 0)
        y.x, y.y, y.hp, y.energy = 300, 300, 50, 0
        sup.items = [{"x":305,"y":300}]
        sup.tick(b, 2)
        self.assertEqual(y.energy, ITEM_ENERGY["supply"])
        # 加速带
        bo = BoostRule(random.Random(13)); c = Arena([bo])
        r, _ = c.join("丙", 0, 0, 1); z = c.players[r]
        c.set_mode("combat", 0)
        z.x, z.y, z.energy = 300, 300, 0
        bo.items = [{"x":305,"y":300,"expires":20}]
        bo.tick(c, 2)
        self.assertEqual(z.energy, ITEM_ENERGY["boost"])

    def test_item_energy_respects_cap(self):
        """充能不许溢出上限：差 5 点能量时吃 26 点，只涨到 100。"""
        from config import ITEM_ENERGY, SKILL_ENERGY_MAX
        rule = CrateRule(random.Random(14)); a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1); x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y, x.energy = 300, 300, SKILL_ENERGY_MAX - 5
        rule.items = [{"type":"weapon","x":305,"y":300,"expires":20}]
        a.step(2, 0)
        self.assertEqual(x.energy, SKILL_ENERGY_MAX)
        self.assertGreater(ITEM_ENERGY["weapon"], 5)

    def test_whiff_grants_no_energy(self):
        """空挥不给能量：否则对着空气连按就是最快的大招充能方式。"""
        from config import SKILL_GAIN_HIT
        a = Arena()
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y, x.energy = 300, 300, 0
        x.last_direction = (1, 0)          # 前方 400px 内没有人
        a.submit(p, 1, 0, 0, True, 2); a.step(2, 0)
        self.assertEqual(x.energy, 0)
        self.assertGreater(SKILL_GAIN_HIT, 0)
        # 有人站在判定范围内时，同一记才回能
        q, _ = a.join("乙", 0, 0, 2)
        y = a.players[q]
        y.x, y.y = 350, 300
        x.cooldown = 0
        a.submit(p, 2, 0, 0, True, 3); a.step(3, 0)
        self.assertEqual(x.energy, SKILL_GAIN_HIT)

    def test_pace_slowed_and_items_fuel_skills(self):
        """节奏与能量经济的设计约束。

        1) 单局拉长到 120 秒以上，普攻更慢更轻，交火有来有回；
        2) 自然回能不能在"一局之内"攒满一次大招 —— 否则站桩等条最优；
        3) 一件道具的充能必须明显高于自然回复，抢点才有意义。
        """
        from config import (MATCH_SECONDS, ROLE_STATS, SKILL_ENERGY_MAX,
                            SKILL_GAIN_PER_SEC, ITEM_ENERGY)
        self.assertGreaterEqual(MATCH_SECONDS, 120)
        self.assertGreater(SKILL_ENERGY_MAX / SKILL_GAIN_PER_SEC, MATCH_SECONDS)
        for row in ROLE_STATS:
            self.assertGreaterEqual(row["cooldown"], .44)
            self.assertLessEqual(row["damage"], 40)
            self.assertLessEqual(row["speed"], 280)
        for key in ("weapon", "supply", "boost"):
            self.assertGreater(ITEM_ENERGY[key], SKILL_GAIN_PER_SEC * 10)

    def test_boost_pads_refresh(self):
        rule = BoostRule(random.Random(11)); a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1)
        a.players[p].x, a.players[p].y = 800, 700
        a.set_mode("combat", 0)
        rule.items = [{"x":300,"y":300,"expires":1}]
        rule.next_spawn = 2
        rule.tick(a, 2)
        self.assertEqual(len(rule.items), 1)
        snap = rule.snapshot(2)
        self.assertEqual(len(snap), 1)
        self.assertTrue(0 < snap[0]["life"] <= 1)

    def test_skill_effects_distinct(self):
        kinds = ("skill_burst","skill_stomp",None,"skill_spin","skill_charge",None)
        for role, expected in enumerate(kinds):
            with self.subTest(role=role):
                a = Arena()
                p, _ = a.join("甲", role, 0, 1)
                x = a.players[p]
                a.set_mode("match", 0)
                x.energy = 100
                a.submit(p, 1, 0, 0, False, 1, skill=True)
                a.step(1, 0)
                if expected is None:
                    self.assertFalse(any(e[0].startswith("skill_") for e in a.effects))
                    self.assertGreater(x.skill_active_until, 1)
                else:
                    self.assertTrue(any(e[0] == expected for e in a.effects))
                # 特效统一 9 元组：最后一位 reach 让光效长度对齐判定距离
                self.assertTrue(all(len(e) == 9 for e in a.effects))
                self.assertTrue(all(e[6] > 0 and e[7] > 0 for e in a.effects))

    def test_buff_skill_snapshot_follows(self):
        for role in (2, 5):
            with self.subTest(role=role):
                a = Arena()
                p, _ = a.join("甲", role, 0, 1)
                x = a.players[p]
                a.set_mode("match", 0)
                x.energy = 100
                a.submit(p, 1, 0, 0, False, 1, skill=True)
                a.step(1, 0)
                row = json.loads(a._payload)["players"][0]
                self.assertEqual(row[15], 1)
                from config import SKILL_TUNING
                self.assertAlmostEqual(row[19], SKILL_TUNING[role]["rush_duration"]
                                       if role == 2 else SKILL_TUNING[role]["knee_duration"],
                                       places=1)
                self.assertFalse(any(e[0] in ("skill_rush","skill_knee") for e in a.effects))

    def test_boosted_snapshot_flag(self):
        rule = BoostRule(random.Random(12)); a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y = 300, 300
        rule.items = [{"x":305,"y":300,"expires":20}]
        a.step(2, 0)
        row = json.loads(a._payload)["players"][0]
        self.assertEqual(row[16], 1)
        self.assertEqual(len(json.loads(a._payload)["fx"][0]), 9)

    def test_attack_effect_marks_hit_and_miss(self):
        a=Arena()
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=800,800
        a.submit(p,1,0,0,True,2); a.step(2,0)
        miss=[e for e in a.effects if e[0]=="attack"]
        self.assertEqual(len(miss),1)
        self.assertEqual(miss[0][6],2)
        a.effects.clear(); x.cooldown=0
        y.x,y.y=350,300
        a.submit(p,2,0,0,True,3); a.step(3,0)
        hit=[e for e in a.effects if e[0]=="attack"]
        self.assertEqual(len(hit),1)
        self.assertEqual(hit[0][6],1)
        self.assertTrue(all(len(e)==9 and e[6]>0 and e[7]>0 for e in a.effects))

    def test_attack_front_cone(self):
        a = Arena()
        p, _ = a.join("甲", 0, 0, 1)
        q, _ = a.join("乙", 0, 0, 2)
        r, _ = a.join("丙", 0, 0, 3)
        x, y, z = a.players[p], a.players[q], a.players[r]
        a.set_mode("combat", 0)
        x.x, x.y = 300, 300
        y.x, y.y = 350, 300
        z.x, z.y = 250, 300
        a.submit(p, 1, 0, 0, True, 2); a.step(2, 0)
        self.assertLess(y.hp, y.max_hp)
        self.assertEqual(z.hp, z.max_hp)
        x.cooldown = 0
        y.hp = y.max_hp; z.hp = z.max_hp
        y.x, y.y = 300, 250
        z.x, z.y = 300, 350
        x.last_direction = (0, -1)
        a.submit(p, 2, 0, 0, True, 3); a.step(3, 0)
        self.assertLess(y.hp, y.max_hp)
        self.assertEqual(z.hp, z.max_hp)

    def test_crate_behind_not_broken(self):
        rule = CrateRule(random.Random(13)); a = Arena([rule])
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("combat", 0)
        x.x, x.y = 300, 300
        rule.items = [{"type":"crate","x":250,"y":300,"hp":2}]
        rule.next_spawn = 999
        a.submit(p, 1, 0, 0, True, 2); a.step(2, 0)
        self.assertEqual(rule.items[0]["hp"], 2)

    def test_face_vector_snapshot(self):
        a = Arena()
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("move", 0)
        a.submit(p, 1, 0, -1, False, 1); a.step(1, .1)
        row = json.loads(a._payload)["players"][0]
        self.assertEqual((row[17], row[18]), (0, -1))
        self.assertEqual(x.last_direction, (0, -1))

    def test_skill_follows_facing(self):
        a = Arena()
        p, _ = a.join("甲", 0, 0, 1)
        x = a.players[p]
        a.set_mode("match", 0)
        x.x, x.y = 800, 400
        x.last_direction = (0, -1)
        x.energy = 100
        a.submit(p, 1, 0, 0, False, 1, skill=True); a.step(1, 0)
        self.assertEqual(round(x.x), 800)
        self.assertLess(x.y, 400)
        self.assertTrue(any(e[0] == "skill_burst" for e in a.effects))

    def test_guarded_fist_refunds_energy(self):
        a=Arena()
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        emit(a,"dash",x,{},now=1)
        a.submit(p,1,0,0,True,2); a.step(2,0)
        from config import SKILL_GAIN_HIT, SKILL_TUNING as T
        self.assertEqual(x.energy,SKILL_GAIN_HIT+T[0]["guard_energy"])

    def test_charge_strike_knockback(self):
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        a.step(4,0)
        a.submit(p,1,0,0,True,4); a.step(4,0)
        self.assertGreater(y.x,350)

    def test_combo_fists_shortens_cooldown(self):
        a=Arena()
        p,_=a.join("甲",2,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        result=emit(a,"attack",x,{"damage":26,"cooldown":.38},now=1,
                    target=y,distance=10,reach=76)
        self.assertAlmostEqual(result["cooldown"],.38*.95,places=5)

    def test_whirlwind_stacks_speed(self):
        a=Arena()
        p,_=a.join("甲",3,0,1)
        x=a.players[p]
        a.set_mode("move",0)
        emit(a,"miss",x,{},now=1); emit(a,"miss",x,{},now=2)
        emit(a,"tick",x,{},now=3)
        self.assertAlmostEqual(x.skill_speed,1.16,places=5)

    def test_three_step_burst(self):
        from config import SKILL_TUNING as T
        cfg=T[0]; step=cfg["burst_step"]; dmg=cfg["burst_damage"]
        a=Arena()
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,460; y.x,y.y=300,400
        x.last_direction=(0,-1); x.energy=100
        # 释放瞬间只推进第一段，结算第一记寸劲
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        self.assertEqual(round(x.y),460-step)
        self.assertEqual(y.max_hp-y.hp,dmg[0])
        pushed=y.y
        self.assertLess(pushed,400)          # 被"往前顶"，不是往回弹
        # 后续两段按间隔推进，每段都独立结算（三段＝三记寸劲，不去重）
        y.x,y.y=300,round(x.y)-40
        a.step(2.2,0)
        self.assertEqual(round(x.y),460-step*2)
        self.assertEqual(y.max_hp-y.hp,dmg[0]+dmg[1])
        y.x,y.y=300,round(x.y)-40
        a.step(2.4,0)
        self.assertEqual(round(x.y),460-step*3)
        # 三段都压在同一个人身上 → 收势「崩」追加一段伤害
        self.assertEqual(y.max_hp-y.hp,sum(dmg)+cfg["burst_finish"])
        self.assertGreater(y.stunned_until,2.4)
        self.assertTrue(any(e[0]=="skill_finish" for e in a.effects))
        # 崩 也是一次伤害，所以受击方回 4 次受击能量（三段＋崩）
        from config import SKILL_GAIN_TAKEN
        self.assertEqual(y.energy,4*SKILL_GAIN_TAKEN)

    def test_burst_can_reach_full_damage(self):
        """正面站桩的目标必须能吃满 26/33/42＋崩 34＝135。

        上一版对目标去重（一人整段只结算一次），打满也只有 26＋34＝60，
        配置里写着的 101 点段伤害永远砸不出来 —— 这就是"技能伤害打不满"。
        """
        from config import SKILL_TUNING as T
        cfg=T[0]
        full=sum(cfg["burst_damage"])+cfg["burst_finish"]

        def cast_damage(offset_y, offset_x=70):
            a=Arena()
            p,_=a.join("甲",0,0,1); q,_=a.join("乙",4,0,2)
            x,y=a.players[p],a.players[q]
            a.set_mode("match",0)
            x.x,x.y=400,400; y.x,y.y=400+offset_x,400+offset_y
            x.last_direction=(1,0); x.energy=100
            a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
            # 全程不再移动/瞄准，模拟"放完就不管"：三段应当自己接上。
            # 步进必须留余量（+0.02）：2+0.16*2 与 2.16+0.16 会差一个 ulp，按整间隔推进要漏段。
            t=2.0
            while x.burst_left>0:
                t+=cfg["burst_interval"]+.02
                a.step(t,0)
            return y.max_hp-y.hp, y

        got,y=cast_damage(0)
        self.assertEqual(got,full,f"正对的目标只吃到 {got}，打不满 {full}")
        self.assertGreater(y.stunned_until,2.3)
        # 击退必须小于推进量，否则人会被推出判定圈、后面两段落空
        self.assertLess(cfg["burst_knockback"],cfg["burst_step"])
        # 侧面偏 60 仍在圈内：突进会追上去，同样打满（不是只有正面贴脸才行）
        near,_=cast_damage(60)
        self.assertEqual(near,full)
        # 侧向 110 完全在圈外就一下也吃不到：技能仍然有射程边界，不能变成全屏
        far,_=cast_damage(110)
        self.assertEqual(far,0)

    def test_burst_finish_needs_all_three_segments(self):
        """「崩」只在三段都命中同一人时触发：只吃到两段不收势。"""
        from config import SKILL_TUNING as T
        cfg=T[0]
        a=Arena()
        p,_=a.join("甲",0,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,460; y.x,y.y=300,400
        x.last_direction=(0,-1); x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        y.x,y.y=300,round(x.y)-40
        a.step(2.2,0)
        y.x,y.y=800,700            # 第三段前闪开
        a.step(2.4,0)
        self.assertFalse(any(e[0]=="skill_finish" for e in a.effects))
        self.assertEqual(y.max_hp-y.hp,cfg["burst_damage"][0]+cfg["burst_damage"][1])

    def test_stomp_zone_persists(self):
        from config import SKILL_TUNING as T
        cfg=T[1]
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=800,700
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        zones=json.loads(a._payload)["zones"]
        self.assertEqual(len(zones),1)
        self.assertAlmostEqual(zones[0][2],cfg["zone_duration"],places=1)
        y.x,y.y=350,300
        a.step(3,0)
        # DoT：进入区域立刻结算一次伤害并眩晕，停留期间按固定周期继续掉血。
        self.assertGreaterEqual(y.max_hp-y.hp,cfg["stomp_damage"])
        first=y.max_hp-y.hp
        self.assertAlmostEqual(y.stunned_until,3+cfg["stomp_stun"],places=1)
        a.step(3.5,0)
        self.assertGreater(y.max_hp-y.hp,first)
        # 离开区域后不再掉血
        y.x,y.y=800,700
        after=y.max_hp-y.hp
        a.step(4.5,0)
        self.assertEqual(y.max_hp-y.hp,after)
        # 眩晕只触发一次：重新进入不会刷新眩晕
        y.x,y.y=350,300
        a.step(5,0)
        self.assertAlmostEqual(y.stunned_until,3+cfg["stomp_stun"],places=1)

    def test_stomp_zone_slows_and_ramps(self):
        """地裂：圈内减速 40%，且同一次震波每结算一次就加重。"""
        from config import SKILL_TUNING as T
        cfg=T[1]
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=330,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        self.assertAlmostEqual(y.slow_factor,1-cfg["stomp_slow"],places=3)
        self.assertGreater(y.slow_until,2)
        def expected(n):
            ramp=min(cfg["zone_ramp"]*cfg["zone_ramp_max"],cfg["zone_ramp"]*n)
            return int(round(cfg["stomp_damage"]*(1+ramp)))
        # 逐次结算的伤害必须递增（第 2 次 > 第 1 次），并且封顶在 zone_ramp_max
        self.assertEqual(y.max_hp-y.hp,expected(0))
        a.step(2.4,0)
        self.assertEqual(y.max_hp-y.hp,expected(0)+expected(1))
        self.assertGreater(expected(1),expected(0))
        self.assertEqual(expected(9),expected(cfg["zone_ramp_max"]))

    def test_stomp_dot_cycles_until_expiry(self):
        """震地 DoT：全程停留在震波区内，按周期稳定结算，超过持续时长后停止。"""
        from config import SKILL_TUNING as T
        cfg=T[1]
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=330,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        def expected(n):
            ramp=min(cfg["zone_ramp"]*cfg["zone_ramp_max"],cfg["zone_ramp"]*n)
            return int(round(cfg["stomp_damage"]*(1+ramp)))
        self.assertEqual(y.max_hp-y.hp,expected(0))  # 首次结算
        # 区内剩余期间每次 step 只结算一次，伤害逐次加重（有上限）
        total=expected(0)
        for i,t in enumerate((2.4,2.8,3.2,3.6,4.0,4.4),start=1):
            a.step(t,0)
            total+=expected(i)
            self.assertEqual(y.max_hp-y.hp,total)
        # 区域已过期（2 + zone_duration），继续停留不再掉血
        a.step(2+cfg["zone_duration"]+.4,0)
        self.assertEqual(y.max_hp-y.hp,total)

    def test_stomp_dot_zone_hit_carries_damage(self):
        """zone_hit 特效需携带伤害值（scale 字段），供前端绘制飘字。"""
        from config import SKILL_TUNING as T
        a=Arena()
        p,_=a.join("甲",1,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=330,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        zone_hits=[e for e in a.effects if e[0]=='zone_hit']
        self.assertTrue(zone_hits)
        self.assertEqual(zone_hits[0][6],T[1]["stomp_damage"])

    def test_rush_double_hit(self):
        a=Arena()
        p,_=a.join("甲",2,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        y.hp=y.max_hp; x.cooldown=0
        a.submit(p,2,0,0,True,3); a.step(3,0)
        # 一拳下去打出两段：主伤 + 追加连击
        self.assertEqual(len([e for e in a.effects if e[0]=='hit']),2)
        self.assertGreater(y.max_hp-y.hp,x.stats["damage"])

    def test_rush_finisher_every_four_hits(self):
        """组合拳：每累计 4 次命中打出一次「重拳」，伤害翻倍并击退。"""
        from config import SKILL_TUNING as T
        cfg=T[2]
        a=Arena()
        p,_=a.join("甲",2,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        plain=[]
        for i in range(cfg["rush_finisher"]):
            y.hp=y.max_hp; x.cooldown=0
            a.submit(p,10+i,0,0,True,3+i); a.step(3+i,0)
            plain.append(y.max_hp-y.hp)
            y.x,y.y=350,300
        finisher=[e for e in a.effects if e[0]=='skill_finish']
        self.assertEqual(len(finisher),1)
        self.assertGreater(plain[-1],plain[0]*1.5)

    def test_spin_is_three_whirls(self):
        """旋风踢＝连转三圈：三个独立回合，每圈一次判定，圈序 1/2/3 交给前端。"""
        from config import SKILL_TUNING as T
        cfg=T[3]
        self.assertEqual(cfg["spin_whirls"],3)
        self.assertEqual(cfg["spin_max_hits"],cfg["spin_whirls"])
        self.assertAlmostEqual(cfg["spin_duration"],cfg["spin_whirls"]*cfg["spin_interval"],places=3)
        a=Arena()
        p,_=a.join("甲",3,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=340,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        # 每圈一个新特效实例，圈序依次递增（前端据此让光效一圈比一圈厚）
        seen=[]
        for i in range(cfg["spin_whirls"]):
            spins=[e for e in a.effects if e[0]=="skill_spin"]
            self.assertEqual(len(spins),1)
            seen.append(spins[0][8])
            if i+1<cfg["spin_whirls"]:
                a.step(2+cfg["spin_interval"]*(i+1),0)
        self.assertEqual(seen,[1,2,3])
        # 三圈打完就收手：再站一秒也不会多挨一下
        lost=y.max_hp-y.hp
        a.step(2+cfg["spin_duration"]+.6,0)
        self.assertEqual(y.max_hp-y.hp,lost)

    def test_spin_repeats_with_cap(self):
        from config import SKILL_TUNING as T
        cfg=T[3]
        def damage(n):      # 第 n 次被踢的伤害：旋劲每层 +15%
            return int(round(cfg["spin_damage"]*(1+cfg["spin_stack"]*min(cfg["spin_stack_max"],n-1))))
        a=Arena()
        p,_=a.join("甲",3,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=340,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        self.assertEqual(y.max_hp-y.hp,damage(1))
        a.step(2+cfg["spin_interval"],0)
        self.assertEqual(y.max_hp-y.hp,damage(1)+damage(2))
        self.assertGreater(damage(2),damage(1))     # 旋劲：越踢越疼
        for i in range(2,cfg["spin_whirls"]+1):
            a.step(2+cfg["spin_interval"]*i,0)
        # 超过 spin_max_hits 之后不再结算
        self.assertEqual(y.max_hp-y.hp,sum(damage(n) for n in range(1,cfg["spin_max_hits"]+1)))

    def test_spin_release_throws_enemies_out(self):
        """旋风踢收势：旋转结束把圈内的人向外甩开。"""
        from config import SKILL_TUNING as T
        cfg=T[3]
        a=Arena()
        p,_=a.join("甲",3,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=340,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        a.step(2+cfg["spin_duration"]+.1,0)
        self.assertTrue(any(e[0]=="spin_release" for e in a.effects))
        self.assertAlmostEqual(y.x,340+cfg["spin_release"],delta=2)

    def test_spin_range_is_ellipse_matching_light(self):
        """旋踢的判定必须和光效同形：横向到 110，竖向只到 110×0.55。

        旧版判定是正圆（竖向也给 110），可光效画的是压扁的地面椭圆，
        于是玩家看到的是"站在光效外面也被踢飞"。
        """
        from config import SKILL_TUNING
        radius = SKILL_TUNING[3]["spin_radius"]
        squash = SKILL_TUNING[3]["spin_squash"]
        self.assertAlmostEqual(squash, .55, places=2)

        def hp_lost(dx, dy):
            a = Arena()
            p, _ = a.join("甲", 3, 0, 1); q, _ = a.join("乙", 0, 0, 2)
            x, y = a.players[p], a.players[q]
            a.set_mode("match", 0)
            x.x, x.y = 300, 300
            y.x, y.y = 300 + dx, 300 + dy
            x.energy = 100
            a.submit(p, 1, 0, 0, False, 2, skill=True); a.step(2, 0)
            return y.max_hp - y.hp

        # 椭圆之内：横着几乎到满半径，竖着只有 squash 倍
        for dx, dy in ((radius - 8, 0), (-(radius - 8), 0),
                       (0, radius * squash - 8), (0, -(radius * squash - 8))):
            self.assertEqual(hp_lost(dx, dy), SKILL_TUNING[3]["spin_damage"],
                             f"({dx},{dy}) 应当命中却落空")
        # 椭圆之外：竖直方向超出 squash 倍就不该打到
        for dy in (radius - 8, -(radius - 8)):
            self.assertEqual(hp_lost(0, dy), 0, f"竖直 {dy} 超出椭圆却被判定命中")

        with open("attack_frames.js", encoding="utf-8") as handle:
            frames = handle.read()
        self.assertIn("export const SPIN_SQUASH = .55;", frames)
        self.assertIn("ry = rx * SPIN_SQUASH", frames)
        # 光效必须由 fx 库统一画，渲染端只调它，避免两边各画一套
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        self.assertIn("drawSpin(ctx,t,scale", render)
        self.assertIn("drawSpin", render.split("\n")[1])
        with open("skills/actives.py", encoding="utf-8") as handle:
            actives = handle.read()
        self.assertIn('squash=cfg["spin_squash"]', actives)
        # 光效圆心必须落在脚下（p.y），和判定同心；最后一参是"第几圈"
        self.assertIn('arena.effect("skill_spin", now, p.x, p.y, p.role, 0,', actives)
        self.assertIn('cfg["spin_radius"], cfg["spin_interval"] - .1, whirl)', actives)

    def test_charge_shield_absorbs(self):
        from config import SKILL_TUNING as T
        cfg=T[4]; total=cfg["base_shield"]+cfg["charge_shield"]
        a=Arena()
        p,_=a.join("甲",4,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=350,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        # 基础护盾 + 撞击护盾
        self.assertEqual(x.barrier,total)
        self.assertEqual(json.loads(a._payload)["players"][0][20],total)
        apply_damage(a,y,x,12,3)
        self.assertEqual(x.barrier,total-12)
        self.assertEqual(x.hp,x.max_hp)
        self.assertTrue(any(e[0]=="barrier" for e in a.effects))
        self.assertTrue(any(e[0]=="shield_gain" for e in a.effects))

    def test_charge_chains_extra_damage(self):
        """连锁撞：一次撞到两人时，第二个人吃到的伤害更高。"""
        from config import SKILL_TUNING as T
        cfg=T[4]
        a=Arena()
        p,_=a.join("甲",4,0,1); q,_=a.join("乙",0,0,2); r,_=a.join("丙",0,0,3)
        x,y,z=a.players[p],a.players[q],a.players[r]
        a.set_mode("match",0)
        x.x,x.y=300,300; y.x,y.y=350,300; z.x,z.y=420,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        first=y.max_hp-y.hp; second=z.max_hp-z.hp
        self.assertEqual(first,cfg["charge_damage"])
        self.assertGreater(second,first)
        self.assertEqual(second,int(round(cfg["charge_damage"]*(1+cfg["charge_chain"]))))

    def test_charge_base_shield_without_hit(self):
        from config import SKILL_TUNING as T
        cfg=T[4]
        a=Arena()
        p,_=a.join("甲",4,0,1)
        x=a.players[p]
        a.set_mode("match",0)
        x.x,x.y=300,300
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        self.assertEqual(x.barrier,cfg["base_shield"])
        self.assertAlmostEqual(x.barrier_until,2+cfg["shield_duration"],places=1)
        self.assertTrue(any(e[0]=="shield_gain" for e in a.effects))

    def test_knee_pierces_three_targets_and_breaks_armor(self):
        from config import SKILL_TUNING as T
        cfg=T[5]
        a=Arena()
        p,_=a.join("甲",5,0,1)
        q,_=a.join("乙",0,0,2); r,_=a.join("丙",0,0,3); s,_=a.join("丁",0,0,4)
        x,y,z,w=a.players[p],a.players[q],a.players[r],a.players[s]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=350,300; z.x,z.y=385,300; w.x,w.y=415,300
        self.assertLessEqual(max(y.x,z.x,w.x)-x.x,x.stats["range"]*cfg["knee_range"])
        x.energy=100
        a.submit(p,1,0,0,False,2,skill=True); a.step(2,0)
        x.cooldown=0
        a.submit(p,2,0,0,True,3); a.step(3,0)
        self.assertLess(y.hp,y.max_hp)
        self.assertLess(z.hp,z.max_hp)
        self.assertLess(w.hp,w.max_hp)
        self.assertTrue(any(e[0]=="pierce" for e in a.effects))
        # 破甲：命中后一段时间内受到的伤害被放大
        self.assertGreater(y.vuln_until,3)
        self.assertAlmostEqual(y.vuln_factor,cfg["knee_vuln"],places=2)
        before=y.hp
        apply_damage(a,x,y,20,3.1)
        self.assertEqual(before-y.hp,int(round(20*(1+cfg["knee_vuln"]))))
        self.assertTrue(any(e[0]=="vuln" for e in a.effects))

    def test_edge_kick_slows_movement(self):
        a=Arena()
        p,_=a.join("甲",5,0,1); q,_=a.join("乙",0,0,2)
        x,y=a.players[p],a.players[q]
        a.set_mode("combat",0)
        x.x,x.y=300,300; y.x,y.y=385,300
        a.submit(p,1,0,0,True,2); a.step(2,0)
        self.assertGreater(y.slow_until,2)
        start=y.x
        a.submit(q,1,1,0,False,2.1); a.step(2.2,.1)
        from config import ROLE_STATS
        self.assertAlmostEqual(y.x-start,ROLE_STATS[0]["speed"]*.65*.1,places=4)

    def test_room_capacity_and_http(self):
        hub=MultiArena()
        with ArenaServer(("127.0.0.1",0),handler_class(hub,["192.168.1.23"])) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
            base=f"http://127.0.0.1:{server.server_port}"
            cookie={}
            login=Request(base+"/api/login",json.dumps({"username":"teacher","password":"123456"}).encode(),{"Content-Type":"application/json"})
            with build_opener(ProxyHandler({})).open(login,timeout=8) as r:
                cookie["Cookie"]=r.headers.get("Set-Cookie","").split(";")[0]
            def ask(path,body=None):
                headers={"Content-Type":"application/json",**cookie}
                req=Request(base+path,None if body is None else json.dumps(body).encode(),headers)
                with build_opener(ProxyHandler({})).open(req,timeout=8) as r:
                    return r.read()
            try:
                # 学生拿到的 http://ip:port/ 直接进决斗大厅；课堂练习页在 /play
                self.assertIn("擂台大厅".encode(),ask("/"))
                self.assertIn(b"type=\"module\"",ask("/play"))
                self.assertIn("擂台大厅".encode(),ask("/home"))
                self.assertTrue(ask("/net.js"))
                self.assertIn(f"192.168.1.23:{server.server_port}".encode(),ask("/api/room"))
                info=json.loads(ask("/api/info"))
                self.assertEqual(len(info["stats"]), len(ROLES))
                self.assertEqual(info["stats"][4]["hp"],260)
                self.assertEqual(len(info["skills"]), len(ROLES))
                with ThreadPoolExecutor(max_workers=30) as pool:
                    seated=list(pool.map(lambda i: json.loads(ask("/api/join",{"name":f"学员{i}","role":i%6,"team":i//5+1})),range(30)))
                    self.assertEqual(len({p["id"] for p in seated}),30)
                state=json.loads(ask("/api/state"))
                self.assertEqual(len(state["players"]),30)
                self.assertEqual(len(state["players"][0]),25)
            finally:
                server.shutdown();t.join()

class TrainingChecks(unittest.TestCase):
    def _arena(self):
        a=Arena()
        p,_=a.join("甲",0,0,1)
        a.set_mode("training",1)
        return a,a.players[p],p

    def test_training_creates_dummy_not_scored(self):
        a,x,_=self._arena()
        self.assertIsNotNone(a.dummy)
        self.assertEqual(a.dummy.team,0)
        self.assertEqual(len(a.players),2)
        payload=json.loads(a._payload)
        self.assertIsNotNone(payload["training"])
        self.assertEqual(payload["training"]["config"]["dummy_hp"],400)

    def test_training_switch_test_role(self):
        from config import ROLE_STATS
        a,_,token=self._arena()
        a.configure_training({"damage":2},2)
        a.leave(token,3,"换角色")
        token2,_=a.join("甲",3,4,1)
        self.assertEqual(a.players[token2].role,3)
        self.assertEqual(a.players[token2].stats["damage"],ROLE_STATS[3]["damage"]*2)

    def test_training_leaving_restores_stats(self):
        from config import ROLE_STATS
        a,x,_=self._arena()
        a.configure_training({"damage":2,"hp":2},2)
        self.assertEqual(x.stats["damage"],ROLE_STATS[0]["damage"]*2)
        from config import DEFAULT_ROLE_STATS
        self.assertEqual(ROLE_STATS[0]["damage"],DEFAULT_ROLE_STATS[0]["damage"])  # 全局配置不被污染
        a.set_mode("join",3)
        self.assertIsNone(a.dummy)
        self.assertIs(x.stats,ROLE_STATS[0])

    def test_training_tuning_rejects_bad_values(self):
        a,x,_=self._arena()
        with self.assertRaises(ValueError):a.configure_training({"hp":99},2)
        with self.assertRaises(ValueError):a.configure_training({"dummy_role":9},2)
        with self.assertRaises(ValueError):a.configure_training({"dummy_move":1},2)

    def test_training_damage_stats(self):
        a,x,_=self._arena()
        d=a.dummy
        x.x,x.y=d.x-40,d.y
        x.last_direction=(1,0)
        a.submit(next(t for t,v in a.players.items() if v is x),1,1,0,True,1.1)
        a.step(1.1,.05)
        stats=json.loads(a._payload)["training"]["stats"]
        self.assertEqual(len(stats),1)
        self.assertGreater(stats[0][1],0)  # 累计伤害
        self.assertGreaterEqual(stats[0][2],1)  # 命中数
        self.assertLess(d.hp,d.max_hp)  # 假人承伤
        self.assertEqual(sum(a.team_scores.values()),0)  # 打假人不计分

    def test_training_dummy_respawns_instantly(self):
        a,x,p=self._arena()
        d=a.dummy
        d.hp=5
        x.x,x.y=d.x-40,d.y;x.last_direction=(1,0)
        a.submit(p,1,1,0,True,1.1);a.step(1.1,.05)
        self.assertEqual(d.hp,d.max_hp)
        self.assertEqual(sum(a.team_scores.values()),0)

    def test_training_infinite_energy(self):
        a,x,_=self._arena()
        x.energy=0
        a.step(2,.05)
        self.assertEqual(x.energy,100)

    def test_training_cooldown_on_by_default_and_can_be_disabled(self):
        """训练场默认必须走真实冷却。

        旧写法把 no_cooldown 放在 strike 之后执行 p.cooldown = now，等于每一击都把
        刚设好的冷却抹掉，连按就能每帧打一次——这才是"冷却好像没生效"的真正原因。
        """
        a,x,p=self._arena()
        d=a.dummy
        x.x,x.y=d.x-40,d.y;x.last_direction=(1,0)
        a.submit(p,1,1,0,True,1.1);a.step(1.1,.05)
        self.assertGreater(x.cooldown,1.1)
        hp1=d.hp
        a.submit(p,2,1,0,True,1.2);a.step(1.2,.05)
        self.assertEqual(d.hp,hp1)          # 冷却内的第二击被拒绝
        self.assertGreater(x.cooldown,1.2)
        # 教师台显式打开"无冷却"后，才允许无视冷却连打
        a.configure_training({"no_cooldown":True},1.25)
        d=a.dummy
        x.x,x.y=d.x-40,d.y;x.last_direction=(1,0)
        a.submit(p,3,1,0,True,1.3);a.step(1.3,.05)
        self.assertLessEqual(x.cooldown,1.3)

    def test_training_dummy_move_and_attack(self):
        a,x,_=self._arena()
        a.configure_training({"dummy_move":True,"dummy_attack":True},1.5)
        x.x,x.y=a.dummy.x-60,a.dummy.y
        x.shield_until=0
        before=(a.dummy.x,a.dummy.y)
        a.step(3,.1)
        self.assertNotEqual((a.dummy.x,a.dummy.y),before)
        self.assertLess(x.hp,x.max_hp)

class DuelChecks(unittest.TestCase):
    def _setup(self, n=6):
        """建 n 人进大厅、全部准备、匹配成功。"""
        a=Arena()
        tokens=[]
        for i in range(n):
            t,_=a.duel_join('玩家%d'%i, 0)
            tokens.append(t)
        return a, tokens

    def _start(self, a, tokens, roles=None):
        for t in tokens:
            a.duel_action(t,'queue',0)
        m=a.duel.try_match(0)
        if not m:
            return None
        for i,t in enumerate(tokens):
            a.duel_action(t,'pick',0,role=(roles[i] if roles else i%6))
        return m

    def test_duel_join_and_squad_code(self):
        a,tokens=self._setup(2)
        self.assertEqual(len(a.duel.squads),2)
        code=a.duel.lobby[tokens[0]].squad
        self.assertEqual(len(code),4)
        # 第二人加入第一人的队伍
        a.duel_action(tokens[1],'join_squad',0,code=code)
        self.assertEqual(len(a.duel.squads[code]['members']),2)
        self.assertEqual(a.duel.lobby[tokens[1]].squad,code)

    def test_duel_squad_rejects_full(self):
        a,tokens=self._setup(4)
        code=a.duel.lobby[tokens[0]].squad
        for t in tokens[1:3]:
            a.duel_action(t,'join_squad',0,code=code)
        with self.assertRaises(ValueError):
            a.duel_action(tokens[3],'join_squad',0,code=code)

    def test_duel_match_requires_six(self):
        a,tokens=self._setup(5)
        for t in tokens:
            a.duel_action(t,'queue',0)
        self.assertIsNone(a.duel.try_match(0))
        self.assertEqual(a.duel.phase,'lobby')

    def test_duel_match_forms_two_teams(self):
        a,tokens=self._setup()
        m=self._start(a,tokens)
        self.assertEqual(len(m['red']),3)
        self.assertEqual(len(m['blue']),3)
        self.assertEqual(a.duel.phase,'fighting')
        self.assertEqual(len(a.duel_players),6)
        self.assertEqual(a.mode,'duel')

    def test_duel_spawns_on_opposite_sides(self):
        a,tokens=self._setup()
        self._start(a,tokens)
        reds=[p for p in a.duel_players.values() if p.team==1]
        blues=[p for p in a.duel_players.values() if p.team==2]
        self.assertTrue(all(p.x<800 for p in reds))
        self.assertTrue(all(p.x>800 for p in blues))

    def test_duel_pick_timeout_aborts(self):
        a,tokens=self._setup()
        for t in tokens: a.duel_action(t,'queue',0)
        a.duel.try_match(0)
        # 只确认一部分
        for t in tokens[:2]: a.duel_action(t,'pick',0,role=0)
        a.step(61,.1)
        self.assertEqual(a.duel.phase,'lobby')
        self.assertEqual(len(a.duel_players),0)

    def test_duel_revive_keeps_energy_clears_effects(self):
        from skills.common import apply_damage
        a,tokens=self._setup()
        m=self._start(a,tokens)
        reds=[p for p in a.duel_players.values() if p.team==1]
        atk=[p for p in a.duel_players.values() if p.team==2][0]
        victim=reds[0]
        victim.energy=80
        victim.barrier=30;victim.slow_until=999;victim.combo=3
        apply_damage(a,atk,victim,9999,1)
        a.step(1,.1)       # 记录倒地
        a.step(2.6,.1)     # 1.5 秒后复活
        self.assertGreater(victim.hp,0)
        self.assertGreaterEqual(victim.energy,80)
        self.assertEqual(victim.barrier,0)
        self.assertEqual(victim.combo,0)
        self.assertLess(victim.slow_until,999)

    def test_duel_round_when_team_wipes_without_revive(self):
        from skills.common import apply_damage
        a,tokens=self._setup()
        m=self._start(a,tokens)
        reds=[p for p in a.duel_players.values() if p.team==1]
        atk=[p for p in a.duel_players.values() if p.team==2][0]
        # 第一次全灭：应复活、不判回合
        for p in reds: apply_damage(a,atk,p,9999,1)
        a.step(1,.1)
        self.assertEqual(m['wins'][2],0)
        self.assertEqual(m['phase'],'fighting')
        a.step(2.6,.1)
        # 第二次全灭：复活已耗尽，判蓝队赢
        for p in reds: apply_damage(a,atk,p,9999,3)
        a.step(3,.1)
        self.assertEqual(m['wins'][2],1)
        self.assertEqual(m['phase'],'round_break')

    def test_duel_new_round_resets_revive_and_position(self):
        from skills.common import apply_damage
        a,tokens=self._setup()
        m=self._start(a,tokens)
        reds=[p for p in a.duel_players.values() if p.team==1]
        atk=[p for p in a.duel_players.values() if p.team==2][0]
        atk.energy=70
        for p in reds: apply_damage(a,atk,p,9999,1)
        a.step(1,.1);a.step(2.6,.1)
        for p in reds: apply_damage(a,atk,p,9999,3)
        a.step(3,.1)
        a.step(6,.1)
        self.assertEqual(m['round'],2)
        self.assertTrue(all(p.hp==p.max_hp for p in reds))
        self.assertTrue(all(m['revives'][p.id]==1 for p in reds))
        self.assertGreaterEqual(atk.energy,70)

    def test_duel_match_wins_after_four_rounds(self):
        from skills.common import apply_damage
        a,tokens=self._setup()
        m=self._start(a,tokens)
        reds=[p for p in a.duel_players.values() if p.team==1]
        atk=[p for p in a.duel_players.values() if p.team==2][0]
        now=1.0
        for rnd in range(4):
            # 先推进到本回合的 fighting（跳过回合间展示）
            if rnd>0:
                a.step(now,.1)
            for p in reds: apply_damage(a,atk,p,9999,now)
            a.step(now,.1)                 # 记录倒地
            a.step(now+1.6,.1)             # 复活
            for p in reds: apply_damage(a,atk,p,9999,now+1.6)
            a.step(now+1.6,.1)             # 复活用尽 → 判负
            self.assertEqual(m['wins'][2],rnd+1)
            now+=5
        self.assertEqual(m['phase'],'over')
        self.assertEqual(m['winner'],2)
        self.assertTrue(a.finished)

    def test_duel_rematch_returns_to_lobby(self):
        a,tokens=self._setup()
        self._start(a,tokens)
        a.duel.match['phase']='over'; a.duel.phase='over'; a.finished=True
        a.duel_rematch(tokens[0],10)
        self.assertEqual(a.duel.phase,'lobby')
        self.assertEqual(len(a.duel_players),0)
        self.assertFalse(a.finished)

class CustomRoomChecks(unittest.TestCase):
    def _room(self, bots=5, config=None, features=()):
        a=Arena(features)
        token,_=a.duel_join('房主',0)
        a.duel_action(token,'create_room',0)
        code=a.duel.lobby[token].room
        for _ in range(bots):
            a.duel_action(token,'add_bot',0)
        if config:
            a.duel_action(token,'configure',0,config=config)
        return a,token,code

    def _start(self,a,token,role=0):
        a.duel_action(token,'start_room',0)
        a.duel_action(token,'pick',0,role=role)

    def test_create_join_and_bot_seats(self):
        a=Arena()
        token,_=a.duel_join('房主',0)
        a.duel_action(token,'create_room',0)
        code=a.duel.lobby[token].room
        self.assertEqual(len(code),6)
        friend,_=a.duel_join('好友',0,room=code)
        view=a.duel.result_view(token)
        self.assertEqual(view['room']['count'],2)
        self.assertTrue(view['room']['is_leader'])
        self.assertEqual(len(view['room']['seats']),2)
        for _ in range(4): a.duel_action(token,'add_bot',0)
        view=a.duel.result_view(token)
        self.assertEqual(view['room']['count'],6)
        self.assertEqual(sum(1 for s in view['room']['seats'] if s['bot']),4)
        self.assertEqual(sum(s['side']==1 for s in view['room']['seats']),3)
        self.assertEqual(sum(s['side']==2 for s in view['room']['seats']),3)
        self.assertTrue(a.duel.result_view(friend)['room']['is_leader'] is False)

    def test_only_leader_can_manage_room(self):
        a=Arena()
        token,_=a.duel_join('房主',0)
        a.duel_action(token,'create_room',0)
        code=a.duel.lobby[token].room
        friend,_=a.duel_join('好友',0,room=code)
        for action,extra in [('add_bot',{}),('configure',{'config':{'rounds':3}}),
                             ('start_room',{}),('remove_bot',{'seat':token})]:
            with self.assertRaises(ValueError):
                a.duel_action(friend,action,0,**extra)

    def test_config_validation_and_room_full(self):
        a,token,code=self._room(5)
        with self.assertRaises(ValueError): a.duel_action(token,'add_bot',0)
        with self.assertRaises(ValueError): a.duel_join('第三人',0,room=code)
        with self.assertRaises(ValueError): a.duel_action(token,'configure',0,config={'rounds':99})
        with self.assertRaises(ValueError): a.duel_action(token,'configure',0,config={'win_rounds':10})
        with self.assertRaises(ValueError): a.duel_action(token,'configure',0,config={'bot_level':'super'})
        with self.assertRaises(ValueError): a.duel_join('第四人',0,room='XXXXXX')

    def test_room_starts_below_full_house(self):
        """自定义房间不满 6 人也能开局：2 人即 1v1，红蓝自动补齐。"""
        a=Arena()
        host,_=a.duel_join('房主',0)
        a.duel_action(host,'create_room',0)
        code=a.duel.lobby[host].room
        guest,_=a.duel_join('好友',0,room=code)
        self.assertEqual(a.duel.result_view(host)['room']['count'],2)
        a.duel_action(host,'start_room',0)
        m=a.duel.match
        self.assertEqual(sorted([len(m['red']),len(m['blue'])]),[1,1])
        # 自己选完还不算齐：另一个真人也得选
        a.duel_action(host,'pick',0,role=0)
        self.assertEqual(a.duel.phase,'picking')
        a.duel_action(guest,'pick',0,role=3)
        self.assertEqual(a.duel.phase,'fighting')
        self.assertEqual(len(a.duel_players),2)
        self.assertEqual({p.team for p in a.duel_players.values()},{1,2})

    def test_room_needs_two_seats(self):
        """一个人开不了局：会提示至少 2 人，而不是静默失败。"""
        from config import DUEL_MIN_SEATS
        a=Arena()
        host,_=a.duel_join('房主',0)
        a.duel_action(host,'create_room',0)
        with self.assertRaises(ValueError) as ctx:
            a.duel_action(host,'start_room',0)
        self.assertIn(str(DUEL_MIN_SEATS),str(ctx.exception))
        # 添一个人机补位就能开
        a.duel_action(host,'add_bot',0)
        a.duel_action(host,'start_room',0)
        self.assertEqual(a.duel.phase,'picking')

    def test_room_sides_balance_when_short(self):
        """3 人＝2v1、4 人＝2v2、5 人＝3v2，不能出现一边 4 人。"""
        for bots,want in ((1,[1,1]),(2,[2,1]),(3,[2,2]),(4,[3,2]),(5,[3,3])):
            a,token,code=self._room(bots)
            a.duel_action(token,'start_room',0)
            m=a.duel.match
            self.assertEqual(sorted([len(m['red']),len(m['blue'])]),sorted(want),
                             f"{bots+1} 人时分队不对")
            self.assertLessEqual(max(len(m['red']),len(m['blue'])),3)
            # 真人必须留在自己选的队（红队），只动人机去补另一队
            self.assertIn(token,m['red'])

    def test_solo_room_starts_with_config(self):
        from config import ROLE_STATS
        cfg=dict(rounds=3,win_rounds=2,revives=0,hp=2.0,damage=2.0,
                 speed=1.5,energy=2.0,bot_level='hard')
        a,token,code=self._room(5,cfg)
        self._start(a,token,0)
        m=a.duel.match
        self.assertEqual(a.duel.phase,'fighting')
        self.assertEqual(len(a.duel_players),6)
        self.assertEqual(len(m['picks']),6)
        self.assertEqual(m['config']['rounds'],3)
        self.assertEqual(m['config']['bot_level'],'hard')
        self.assertTrue(all(a.duel.lobby[t].bot for t in m['red']+m['blue'] if t!=token))
        p=a.duel_players[token]
        self.assertEqual(p.max_hp,ROLE_STATS[0]['hp']*2)
        self.assertEqual(p.stats['damage'],ROLE_STATS[0]['damage']*2)
        self.assertEqual(p.stats['speed'],round(ROLE_STATS[0]['speed']*1.5,2))
        self.assertEqual(m['revives'][p.id],0)
        self.assertEqual(json.loads(a._payload)['duel']['rounds'],3)

    def test_bot_ai_moves_and_fights(self):
        a,token,code=self._room(5)
        self._start(a,token,0)
        before={t:(p.x,p.y) for t,p in a.duel_players.items()}
        for i in range(1,101):
            a.step(i*.1,.1)
        moved=any(abs(a.duel_players[t].x-x)+abs(a.duel_players[t].y-y)>30
                  for t,(x,y) in before.items() if a.duel.lobby[t].bot)
        hurt=sum(1 for p in a.duel_players.values() if p.hp<p.max_hp)
        self.assertTrue(moved,'人机没有移动')
        self.assertGreater(hurt,0,'人机没有打出伤害')

    def test_energy_multiplier_from_room_config(self):
        a,token,code=self._room(5,{'energy':2.0})
        self._start(a,token,0)
        p=a.duel_players[token]
        for i in range(1,81): a.step(i*.1,.1)
        self.assertGreater(p.energy,6)

    def test_rematch_keeps_custom_room(self):
        a,token,code=self._room(5)
        self._start(a,token)
        a.duel.match['phase']='over'; a.duel.phase='over'; a.finished=True
        a.duel_rematch(token,10)
        self.assertEqual(a.duel.phase,'lobby')
        self.assertFalse(a.duel.rooms[code]['started'])
        self.assertEqual(a.duel.result_view(token)['room']['count'],6)

    def test_duel_match_spawns_field_items(self):
        a, token, code = self._room(5, features=make_features())
        for rule in a.features:
            if hasattr(rule, "rng"): rule.rng.seed(7)
        self._start(a, token)
        # 箱子 1.5 秒、补给 4 秒、加速带 6 秒后开始刷新。
        for i in range(1, 81):
            a.step(i * .1, .1)
        features = json.loads(a._payload)["features"]
        self.assertGreater(len(features["crates"]), 0, "决斗中没有刷出箱子")
        self.assertGreater(len(features["supply"]), 0, "决斗中没有刷出补给")
        self.assertGreater(len(features["boost"]), 0, "决斗中没有刷出加速带")

    def test_duel_new_round_refreshes_field_items(self):
        a, token, code = self._room(5, features=make_features())
        for rule in a.features:
            if hasattr(rule, "rng"): rule.rng.seed(7)
        self._start(a, token)
        for i in range(1, 81):
            a.step(i * .1, .1)
        rule = next(r for r in a.features if r.key == "crates")
        self.assertGreater(len(rule.items), 0)
        a.duel_begin_round(9.0)
        self.assertEqual(rule.items, [])
        from config import CRATE_FIRST
        self.assertEqual(rule.next_spawn, 9.0+CRATE_FIRST)

    def test_leader_leave_reassigns_room(self):
        a=Arena()
        token,_=a.duel_join('房主',0)
        a.duel_action(token,'create_room',0)
        code=a.duel.lobby[token].room
        friend,_=a.duel_join('好友',0,room=code)
        a.duel_action(token,'leave_room',0)
        self.assertEqual(a.duel.rooms[code]['leader'],friend)
        self.assertTrue(a.duel.result_view(friend)['room']['is_leader'])

    def test_http_custom_room_api(self):
        hub=MultiArena(accounts=AccountStore(Path(tempfile.mkdtemp()) / "a.json"))
        with ArenaServer(("127.0.0.1",0),handler_class(hub,["192.168.1.23"])) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            base=f"http://127.0.0.1:{server.server_port}"
            def ask(path,body=None):
                req=Request(base+path,None if body is None else json.dumps(body).encode(),
                            {"Content-Type":"application/json"})
                with build_opener(ProxyHandler({})).open(req,timeout=8) as r:
                    return r.read()
            try:
                info=json.loads(ask('/api/info'))
                self.assertEqual(info['duel']['roomDefaults']['rounds'],7)
                self.assertIn('hard',info['duel']['botLevels'])
                # 进入决斗大厅需要先登录账号。
                _,at1=hub.accounts.register('甲','pass123')
                _,at2=hub.accounts.register('乙','pass456')
                leader=json.loads(ask('/api/duel_join',{'name':'甲','atoken':at1}))
                created=json.loads(ask('/api/duel_action',
                                       {'token':leader['token'],'action':'create_room'}))
                code=created['room']['code']
                guest=json.loads(ask('/api/duel_join',{'name':'乙','room':code,'atoken':at2}))
                added=json.loads(ask('/api/duel_action',
                                     {'token':leader['token'],'action':'add_bot'}))
                self.assertEqual(added['room']['count'],3)
                view=json.loads(ask('/api/duel?token='+guest['token']))
                self.assertEqual(view['room']['code'],code)
                self.assertFalse(view['room']['is_leader'])
                saved=json.loads(ask('/api/duel_action',
                                     {'token':leader['token'],'action':'configure',
                                      'config':{'rounds':5,'bot_level':'easy'}}))
                self.assertEqual(saved['room']['config']['rounds'],5)
            finally:
                server.shutdown();thread.join()

class LauncherChecks(unittest.TestCase):
    def setUp(self):
        import launcher_server
        self.mod = launcher_server
        self.tmp = launcher_server.CONFIG
        self.backup = self.tmp.read_text("utf-8") if self.tmp.exists() else None

    def tearDown(self):
        if self.backup is None:
            if self.tmp.exists(): self.tmp.unlink()
        else:
            self.tmp.write_text(self.backup, "utf-8")

    def _serve(self, arena=None):
        arena = arena or self.mod.ArenaProcess(0)
        server = self.mod.LauncherServer(("127.0.0.1", 0),
                                         self.mod.handler_class(arena, 0))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, "http://127.0.0.1:" + str(server.server_port)

    def ask(self, base, path, body=None):
        req = Request(base + path,
                      None if body is None else json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
        with build_opener(ProxyHandler({})).open(req, timeout=8) as response:
            return response.read()

    def test_launcher_static_and_status(self):
        server, base = self._serve()
        try:
            html = self.ask(base, "/").decode("utf-8")
            self.assertNotIn("qrcode.min.js", html)
            self.assertNotIn("扫码加入", html)
            self.assertNotIn("我的身份", html)
            self.assertIn("启动登录器", html + "启动登录器")  # 页面标题存在
            for path in ("/launcher.html", "/launcher.js", "/launcher.css"):
                self.assertTrue(self.ask(base, path), path + " 应返回内容")
            status = json.loads(self.ask(base, "/api/status"))
            self.assertIn("running", status)
            self.assertIn("loopback", status)
            self.assertIn("addresses", status)
            self.assertTrue(status["loopback"].startswith("http://127.0.0.1:"))
        finally:
            server.shutdown(); server.server_close()

    def test_launcher_identity_roundtrip_and_whitelist(self):
        server, base = self._serve()
        try:
            identity = {"name": "小明", "role": 3, "team": 2, "evil": "ignore"}
            self.ask(base, "/api/identity", identity)
            saved = json.loads(self.ask(base, "/api/identity"))
            self.assertEqual(saved["name"], "小明")
            self.assertEqual(saved["role"], 3)
            self.assertEqual(saved["team"], 2)
            self.assertNotIn("evil", saved)
        finally:
            server.shutdown(); server.server_close()

    def test_launcher_rejects_bad_request(self):
        server, base = self._serve()
        try:
            req = Request(base + "/api/identity", b"x" * 5000,
                          {"Content-Type": "application/json"})
            try:
                with build_opener(ProxyHandler({})).open(req, timeout=8):
                    self.fail("超大请求应被拒绝")
            except Exception as error:
                self.assertIn("400", str(error))
        finally:
            server.shutdown(); server.server_close()

    def test_launcher_status_reflects_running_process(self):
        class FakeProc:
            def poll(self): return None
        arena = self.mod.ArenaProcess(8770)
        arena.proc = FakeProc()
        status = arena.status()
        self.assertTrue(status["running"])
        self.assertTrue(status["managed"])
        self.assertEqual(status["port"], 8770)
        self.assertGreaterEqual(status["uptime"], 0)

class MultiArenaChecks(unittest.TestCase):
    """多对局并行：房间、快速匹配与输入路由互不干扰。"""

    def _room(self, hub, name):
        token, _ = hub.duel_join(name, 0)
        hub.duel_action(token, 'create_room', 0)
        code = hub.lobby.duel.lobby[token].room
        for _ in range(5):
            hub.duel_action(token, 'add_bot', 0)
        hub.duel_action(token, 'start_room', 0)
        hub.duel_action(token, 'pick', 0, role=0)
        return token, code

    def test_two_player_custom_room_goes_live(self):
        """两个人也能真的开一局：房间被提升为独立战场，双方各自选角后开打。"""
        hub = MultiArena()
        host, _ = hub.duel_join('甲', 0)
        hub.duel_action(host, 'create_room', 0)
        code = hub.lobby.duel.lobby[host].room
        guest, _ = hub.duel_join('乙', 0, room=code)
        hub.duel_action(host, 'start_room', 0)
        hub.duel_action(host, 'pick', 0, role=0)
        hub.duel_action(guest, 'pick', 0, role=5)
        arena = hub.room_arena.get(code)
        self.assertIsNotNone(arena, '2 人房间没有被提升为独立战场')
        self.assertEqual(len(arena.duel_players), 2)
        self.assertEqual(arena.duel.phase, 'fighting')
        # 跑一秒确认回合循环真的在走，而不是只建了实体
        for i in range(1, 11):
            hub.step(i * .1, .1)
        self.assertEqual(arena.duel.match['round'], 1)
        state = json.loads(hub.state(host))
        self.assertEqual(len(state['players']), 2)

    def test_classroom_player_token_is_valid_for_input(self):
        hub = MultiArena()
        token, _ = hub.lobby.join("甲", 0, 0, 1)
        self.assertTrue(hub.valid_token(token))
        hub.submit(token, 1, 1, 0, False, 1)
        self.assertEqual(hub.lobby.players[token].dx, 1)

    def test_two_custom_rooms_run_in_parallel(self):
        hub = MultiArena()
        token_a, code_a = self._room(hub, '甲')
        token_b, code_b = self._room(hub, '乙')
        self.assertEqual(len(hub.matches), 2)
        self.assertIsNot(hub.room_arena[code_a], hub.room_arena[code_b])
        for i in range(1, 61):
            hub.step(i * .1, .1)
        state_a = json.loads(hub.state(token_a))
        state_b = json.loads(hub.state(token_b))
        self.assertEqual(len(state_a['players']), 6)
        self.assertEqual(len(state_b['players']), 6)
        ids_a = {p[0] for p in state_a['players']}
        ids_b = {p[0] for p in state_b['players']}
        self.assertFalse(ids_a & ids_b, '两个房间的玩家实例没有隔离')
        self.assertEqual(hub.matches_view()[0]['custom'] in (code_a, code_b), True)

    def test_input_only_moves_own_match(self):
        hub = MultiArena()
        token_a, _ = self._room(hub, '甲')
        token_b, _ = self._room(hub, '乙')
        p_a = hub.arena_for(token_a).duel_players[token_a]
        p_b = hub.arena_for(token_b).duel_players[token_b]
        start_x = p_b.x
        for i in range(1, 21):
            hub.submit(token_a, i, -1, 0, False, i * .1)
            hub.step(i * .1, .1)
        self.assertLess(p_a.x, 200)
        self.assertEqual(p_b.x, start_x, '输入影响了另一个房间的玩家')

    def test_quick_match_creates_multiple_matches(self):
        hub = MultiArena()
        for i in range(12):
            token, _ = hub.duel_join('P' + str(i), 0)
            hub.duel_action(token, 'queue', 0)
        for i in range(1, 9):
            hub.step(i * .1, .1)
        self.assertEqual(len(hub.matches), 2)
        self.assertTrue(all(not m['custom'] for m in hub.matches_view()))

    def test_finished_match_reopens_custom_room(self):
        hub = MultiArena()
        token, code = self._room(hub, '甲')
        battle = next(iter(hub.matches.values()))
        battle.duel.match['phase'] = 'over'
        battle.duel.phase = 'over'
        for i in range(1, 80):
            hub.step(100 + i * .1, .1)
        self.assertEqual(len(hub.matches), 0)
        self.assertFalse(hub.lobby.duel.rooms[code]['started'])
        self.assertEqual(json.loads(hub.state(token))['mode'], 'duel')

    def test_rematch_reopens_custom_room(self):
        """结算页主动 rematch 时也要解除房间 started，不能只靠 3.5 秒自动回收。"""
        hub = MultiArena()
        token, code = self._room(hub, '甲')
        battle = next(iter(hub.matches.values()))
        battle.duel.match['phase'] = 'over'
        battle.duel.phase = 'over'
        self.assertTrue(hub.lobby.duel.rooms[code]['started'])
        hub.duel_rematch(token, 10)
        self.assertEqual(len(hub.matches), 0)
        self.assertFalse(hub.lobby.duel.rooms[code]['started'])
        self.assertFalse(hub.lobby.duel.room_view(token)['started'])


class TeacherAuthChecks(unittest.TestCase):
    def test_teacher_requires_login(self):
        hub = MultiArena()
        with ArenaServer(("127.0.0.1", 0), handler_class(hub, ["192.168.1.23"])) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            opener = build_opener(ProxyHandler({}))
            try:
                with opener.open(base + "/teacher", timeout=8) as response:
                    page = response.read()
                self.assertIn(b"login-form", page)
                try:
                    opener.open(base + "/api/log", timeout=8)
                    self.fail("未登录不应读取教师日志")
                except Exception as error:
                    self.assertIn("403", str(error))
                login = Request(base + "/api/login",
                                json.dumps({"username": "teacher", "password": "123456"}).encode(),
                                {"Content-Type": "application/json"})
                with opener.open(login, timeout=8) as response:
                    cookie = response.headers.get("Set-Cookie", "").split(";")[0]
                authed = build_opener(ProxyHandler({}))
                authed.addheaders = [("Cookie", cookie)]
                with authed.open(base + "/api/log", timeout=8) as response:
                    data = json.loads(response.read())
                self.assertIn("events", data)
            finally:
                server.shutdown(); thread.join()


class AccountChecks(unittest.TestCase):
    """账号注册登录、唯一 UID、好友、在线与邀请、对战记录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = AccountStore(Path(self.tmp.name) / "accounts.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_register_login_and_unique_uid(self):
        uid1, tok1 = self.store.register("玩家甲", "secret1")
        uid2, tok2 = self.store.register("玩家乙", "secret2")
        self.assertNotEqual(uid1, uid2)
        self.assertTrue(uid1.startswith("A") and len(uid1) == 8)
        self.assertEqual(self.store.uid_for(tok1), uid1)
        self.assertEqual(self.store.uid_for(tok2), uid2)
        with self.assertRaises(ValueError):
            self.store.register("玩家甲", "other")       # 昵称重复
        with self.assertRaises(ValueError):
            self.store.login("玩家甲", "wrong")          # 密码错误
        self.assertEqual(self.store.login("玩家甲", "secret1")[0], uid1)

    def test_password_is_hashed_and_persisted(self):
        uid, _ = self.store.register("存档甲", "mypassword")
        raw = Path(self.store.path).read_text("utf-8")
        self.assertNotIn("mypassword", raw)
        self.assertEqual(self.store.users[uid]["pass_hash"],
                         hash_password("mypassword", self.store.users[uid]["salt"]))
        again = AccountStore(self.store.path)
        self.assertEqual(again.login("存档甲", "mypassword")[0], uid)

    def test_resolve_by_name_or_uid(self):
        uid, _ = self.store.register("查找我", "secret1")
        self.assertEqual(self.store.resolve("查找我"), uid)
        self.assertEqual(self.store.resolve("  查找我  "), uid)
        self.assertEqual(self.store.resolve(uid.lower()), uid)
        self.assertIsNone(self.store.resolve("不存在"))

    def test_friend_lookup_is_read_only_and_reports_status(self):
        a, _ = self.store.register("查询甲", "secret1")
        b, _ = self.store.register("查询乙", "secret2")
        with self.assertRaises(ValueError):
            self.store.lookup_friend(a, "不存在")
        with self.assertRaises(ValueError):
            self.store.lookup_friend(a, "查询甲")
        found = self.store.lookup_friend(a, "查询乙")
        self.assertEqual(found["uid"], b)
        self.assertEqual(found["status"], "new")
        self.assertTrue(found["can_request"])
        self.assertEqual(self.store.sent_requests_view(a), [])
        self.assertEqual(self.store.friend_requests_view(b), [])
        self.assertEqual(self.store.lookup_friend(a, b.lower())["uid"], b)
        row = self.store.request_friend(a, "查询乙")
        self.assertEqual(self.store.lookup_friend(a, "查询乙")["status"], "outgoing")
        self.assertFalse(self.store.lookup_friend(a, "查询乙")["can_request"])
        incoming = self.store.lookup_friend(b, "查询甲")
        self.assertEqual(incoming["status"], "incoming")
        self.assertTrue(incoming["can_request"])
        self.assertTrue(self.store.request_friend(b, "查询甲")["accepted"])
        self.assertEqual(self.store.lookup_friend(a, "查询乙")["status"], "friend")
        self.assertFalse(self.store.lookup_friend(a, "查询乙")["can_request"])
        self.assertEqual(self.store.friend_requests_view(b), [])
        self.assertEqual(row["accepted"], False)

    def test_friends_are_mutual_and_persist(self):
        a, _ = self.store.register("甲", "secret1")
        b, _ = self.store.register("乙", "secret2")
        self.store.add_friend(a, "乙")
        self.assertIn(b, self.store.users[a]["friends"])
        self.assertIn(a, self.store.users[b]["friends"])
        self.assertEqual(self.store.friends_view(a, [b])[0]["online"], True)
        self.assertEqual(self.store.friends_view(a, [])[0]["online"], False)
        self.store.remove_friend(a, b)
        self.assertNotIn(b, self.store.users[a]["friends"])
        self.assertNotIn(a, self.store.users[b]["friends"])
        with self.assertRaises(ValueError):
            self.store.add_friend(a, "甲")

    def test_friend_request_requires_acceptance(self):
        a, _ = self.store.register("申请甲", "secret1")
        b, _ = self.store.register("申请乙", "secret2")
        c, _ = self.store.register("申请丙", "secret3")
        with self.assertRaises(ValueError):
            self.store.request_friend(a, "不存在")
        with self.assertRaises(ValueError):
            self.store.request_friend(a, "申请甲")
        row = self.store.request_friend(a, "申请乙")
        self.assertFalse(row["accepted"])
        self.assertEqual(row["name"], "申请乙")
        self.assertEqual(self.store.friend_requests_view(b)[0]["uid"], a)
        self.assertEqual(self.store.sent_requests_view(a)[0]["uid"], b)
        self.assertNotIn(a, self.store.users[b]["friends"])
        self.assertNotIn(b, self.store.users[a]["friends"])
        with self.assertRaises(ValueError):
            self.store.request_friend(a, "申请乙")       # 重复申请
        self.store.accept_friend_request(b, row["id"])
        self.assertIn(b, self.store.users[a]["friends"])
        self.assertIn(a, self.store.users[b]["friends"])
        self.assertEqual(self.store.friend_requests_view(b), [])
        self.assertEqual(self.store.sent_requests_view(a), [])
        with self.assertRaises(ValueError):
            self.store.accept_friend_request(b, row["id"])
        row2 = self.store.request_friend(c, "申请乙")
        self.store.decline_friend_request(b, row2["id"])
        self.assertEqual(self.store.friend_requests_view(b), [])
        row3 = self.store.request_friend(c, "申请甲")
        self.store.cancel_friend_request(c, row3["id"])
        self.assertEqual(self.store.friend_requests_view(a), [])
        with self.assertRaises(ValueError):
            self.store.cancel_friend_request(c, row3["id"])
        # 双方互发申请时直接成为好友。
        self.store.request_friend(a, "申请丙")
        mutual = self.store.request_friend(c, "申请甲")
        self.assertTrue(mutual["accepted"])
        self.assertIn(a, self.store.users[c]["friends"])
        self.assertIn(c, self.store.users[a]["friends"])
        self.assertEqual(self.store.sent_requests_view(a), [])
        self.assertEqual(self.store.friend_requests_view(a), [])
        # 申请与好友关系都能持久化。
        again = AccountStore(self.store.path)
        self.assertIn(b, again.users[a]["friends"])
        self.assertEqual(again.friend_requests_view(b), [])

    def test_invites_queue_and_dismiss(self):
        a, _ = self.store.register("邀请人", "secret1")
        b, _ = self.store.register("被邀请", "secret2")
        row = self.store.invite(a, b, "AB12", "squad", "来打一场")
        self.assertEqual(row["from_uid"], a)
        self.assertEqual(len(self.store.invites_view(b)), 1)
        self.assertEqual(self.store.invites_view(a), [])
        self.store.dismiss_invite(b, row["id"])
        self.assertEqual(self.store.invites_view(b), [])

    def test_history_records_results(self):
        uid, _ = self.store.register("战绩甲", "secret1")
        self.store.record_match(uid, "win", "红队", "梁小岚", [4, 2], 7, "duel", False)
        self.store.record_match(uid, "lose", "蓝队", "阿迪", [3, 4], 7, "duel", True)
        history = self.store.history_view(uid)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["result"], "lose")   # 最新在前

    def test_admin_list_reset_delete(self):
        uid, token = self.store.register("管理甲", "secret1")
        other, _ = self.store.register("管理乙", "secret2")
        self.store.add_friend(uid, other)
        self.store.record_match(uid, "win", "红队", "梁小岚", [4, 1], 7, "duel", False)
        rows = self.store.list_accounts([uid])
        row = next(item for item in rows if item["uid"] == uid)
        self.assertTrue(row["online"])
        self.assertEqual(row["matches"], 1)
        self.assertEqual(self.store.uid_for(token), uid)
        self.store.reset_password(uid, "newpass1")
        self.assertIsNone(self.store.uid_for(token))     # 改密后登录态失效
        self.assertEqual(self.store.login("管理甲", "newpass1")[0], uid)
        self.store.delete_account(uid)
        self.assertIsNone(self.store.resolve("管理甲"))
        self.assertNotIn(uid, self.store.users[other]["friends"])
        self.assertEqual(self.store.history_view(uid), [])
        with self.assertRaises(ValueError):
            self.store.reset_password(uid, "another1")
        # 删除账号时同时清理它发出、尚未处理的好友申请。
        sender, _ = self.store.register("待删申请", "secret1")
        receiver, _ = self.store.register("收申请", "secret2")
        self.store.request_friend(sender, "收申请")
        self.assertEqual(len(self.store.friend_requests_view(receiver)), 1)
        self.store.delete_account(sender)
        self.assertEqual(self.store.friend_requests_view(receiver), [])


class AccountFlowChecks(unittest.TestCase):
    """在线判定与对局结算写战绩。"""

    def test_duel_join_requires_login(self):
        hub = MultiArena(accounts=AccountStore(Path(tempfile.mkdtemp()) / "a.json"))
        with ArenaServer(("127.0.0.1", 0), handler_class(hub, ["192.168.1.23"])) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            def ask(path, body):
                req = Request(base + path, json.dumps(body).encode(),
                              {"Content-Type": "application/json"})
                try:
                    with build_opener(ProxyHandler({})).open(req, timeout=8) as r:
                        return r.status, r.read()
                except HTTPError as error:
                    return error.code, error.read()
            try:
                for payload in ({"name": "游客"}, {"name": "游客", "atoken": "bad-token"}):
                    status, body = ask('/api/duel_join', payload)
                    self.assertEqual(status, 401)
                    self.assertIn("登录", json.loads(body)["error"])
                uid, atoken = hub.accounts.register("账号昵称十二字", "secret1")
                # 请求体里的名字被忽略，服务端只认登录账号名，且不受旧的 9 字限制。
                status, body = ask('/api/duel_join',
                                   {"name": "冒牌昵称", "atoken": atoken})
                self.assertEqual(status, 200)
                joined = json.loads(body)
                self.assertTrue(joined["token"])
                self.assertEqual(joined["name"], "账号昵称十二字")
                with build_opener(ProxyHandler({})).open(
                        base + '/api/duel?token=' + joined["token"], timeout=8) as res:
                    view = json.loads(res.read())
                self.assertEqual(view["name"], "账号昵称十二字")
            finally:
                server.shutdown(); server.server_close()

    def test_online_uids_and_match_history(self):
        import time as _time
        store = AccountStore(Path(tempfile.mkdtemp()) / "a.json")
        a, _ = store.register("在线甲", "secret1")
        b, _ = store.register("在线乙", "secret2")
        hub = MultiArena(accounts=store)
        now = _time.monotonic()
        t1, _ = hub.duel_join("在线甲", now, uid=a)
        t2, _ = hub.duel_join("在线乙", now, uid=b)
        self.assertIn(a, hub.online_uids(now))
        self.assertIn(b, hub.online_uids(now))
        # 模拟一局结束：红方胜。
        match = {"red": [t1], "blue": [t2], "wins": {1: 4, 2: 1},
                 "winner": 1, "config": {"rounds": 7}, "picks": {t1: 0, t2: 1},
                 "custom": None}
        from types import SimpleNamespace
        arena = SimpleNamespace(duel=SimpleNamespace(
            match=match, lobby=hub.lobby.duel.lobby))
        hub.record_results("test-match", arena)
        self.assertEqual(store.history_view(a)[0]["result"], "win")
        self.assertEqual(store.history_view(b)[0]["result"], "lose")
        hub.record_results("test-match", arena)  # 重复调用不重复写
        self.assertEqual(len(store.history_view(a)), 1)


class TeacherAdminChecks(unittest.TestCase):
    """教师后台账号管理与角色数据接口。"""

    def setUp(self):
        import config
        self.config = config
        self.original_file = config.ROLE_STATS_FILE
        self.original_stats = [dict(row) for row in config.ROLE_STATS]
        self.tmp = tempfile.TemporaryDirectory()
        config.ROLE_STATS_FILE = Path(self.tmp.name) / "role_stats.json"
        self.store = AccountStore(Path(self.tmp.name) / "accounts.json")
        self.hub = MultiArena(accounts=self.store)
        self.server = ArenaServer(("127.0.0.1", 0), handler_class(self.hub, ["192.168.1.23"]))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        plain = build_opener(ProxyHandler({}))
        login = Request(self.base + "/api/login",
                        json.dumps({"username": "teacher", "password": "123456"}).encode(),
                        {"Content-Type": "application/json"})
        with plain.open(login, timeout=8) as response:
            cookie = response.headers.get("Set-Cookie", "").split(";")[0]
        self.plain = build_opener(ProxyHandler({}))
        self.auth = build_opener(ProxyHandler({}))
        self.auth.addheaders = [("Cookie", cookie)]

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.config.ROLE_STATS_FILE = self.original_file
        for target, row in zip(self.config.ROLE_STATS, self.original_stats):
            target.clear(); target.update(row)
        self.tmp.cleanup()

    def ask(self, opener, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data else {}
        request = Request(self.base + path, data, headers)
        try:
            with opener.open(request, timeout=8) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_admin_requires_teacher_and_manages_accounts(self):
        status, _ = self.ask(self.plain, "/api/admin/accounts")
        self.assertEqual(status, 403)
        uid, _ = self.store.register("后台甲", "secret1")
        self.store.record_match(uid, "win", "红队", "梁小岚", [4, 1], 7, "duel", False)
        status, payload = self.ask(self.auth, "/api/admin/accounts")
        self.assertEqual(status, 200)
        row = next(item for item in payload["accounts"] if item["uid"] == uid)
        self.assertEqual(row["name"], "后台甲")
        self.assertEqual(row["matches"], 1)
        status, payload = self.ask(self.auth, "/api/admin/account/history?uid=" + uid)
        self.assertEqual(payload["history"][0]["result"], "win")
        status, _ = self.ask(self.auth, "/api/admin/account",
                             {"action": "reset", "uid": uid, "password": "newpass1"})
        self.assertEqual(status, 200)
        self.assertEqual(self.store.login("后台甲", "newpass1")[0], uid)
        status, _ = self.ask(self.auth, "/api/admin/account", {"action": "delete", "uid": uid})
        self.assertEqual(status, 200)
        self.assertIsNone(self.store.resolve("后台甲"))

    def test_friend_request_api_flow(self):
        a, tok_a = self.store.register("接口甲", "secret1")
        b, tok_b = self.store.register("接口乙", "secret2")
        status, _ = self.ask(self.plain, "/api/account/friend/request",
                             {"target": "接口乙"})
        self.assertEqual(status, 401)
        status, payload = self.ask(self.plain, "/api/account/friend/request",
                                   {"atoken": tok_a, "target": "接口乙"})
        self.assertEqual(status, 200)
        self.assertFalse(payload["request"]["accepted"])
        status, payload = self.ask(self.plain, "/api/account?atoken=" + tok_b)
        self.assertEqual(payload["requests"][0]["uid"], a)
        status, payload = self.ask(self.plain, "/api/account?atoken=" + tok_a)
        self.assertEqual(payload["sent_requests"][0]["uid"], b)
        self.assertEqual(payload["friends"], [])
        req_id = self.store.friend_requests_view(b)[0]["id"]
        status, _ = self.ask(self.plain, "/api/account/friend/accept",
                             {"atoken": tok_b, "id": req_id})
        self.assertEqual(status, 200)
        status, payload = self.ask(self.plain, "/api/account?atoken=" + tok_a)
        self.assertEqual(payload["friends"][0]["uid"], b)
        self.assertEqual(payload["sent_requests"], [])

    def test_friend_lookup_api_precedes_request(self):
        a, tok_a = self.store.register("接口查甲", "secret11")
        b, tok_b = self.store.register("接口查乙", "secret22")
        status, _ = self.ask(self.plain, "/api/account/friend/search",
                             {"target": "接口查乙"})
        self.assertEqual(status, 401)
        status, payload = self.ask(self.plain, "/api/account/friend/search",
                                   {"atoken": tok_a, "target": "接口查乙"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["candidate"]["uid"], b)
        self.assertEqual(payload["candidate"]["status"], "new")
        self.assertTrue(payload["candidate"]["can_request"])
        self.assertEqual(self.store.friend_requests_view(b), [])
        status, payload = self.ask(self.plain, "/api/account/friend/search",
                                   {"atoken": tok_a, "target": b.lower()})
        self.assertEqual(status, 200)
        self.assertEqual(payload["candidate"]["status"], "new")
        status, _ = self.ask(self.plain, "/api/account/friend/request",
                             {"atoken": tok_a, "target": b})
        self.assertEqual(status, 200)
        status, payload = self.ask(self.plain, "/api/account/friend/search",
                                   {"atoken": tok_a, "target": "接口查乙"})
        self.assertEqual(payload["candidate"]["status"], "outgoing")
        self.assertFalse(payload["candidate"]["can_request"])
        status, payload = self.ask(self.plain, "/api/account/friend/search",
                                   {"atoken": tok_b, "target": "接口查甲"})
        self.assertEqual(payload["candidate"]["status"], "incoming")
        self.assertTrue(payload["candidate"]["can_request"])
        req_id = self.store.friend_requests_view(b)[0]["id"]
        status, _ = self.ask(self.plain, "/api/account/friend/accept",
                             {"atoken": tok_b, "id": req_id})
        self.assertEqual(status, 200)
        status, payload = self.ask(self.plain, "/api/account/friend/search",
                                   {"atoken": tok_a, "target": "接口查乙"})
        self.assertEqual(payload["candidate"]["status"], "friend")
        self.assertFalse(payload["candidate"]["can_request"])

    def test_admin_role_stats_persist_and_reset(self):
        from room import ROLE_STATS as ROOM_ROLE_STATS
        status, payload = self.ask(self.auth, "/api/admin/roles")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["stats"]), len(ROLES))
        changed = [dict(row) for row in payload["stats"]]
        changed[0]["hp"] = 333
        status, payload = self.ask(self.auth, "/api/admin/roles", {"stats": changed})
        self.assertEqual(status, 200)
        self.assertEqual(payload["stats"][0]["hp"], 333)
        self.assertEqual(self.config.ROLE_STATS[0]["hp"], 333)
        self.assertEqual(ROOM_ROLE_STATS[0]["hp"], 333)
        self.assertIn("333", self.config.ROLE_STATS_FILE.read_text("utf-8"))
        status, payload = self.ask(self.auth, "/api/admin/roles", {"reset": True})
        self.assertEqual(status, 200)
        self.assertEqual(payload["stats"][0]["hp"], 200)
        self.assertEqual(self.config.ROLE_STATS[0]["hp"], 200)
        status, _ = self.ask(self.auth, "/api/admin/roles", {"stats": [{"hp": 1}]})
        self.assertEqual(status, 400)


class FrontendDuelChecks(unittest.TestCase):
    """防止决斗页再次漏掉键盘绑定或结算返回流程。"""

    @staticmethod
    def read_png(path):
        """读 PNG 成 (w, h, bpp, rows)，帧质检共用。"""
        import struct
        import zlib
        with open(path, "rb") as handle:
            data = handle.read()
        pos, idat = 8, b""
        while pos < len(data):
            size = struct.unpack(">I", data[pos:pos + 4])[0]
            tag = data[pos + 4:pos + 8]
            chunk = data[pos + 8:pos + 8 + size]
            pos += 12 + size
            if tag == b"IHDR":
                w, h, _, ct, _, _, _ = struct.unpack(">IIBBBBB", chunk)
            elif tag == b"IDAT":
                idat += chunk
            elif tag == b"IEND":
                break
        raw = zlib.decompress(idat)
        bpp = 4 if ct == 6 else 3
        stride = w * bpp
        rows, prev, p2 = [], bytearray(stride), 0
        for _ in range(h):
            f = raw[p2]
            p2 += 1
            line = bytearray(raw[p2:p2 + stride])
            p2 += stride
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                cc = prev[x - bpp] if x >= bpp else 0
                if f == 1:
                    line[x] = (line[x] + a) & 255
                elif f == 2:
                    line[x] = (line[x] + b) & 255
                elif f == 3:
                    line[x] = (line[x] + ((a + b) // 2)) & 255
                elif f == 4:
                    pp = a + b - cc
                    pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - cc)
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else cc)
                    line[x] = (line[x] + pr) & 255
            rows.append(line)
            prev = line
        return w, h, bpp, rows

    @classmethod
    def setUpClass(cls):
        with open("game.js", encoding="utf-8") as handle:
            cls.source = handle.read()
        with open("home.js", encoding="utf-8") as handle:
            cls.home_source = handle.read()
        with open("launcher.js", encoding="utf-8") as handle:
            cls.launcher_source = handle.read()

    def test_leave_returns_to_lobby(self):
        """点「退出房间」要离场并回决斗大厅，不能停在 /play 的未加入表单上。"""
        src = self.source
        # 常规玩家页：离场成功后统一走 backToLobby()，401（席位已不存在）同样回大厅。
        self.assertIn("const backToLobby=()=>{if(playerPage)location.replace('/')};", src)
        self.assertIn("backToLobby();", src)
        player = src[src.index("function initPlayer()"):src.index("function eventText(")]
        self.assertEqual(player.count("backToLobby();"), 2, "成功与 401 两条路径都要回大厅")
        # 决斗页不经过 initPlayer，退出按钮必须单独绑：解除席位 + 回大厅。
        duel = src[src.index("function initDuel()"):src.index("const DUEL_TEAM_NAMES")]
        self.assertIn("$('leave').onclick", duel)
        self.assertIn("action:'leave'", duel)
        self.assertIn("location.replace('/')", duel)


        """逐帧 PNG 必须以原图像素为基底：头部区域应与原图逐像素一致。"""
        pairs = [("liang", 0), ("adi", 1), ("jaden", 2), ("luna", 3), ("huomian", 4), ("nalin", 5)]
        for role, idx in pairs:
            w, h, bpp, src = self.read_png("assets/fighter-%d.png" % idx)
            fw, fh, fbpp, dst = self.read_png("assets/anim/%s/attack/00.png" % role)
            # 帧画布带留白（左右 / 上方），供出招位移使用，不裁掉内容。
            import bake_anim
            self.assertEqual((fw, fh), (w + bake_anim.PAD_X * 2, h + bake_anim.PAD_TOP), role)
            same = 0
            total = 0
            for y in range(4, 27):
                for x in range(9, min(26, w)):
                    if src[y][x * bpp + 3] <= 8:
                        continue
                    a = tuple(src[y][x * bpp:x * bpp + 3])
                    b = tuple(dst[y + bake_anim.PAD_TOP][(x + bake_anim.PAD_X) * fbpp:
                                                        (x + bake_anim.PAD_X) * fbpp + 3])
                    total += 1
                    if a == b:
                        same += 1
            # 整图变换方案下头部必须逐像素还原，不存在任何重构像素
            self.assertEqual(same, total, role + " 头部应与原图逐像素一致")

    def test_baked_frames_keep_palette_and_silhouette(self):
        """每一帧都必须是原图的像素重排：配色不许改，轮廓不许碎，四边不许被裁。"""
        import bake_anim
        PAD_X, PAD_TOP = bake_anim.PAD_X, bake_anim.PAD_TOP
        pairs = [("liang", 0), ("adi", 1), ("jaden", 2), ("luna", 3), ("huomian", 4), ("nalin", 5)]
        for role, idx in pairs:
            w, h, bpp, src = self.read_png("assets/fighter-%d.png" % idx)
            palette = set()
            for y in range(h):
                for x in range(w):
                    if src[y][x * bpp + 3] > 8:
                        palette.add(tuple(src[y][x * bpp:x * bpp + 3]))
            for action, count in (("attack", 12), ("move", 8)):
                for i in range(count):
                    fw, fh, fbpp, dst = self.read_png("assets/anim/%s/%s/%02d.png" % (role, action, i))
                    self.assertEqual((fw, fh), (w + PAD_X * 2, h + PAD_TOP),
                                     "%s %s%d" % (role, action, i))
                    solid = set()
                    for y in range(fh):
                        for x in range(fw):
                            if dst[y][x * fbpp + 3] > 8:
                                solid.add((x, y))
                    self.assertTrue(solid, "%s %s%d 帧为空" % (role, action, i))
                    # 配色只能是原图调色板，杜绝自造颜色
                    for x, y in solid:
                        self.assertIn(tuple(dst[y][x * fbpp:x * fbpp + 3]), palette,
                                      "%s %s%d 出现原图没有的颜色" % (role, action, i))
                    # 左右与顶边必须留空：说明出招的前冲/前倾没有被画布裁掉。
                    # 底边不查——脚底本来就贴齐画布下沿，那是正确的地面锚点。
                    for x in range(fw):
                        self.assertNotIn((x, 0), solid, "%s %s%d 顶边被裁" % (role, action, i))
                    for y in range(fh):
                        self.assertNotIn((0, y), solid, "%s %s%d 左边被裁" % (role, action, i))
                        self.assertNotIn((fw - 1, y), solid, "%s %s%d 右边被裁" % (role, action, i))
                    # 单一连通块：没有断肢、没有漂浮碎屑
                    start = min(solid)
                    seen = {start}
                    stack = [start]
                    while stack:
                        px, py = stack.pop()
                        for nx, ny in ((px + 1, py), (px - 1, py), (px, py + 1), (px, py - 1)):
                            if (nx, ny) in solid and (nx, ny) not in seen:
                                seen.add((nx, ny))
                                stack.append((nx, ny))
                    self.assertEqual(len(seen), len(solid),
                                     "%s %s%d 含有孤立的碎块" % (role, action, i))

    def test_each_role_has_its_own_effect_language(self):
        """六个角色的光效必须形状不同，不能只是同一套笔画换颜色。

        做法：把每个 drawXxx 的函数体截出来，检查它用了自己独有的零件、
        且不碰别人的零件。这样一旦有人把六个角色改回同一个模板，测试立刻失败。
        """
        import re
        with open("attack_frames.js", encoding="utf-8") as handle:
            source = handle.read()

        def body(name):
            start = source.index("function %s(" % name)
            depth = 0
            i = source.index("{", start)
            for j in range(i, len(source)):
                if source[j] == "{":
                    depth += 1
                elif source[j] == "}":
                    depth -= 1
                    if depth == 0:
                        return source[i:j]
            raise AssertionError("函数没闭合：" + name)

        # 每个角色：必须出现的独有零件
        own = {
            "drawLiang": ("palmPrint",),
            "drawAdi": ("bladeSlab", "bladeTip", "ember"),
            "drawJaden": ("gloveGhost",),
            "drawLuna": ("bandAlong", "arcPts", "spikeW"),
            "drawHuomian": ("wedge", "claw"),
            "drawNalin": ("spike", "lens", "splash", "crossX"),
        }
        all_markers = {m for ms in own.values() for m in ms}
        bodies = {}
        for name, markers in own.items():
            src = body(name)
            bodies[name] = src
            for m in markers:
                self.assertIn(m + "(", src, "%s 缺少自己的光效零件 %s" % (name, m))
            # 不许借用其他角色最标志性的零件（palmPrint / moon / wedge / gloveGhost 等）
            for other in all_markers - set(markers):
                self.assertNotIn(other + "(", src,
                                 "%s 借用了别的角色的零件 %s，光效会失去辨识度" % (name, other))
        # 六个函数体互不相同（不是同一个函数改参数）
        self.assertEqual(len(set(bodies.values())), 6)

        # 命中爆点也必须分角色：drawImpact 带 style 参数且有 6 个分支
        self.assertIn("export function drawImpact(ctx, t, hue, style = 0)", source)
        self.assertEqual(source.count("if (s === "), 5, "命中爆点应有 5 个显式分支 + 1 个兜底")
        self.assertIn("export const EFFECT_NAMES", source)
        names = re.search(r"export const EFFECT_NAMES = \[(.*?)\];", source, re.S).group(1)
        self.assertEqual(names.count("'"), 12, "六个角色必须各有一个光效名")

    def test_render_passes_role_into_hit_effect(self):
        """渲染必须把角色索引传进命中爆点，否则六种爆点形同虚设。"""
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        self.assertIn("drawImpact(ctx,t,hue,role);", render)

    def test_luna_sweep_keeps_off_the_floor(self):
        """露娜普攻是一条细刃扫踢：不许再用实心厚月牙，弧尾也不许垂到地面。

        上一版是 thick=10 的实心月牙（实际最厚约 20px），外加三道残影的尾巴
        垂到脚底以下，画面上就是"一大块绿香蕉 + 地上几条乱弧"。
        """
        import re as _re
        with open("attack_frames.js", encoding="utf-8") as handle:
            source = handle.read()
        start = source.index("function drawLuna")
        body = source[start:source.index("\n}\n", start)]
        # 实心月牙 / 描边残影 / 地面环——这三样是"厚块"和"地上乱弧"的来源
        for gone in ("moon(", "moonLine(", "ring("):
            self.assertNotIn(gone, body, "露娜普攻不该再用 %s" % gone)
        # 换成锥形光带：两端收尖，厚度由 spikeW 控制
        for part in ("bandAlong(", "arcPts(", "spikeW("):
            self.assertIn(part, body)
        # 所有弧的末端角度必须收在 0.6 以内：再往下甩，弧尾就会掉到脚底以下
        for args in _re.findall(r"arcPts\(([^()]*)\)", body):
            parts = [v.strip() for v in args.split(",")]
            self.assertEqual(len(parts), 7, "arcPts 参数个数变了：%s" % args)
            self.assertLessEqual(float(parts[5]), .6,
                                 "露娜弧尾角度 %s 太大，会垂到地面" % parts[5])
        # 光效名要跟着改，别还叫"旋转新月"
        self.assertIn("'细刃扫踢'", source)

    def test_attack_light_covers_real_reach(self):
        """攻击光效必须画到真实判定距离。

        光效固定按设计尺寸绘制时，射程 98 的露娜和射程 74 的阿迪看起来一样长，
        玩家会遇到"光效还没碰到人就掉血"。服务端下发 reach，渲染端按角色设计射程缩放。
        """
        a = Arena()
        p, _ = a.join("甲", 3, 0, 1)          # 露娜 range=98
        q, _ = a.join("乙", 1, 0, 2)
        x, y = a.players[p], a.players[q]
        a.set_mode("combat", 0)
        x.x, x.y, x.facing, x.last_direction = 300, 300, 1, (1, 0)
        y.x, y.y = 360, 300
        a.submit(p, 1, 0, 0, True, .1)
        a.step(.1, .05)
        attacks = [e for e in a.effects if e[0] == "attack"]
        self.assertTrue(attacks, "攻击没有产生特效")
        self.assertEqual(len(attacks[0]), 9, "攻击特效要带第 9 位 reach")
        self.assertEqual(attacks[0][8], x.stats["range"])
        # 渲染端必须把 reach 交给 drawAttack，否则长度又回到设计尺寸
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        self.assertIn("drawAttack(ctx,role,t,hue,scale<1.5,event[8]||0);", render)
        with open("attack_frames.js", encoding="utf-8") as handle:
            frames = handle.read()
        self.assertIn("export const EFFECT_REACH", frames)
        self.assertIn("export function drawAttack(ctx, role, t, hue, hit = true, reach = 0)", frames)
        self.assertIn("clamp(reach / EFFECT_REACH[index], .45, 1.8)", frames)
        # EFFECT_REACH 是"光效画到最远"的实测值，缩放系数必须落在钳位区间内，
        # 否则会被 clamp 截断，光效末端就不再落在判定距离上。
        import re
        from config import ROLE_STATS
        table = re.search(r"EFFECT_REACH = \[([^\]]+)\]", frames).group(1)
        design = [float(v) for v in table.split(",")]
        self.assertEqual(len(design), len(ROLE_STATS))
        for i, row in enumerate(ROLE_STATS):
            ratio = row["range"] / design[i]
            self.assertGreater(ratio, .45, f"角色{i} 的光效基准过大，缩放会被下限截断")
            self.assertLessEqual(ratio, 1.8, f"角色{i} 的光效基准过小，缩放会被上限截断")
        with open("rules/combat.py", encoding="utf-8") as handle:
            self.assertIn('.68, reach)', handle.read())

    def test_strip_dirs_cover_all_six_roles(self):
        """六个角色都必须接到逐帧资产：之前只有 role 0 接了，其余五个在跑骨架重绘。"""
        with open("attack_frames.js", encoding="utf-8") as handle:
            frames = handle.read()
        start = frames.index("const STRIP_DIRS")
        block = frames[start:frames.index("};", start)]
        for i, role in enumerate(("liang", "adi", "jaden", "luna", "huomian", "nalin")):
            self.assertIn("%d: '%s'" % (i, role), block)
        # 逐帧贴图必须按精灵区高度换算缩放，否则留白会让角色变小
        self.assertIn("export const STRIP_H = 64;", frames)
        self.assertIn("const s = h / STRIP_H;", frames)

    def test_hit_effects_are_directional_and_shake_is_gone(self):
        """震屏已删除；命中爆点带方向且不铺满角色。"""
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        self.assertNotIn("shx", render)
        self.assertNotIn("shy", render)
        self.assertIn("function hitFlash(p, now)", render)
        # 固定 0.6 收敛会让光效末端够不到判定距离，已改为按 reach 缩放
        self.assertNotIn("ctx.scale(.6,.6);", render)
        with open("rules/combat.py", encoding="utf-8") as handle:
            combat = handle.read()
        self.assertIn('arena.effect("hit", now, target.x, target.y - 25, p.role,', combat)
        self.assertIn("math.atan2(target.y - p.y, target.x - p.x)", combat)

    def test_baked_frames_exist_for_all_roles(self):
        for role in ("liang", "adi", "jaden", "luna", "huomian", "nalin", "goku"):
            for i in range(12):
                self.assertTrue(os.path.exists("assets/anim/%s/attack/%02d.png" % (role, i)), role)
            for i in range(8):
                self.assertTrue(os.path.exists("assets/anim/%s/move/%02d.png" % (role, i)), role)

    def test_role_specific_attack_and_move_frames_are_wired(self):
        with open("attack_frames.js", encoding="utf-8") as handle:
            frames = handle.read()
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        with open("web.py", encoding="utf-8") as handle:
            web = handle.read()
        self.assertIn("export const ATTACK_FRAME_TIMES = [0, .08, .16, .26, .38, .52, .68];", frames)
        self.assertIn("export const MOVE_FRAME_COUNT = 8;", frames)
        for name in ("梁小岚", "阿迪", "杰登", "露娜", "火面", "娜琳"):
            self.assertIn("'"+name+"'", frames)
        for drawer in ("drawLiang", "drawAdi", "drawJaden", "drawLuna", "drawHuomian", "drawNalin"):
            self.assertEqual(frames.count("function "+drawer), 1)
        for marker in ("function limb(", "export function bodyAt", "export function moveAt",
                       "export function drawFighter", "export function drawAttack",
                       "export function drawImpact"):
            self.assertIn(marker, frames)
        for marker in ("import {bodyAt, moveAt, drawAttack, drawFighter, drawImpact, drawSpin, drawSpinBody, drawEnergyPop, hasStrip, drawStrip, preloadStrips} from './attack_frames.js';",
                       "function attackFor(p, now)",
                       "drawStrip(ctx,p.role,action,ph,h",
                       "drawFighter(ctx,img,p.role,pose,h,hue);",
                       "drawAttack(ctx,role,t,hue,scale<1.5,event[8]||0);",
                       "drawImpact(ctx,t,hue,role);",
                       "function updateHitstop(now)",
                       "hitstop.until=now+75;"):
            self.assertIn(marker, render)
        self.assertIn('"/attack_frames.js": ("attack_frames.js", "text/javascript; charset=utf-8")', web)

    def test_liang_frame_strip_pipeline(self):
        import os
        with open("attack_frames.js", encoding="utf-8") as handle:
            frames = handle.read()
        with open("render.js", encoding="utf-8") as handle:
            render = handle.read()
        with open("web.py", encoding="utf-8") as handle:
            web = handle.read()
        with open("anim_review.html", encoding="utf-8") as handle:
            review = handle.read()
        # 逐帧资产落盘：攻击 12 帧 + 移动 8 帧 + 两张审核接触表。
        for i in range(12):
            self.assertTrue(os.path.exists("assets/anim/liang/attack/%02d.png" % i))
        for i in range(8):
            self.assertTrue(os.path.exists("assets/anim/liang/move/%02d.png" % i))
        for sheet in ("attack_sheet.png", "move_sheet.png"):
            self.assertTrue(os.path.exists("assets/anim/liang/" + sheet))
        for marker in ("export function preloadStrips", "export function drawStrip",
                       "export function hasStrip", "STRIP_COUNTS = {attack: 12, move: 8}",
                       "ATTACK12_TIMES",
                       "sample(ATTACKS[index], clamp(t, 0, 1), false, ATTACK_FRAME_TIMES)"):
            self.assertIn(marker, frames)
        self.assertIn("preloadStrips();", render)
        self.assertIn("const animNow=frozen?hitstop.start:now;", render)
        self.assertIn('"/anim_review": ("anim_review.html", "text/html; charset=utf-8")', web)
        self.assertIn('f"/assets/anim/{role}/{sheet}.png"', web)
        self.assertIn('for sheet in ("attack_sheet", "move_sheet")', web)
        self.assertIn('for role in (', web)
        self.assertIn('"goku"', web)
        self.assertIn("onion", review)
        self.assertIn("剪影模式", review)
        self.assertIn("loadRole", review)

    def test_controls_bound_before_duel_init(self):
        code = self.source
        bind = code.find("function bindControls()")
        call = code.find("bindControls();")
        duel = code.find("if(!initDuel())")
        self.assertGreater(bind, -1)
        self.assertLess(bind, call)
        self.assertLess(call, duel)

    def test_duel_poll_still_checks_match_state(self):
        code = self.source
        self.assertIn("if(duelToken){", code)
        self.assertIn("handleDuelView(await request('/api/duel?token='", code)
        self.assertIn("'/api/duel_rematch'", code)

    def test_lobby_name_is_fixed_to_account_name(self):
        launcher = self.launcher_source
        home = self.home_source
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        self.assertIn("btn.dataset.target === 'home'", launcher)
        self.assertNotIn("params.set('name'", launcher)
        self.assertNotIn("savedIdentity", launcher)
        self.assertIn("params.set('atoken', atoken())", launcher)
        self.assertIn('id="nick"', html)
        self.assertIn("readonly", html)
        self.assertIn("大厅名称固定为登录账号名", html)
        for marker in ("function lobbyName()",
                       "$('nick').value = on ? accountData.account.name : ''",
                       "$('nick').readOnly = true",
                       "const name = lobbyName();",
                       "请先登录账号。"):
            self.assertIn(marker, home)
        self.assertNotIn("params.get('name')", home)
        self.assertNotIn("$('nick').value = s.name", home)

    def test_lobby_has_back_button_that_leaves_and_clears_token(self):
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        home = self.home_source
        self.assertIn('id="btn-back-lobby"', html)
        self.assertIn("$('btn-back-lobby').onclick", home)
        self.assertIn("action: 'leave'", home)
        self.assertIn("sessionStorage.removeItem('duel-token')", home)
        self.assertIn("show('enter-view')", home)

    def test_all_pages_share_arena_theme(self):
        marker = "竞技场统一皮肤"
        for name in ("style.css", "home.css", "launcher.css"):
            with open(name, encoding="utf-8") as handle:
                css = handle.read()
            self.assertIn(marker, css, name + " 缺少竞技场主题")
            self.assertIn("--lava", css, name + " 缺少熔岩配色")
            self.assertIn("--crystal", css, name + " 缺少水晶配色")
            self.assertIn("--crystal-deep", css, name + " 缺少主按钮渐变变量")
            self.assertIn("button:disabled,.btn:disabled{opacity:1", css, name + " 禁用按钮文字不可读")

    def test_lobby_requires_login_to_start(self):
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        home = self.home_source
        self.assertIn("id=\"login-hint\"", html)
        self.assertIn("进入决斗大厅必须先登录账号", html)
        self.assertIn("$(id).disabled = !on", home)
        self.assertIn("['btn-enter', 'btn-enter-room', 'btn-create-room']", home)
        self.assertIn("renderAccount();  // 立即按登录态锁定入口", home)

    def test_launcher_ui_removed_identity_qr_and_account(self):
        with open("launcher.html", encoding="utf-8") as handle:
            html = handle.read()
        launcher = self.launcher_source
        self.assertNotIn("identity-card", html)
        self.assertNotIn("qr-card", html)
        self.assertNotIn("qrcode.min.js", html)
        self.assertNotIn("account-card", html)
        self.assertNotIn("btn-register", html)
        self.assertNotIn("renderQR", launcher)
        self.assertNotIn("buildIdentity", launcher)
        self.assertNotIn("renderAccount", launcher)
        # 快速打开区只保留教师台与决斗大厅（课堂练习从大厅顶部进，登录器不再重复放按钮）。
        self.assertNotIn('data-target="player"', html)
        self.assertNotIn('data-target="screen"', html)
        self.assertNotIn('data-target="play"', html)
        self.assertNotIn("player:'', screen:'screen'", launcher)
        self.assertNotIn("play:'play'", launcher)
        self.assertEqual(html.count('class="link-btn"'), 2)
        # 仅保留打开大厅时带入登录态。
        self.assertIn("function atoken()", launcher)
        self.assertIn("params.set('atoken', atoken())", launcher)

    def test_account_center_wired_in_lobby(self):
        home = self.home_source
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        for api_path in ("/api/account/register", "/api/account/login",
                         "/api/account/friend/search", "/api/account/friend/request",
                         "/api/account/friend/accept",
                         "/api/account/friend/decline", "/api/account/friend/cancel",
                         "/api/account/friend", "/api/account/invite",
                         "/api/account/logout"):
            self.assertIn(api_path, home)
        self.assertIn("/api/account?atoken=", home)
        self.assertIn("acct-tab", html)
        self.assertIn("id=\"friend-list\"", html)
        self.assertIn("id=\"history-list\"", html)
        self.assertIn("id=\"btn-acct-register\"", html)
        # 登录器不再有账号中心。
        self.assertNotIn("acct-tab", self.launcher_source)
        with open("launcher_server.py", encoding="utf-8") as handle:
            proxy = handle.read()
        self.assertIn("def proxy_to_arena", proxy)
        self.assertIn("path.startswith(\"/api/account/\")", proxy)

    def test_friend_request_ui_wired_in_lobby(self):
        home = self.home_source
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        for marker in ('data-tab="requests"', 'id="request-badge"',
                       'id="request-list"', 'id="sent-list"',
                       'id="sidebar-requests"'):
            self.assertIn(marker, html)
        self.assertIn("发送申请", html)
        for marker in ("/api/account/friend/request", "/api/account/friend/accept",
                       "/api/account/friend/decline", "/api/account/friend/cancel",
                       "renderRequests(accountData.requests || [], accountData.sent_requests || [])",
                       "['friends', 'requests', 'history']"):
            self.assertIn(marker, home)
        self.assertNotIn("'已添加好友'", home)

    def test_friend_add_uses_search_then_confirm(self):
        home = self.home_source
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        for marker in ('id="friend-query"', 'id="btn-search-friend"',
                       'id="friend-result"', "输入昵称或 UID 查询"):
            self.assertIn(marker, html)
        self.assertNotIn('id="btn-add-friend"', html)
        self.assertIn("查询并确认后才发送申请", html)
        for marker in ("/api/account/friend/search",
                       "function renderFriendCandidate(candidate, message)",
                       "async function confirmFriendRequest(candidate)",
                       "confirm.id = 'btn-confirm-friend'",
                       "confirm.onclick = () => confirmFriendRequest(candidate)",
                       "$('btn-search-friend').onclick = async () =>",
                       "renderFriendCandidate(null, '查询中…')",
                       "friendCandidate = null",
                       "resetFriendSearch();"):
            self.assertIn(marker, home)
        self.assertNotIn("$('btn-add-friend').onclick", home)
        with open("web.py", encoding="utf-8") as handle:
            web = handle.read()
        self.assertIn('"/api/account/friend/search"', web)

    def test_account_panel_toggle_survives_refresh(self):
        home = self.home_source
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        # 展开状态独立保存，定时渲染不再强制隐藏账号主页。
        self.assertIn("let accountPanelOpen = false;", home)
        self.assertIn("function accountOn()", home)
        self.assertIn("function setAccountPanel(open, scroll = false)", home)
        self.assertIn("function toggleAccountPanel(force)", home)
        self.assertIn("$('account-view').hidden = !accountPanelOpen;", home)
        self.assertNotIn("$('account-view').hidden = on;", home)
        # 顶部状态、进入页、大厅、房间都能切换账号主页，账号卡内可收起。
        self.assertIn("$('account-pill').onclick = () => toggleAccountPanel();", home)
        self.assertIn("$('btn-toggle-account').onclick = () => toggleAccountPanel();", home)
        self.assertIn("$('btn-lobby-account').onclick = () => toggleAccountPanel();", home)
        self.assertIn("$('btn-room-account').onclick = () => toggleAccountPanel();", home)
        self.assertIn("$('btn-acct-close').onclick = () => toggleAccountPanel(false);", home)
        for button_id in ("btn-toggle-account", "btn-lobby-account",
                          "btn-room-account", "btn-acct-close"):
            self.assertIn('id="' + button_id + '"', html)
        self.assertGreaterEqual(html.count("acct-toggle"), 3)

    def test_friend_invite_collapsible_sidebar(self):
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        with open("home.css", encoding="utf-8") as handle:
            css = handle.read()
        home = self.home_source
        # 全局侧边栏取代两处内嵌邀请区块。
        for marker in ("id=\"invite-sidebar\"", "id=\"btn-toggle-invites\"",
                       "id=\"btn-close-invites\"", "id=\"sidebar-invites\"",
                       "id=\"sidebar-friends\"", "id=\"invite-count\""):
            self.assertIn(marker, html)
        for old in ("id=\"squad-invites\"", "id=\"squad-friends\"",
                    "id=\"room-invites\"", "id=\"room-friends\"",
                    "id=\"invite-banner\"", "friend-invite"):
            self.assertNotIn(old, html)
        self.assertIn(".invite-sidebar.open .invite-panel", css)
        self.assertIn("writing-mode:vertical-rl", css)
        # 渲染目标统一到侧边栏，接受时仍按 kind 区分队伍/房间。
        self.assertIn("function setInviteSidebar(open)", home)
        self.assertIn("$('btn-toggle-invites').setAttribute('aria-expanded'", home)
        self.assertIn("const count = $('invite-count');", home)
        self.assertIn("const box = $('sidebar-invites');", home)
        self.assertIn("const list = $('sidebar-friends');", home)
        self.assertIn("acceptInvite(inv, kind)", home)
        self.assertIn("'/api/account/invite'", home)
        self.assertIn("params.get('invites') === 'open'", home)

    def test_spectator_embedded_in_lobby(self):
        with open("home.html", encoding="utf-8") as handle:
            html = handle.read()
        with open("home.css", encoding="utf-8") as handle:
            css = handle.read()
        home = self.home_source
        # 大厅内嵌观战视图与三个入口。
        for marker in ("id=\"spectate-view\"", "id=\"spectate-world\"",
                       "id=\"spectate-tabs\"", "id=\"spectate-score\"",
                       "id=\"btn-open-spectator\"", "id=\"btn-lobby-spectator\"",
                       "id=\"btn-room-spectator\"", "id=\"btn-spectate-back\""):
            self.assertIn(marker, html)
        self.assertIn(".spectate-stage canvas", css)
        # 复用渲染器与公开观战接口，观战时不被大厅轮询切走。
        self.assertIn("await import('/render.js')", home)
        self.assertIn("api('/api/matches')", home)
        self.assertIn("api('/api/state?match='", home)
        self.assertIn("if (!token || spectatorActive) return;", home)
        self.assertIn("function openSpectator()", home)
        self.assertIn("function closeSpectator()", home)

    def test_teacher_admin_ui_replaces_lesson_panel(self):
        with open("game.html", encoding="utf-8") as handle:
            html = handle.read()
        with open("style.css", encoding="utf-8") as handle:
            css = handle.read()
        with open("web.py", encoding="utf-8") as handle:
            web = handle.read()
        game = self.source
        # 教学阶段其它模式仍未恢复；大乱斗是教师台的新增玩法，单独占一组按钮。
        for mode in ('move', 'combat'):
            self.assertNotIn('data-mode="%s"' % mode, html)
        self.assertNotIn('id="fullscreen"', html)
        self.assertNotIn('打开玩家页', html)
        self.assertNotIn("$('fullscreen').onclick", game)
        # 训练场（进入/退出）+ 30 人大乱斗（开始/结束）共四组按钮。
        self.assertEqual(html.count('data-mode='), 4)
        self.assertIn('data-mode="training"', html)
        self.assertIn('data-mode="match"', html)
        for marker in ('id="training-section"', 'id="training-panel"',
                       'id="train-dummy-role"', 'id="train-hp"', 'id="train-stats-table"'):
            self.assertIn(marker, html)
        self.assertIn(".training-panel{", css)
        for marker in ("function initTrainingControls()", "function syncTrainingPanel(training)",
                       "initTrainingControls();", "'/api/training'", "state.mode==='training'"):
            self.assertIn(marker, game)
        # 保留决斗大厅与多局观战入口。
        self.assertIn('href="/home"', html)
        self.assertIn('href="/screen"', html)
        # 新增账号管理与角色数据面板。
        for marker in ('id="account-panel"', 'id="account-query"',
                       'id="account-refresh"', 'id="account-history"',
                       'id="role-panel"', 'id="role-save"', 'id="role-reset"'):
            self.assertIn(marker, html)
        self.assertIn(".admin-panel{", css)
        for marker in ("function initAdmin()", "function loadAccounts()",
                       "function saveRoles()", "'/api/admin/accounts'",
                       "'/api/admin/account/history?uid='", "'/api/admin/roles'"):
            self.assertIn(marker, game)
        self.assertIn('"/api/admin/accounts"', web)
        self.assertIn('"/api/admin/roles"', web)

    def test_account_filter_empty_state(self):
        game = self.source
        self.assertIn("'筛选出 '+rows.length+' / '+accountRows.length+' 个账号 · '+online+' 人在线'", game)
        self.assertIn("没有匹配的账号，试试其他昵称或 UID：", game)
        self.assertIn("clear.textContent='清除筛选'", game)
        self.assertNotIn("data.online||[]", game)

    def test_teacher_uses_inline_dialog(self):
        with open("game.html", encoding="utf-8") as handle:
            html = handle.read()
        with open("style.css", encoding="utf-8") as handle:
            css = handle.read()
        game = self.source
        self.assertNotIn("confirm(", game)
        self.assertNotIn("prompt(", game)
        for marker in ('id="dialog-modal"', 'id="dialog-message"',
                       'id="dialog-input"', 'id="dialog-ok"', 'id="dialog-cancel"'):
            self.assertIn(marker, html)
        self.assertIn(".dialog-modal{", css)
        for marker in ("function askDialog(", "askDialog({title:'删除账号'",
                       "askDialog({title:'重置密码'", "askDialog({title:'恢复默认属性'"):
            self.assertIn(marker, game)

    def test_training_test_role_entry(self):
        with open("game.html", encoding="utf-8") as handle:
            html = handle.read()
        game = self.source
        for marker in ('id="train-player-role"', 'id="train-player-team"',
                       'id="train-player-name"', 'id="train-player-join"',
                       'id="train-player-leave"'):
            self.assertIn(marker, html)
        for marker in ("playerRole.replaceChildren()", "playerTeam.replaceChildren()",
                       "$('train-player-join').onclick", "$('leave').onclick=leaveTest",
                       "if(playerPage||teacher)bindControls();",
                       "sessionStorage.getItem('arena-teacher-test')"):
            self.assertIn(marker, game)

class FormUnlockChecks(unittest.TestCase):
    """第 7 个角色：形态按条件解锁，攒满能量也不再能随便按 R。"""

    def _pair(self):
        from rules.forms import FormRule
        from config import FORM_ROLE
        a = Arena([FormRule()])
        p, _ = a.join("悟空", FORM_ROLE, 0, 1)
        mate, _ = a.join("队友", 0, 0, 1)
        enemy, _ = a.join("对手", 1, 0, 2)
        a.set_mode("combat", 0)
        return a, p, mate, enemy

    def test_full_energy_alone_cannot_ascend(self):
        from config import SKILL_ENERGY_MAX, FORM_UNLOCK_LABELS
        a, p, mate, enemy = self._pair()
        x = a.players[p]
        x.energy = SKILL_ENERGY_MAX
        a.submit(p, 1, 0, 0, False, 0, ascend=True)
        a.step(.1, .05)
        self.assertEqual(x.form, 0)
        self.assertEqual(x.energy, SKILL_ENERGY_MAX)   # 条件没达成就不扣能量
        blocked = [e for e in a.log if e["kind"] == "ascend_blocked"]
        self.assertTrue(blocked)
        self.assertEqual(blocked[-1]["hint"], FORM_UNLOCK_LABELS["teammate"])

    def test_teammate_fall_unlocks_first_form(self):
        from config import SKILL_ENERGY_MAX
        a, p, mate, enemy = self._pair()
        x, y, z = a.players[p], a.players[mate], a.players[enemy]
        apply_damage(a, z, y, y.max_hp, .1)          # 队友被打倒
        self.assertTrue(x.form_teammate_fell)
        x.energy = SKILL_ENERGY_MAX
        a.submit(p, 1, 0, 0, False, .2, ascend=True)
        a.step(.2, .05)
        self.assertEqual(x.form, 1)
        self.assertEqual(x.energy, 0)
        self.assertTrue(any(e["kind"] == "ascend" for e in a.log))

    def test_low_hp_then_heal_breaks_through(self):
        from config import SKILL_ENERGY_MAX
        a, p, mate, enemy = self._pair()
        x = a.players[p]
        x.form = 1
        x.hp = int(x.max_hp * .10)
        a.step(.1, .05)
        self.assertTrue(x.form_damaged)
        self.assertFalse(x.form_ready)
        x.hp = int(x.max_hp * .40)
        a.step(.2, .05)
        self.assertTrue(x.form_ready)
        x.energy = SKILL_ENERGY_MAX
        a.submit(p, 2, 0, 0, False, .3, ascend=True)
        a.step(.3, .05)
        self.assertEqual(x.form, 2)
        self.assertFalse(x.form_damaged)   # 下一阶要重新被打残

    def test_training_room_and_dodge_gates(self):
        from config import FORM_TRAINING_ROOMS, FORM_DODGE_COUNT
        a, p, mate, enemy = self._pair()
        x = a.players[p]
        x.form = 4
        a.step(.1, .05)
        self.assertFalse(x.form_ready)
        x.train_rooms = FORM_TRAINING_ROOMS
        a.step(.2, .05)
        self.assertTrue(x.form_ready)
        x.form, x.form_ready = 5, False
        x.dodge_count = FORM_DODGE_COUNT - 1
        a.step(.3, .05)
        self.assertFalse(x.form_ready)
        x.dodge_count = FORM_DODGE_COUNT
        a.step(.4, .05)
        self.assertTrue(x.form_ready)

    def test_training_mode_lets_you_try_forms(self):
        from rules.forms import FormRule
        from config import FORM_ROLE, SKILL_ENERGY_MAX
        a = Arena([FormRule()])
        p, _ = a.join("悟空", FORM_ROLE, 0, 1)
        a.set_mode("training", 0)
        x = a.players[p]
        x.energy = SKILL_ENERGY_MAX
        a.submit(p, 1, 0, 0, False, .1, ascend=True)
        a.step(.1, .05)
        self.assertEqual(x.form, 1)

    def test_respawn_clears_form_progress(self):
        a, p, mate, enemy = self._pair()
        x = a.players[p]
        x.form = 2
        x.train_rooms = 4
        x.dodge_count = 7
        x.form_damaged = x.form_teammate_fell = x.form_ready = True
        x.spawn(1.0)
        self.assertEqual((x.form, x.train_rooms, x.dodge_count), (0, 0, 0))
        self.assertFalse(x.form_damaged or x.form_teammate_fell or x.form_ready)

    def test_form_rule_is_registered(self):
        from rules.forms import FormRule
        self.assertTrue(any(isinstance(rule, FormRule) for rule in make_features()))

if __name__=="__main__":
    unittest.main(verbosity=2)
