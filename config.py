import json
import os
from pathlib import Path

WIDTH, HEIGHT, MAX_PLAYERS = 1600, 806, 30
# 节奏调慢：单局从 90s 拉到 120s，否则普攻变慢后一局打不完几套攻防。
MATCH_SECONDS = 120
PLAYER_TIMEOUT = 8.0
PLAYER_SPEED, ATTACK_RADIUS, DAMAGE = 255, 82, 28
ATTACK_COOLDOWN, REJOIN_DELAY, SPAWN_SHIELD = .66, 2.6, 1.4
DASH_DISTANCE, DASH_COOLDOWN = 95, 1.45
SPAWNS = [(175 + 245 * col + (row % 2) * 12, 112 + 145 * row)
          for row in range(5) for col in range(6)]
MODE_LABELS = {"join": "进退房间", "move": "同步移动",
               "combat": "命中练习", "match": "全班对战", "training": "训练场",
               "duel": "3v3 决斗"}

# 3v3 决斗规则
DUEL_TEAM_SIZE = 3            # 每队人数
DUEL_TOTAL = DUEL_TEAM_SIZE * 2
# 自定义房间的最低开局人数：2 人即可（红蓝各 1），不必凑满 6 席。
# 人数不足时由 duel._balance_sides 把人挪匀（两边相差不超过 1），
# 3 人就是 2v1、4 人 2v2、5 人 3v2，全员到齐才是 3v3。
DUEL_MIN_SEATS = 2
DUEL_ROUNDS = 7               # 总回合数
DUEL_WIN_ROUNDS = 4           # 先赢 4 回合获胜
DUEL_REVIVES_PER_ROUND = 1    # 每回合每人复活机会
DUEL_REVIVE_DELAY = 1.5       # 复活等待秒数
DUEL_PICK_SECONDS = 60        # 选角超时秒数
DUEL_ROUND_BREAK = 2.5        # 回合间展示秒数
DUEL_LOBBY_TIMEOUT = 20.0     # 大厅玩家离线超时
DUEL_SQUAD_CODE_LEN = 4       # 组队邀请码长度
DUEL_ROOM_CODE_LEN = 6        # 自定义房间邀请码长度
# 自定义房间默认值：房主可在线调整，开局时写入 match.config。
DUEL_ROOM_DEFAULTS = dict(rounds=7, win_rounds=4, revives=1, pick_seconds=60,
                          hp=1.0, damage=1.0, speed=1.0, energy=1.0,
                          bot_level="normal")
DUEL_BOT_LEVELS = {
    "easy":   dict(label="新手", reaction=.30, accuracy=.58, skill_chance=.18, dodge=.06),
    "normal": dict(label="标准", reaction=.18, accuracy=.80, skill_chance=.38, dodge=.20),
    "hard":   dict(label="高手", reaction=.10, accuracy=.96, skill_chance=.65, dodge=.38),
}
BOT_NAMES = ("木人·小岚", "木人·阿迪", "木人·杰登", "木人·露娜",
             "木人·火面", "木人·娜琳")

# 教师后台账号：可用环境变量覆盖，避免把密码写死在部署里。
TEACHER_USER = os.environ.get("ARENA_TEACHER_USER", "teacher")
TEACHER_PASSWORD = os.environ.get("ARENA_TEACHER_PASSWORD", "123456")
# 红队站地图左边，蓝队站右边；每队 3 个站位。
DUEL_SPAWNS = {
    1: [(220, 250), (220, 403), (220, 556)],
    2: [(1380, 250), (1380, 403), (1380, 556)],
}
DUEL_TEAM_NAMES = {1: "红队", 2: "蓝队"}
DUEL_TEAM_COLORS = {1: "#ff6b6b", 2: "#5b9dff"}
# 训练场默认值：教师可在教师台实时调整，不写回 ROLE_STATS。
# no_cooldown 默认关闭——训练也要守节奏，否则学生会养成"无冷却连打"的手感。
TRAINING_DEFAULTS = dict(dummy_role=4, dummy_hp=400, dummy_move=False,
                         dummy_attack=False, infinite_energy=True, no_cooldown=False,
                         hp=1.0, damage=1.0, speed=1.0, cooldown=1.0)
ROLES = [
    ("梁小岚", "中国功夫", "#62baff"),
    ("阿迪", "印度·Kalari", "#ff8c79"),
    ("杰登", "美国·拳击", "#ffd275"),
    ("露娜", "巴西·卡波耶拉", "#6ee0ae"),
    ("火面", "墨西哥·摔角", "#c69cff"),
    ("娜琳", "泰国·泰拳", "#43dce8"),
]

# 按 ROLES 同索引：六个角色的战斗属性。DPS 大致相当，强弱项互补。
# 节奏调慢统一口径：伤害 ×0.80、冷却 ×1.15、移速 ×0.90、突进 ×0.92、突进冷却 ×1.15。
# range 一个都不动 —— 普攻光效的末端是按 range/EFFECT_REACH 标定的，动它就要全部重测。
ROLE_STATS = (
    dict(hp=200, damage=26, range=82, cooldown=.60, speed=270, dash=104, dash_cooldown=1.38),
    dict(hp=220, damage=34, range=74, cooldown=.83, speed=240, dash=85,  dash_cooldown=1.67),
    dict(hp=180, damage=21, range=76, cooldown=.44, speed=266, dash=92,  dash_cooldown=1.21),
    dict(hp=190, damage=24, range=98, cooldown=.71, speed=275, dash=110, dash_cooldown=1.32),
    dict(hp=260, damage=31, range=78, cooldown=.86, speed=225, dash=78,  dash_cooldown=1.84),
    dict(hp=200, damage=31, range=92, cooldown=.78, speed=245, dash=83,  dash_cooldown=1.50),
)

# 教师台可调整角色基础属性；覆盖值落盘，重启后仍生效。
# 原地修改 ROLE_STATS 中的字典，让所有 from config import ROLE_STATS 的模块同步看到新值。
ROLE_STATS_FILE = Path(__file__).resolve().parent / "role_stats.json"
ROLE_STAT_KEYS = ("hp", "damage", "range", "cooldown", "speed", "dash", "dash_cooldown")
ROLE_STAT_LIMITS = {
    "hp": (1, 5000), "damage": (1, 1000), "range": (1, 500),
    "cooldown": (.05, 10), "speed": (1, 2000), "dash": (1, 1000),
    "dash_cooldown": (.05, 10),
}
DEFAULT_ROLE_STATS = tuple(dict(row) for row in ROLE_STATS)


def clean_role_stats(rows):
    if not isinstance(rows, list) or len(rows) != len(ROLE_STATS):
        raise ValueError("角色数据必须包含全部六个角色。")
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("角色数据格式无效。")
        item = {}
        for key in ROLE_STAT_KEYS:
            value = row.get(key)
            if type(value) not in (int, float) or value != value or value in (float("inf"), float("-inf")):
                raise ValueError("角色属性必须是有效数字。")
            low, high = ROLE_STAT_LIMITS[key]
            if not low <= value <= high:
                raise ValueError("角色属性超出允许范围：" + key)
            item[key] = value
        result.append(item)
    return result


def apply_role_stats(rows, persist=True):
    clean = clean_role_stats(rows)
    if persist:
        ROLE_STATS_FILE.write_text(
            json.dumps({"stats": clean}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    for target, value in zip(ROLE_STATS, clean):
        target.update(value)
    return [dict(row) for row in ROLE_STATS]


def load_role_stats():
    try:
        data = json.loads(ROLE_STATS_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return
    rows = data.get("stats") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return
    try:
        clean = clean_role_stats(rows)
    except ValueError:
        return
    for target, value in zip(ROLE_STATS, clean):
        target.update(value)


load_role_stats()



TEAMS = {i: f"第 {i} 组" for i in range(1,7)}
TEAM_CAPACITY = 5

# 主动技能能量：命中与受击积攒，也可自然缓慢回复，满值按 L 释放。
# 技能要成为胜负手，就必须让能量来自"打起来 / 抢到道具"而不是"站着等条"：
# 自然回复砍到 0.6/s（挂机 167 秒才满，一整局都攒不出来），命中 8、受击 5，
# 三种道具各给一大截 —— 抢一次道具 ≈ 打三十秒，道具争夺直接换算成大招。
SKILL_ENERGY_MAX = 100
SKILL_GAIN_HIT = 8
SKILL_GAIN_TAKEN = 5
SKILL_GAIN_PER_SEC = .6
ITEM_ENERGY = dict(weapon=32, supply=26, boost=22)

# 道具刷新与收益：密度提高、单件更值钱，让每个十几秒都有一处值得争的地方。
# 全部集中在这里，改节奏不用翻规则文件。
CRATE_INTERVAL, CRATE_LIMIT, CRATE_FIRST = 2.2, 6, 1.0
CRATE_HP = 2
CRATE_WEAPON_BONUS, CRATE_WEAPON_LIFE = 20, 20
SUPPLY_INTERVAL, SUPPLY_LIMIT, SUPPLY_FIRST = 6.0, 4, 2.0
SUPPLY_HEAL, SUPPLY_RADIUS = 30, 38
BOOST_INTERVAL, BOOST_LIMIT, BOOST_FIRST = 7.5, 3, 4.0
BOOST_LIFETIME, BOOST_DURATION, BOOST_MULTIPLIER, BOOST_RADIUS = 14.0, 3.5, 1.35, 42

# 生命回复（rules/regen.py）：沿用 develop 上同学已合并的实现——
# 每 10 秒判定一次、50% 概率回 2 点。数值搬到这里只是为了让"改节奏不用翻规则文件"，
# 判定节奏与概率一律不改，避免动到同学已经验证过的手感。
# 上限在规则里取 p.max_hp（原版是写死的 100，本版每角色 180~260）。
REGEN_INTERVAL, REGEN_CHANCE, REGEN_HEAL = 10.0, .5, 2

# 按 ROLES / ROLE_STATS 同索引：每个角色的被动与主动技能参数。
# 六个主动分别绑定独有判定维度：多段位移 / 场地机关 / 多重打击 / 持续范围 / 护盾反伤 / 多目标穿刺。
# 主动技能是"攒满 100 能量才放一次"的大招，所以数值按"一次技能 ≈ 2.5~3 次普攻"来定，
# 每个技能再各自带一条专属机制（崩/减速+加重/重拳/旋劲/连锁/破甲），否则六个技能只是伤害不同的同一个东西。
SKILL_TUNING = (
    dict(passive="以柔克刚", passive_desc="闪避后 3 秒下次攻击 +30% 伤害，命中回 8 能量",
         active="三段寸劲",
         active_desc="三段突进各 26/33/42 伤害，每段独立结算并把人往前顶 34px；三段全落在同一人身上追加「崩」：34 伤害＋眩晕 0.55 秒",
         guard_bonus=.30, guard_window=3.0, guard_energy=8,
         # burst_knockback 是"往前顶"的距离，必须小于 burst_step（46）：
         # 顶得比追得快，人就被推出 84 判定圈，第二、三段必然落空 —— 这是上一版打不满 135 的根因之一。
         burst_step=46, burst_interval=.16, burst_damage=(26, 33, 42), burst_knockback=34,
         burst_radius=84, burst_finish=34, burst_finish_stun=.55, burst_finish_knock=80),
    dict(passive="蓄势", passive_desc="静止 3 秒蓄满，下次攻击 +50% 伤害并击退 40px，走位不打断",
         active="震地",
         active_desc="留下 3.2 秒震波区，每 0.38 秒 10 伤害且逐次加重（最多 +45%）；首次进入眩晕 0.6 秒，区内减速 40%",
         charge_time=3.0, charge_bonus=.50, charge_knockback=40,
         stomp_radius=132, stomp_damage=10, stomp_stun=.6,
         zone_duration=3.2, stomp_interval=.38,
         stomp_slow=.40, stomp_slow_duration=.6, zone_ramp=.15, zone_ramp_max=3),
    dict(passive="连打", passive_desc="连续命中同一目标每层 +10% 伤害、冷却 -5%，换目标清零",
         active="组合拳",
         active_desc="5.5 秒攻速爆发，每次攻击追加 65% 连击；每累计 4 次命中打出「重拳」：伤害翻倍并击退 55px",
         streak_step=.10, streak_max=3, streak_cdr=.05,
         rush_duration=5.5, rush_cooldown=.16, rush_damage=.95,
         rush_extra_hits=1, rush_second_ratio=.65,
         rush_finisher=4, rush_finisher_scale=2.0, rush_finisher_knock=55),
    dict(passive="回旋", passive_desc="未命中每层 +15% 范围、+8% 移速，命中清零",
         active="旋风踢",
         active_desc="连转三圈，每圈一次范围判定（半径 132），同一目标最多挨 3 次；每圈 +15%，第三圈收势把圈内敌人甩开 84px",
         miss_step=.15, miss_speed=.08, miss_max=3,
         # 三圈＝三个独立回合：每圈 0.5 秒、每圈结算一次，转完正好 1.5 秒。
         # spin_duration 必须等于 spin_whirls*spin_interval，否则"三圈"会变成三圈半或两圈半。
         spin_whirls=3, spin_duration=1.5, spin_interval=.5,
         spin_radius=132, spin_squash=.55,
         spin_damage=30, spin_max_hits=3, spin_stack=.15, spin_stack_max=3,
         spin_release=84),
    dict(passive="坚韧", passive_desc="生命低于 40% 时减伤 25%，并反弹 20% 承伤给攻击者",
         active="角力冲撞",
         active_desc="突进 210px 眩晕 1.5 秒；释放即获 20 护盾，每撞一人 +25（上限 95）；连续撞人伤害每次 +40%",
         tough_threshold=.40, tough_reduction=.25, tough_reflect=.20,
         charge_distance=210, charge_damage=34, charge_stun=1.5, charge_knockback=110,
         base_shield=20, charge_shield=25, shield_max=95, shield_duration=5.0,
         charge_chain=.40, charge_chain_max=2),
    dict(passive="扫腿", passive_desc="边缘命中 +25% 伤害，并使目标减速 2.2 秒",
         active="铁膝",
         active_desc="5.5 秒范围 +45%、冷却 -55%，正面直线可同时命中 3 个目标；命中使目标破甲：2.5 秒内受到伤害 +18%",
         edge_ratio=.70, edge_bonus=.25, slow_duration=2.2, slow_factor=.65,
         knee_duration=5.5, knee_range=1.45, knee_cooldown=.45,
         knee_targets=3, knee_extra_ratio=.80,
         knee_vuln=.18, knee_vuln_duration=2.5),
)

# ── 第 7 个角色：孙悟空（基础形态）──
ROLES = ROLES + [("孙悟空", "赛亚人", "#ffb347")]
ROLE_STATS = ROLE_STATS + (
    dict(hp=240, damage=30, range=86, cooldown=.70, speed=250, dash=96, dash_cooldown=1.45),
)
# 默认表随角色表一起变长，教师台"重置"才不会退回 6 条。
DEFAULT_ROLE_STATS = tuple(dict(row) for row in ROLE_STATS)
# 极简版：先复用第一个角色的技能引擎数值，仅换名字。
SKILL_TUNING = SKILL_TUNING + (
    dict(SKILL_TUNING[0], passive="赛亚人之血", passive_desc="闪避后短时间内下次攻击伤害提升，命中回能",
         active="气功冲击",
         active_desc="三段突进，每段独立结算；三段全中追加「崩」效果"),
)

# ── 孙悟空形态：能量满时按 R 升一阶，消耗全部能量 ──
FORM_ROLE = 6
FORM_NAMES = ("普通", "超赛1", "超赛2", "超赛3", "超赛4", "超蓝", "自在极意")
FORM_DAMAGE = (0, 10, 20, 35, 50, 80, 120)

# ── 形态的解锁条件：能量满只是前提，条件达成才变得了身 ──
# 第 i 项 = 从 i 阶升到 i+1 阶的门槛。
# "training" / "dodge" 的计数来源（训练室道具、闪避判定）在后续 PR 里补，
# 这里先把闸门和计数位立起来，条件本身照常生效。
FORM_UNLOCK = ("teammate", "low_hp", "low_hp", "low_hp", "training", "dodge")
FORM_UNLOCK_LABELS = {
    "teammate": "需要一名队友先倒下",
    "low_hp": "需要先被打到残血、再回血到三分之一",
    "training": "需要 10 个训练室",
    "dodge": "需要在战斗中闪避 81 次攻击",
}
FORM_LOW_HP_RATIO = .18      # 低于满血 18% 算「被打残」
FORM_BREAK_HP_RATIO = .34    # 回血到三分之一左右即算「突破」（略高于 1/3，避开浮点误差）
FORM_TRAINING_ROOMS = 10     # 超蓝门槛
FORM_DODGE_COUNT = 81        # 自在极意门槛
