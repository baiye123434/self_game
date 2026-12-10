# 孙悟空形态进阶 测试报告

| 项 | 内容 |
| --- | --- |
| 提交人 | 谢广福 · 软件2504 · GitHub：baiye123434 |
| 分支 | `feature/goku-forms` |
| 自检命令 | `.\runtime\python.exe -X utf8 verify.py` |

## 一、改动范围

| 文件 | 改动 |
| --- | --- |
| `config.py` | 新增 `FORM_ROLE` / `FORM_NAMES` / `FORM_DAMAGE`（七形态与伤害加成） |
| `player.py` | 新增 `form`、`ascend` 字段与 `form_bonus` 属性；重生重置形态 |
| `room.py` | `submit` 接收 `ascend`；教学/对战与决斗两条战斗路径都结算变身；状态表追加 `form` |
| `rules/combat.py` | 普攻伤害计入形态加成 |
| `web.py` | `/api/input` 校验并透传 `ascend`；静态资源表登记六张形态贴图 |
| `game.js` | 解包 `form`、发送 `ascend`、`R` 键变身、加载形态贴图、状态栏显示形态 |
| `render.js` | 按 `p.form` 选择形态贴图 |
| `game.html` | 按键提示补「R 变身」 |
| `assets/fighter-6-form1..6.png` | 六张形态立绘 |
| `verify.py` | 状态表字段数断言 24 → 25 |

## 二、形态数据

| 形态 | 额外伤害 | 使用贴图 |
| --- | --- | --- |
| 普通 | 0 | `fighter-6.png` |
| 超赛1 | +10 | `fighter-6-form1.png` |
| 超赛2 | +20 | `fighter-6-form2.png` |
| 超赛3 | +35 | `fighter-6-form3.png` |
| 超赛4 | +50 | `fighter-6-form4.png` |
| 超蓝 | +80 | `fighter-6-form5.png` |
| 自在极意 | +120 | `fighter-6-form6.png` |

变身条件：**能量满 100 时按 R**，升一阶并清空能量；只有孙悟空（role 6）可触发。

## 三、正常用例

| 场景 | 预期 | 实测 |
| --- | --- | --- |
| 能量满 + R | form 0 → 1，能量清零 | form=1，energy=0 ✅ |
| 超赛1 普攻 | 30 + 10 = 40 | 40 ✅ |
| 再按一次 R | form 1 → 2 | form=2 ✅ |
| 超赛2 普攻 | 30 + 20 = 50 | 50 ✅ |
| 状态表 | 追加 form 字段 | 25 个字段 ✅ |

## 四、边界用例

| 场景 | 预期 | 实测 |
| --- | --- | --- |
| 能量不足按 R | 不变身 | form 不变 ✅ |
| 其他角色按 R | 不变身 | form 恒为 0 ✅ |
| 倒地时按 R | 不生效 | `p.hp` 拦截 ✅ |
| 已到自在极意 | 不再升阶 | `form < len(FORM_NAMES)-1` ✅ |
| 重生 | 形态归零 | `spawn()` 重置 ✅ |

## 五、回归

`verify.py` 152 条测试全部通过。

## 六、已知问题与未测项

- **触发方式是"能量满按 R"**，尚未接入队友阵亡 / 残血突破 / 训练室 / 闪避计数等条件，条件版在后续 PR。
- 形态只影响普攻伤害，技能伤害暂未随形态加成。
- 形态切换没有过渡动画，为瞬间换图（旧版有 burst 特效，本版服务端已发 `burst` 事件，前端尚未绘制）。
- 未做双人实战观感验证。
