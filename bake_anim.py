# 逐帧 PNG 烘焙器 v4：整图变换，不拆身体。
#
# v3 试图抠出手臂绕肘旋转、抠出双腿平移，实际抠图矩形无法通用：矩形一歪就把
# 腰胯/腿一起卷进“手臂”里旋转，画面上就是一根横杠穿过身体、腿变短桩，角色完全崩形。
# v4 彻底放弃肢体拆分——每一帧都是整张原图做一次仿射变换（平移 + 整体前倾 + 挤压
# 拉伸），支点固定在脚底中心。因为从不挖洞、从不拼接，任何一帧都不可能破坏轮廓或
# 换掉配色，帧与帧之间也不会有接缝。纯标准库，无第三方依赖。
# 帧素材仍可被同名手绘 PNG 直接替换，渲染管线不变。
import math
import os
import struct
import zlib

W, H = 48, 64


# ---------- PNG 读写 ----------
def load_png(path):
    d = open(path, 'rb').read()
    pos = 8
    idat = b''
    while pos < len(d):
        n = struct.unpack('>I', d[pos:pos + 4])[0]
        t = d[pos + 4:pos + 8]
        c = d[pos + 8:pos + 8 + n]
        pos += 12 + n
        if t == b'IHDR':
            w, h, bd, ct, _, _, _ = struct.unpack('>IIBBBBB', c)
        elif t == b'IDAT':
            idat += c
        elif t == b'IEND':
            break
    raw = zlib.decompress(idat)
    bpp = 4 if ct == 6 else 3
    stride = w * bpp
    out = []
    prev = bytearray(stride)
    p2 = 0
    for _ in range(h):
        f = raw[p2]; p2 += 1
        line = bytearray(raw[p2:p2 + stride]); p2 += stride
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
                pa = abs(pp - a); pb = abs(pp - b); pc = abs(pp - cc)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else cc)
                line[x] = (line[x] + pr) & 255
        out.append(line)
        prev = line
    return w, h, bpp, out


class Canvas:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.buf = bytearray(w * h * 4)

    def px(self, x, y):
        if not (0 <= x < self.w and 0 <= y < self.h):
            return b'\0\0\0\0'
        i = (y * self.w + x) * 4
        return self.buf[i:i + 4]

    def set(self, x, y, c):
        x = int(x); y = int(y)
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 4
            self.buf[i:i + 4] = bytes(c)

    def fill(self, c):
        self.buf = bytearray(bytes(c) * (self.w * self.h))

    def clear_rect(self, x0, y0, x1, y1):
        for y in range(max(0, y0), min(self.h, y1)):
            for x in range(max(0, x0), min(self.w, x1)):
                i = (y * self.w + x) * 4
                self.buf[i:i + 4] = b'\0\0\0\0'

    def blit(self, src, dx, dy, x0=0, y0=0, x1=None, y1=None):
        x1 = src.w if x1 is None else x1
        y1 = src.h if y1 is None else y1
        for y in range(max(0, y0), min(src.h, y1)):
            for x in range(max(0, x0), min(src.w, x1)):
                c = src.px(x, y)
                if c[3] > 0:
                    self.set(x + dx, y + dy, c)

    def bar(self, a, b, width, col, edge):
        x0, y0 = a; x1, y1 = b
        n = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        lo = -width // 2
        hi = lo + width
        for i in range(n + 1):
            t = i / n
            cx = x0 + (x1 - x0) * t
            cy = y0 + (y1 - y0) * t
            for dy in range(lo, hi):
                for dx in range(lo, hi):
                    self.set(cx + dx, cy + dy, edge)
        for i in range(n + 1):
            t = i / n
            cx = x0 + (x1 - x0) * t
            cy = y0 + (y1 - y0) * t
            for dy in range(lo + 1, hi - 1):
                for dx in range(lo + 1, hi - 1):
                    self.set(cx + dx, cy + dy, col)


def write_png(path, cv):
    raw = bytearray()
    for y in range(cv.h):
        raw.append(0)
        raw.extend(cv.buf[y * cv.w * 4:(y + 1) * cv.w * 4])

    def chunk(typ, data):
        return (struct.pack('>I', len(data)) + typ + data
                + struct.pack('>I', zlib.crc32(typ + data) & 0xFFFFFFFF))
    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', cv.w, cv.h, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(bytes(raw), 9))
           + chunk(b'IEND', b''))
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(png)


# ---------- 取色 ----------
def tint(c, k):
    return (min(255, int(c[0] * k)), min(255, int(c[1] * k)), min(255, int(c[2] * k)), 255)


def pick(base, pred, fallback):
    vals = []
    for y in range(base.h):
        for x in range(base.w):
            c = base.px(x, y)
            if c[3] > 200 and pred(c):
                vals.append((c[0], c[1], c[2]))
    if not vals:
        return fallback
    vals.sort(key=lambda v: v[0] + v[1] + v[2])
    return vals[len(vals) // 2] + (255,)


def load_base(src):
    w, h, bpp, rows = load_png(src)
    cv = Canvas(w, h)
    for y in range(h):
        for x in range(w):
            i = x * bpp
            a = rows[y][i + 3] if bpp == 4 else 255
            if a > 8:
                cv.set(x, y, (rows[y][i], rows[y][i + 1], rows[y][i + 2], 255))
    return cv


# ---------- 手臂 ----------
def cut_arm(base, cut, seed):
    """连通域抠图：只取与手掌相连的像素，避免把脸/脖子的描边一起抠走。"""
    x0, y0, x1, y1 = cut
    arm = Canvas(base.w, base.h)
    seen = set()
    q = [seed]
    while q:
        x, y = q.pop()
        if (x, y) in seen:
            continue
        if not (x0 <= x < x1 and y0 <= y < y1):
            continue
        c = base.px(x, y)
        if c[3] == 0:
            continue
        seen.add((x, y))
        arm.set(x, y, c)
        q.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    return arm


def rot_arm(src, deg, anchor):
    """最近邻旋转，前向映射并补 2x2 邻域，避免像素丢失形成破洞。"""
    out = Canvas(src.w, src.h)
    if abs(deg) < 0.001:
        out.blit(src, 0, 0)
        return out
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    ax, ay = anchor
    for y in range(src.h):
        for x in range(src.w):
            c = src.px(x, y)
            if c[3] == 0:
                continue
            dx, dy = x - ax, y - ay
            nx = ax + dx * ca - dy * sa
            ny = ay + dx * sa + dy * ca
            for oy in (0, -1):
                for ox in (0, -1):
                    out.set(round(nx) + ox, round(ny) + oy, c)
    return out


def clean(src, keep=18):
    """删除旋转后产生的孤立碎片。

    规则：保留最大连通块，以及面积达到最大块 20% 的另一块（真被位移分开的腿/手臂
    也在这个量级）。旋转碎屑通常只有几十像素，会被一并清掉。
    """
    seen = set()
    blobs = []
    for y in range(src.h):
        for x in range(src.w):
            if (x, y) in seen or src.px(x, y)[3] == 0:
                continue
            q = [(x, y)]
            pts = []
            while q:
                px, py = q.pop()
                if (px, py) in seen or not (0 <= px < src.w and 0 <= py < src.h):
                    continue
                if src.px(px, py)[3] == 0:
                    continue
                seen.add((px, py))
                pts.append((px, py))
                q.extend(((px + 1, py), (px - 1, py), (px, py + 1), (px, py - 1)))
            if len(pts) >= keep:
                blobs.append(pts)
    if blobs:
        blobs.sort(key=len, reverse=True)
        floor = max(keep, int(len(blobs[0]) * 0.2))
        blobs = [b for b in blobs if len(b) >= floor]
    out = Canvas(src.w, src.h)
    for pts in blobs:
        for x, y in pts:
            out.set(x, y, src.px(x, y))
    return out


# ---------- 腿部 ----------
LEG_F = (26, 48, 43, 64)
LEG_B = (3, 48, 22, 64)
SHOULDER = (33, 32, 41, 40)


def cut_rect(base, rect):
    x0, y0, x1, y1 = rect
    c = Canvas(base.w, base.h)
    for y in range(y0, y1):
        for x in range(x0, x1):
            px = base.px(x, y)
            if px[3] > 0:
                c.set(x, y, px)
    return c


# ---------- 角色配置 ----------
# 帧画布留白（左右 / 上方）。渲染侧用 STRIP_H 换算缩放，屏幕尺寸不受留白影响。
PAD_X, PAD_TOP = 26, 12

ROLES = {
    # src=原始精灵图；power=前冲幅度系数；lean=前倾角度系数（六角色手感差异）
    "liang": dict(src="assets/fighter-0.png", power=1.00, lean=1.00),
    "adi": dict(src="assets/fighter-1.png", power=1.15, lean=1.15),
    "jaden": dict(src="assets/fighter-2.png", power=0.90, lean=0.85),
    "luna": dict(src="assets/fighter-3.png", power=1.20, lean=1.25),
    "huomian": dict(src="assets/fighter-4.png", power=0.85, lean=0.70),
    "nalin": dict(src="assets/fighter-5.png", power=1.05, lean=1.00),
    "goku": dict(src="assets/fighter-6.png", power=1.10, lean=1.15),
    # 孙悟空的六个进阶形态：同一套姿态，各自烘焙一套帧。
    "goku-f1": dict(src="assets/fighter-6-form1.png", power=1.16, lean=1.20),
    "goku-f2": dict(src="assets/fighter-6-form2.png", power=1.18, lean=1.22),
    "goku-f3": dict(src="assets/fighter-6-form3.png", power=1.22, lean=1.26),
    "goku-f4": dict(src="assets/fighter-6-form4.png", power=1.26, lean=1.30),
    "goku-f5": dict(src="assets/fighter-6-form5.png", power=1.30, lean=1.34),
    "goku-f6": dict(src="assets/fighter-6-form6.png", power=1.34, lean=1.38),
}


def build(base, dx, dy, deg, sy, sx):
    """整图仿射：以脚底中心为支点做平移 / 前倾 / 挤压拉伸。

    画布左右各留 PAD_X、上方留 PAD_TOP，给前冲和躬身留出空间——原始精灵图的内容
    正好顶满四边，不留白的话出招帧会被画布裁掉一截。
    输出像素反查原图坐标取最近邻，因此画质是原图像素的整数重排，不产生插值糊边。
    """
    fw, fh = base.w + PAD_X * 2, base.h + PAD_TOP
    cv = Canvas(fw, fh)
    cx, cy = PAD_X + base.w / 2.0, float(PAD_TOP + base.h)
    rad = math.radians(deg)
    cos, sin = math.cos(rad), math.sin(rad)
    for y in range(fh):
        for x in range(fw):
            ux = x - dx - cx
            uy = y - dy - cy
            rx = ux * cos + uy * sin
            ry = -ux * sin + uy * cos
            px = int(math.floor(rx / sx + cx - PAD_X + 0.5))
            py = int(math.floor(ry / sy + cy - PAD_TOP + 0.5))
            if 0 <= px < base.w and 0 <= py < base.h:
                c = base.px(px, py)
                if c[3] > 8:
                    cv.set(x, y, c)
    return cv


# 攻击 12 帧：(前冲 dx, 起伏 dy, 前倾 deg, 纵向 sy, 横向 sx)
# 节奏：0 静止 → 1-3 后坐蓄力(压缩) → 4-6 出招极点(拉长前倾) → 7-9 跟随过冲 → 10-11 回正
ATTACK = [
    (0, 0, 0.0, 1.00, 1.00),
    (-2, 0, -3.0, 1.02, 0.98),
    (-5, 0, -5.5, 0.94, 1.06),
    (-4, 0, -4.0, 0.96, 1.04),
    (2, 0, 2.0, 1.04, 0.96),
    (7, -2, 7.0, 1.08, 0.94),
    (9, -2, 9.0, 1.06, 0.95),
    (8, -1, 6.0, 1.02, 0.98),
    (5, 0, 2.0, 0.97, 1.02),
    (3, 0, 0.0, 1.00, 1.00),
    (1, 0, -1.0, 1.00, 1.00),
    (0, 0, 0.0, 1.00, 1.00),
]

# 移动 8 帧：上下起伏 + 轻微前后晃动，脚底不脱离地面
MOVE = [
    (0, 0, 0.0, 1.00, 1.00),
    (0, -2, -2.0, 1.02, 0.98),
    (2, -4, 1.0, 1.04, 0.97),
    (2, -2, 3.0, 1.02, 0.98),
    (2, 0, 2.0, 1.00, 1.00),
    (0, -2, 0.0, 1.02, 0.98),
    (0, -4, -2.0, 1.04, 0.97),
    (0, -2, -1.0, 1.02, 0.98),
]


def contact_sheet(frames, cols, path, zoom=3, bg=(18, 26, 37, 255)):
    rows = (len(frames) + cols - 1) // cols
    fw = max(f.w for f in frames)
    fh = max(f.h for f in frames)
    cw, ch = fw * zoom + 4, fh * zoom + 4
    sheet = Canvas(cols * cw + 4, rows * ch + 4)
    sheet.fill(bg)
    for i, fr in enumerate(frames):
        ox = 4 + (i % cols) * cw
        oy = 4 + (i // cols) * ch
        for y in range(fr.h):
            for x in range(fr.w):
                px = fr.px(x, y)
                if px[3] > 0:
                    for dy in range(zoom):
                        for dx in range(zoom):
                            sheet.set(ox + x * zoom + dx, oy + y * zoom + dy, tuple(px))
    write_png(path, sheet)


def bake(role="liang"):
    spec = ROLES[role]
    base = load_base(spec["src"])
    root = os.path.join("assets", "anim", role)
    for act in ("attack", "move"):
        os.makedirs(os.path.join(root, act), exist_ok=True)

    # 前冲和绕脚底的倾斜都会把上半身推出画布。按所有帧的峰值需求算收敛系数，
    # 留白不够就整体等比缩小幅度——宁可动作小一点，也绝不裁掉角色的边。
    peak = max(abs(dx) + base.h * abs(math.sin(math.radians(deg)))
               for dx, _, deg, _, _ in ATTACK + MOVE)
    peak *= max(spec["power"], spec["lean"])
    fit = min(1.0, (PAD_X - 2.0) / peak) if peak > PAD_X - 2.0 else 1.0
    if fit < 1.0:
        print("FIT %s 收敛 %.2f（峰值 %.1fpx > 可用 %.1fpx）" % (role, fit, peak, PAD_X - 2.0))

    def render(timeline):
        out = []
        for dx, dy, deg, sy, sx in timeline:
            out.append(build(base, dx * spec["power"] * fit, dy,
                             deg * spec["lean"] * fit, sy, sx))
        return out

    aframes = render(ATTACK)
    for i, cv in enumerate(aframes):
        write_png(os.path.join(root, "attack", "%02d.png" % i), cv)
    mframes = render(MOVE)
    for i, cv in enumerate(mframes):
        write_png(os.path.join(root, "move", "%02d.png" % i), cv)
    rest = build(base, 0, 0, 0, 1, 1)   # 留白后的原图，作为接触表首格方便比对
    contact_sheet([rest] + aframes, 7, os.path.join(root, "attack_sheet.png"))
    contact_sheet([rest] + mframes, 9, os.path.join(root, "move_sheet.png"))
    print("BAKED", role, "attack", len(aframes), "move", len(mframes))


if __name__ == "__main__":
    for name in ROLES:
        bake(name)
