# 新增角色「孙悟空」 测试报告

| 项 | 内容 |
| --- | --- |
| 提交人 | 谢广福 · 软件2504 · GitHub：baiye123434 |
| 分支 | `feature/goku-role` |
| 自检命令 | `.\runtime\python.exe -X utf8 verify.py` |

## 一、改动范围

| 文件 | 改动 |
| --- | --- |
| `config.py` | `ROLES` / `ROLE_STATS` / `SKILL_TUNING` 各追加第 7 条；`DEFAULT_ROLE_STATS` 随角色表重新生成 |
| `skills/passives.py` `skills/actives.py` | 各追加第 7 项（本期复用现成实现，仅换名牌） |
| `attack_frames.js` | `ROLE_NAMES` / `ATTACKS` / `MOVE_TUNING` / `MOVES` / `DRAWERS` / `EFFECT_NAMES` / `EFFECT_REACH` 各补第 7 项 |
| `game.js` `home.js` | 角色贴图数组由 6 扩到 7 |
| `web.py` | 静态资源表 `fighter-{i}.png` 由 `range(6)` 改为 `range(7)`，否则选人卡破图 |
| `assets/fighter-6.png` | 新增孙悟空立绘（48×64，透明底） |
| `verify.py` | 3 处写死的角色数改为按 `ROLES` 长度；新增模块级导入 |

## 二、角色数值

| 属性 | 值 |
| --- | --- |
| 血量 | 240 |
| 伤害 | 30 |
| 射程 | 86 |
| 冷却 | 0.70s |
| 移速 | 250 |
| 突进 / 冷却 | 96 / 1.45s |
| 被动 / 主动 | 赛亚人之血 / 气功冲击 |

## 三、实测

| 场景 | 预期 | 实测 |
| --- | --- | --- |
| `/api/info` | 角色 7 个、技能 7 条、属性 7 条 | 7 / 7 / 7 ✅ |
| 选人界面 | 出现第 7 张卡片 | 卡片 7 张，末项「孙悟空」✅ |
| 角色卡贴图 | 正常显示 | `naturalWidth = 48` ✅ |
| 加入对局（role=6） | 成功入场 | 返回 token，状态表出现 role 6 ✅ |
| 页面内加入 | 进入擂台并显示昵称 | 底部显示「悟空测试」✅ |
| 教师台重置角色数据 | 不退回 6 条 | 通过（`DEFAULT_ROLE_STATS` 同步）✅ |

## 四、回归

`verify.py` 152 条测试全部通过。

## 五、已知问题与未测项

- **技能暂为复用**：被动与主动沿用第一个角色的实现与数值，仅改显示名；专属机制在下一个 PR 实现。
- **动画为骨架绘制**：孙悟空没有逐帧贴图条（`STRIP_DIRS`），走的是骨架重绘分支，动作比其它六人简单。
- **形态进阶未实现**：目前只有基础形态，超级赛亚人等形态在后续 PR。
- 未在手机端验证第 7 张角色卡的排版。
