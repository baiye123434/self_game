from dataclasses import dataclass, field
from config import SPAWNS, SPAWN_SHIELD, ROLE_STATS

@dataclass
class Player:
    id: int
    name: str
    role: int
    slot: int
    seen: float
    team: int = 1
    is_dummy: bool = False
    bonus_damage: int = 0
    bonus_until: float = 0
    x: float = 0
    y: float = 0
    hp: int = 200
    score: int = 0
    facing: int = 1
    dx: int = 0
    dy: int = 0
    seq: int = 0
    attack: bool = False
    dash: bool = False
    cooldown: float = 0
    dash_ready_at: float = 0
    last_direction: tuple = (1, 0)
    revive_at: float = 0
    shield_until: float = 0
    stats: dict = field(default_factory=lambda: ROLE_STATS[0], repr=False)
    max_hp: int = 200
    combo: int = 0
    combo_until: float = 0
    speed_boost: float = 1.0
    boost_until: float = 0
    skill: bool = False
    energy: int = 0
    stunned_until: float = 0
    skill_active_until: float = 0
    skill_state: dict = field(default_factory=dict)
    barrier: int = 0
    barrier_until: float = 0
    slow_until: float = 0
    slow_factor: float = 1.0
    # 破甲：在这之前受到的伤害按 vuln_factor 放大（娜琳铁膝挂上的减益）
    vuln_until: float = 0
    vuln_factor: float = 0.0
    skill_speed: float = 1.0
    zone_until: float = 0
    zone_next: float = 0
    zone_x: float = 0
    zone_y: float = 0
    zone_hit: set = field(default_factory=set)
    spin_until: float = 0
    spin_next: float = 0
    spin_hits: dict = field(default_factory=dict)
    burst_left: int = 0
    burst_next: float = 0
    burst_hit: set = field(default_factory=set)
    form: int = 0
    ascend: bool = False
    # 形态解锁进度：form_ready = 下一阶条件已达成；form_damaged = 本阶内被打到过残血。
    # train_rooms / dodge_count 是超蓝与自在极意的计数位，后续 PR 复用。
    form_ready: bool = False
    form_damaged: bool = False
    form_teammate_fell: bool = False
    train_rooms: int = 0
    dodge_count: int = 0

    def __post_init__(self):
        self.stats = ROLE_STATS[self.role]
        self.max_hp = self.stats["hp"]
        self.hp = self.max_hp

    def spawn(self, now):
        self.x, self.y = SPAWNS[self.slot]
        self.hp, self.revive_at = self.max_hp, 0
        self.bonus_damage = 0
        self.bonus_until = 0
        self.cooldown = now
        self.dash_ready_at = now
        self.facing, self.last_direction = 1, (1, 0)
        self.shield_until = now + SPAWN_SHIELD
        self.combo, self.combo_until = 0, 0
        self.speed_boost, self.boost_until = 1.0, 0
        self.skill = False
        self.ascend = False
        self.form = 0
        self.form_ready = False
        self.form_damaged = False
        self.form_teammate_fell = False
        self.train_rooms = 0
        self.dodge_count = 0
        self.energy = 0
        self.stunned_until = 0
        self.skill_active_until = 0
        self.skill_state.clear()
        self.skill_state["idle_since"] = now
        self.barrier = 0
        self.barrier_until = 0
        self.slow_until = 0
        self.slow_factor = 1.0
        self.vuln_until = 0
        self.vuln_factor = 0.0
        self.skill_speed = 1.0
        self.zone_until = 0
        self.zone_next = 0
        self.zone_hit.clear()
        self.spin_until = 0
        self.spin_hits.clear()
        self.burst_left = 0
        self.burst_next = 0
        self.burst_hit.clear()

    @property
    def form_bonus(self):
        """形态额外伤害：只有孙悟空有形态，其余角色恒为 0。"""
        from config import FORM_ROLE, FORM_DAMAGE
        if self.role != FORM_ROLE:
            return 0
        return FORM_DAMAGE[min(self.form, len(FORM_DAMAGE) - 1)]
