// 角色动作帧：攻击姿态 + 移动循环 + 命中反馈。
// 姿态数据只影响绘制，不参与任何伤害判定；角色索引与 config.ROLES 一致。
export const ATTACK_FRAME_TIMES = [0, .08, .16, .26, .38, .52, .68];
export const MOVE_FRAME_COUNT = 8;
export const ROLE_NAMES = ['梁小岚', '阿迪', '杰登', '露娜', '火面', '娜琳'];

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const mix = (a, b, k) => a + (b - a) * k;
const ease = (k) => k * k * (3 - 2 * k);
function shade(hex, factor) {
  if (!hex || hex[0] !== '#') return hex;
  const n = parseInt(hex.slice(1), 16);
  const r = Math.round(((n >> 16) & 255) * factor);
  const g = Math.round(((n >> 8) & 255) * factor);
  const b = Math.round((n & 255) * factor);
  return '#' + [r, g, b].map((v) => clamp(v, 0, 255).toString(16).padStart(2, '0')).join('');
}

const ZERO = {
  x: 0, y: 0, r: 0, s: 1,
  head: {x: 0, y: 0, r: 0},
  torso: {x: 0, y: 0, r: 0, sx: 1, sy: 1},
  armB: {x: 0, y: 0, r: 0},
  armF: {x: 0, y: 0, r: 0},
  legB: {x: 0, y: 0, r: 0},
  legF: {x: 0, y: 0, r: 0},
};

function pose(data = {}) {
  const result = {
    x: 0, y: 0, r: 0, s: 1, dust: 0,
    head: {...ZERO.head}, torso: {...ZERO.torso},
    armB: {...ZERO.armB}, armF: {...ZERO.armF},
    legB: {...ZERO.legB}, legF: {...ZERO.legF},
    weapon: null,
  };
  for (const [key, value] of Object.entries(data)) {
    if (value && typeof value === 'object' && result[key] && typeof result[key] === 'object') {
      result[key] = {...result[key], ...value};
    } else {
      result[key] = value;
    }
  }
  return result;
}

function mixPose(a, b, k) {
  const out = {};
  for (const key of Object.keys(a)) {
    const av = a[key], bv = b[key];
    if (av && bv && typeof av === 'object' && typeof bv === 'object') out[key] = mixPose(av, bv, k);
    else if (typeof av === 'number' && typeof bv === 'number') out[key] = mix(av, bv, k);
    else out[key] = k < .5 ? av : bv;
  }
  return out;
}

function sample(frames, t, cycle = false, times = null) {
  if (cycle) {
    const p = clamp(t, 0, 1) * frames.length;
    const i = Math.floor(p) % frames.length;
    return mixPose(frames[i], frames[(i + 1) % frames.length], ease(p - Math.floor(p)));
  }
  if (t <= 0) return frames[0];
  // 非均匀节奏：按真实关键帧时间点定位，而不是均分。
  if (times && times.length === frames.length) {
    const last = times[times.length - 1];
    const tt = clamp(t, 0, 1) * last;
    let i = 0;
    while (i < times.length - 2 && tt > times[i + 1]) i++;
    const k = ease(clamp((tt - times[i]) / (times[i + 1] - times[i]), 0, 1));
    return mixPose(frames[i], frames[i + 1], k);
  }
  const step = 1 / (frames.length - 1);
  const p = clamp(t, 0, 1) / step;
  const i = Math.min(frames.length - 2, Math.floor(p));
  return mixPose(frames[i], frames[i + 1], ease(p - i));
}

// 攻击姿态：7 帧，起手 → 蓄力 → 第一段 → 第二段 → 收势 → 回正。
const ATTACKS = [
  [ // 梁小岚：沉肩、双掌两段推进
    pose({x:-8,y:2,r:-.07,head:{r:-.05},torso:{r:-.08},armB:{x:-2,r:.55},armF:{x:1,r:-.62},legB:{r:.12},legF:{r:-.10}}),
    pose({x:-11,y:3,r:-.10,head:{r:-.03},torso:{r:-.13,sx:.96},armB:{x:-3,r:.30},armF:{x:0,r:-.38},legB:{r:.18},legF:{r:-.16}}),
    pose({x:-3,y:0,r:.01,head:{r:.02},torso:{r:.04,sx:1.04},armB:{x:3,r:-.02},armF:{x:7,r:-.06},legB:{r:.06},legF:{r:-.18}}),
    pose({x:11,y:-2,r:.09,head:{r:.05},torso:{r:.11,sx:1.08},armB:{x:6,r:-.10},armF:{x:10,r:-.02},legB:{r:-.12},legF:{r:.20}}),
    pose({x:9,y:-1,r:.07,head:{r:.03},torso:{r:.08,sx:1.04},armB:{x:5,r:.02},armF:{x:8,r:.06},legB:{r:-.08},legF:{r:.14}}),
    pose({x:3,y:1,r:.02,torso:{r:.02},armB:{x:1,r:.22},armF:{x:2,r:-.20},legB:{r:.04},legF:{r:.02}}),
    pose({x:0,y:0,r:0}),
  ],
  [ // 阿迪：长兵器后引、斜线横扫
    pose({x:-11,y:3,r:-.11,head:{r:-.06},torso:{r:-.12},armB:{x:-4,r:.62},armF:{x:2,r:-.70},legB:{r:.20},legF:{r:-.14},weapon:{x:-8,y:-3,r:-1.18,len:1.12}}),
    pose({x:-13,y:4,r:-.13,head:{r:-.05},torso:{r:-.15,sx:.95},armB:{x:-5,r:.48},armF:{x:1,r:-.58},legB:{r:.24},legF:{r:-.20},weapon:{x:-10,y:-3,r:-.95,len:1.12}}),
    pose({x:-4,y:1,r:-.04,head:{r:0},torso:{r:-.04,sx:1.03},armB:{x:0,r:.18},armF:{x:5,r:-.30},legB:{r:.14},legF:{r:-.10},weapon:{x:-4,y:-2,r:-.30,len:1.16}}),
    pose({x:8,y:-1,r:.06,head:{r:.05},torso:{r:.09,sx:1.07},armB:{x:5,r:-.12},armF:{x:9,r:.10},legB:{r:-.10},legF:{r:.18},weapon:{x:4,y:-2,r:.18,len:1.22}}),
    pose({x:11,y:1,r:.09,head:{r:.04},torso:{r:.10,sx:1.04},armB:{x:6,r:-.05},armF:{x:8,r:.22},legB:{r:-.08},legF:{r:.16},weapon:{x:7,y:-1,r:.52,len:1.18}}),
    pose({x:4,y:2,r:.03,torso:{r:.03},armB:{x:1,r:.26},armF:{x:2,r:-.18},legB:{r:.08},legF:{r:.04},weapon:{x:0,y:0,r:-.60,len:1.12}}),
    pose({x:0,y:0,r:0,weapon:{x:0,y:0,r:-.75,len:1.1}}),
  ],
  [ // 杰登：直拳 → 摆拳，重心快速弹动
    pose({x:-7,y:2,r:-.06,head:{r:-.04},torso:{r:-.07},armB:{x:-1,r:.95},armF:{x:1,r:-.95},legB:{r:.14},legF:{r:-.10}}),
    pose({x:-9,y:3,r:-.08,head:{r:-.02},torso:{r:-.10,sx:.94,sy:.96},armB:{x:-2,r:.80},armF:{x:0,r:-.78},legB:{r:.18},legF:{r:-.14}}),
    pose({x:6,y:-2,r:.07,head:{r:.03},torso:{r:.09,sx:1.06},armB:{x:0,r:.72},armF:{x:10,r:-.08},legB:{r:-.06},legF:{r:.18}}),
    pose({x:10,y:-3,r:.10,head:{r:.06},torso:{r:.12,sx:1.08},armB:{x:9,r:-.12},armF:{x:5,r:-.52},legB:{r:-.10},legF:{r:.22}}),
    pose({x:7,y:-1,r:.06,head:{r:.02},torso:{r:.07,sx:1.03},armB:{x:6,r:-.02},armF:{x:3,r:-.62},legB:{r:-.05},legF:{r:.14}}),
    pose({x:2,y:1,r:0,torso:{r:.01},armB:{x:-1,r:.86},armF:{x:1,r:-.84},legB:{r:.08},legF:{r:.02}}),
    pose({x:0,y:0,r:0,armB:{r:.90},armF:{r:-.90}}),
  ],
  [ // 露娜：压低重心，旋身半月踢
    pose({x:-9,y:4,r:-.12,head:{r:-.08},torso:{r:-.14},armB:{x:-3,r:.72},armF:{x:2,r:-.80},legB:{r:.22},legF:{r:-.18}}),
    pose({x:-10,y:5,r:-.16,head:{r:-.06},torso:{r:-.18,sx:.94,sy:.96},armB:{x:-4,r:.60},armF:{x:1,r:-.70},legB:{r:.30},legF:{r:-.26}}),
    pose({x:2,y:0,r:.12,head:{r:.10},torso:{r:.15,sx:1.05},armB:{x:4,r:.20},armF:{x:6,r:-.28},legB:{r:.08},legF:{r:-.70}}),
    pose({x:12,y:-4,r:.27,head:{r:.14},torso:{r:.22,sx:1.10},armB:{x:7,r:-.20},armF:{x:9,r:.18},legB:{r:-.16},legF:{r:-1.05}}),
    pose({x:10,y:-2,r:.20,head:{r:.10},torso:{r:.17,sx:1.06},armB:{x:6,r:-.10},armF:{x:8,r:.12},legB:{r:-.10},legF:{r:-.80}}),
    pose({x:4,y:2,r:.07,torso:{r:.06},armB:{x:1,r:.45},armF:{x:2,r:-.42},legB:{r:.10},legF:{r:-.24}}),
    pose({x:0,y:0,r:0}),
  ],
  [ // 火面：低身肩撞，双臂护在胸前
    pose({x:-11,y:5,r:-.12,head:{r:-.10},torso:{r:-.14,sx:.95,sy:.94},armB:{x:-2,r:.78},armF:{x:2,r:-.78},legB:{r:.24},legF:{r:-.18}}),
    pose({x:-12,y:6,r:-.14,head:{r:-.08},torso:{r:-.16,sx:.92,sy:.90},armB:{x:-3,r:.68},armF:{x:1,r:-.68},legB:{r:.28},legF:{r:-.22}}),
    pose({x:2,y:1,r:.03,head:{r:.02},torso:{r:.06,sx:1.06,sy:1.02},armB:{x:4,r:.30},armF:{x:6,r:-.30},legB:{r:.10},legF:{r:-.12}}),
    pose({x:14,y:0,r:.10,head:{r:.05},torso:{r:.12,sx:1.12,sy:1.04},armB:{x:8,r:-.06},armF:{x:10,r:.06},legB:{r:-.14},legF:{r:.24}}),
    pose({x:11,y:1,r:.08,head:{r:.03},torso:{r:.09,sx:1.07},armB:{x:7,r:.12},armF:{x:8,r:-.12},legB:{r:-.08},legF:{r:.18}}),
    pose({x:4,y:3,r:.02,torso:{r:.02},armB:{x:1,r:.55},armF:{x:2,r:-.55},legB:{r:.10},legF:{r:.04}}),
    pose({x:0,y:0,r:0}),
  ],
  [ // 娜琳：提膝上顶，再接低位扫腿
    pose({x:-8,y:3,r:-.07,head:{r:-.05},torso:{r:-.09},armB:{x:-2,r:.62},armF:{x:1,r:-.66},legB:{r:.16},legF:{r:-.12}}),
    pose({x:-9,y:4,r:-.09,head:{r:-.03},torso:{r:-.12,sx:.95},armB:{x:-3,r:.50},armF:{x:0,r:-.54},legB:{r:.22},legF:{r:-.34}}),
    pose({x:5,y:-2,r:.06,head:{r:.04},torso:{r:.08,sx:1.05},armB:{x:3,r:.16},armF:{x:5,r:-.20},legB:{r:.08},legF:{r:-.88}}),
    pose({x:11,y:-1,r:.10,head:{r:.05},torso:{r:.12,sx:1.08},armB:{x:6,r:-.08},armF:{x:8,r:.04},legB:{r:-.08},legF:{r:-.62}}),
    pose({x:10,y:2,r:.09,head:{r:.03},torso:{r:.10,sx:1.05},armB:{x:6,r:.04},armF:{x:8,r:-.04},legB:{r:-.04},legF:{r:.42}}),
    pose({x:4,y:3,r:.03,torso:{r:.03},armB:{x:1,r:.42},armF:{x:2,r:-.42},legB:{r:.10},legF:{r:.12}}),
    pose({x:0,y:0,r:0}),
  ],
];

// 移动步态：8 帧循环，按角色体型调步幅、起伏和手臂姿态。
const MOVE_TUNING = [
  {lean:1, bob:2.0, leg:.42, arm:.34, armB:.72, armF:-.72},
  {lean:2, bob:1.7, leg:.36, arm:.28, armB:.66, armF:-.66},
  {lean:1, bob:3.2, leg:.38, arm:.26, armB:.92, armF:-.92},
  {lean:1, bob:2.6, leg:.52, arm:.40, armB:.62, armF:-.70},
  {lean:2, bob:1.4, leg:.30, arm:.22, armB:.70, armF:-.70},
  {lean:1, bob:2.2, leg:.48, arm:.30, armB:.66, armF:-.62},
];

const MOVES = MOVE_TUNING.map((tune) => Array.from({length: MOVE_FRAME_COUNT}, (_, i) => {
  const p = i * Math.PI * 2 / MOVE_FRAME_COUNT;
  const s = Math.sin(p);
  return pose({
    x: tune.lean,
    y: -Math.abs(s) * tune.bob,
    r: tune.lean * .012 * s,
    head: {x: -tune.lean * .2 * s, y: Math.abs(s) * .8, r: -tune.lean * .006 * s},
    torso: {r: tune.lean * .010 * s, sx: 1 + Math.abs(s) * .015},
    armB: {x: -s * 1.2, r: tune.armB - tune.arm * s},
    armF: {x: s * 1.2, r: tune.armF + tune.arm * s},
    legB: {x: -s * 1.5, r: tune.leg * s},
    legF: {x: s * 1.5, r: -tune.leg * s},
    dust: i === 0 || i === 4 ? 1 : 0,
  });
}));

export function bodyAt(role, t) {
  const index = clamp(Math.round(role) || 0, 0, ATTACKS.length - 1);
  return sample(ATTACKS[index], clamp(t, 0, 1), false, ATTACK_FRAME_TIMES);
}

export function moveAt(role, t) {
  const index = clamp(Math.round(role) || 0, 0, MOVES.length - 1);
  return sample(MOVES[index], t, true);
}

function partRect(img, h, x0, y0, x1, y1) {
  const sw = img.naturalWidth, sh = img.naturalHeight;
  const w = h * sw / sh;
  return {
    sx: x0 * sw, sy: y0 * sh, sw: (x1 - x0) * sw, sh: (y1 - y0) * sh,
    dx: -w / 2 + x0 * w, dy: -h + y0 * h, dw: (x1 - x0) * w, dh: (y1 - y0) * h,
  };
}

function drawPart(ctx, img, rect, part, pivotX, pivotY) {
  ctx.save();
  ctx.translate(part.x || 0, part.y || 0);
  ctx.translate(pivotX, pivotY);
  ctx.rotate(part.r || 0);
  ctx.scale(part.sx ?? 1, part.sy ?? 1);
  ctx.translate(-pivotX, -pivotY);
  ctx.drawImage(img, rect.sx, rect.sy, rect.sw, rect.sh,
                rect.dx, rect.dy, rect.dw, rect.dh);
  ctx.restore();
}

function drawWeapon(ctx, weapon, h, hue) {
  ctx.save();
  ctx.translate(8, -h * .42);
  ctx.translate(weapon.x || 0, weapon.y || 0);
  ctx.rotate(weapon.r || 0);
  const len = 54 * (weapon.len || 1);
  ctx.fillStyle = '#5a3a24';
  ctx.fillRect(0, -2.5, len, 5);
  ctx.fillStyle = '#c08a54';
  ctx.fillRect(4, -1.5, len - 10, 3);
  ctx.fillStyle = '#e8d39a';
  ctx.beginPath();
  ctx.moveTo(len - 12, -4);
  ctx.lineTo(len + 6, 0);
  ctx.lineTo(len - 12, 4);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = hue;
  ctx.lineWidth = 1.5;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 8;
  ctx.beginPath();
  ctx.moveTo(len - 8, -4);
  ctx.lineTo(len + 6, 0);
  ctx.lineTo(len - 8, 4);
  ctx.stroke();
  ctx.restore();
}

function limb(ctx, x0, y0, angle, length, width, color, edge, tip) {
  const x1 = x0 + Math.cos(angle) * length;
  const y1 = y0 + Math.sin(angle) * length;
  ctx.save();
  ctx.lineCap = 'round';
  ctx.strokeStyle = edge;
  ctx.lineWidth = width + 3;
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
  ctx.fillStyle = edge;
  ctx.beginPath(); ctx.ellipse(x1, y1, width * .72, width * .58, 0, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = tip;
  ctx.beginPath(); ctx.ellipse(x1, y1, width * .48, width * .38, 0, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
  return [x1, y1];
}

function drawFallback(ctx, poseData, h, hue) {
  ctx.save();
  ctx.fillStyle = hue;
  ctx.fillRect(-10 + poseData.x, -h * .62 + poseData.y, 20, 26);
  ctx.fillStyle = '#f0c9a0';
  ctx.fillRect(-8 + poseData.x + poseData.head.x, -h * .90 + poseData.y, 16, 14);
  ctx.fillStyle = hue;
  ctx.save();
  ctx.translate(-8 + poseData.x, -h * .34 + poseData.y);
  ctx.rotate(poseData.legB.r);
  ctx.fillRect(-4, 0, 7, h * .32);
  ctx.restore();
  ctx.save();
  ctx.translate(8 + poseData.x, -h * .34 + poseData.y);
  ctx.rotate(poseData.legF.r);
  ctx.fillRect(-3, 0, 7, h * .32);
  ctx.restore();
  ctx.restore();
}

// 在已 translate 到脚底原点、已按 facing 镜像的 ctx 上绘制分层角色。
export function drawFighter(ctx, img, role, poseData, h, hue) {
  const index = clamp(Math.round(role) || 0, 0, ATTACKS.length - 1);
  const w = img?.naturalWidth ? h * img.naturalWidth / img.naturalHeight : 36;
  if (!img?.naturalWidth) {
    drawFallback(ctx, poseData, h, hue);
    return;
  }
  const rects = {
    head: partRect(img, h, .12, 0, .88, .32),
    torso: partRect(img, h, .08, .22, .92, .56),
    armB: partRect(img, h, 0, .24, .34, .52),
    armF: partRect(img, h, .66, .24, 1, .52),
    legB: partRect(img, h, 0, .46, .56, 1),
    legF: partRect(img, h, .44, .46, 1, 1),
  };
  ctx.save();
  ctx.translate(poseData.x || 0, poseData.y || 0);
  ctx.rotate(poseData.r || 0);
  ctx.scale(poseData.s ?? 1, poseData.s ?? 1);
  ctx.imageSmoothingEnabled = false;
  const edge = '#0b1320', skin = '#f0c9a0', boot = '#26334a';
  const armBackAngle = Math.PI - (poseData.armB.r || 0);
  const armFrontAngle = poseData.armF.r || 0;
  const legBackAngle = Math.PI / 2 + (poseData.legB.r || 0);
  const legFrontAngle = Math.PI / 2 + (poseData.legF.r || 0);

  drawPart(ctx, img, rects.armB, poseData.armB, -w * .16, -h * .60);
  drawPart(ctx, img, rects.legB, poseData.legB, -w * .14, -h * .52);
  limb(ctx, -w * .13, -h * .34, legBackAngle, h * .28, 6, shade(hue, .58), edge, boot);
  limb(ctx, -w * .16, -h * .58, armBackAngle,
       clamp(14 + (poseData.armB.x || 0) * .6, 11, 24), 5, shade(hue, .68), edge, skin);
  drawPart(ctx, img, rects.torso, poseData.torso, 0, -h * .54);
  drawPart(ctx, img, rects.legF, poseData.legF, w * .14, -h * .52);
  limb(ctx, w * .13, -h * .34, legFrontAngle, h * .28, 6, shade(hue, .74), edge, boot);
  drawPart(ctx, img, rects.armF, poseData.armF, w * .16, -h * .60);
  limb(ctx, w * .16, -h * .58, armFrontAngle,
       clamp(14 + (poseData.armF.x || 0) * .8, 11, 27), 5, shade(hue, .82), edge, skin);
  drawPart(ctx, img, rects.head, poseData.head, 0, -h * .80);

  const weapon = poseData.weapon;
  if (weapon) drawWeapon(ctx, weapon, h, hue);
  if (poseData.dust) {
    ctx.save();
    ctx.globalAlpha = .35;
    ctx.fillStyle = '#d8c2a0';
    for (const side of [-1, 1]) {
      ctx.beginPath();
      ctx.ellipse(side * w * .22, -2, 7, 2.5, 0, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }
  ctx.restore();
}

function window(t, start, peak, end) {
  if (t <= start || t >= end) return 0;
  return t < peak ? (t - start) / (peak - start) : (end - t) / (end - peak);
}

function ribbon(ctx, path, width, hue, alpha, core = '#fff6d8') {
  if (alpha <= 0) return;
  ctx.save();
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.shadowColor = hue;
  ctx.shadowBlur = 18;
  ctx.strokeStyle = hue;
  ctx.globalAlpha = alpha * .30;
  ctx.lineWidth = width * 1.9;
  path(); ctx.stroke();
  ctx.shadowBlur = 9;
  ctx.globalAlpha = alpha * .72;
  ctx.lineWidth = width;
  path(); ctx.stroke();
  ctx.shadowBlur = 3;
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = core;
  ctx.lineWidth = Math.max(1.5, width * .26);
  path(); ctx.stroke();
  ctx.restore();
}

function line(ctx, x1, y1, x2, y2, width, alpha, hue) {
  ribbon(ctx, () => {
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2);
  }, width, hue, alpha);
}

function curve(ctx, x1, y1, cx, cy, x2, y2, width, alpha, hue, core) {
  ribbon(ctx, () => {
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.quadraticCurveTo(cx, cy, x2, y2);
  }, width, hue, alpha, core);
}

function dust(ctx, x, y, count, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = hue;
  ctx.lineWidth = 2;
  for (let i = 0; i < count; i++) {
    const dx = x - i * 13;
    ctx.beginPath();
    ctx.moveTo(dx - 8, y + (i % 2) * 2);
    ctx.lineTo(dx + 7, y - 4 - (i % 2) * 2);
    ctx.stroke();
  }
  ctx.restore();
}

function impact(ctx, x, y, alpha, hue, hit) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.shadowColor = '#fff8df';
  ctx.shadowBlur = 18;
  ctx.fillStyle = hit ? '#fff8df' : '#dbe9ff';
  ctx.beginPath();
  ctx.ellipse(x, y, 5 + alpha * 6, 3 + alpha * 3.5, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = hue;
  ctx.lineWidth = 2.5;
  for (let i = 0; i < 6; i++) {
    const q = i * Math.PI / 3;
    const inner = 7 + alpha * 5, outer = 14 + alpha * 16;
    ctx.beginPath();
    ctx.moveTo(x + Math.cos(q) * inner, y + Math.sin(q) * inner * .65);
    ctx.lineTo(x + Math.cos(q) * outer, y + Math.sin(q) * outer * .65);
    ctx.stroke();
  }
  ctx.globalAlpha = alpha * .55;
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.ellipse(x, y, 8 + alpha * 22, 5 + alpha * 12, 0, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

// ---------- 光效零件 ----------
// 六个角色不共用同一套笔画：每个流派只用属于自己的那几件，形状本身就是识别符。
function ring(ctx, x, y, rx, ry, width, alpha, hue, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = core || hue;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.ellipse(x, y, Math.max(.5, rx), Math.max(.5, ry), 0, 0, Math.PI * 2);
  ctx.stroke();
  ctx.restore();
}

// 掌印：中国功夫的读点——打在身上的是一只张开的手，不是一团光。
function palmPrint(ctx, x, y, s, alpha) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = '#ffffff';
  ctx.beginPath();
  ctx.ellipse(x, y, 3.4 * s, 4.2 * s, 0, 0, Math.PI * 2);
  ctx.fill();
  for (let i = 0; i < 4; i++) ctx.fillRect(x + 1.2 * s, y - 4.6 * s + i * 2.6 * s, 6.4 * s, 1.5 * s);
  ctx.fillRect(x - 1.4 * s, y + 3.2 * s, 4.4 * s, 1.5 * s);
  ctx.restore();
}

// 火星：断弧末端被甩出去的火点，带短拖尾。
function ember(ctx, x, y, k, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  for (let i = 0; i < 9; i++) {
    const a = (i / 8 - .5) * 1.5;
    const d = 10 + k * (24 + (i % 3) * 9);
    ctx.globalAlpha = alpha * (i % 3 ? .85 : 1);
    ctx.fillStyle = i % 3 ? hue : '#fff0dc';
    const px = x + Math.cos(a) * d, py = y + Math.sin(a) * d * .72;
    ctx.fillRect(px, py, 2.2, 2.2);
    ctx.fillRect(px - Math.cos(a) * 5, py - Math.sin(a) * 4, 1.3, 1.3);
  }
  ctx.restore();
}

// 拳套轮廓：拳击的速度残影，看得出是"这一拳的上一帧"。
function gloveGhost(ctx, x, y, s, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = hue;
  ctx.beginPath();
  ctx.ellipse(x, y, 6.5 * s, 5.4 * s, -.2, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillRect(x - 9.5 * s, y - 2.4 * s, 5 * s, 3.8 * s);
  ctx.globalAlpha = alpha * .95;
  ctx.strokeStyle = '#fff8e2';
  ctx.lineWidth = 1.9;
  ctx.beginPath();
  ctx.ellipse(x, y, 6.5 * s, 5.4 * s, -.2, 0, Math.PI * 2);
  ctx.stroke();
  // 拳背高光：不然缩到 44px 只剩两个金点
  ctx.globalAlpha = alpha * .8;
  ctx.fillStyle = '#fffdf2';
  ctx.beginPath();
  ctx.ellipse(x + 1.5 * s, y - 1.6 * s, 2.4 * s, 1.6 * s, -.2, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

// 实体月牙：卡波耶拉的踢是一条弧，不是圆点也不是直线。
function moon(ctx, cx, cy, r, rot, thick, alpha, hue, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(rot);
  ctx.globalAlpha = alpha;
  ctx.fillStyle = hue;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 12;
  ctx.beginPath();
  ctx.arc(0, 0, Math.max(2, r), -1.15, 1.15);
  ctx.arc(-thick * 1.6, 0, Math.max(2, r * .86), 1.0, -1.0, true);
  ctx.closePath();
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.globalAlpha = alpha * .85;
  ctx.strokeStyle = core || '#f4fffb';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(0, 0, Math.max(2, r), -1.1, 1.1);
  ctx.stroke();
  ctx.restore();
}

// 冲锋楔：摔角的"整个身体压上去"，比线条重得多。
function wedge(ctx, x0, y0, x1, y1, spread, alpha, hue, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha * .55;
  ctx.fillStyle = hue;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 16;
  ctx.beginPath();
  ctx.moveTo(x0, y0 - spread);
  ctx.lineTo(x1, y1);
  ctx.lineTo(x0, y0 + spread);
  ctx.closePath();
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.globalAlpha = alpha;
  ctx.fillStyle = core || '#f7ecff';
  ctx.beginPath();
  ctx.moveTo(x0 + spread * .8, y0 - spread * .42);
  ctx.lineTo(x1 - spread * .8, y1);
  ctx.lineTo(x0 + spread * .8, y0 + spread * .42);
  ctx.closePath();
  ctx.fill();
  ctx.restore();
}

// 爪痕：面具上的三道纹路留下的抓痕。
function claw(ctx, x, y, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = '#ffffff';
  ctx.lineCap = 'round';
  for (let i = 0; i < 3; i++) {
    ctx.lineWidth = 2.6 - i * .55;
    ctx.beginPath();
    ctx.moveTo(x - 6, y - 12 + i * 9);
    ctx.quadraticCurveTo(x + 7, y - 15 + i * 9, x + 13, y - 5 + i * 9);
    ctx.stroke();
  }
  ctx.restore();
}

// 水花：泰拳的汗/水在扫击线上被甩开。
function splash(ctx, x, y, k, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  for (let i = 0; i < 7; i++) {
    const a = -1.35 + i * .45;
    const d = 8 + k * (18 + (i % 2) * 9);
    ctx.globalAlpha = alpha * (i % 2 ? .8 : 1);
    ctx.fillStyle = i % 3 ? hue : '#e8feff';
    ctx.beginPath();
    ctx.ellipse(x + Math.cos(a) * d, y + Math.sin(a) * d * .9, 1.8, 2.6, a, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

// × 交叉：泰拳的双段落点。
function crossX(ctx, x, y, r, width, alpha, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = core || '#ffffff';
  ctx.lineWidth = width;
  ctx.lineCap = 'round';
  for (const dir of [1, -1]) {
    ctx.beginPath();
    ctx.moveTo(x - r * dir, y - r);
    ctx.lineTo(x + r * dir, y + r);
    ctx.stroke();
  }
  ctx.restore();
}

// 刀刃残像：一片有体积的斜切——尾端宽、尖端收成一点，边缘是鼓起的弓形。
// 长刃的"斩"必须读得出面；等粗的一根线在 40 多像素高的人物旁只会像飘带。
function bladeSlab(ctx, x0, y0, x1, y1, w, bow, alpha, hue, core) {
  if (alpha <= 0) return;
  const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len, ny = dx / len;
  const mx = x0 + dx * .5 + nx * bow, my = y0 + dy * .5 + ny * bow;
  // 刀根向前斜切一点，避免尾端是一根平口木棒
  const bx = x0 + dx / len * w * .35, by = y0 + dy / len * w * .35;
  const hw = w * .5;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = hue;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 11;
  ctx.beginPath();
  ctx.moveTo(bx + nx * hw, by + ny * hw);
  ctx.quadraticCurveTo(mx + nx * w * .30, my + ny * w * .30, x1, y1);
  ctx.quadraticCurveTo(mx - nx * w * .30, my - ny * w * .30, bx - nx * hw, by - ny * hw);
  ctx.closePath();
  ctx.fill();
  ctx.shadowBlur = 0;
  // 刃口：贴着内缘走一条细白线，尖端最亮，锋才落在对手身上
  ctx.globalAlpha = alpha * .9;
  ctx.strokeStyle = core || '#fff2e6';
  ctx.lineWidth = Math.max(1.1, w * .2);
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(bx + nx * hw * .55, by + ny * hw * .55);
  ctx.quadraticCurveTo(mx + nx * w * .18, my + ny * w * .18, x1, y1);
  ctx.stroke();
  ctx.restore();
}

// 刃尖收势：一个极小的菱形加两道反射线。这里不用十字——十字是命中爆点的语言。
function bladeTip(ctx, x, y, s, alpha, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.translate(x, y);
  ctx.globalAlpha = alpha;
  ctx.fillStyle = core || '#fff6ec';
  ctx.beginPath();
  ctx.moveTo(0, -s);
  ctx.lineTo(s * .5, 0);
  ctx.lineTo(0, s * .8);
  ctx.lineTo(-s * .5, 0);
  ctx.closePath();
  ctx.fill();
  ctx.globalAlpha = alpha * .7;
  ctx.strokeStyle = core || '#fff6ec';
  ctx.lineWidth = 1.2;
  ctx.beginPath(); ctx.moveTo(-s * 1.9, -s * .5); ctx.lineTo(-s * .9, -s * .2); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(s * .9, s * .45); ctx.lineTo(s * 1.8, s * .8); ctx.stroke();
  ctx.restore();
}

// 膝/肘的上顶：一条从下往上收窄的尖刺，泰拳的"顶"是有体积的，不是一根线。
function spike(ctx, x0, y0, x1, y1, w, alpha, hue, core) {
  if (alpha <= 0) return;
  const dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy) || 1;
  const nx = -dy / len * w, ny = dx / len * w;
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.fillStyle = hue;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 14;
  ctx.beginPath();
  ctx.moveTo(x0 - nx, y0 - ny);
  ctx.quadraticCurveTo(x0 + dx * .55 - nx * .55, y0 + dy * .55 - ny * .55, x1, y1);
  ctx.quadraticCurveTo(x0 + dx * .55 + nx * .55, y0 + dy * .55 + ny * .55, x0 + nx, y0 + ny);
  ctx.closePath();
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.globalAlpha = alpha * .95;
  ctx.strokeStyle = core || '#ffffff';
  ctx.lineWidth = 1.7;
  ctx.beginPath();
  ctx.moveTo(x0, y0);
  ctx.lineTo(x1, y1);
  ctx.stroke();
  ctx.restore();
}

// 平扫风压：中间厚、两端尖的透镜形，横向的低扫读作"一片风"而不是"一条尺子"。
function lens(ctx, x0, y0, x1, y1, thick, alpha, hue, core) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.translate((x0 + x1) / 2, (y0 + y1) / 2);
  ctx.rotate(Math.atan2(y1 - y0, x1 - x0));
  const half = Math.hypot(x1 - x0, y1 - y0) / 2;
  ctx.globalAlpha = alpha;
  ctx.fillStyle = hue;
  ctx.shadowColor = hue;
  ctx.shadowBlur = 12;
  ctx.beginPath();
  ctx.moveTo(-half, 0);
  ctx.quadraticCurveTo(0, -thick, half, 0);
  ctx.quadraticCurveTo(0, thick, -half, 0);
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.globalAlpha = alpha * .95;
  ctx.fillStyle = core || '#ffffff';
  ctx.beginPath();
  ctx.moveTo(-half * .78, 0);
  ctx.quadraticCurveTo(0, -thick * .34, half * .78, 0);
  ctx.quadraticCurveTo(0, thick * .34, -half * .78, 0);
  ctx.fill();
  ctx.restore();
}

// 月牙残影：只画外缘一段弧，不填充——三个实心月牙叠在一起会糊成一块绿斑。
function moonLine(ctx, cx, cy, r, rot, width, alpha, hue) {
  if (alpha <= 0) return;
  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(rot);
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = hue;
  ctx.lineWidth = width;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.arc(0, 0, Math.max(2, r), -1.05, 1.05);
  ctx.stroke();
  ctx.restore();
}

// 候选页（/atk_cand）要复用同一套笔画零件——分开实现会让"预览好看、实战难看"。
// 只导出纯绘制件，不含任何角色签名，避免候选页悄悄改到正式光效。
export {line, curve, dust, ring, palmPrint, ember, gloveGhost, wedge, claw, splash,
  crossX, spike, lens, bladeSlab, bladeTip};

// ---------- 六个角色的光效签名 ----------
// 0 梁小岚 · 中国功夫：缠丝劲——两股螺旋绕着中轴拧出去，末端一只手印（旋）
// 螺旋用短弧拼，不用 bandAlong：那是露娜扫踢的零件，两边都用就分不出是谁的招了。
function drawLiang(ctx, t, hue, hit) {
  const c = window(t, .04, .26, .70);
  const tail = window(t, .30, .46, .84);
  const k = ease(clamp((t - .04) / .30, 0, 1));
  const tip = 50 + k * 28 + (hit ? 0 : 4);
  // 中轴：一道细白芯，两股螺旋绕着它走，否则读成一串弹簧
  line(ctx, 20, -12, tip - 5, -12, 1.6, c * .5, '#ffffff');
  const N = 9, amp0 = 15, turns = 1.5;
  for (const [phase, weight] of [[0, 1], [Math.PI, .82]]) {
    for (let i = 0; i < N; i++) {
      const s0 = i / N, s1 = (i + 1) / N;
      const ph0 = s0 * turns * Math.PI * 2 + phase;
      const ph1 = s1 * turns * Math.PI * 2 + phase;
      const x0 = 18 + (tip - 18) * s0, x1 = 18 + (tip - 18) * s1;
      const y0 = -12 + Math.sin(ph0) * amp0 * (1 - .70 * s0);
      const y1 = -12 + Math.sin(ph1) * amp0 * (1 - .70 * s1);
      // 中段最粗、两端收细：一股劲从掌根推到手心
      const w = weight * (1.6 + 3.6 * Math.sin(Math.PI * (s0 + s1) / 2)) * c;
      curve(ctx, x0, y0, (x0 + x1) / 2 + Math.cos(ph0) * 3, (y0 + y1) / 2, x1, y1,
        w, c, hue, '#dff2ff');
    }
  }
  ring(ctx, tip, -12, 9.5, 7.5, 1.6, c * .55, hue, '#ffffff');
  palmPrint(ctx, tip + 5, -12, .8, c * .85);
  dust(ctx, 18 + (tip - 18) * .45, 7, 2, tail * .28, hue);
}

// 1 阿迪 · 卡拉里：一撩一劈交成 X，两刀都从身体外侧起手（交叉点在前方 46px，不遮人）
function drawAdi(ctx, t, hue, hit) {
  const drawOut = window(t, .02, .10, .30);   // 抽剑
  const up = window(t, .04, .16, .48);        // 上撩：胯侧撩到头顶
  const down = window(t, .12, .24, .58);      // 下劈：肩上劈到腰下，压在撩刃之上
  const tail = window(t, .32, .44, .80);
  const k = ease(clamp((t - .10) / .30, 0, 1));
  const gap = hit ? 0 : 6;
  // 抽剑痕贴着身体外侧竖着拉，刻意不进躯干
  bladeSlab(ctx, 20, 8, 25, -34, 5, -3, drawOut * .5, hue);
  // 上撩：起点在胯侧外侧，向右上撩到对手头顶，不穿过身体；比下劈更细更淡，主次分明
  bladeSlab(ctx, 24, 26, 78 - gap, -30, 10, 8, up * .88, hue);
  bladeSlab(ctx, 54, 4, 77 - gap, -29, 3, 4, up * .8, hue, '#ffe9df');
  // 下劈：从肩外侧劈到对手腰下，压在撩刃之上，两刀交成 X
  bladeSlab(ctx, 22, -36, 96 - gap, 26, 16, -9, down, hue);
  bladeSlab(ctx, 52, -4, 95 - gap, 25, 4, -3, down * .95, hue, '#ffffff');
  bladeTip(ctx, 96 - gap, 26, 4.6 + down * 2.4, down, '#fff6ec');
  ember(ctx, 92 - gap, 20, k, down * .75, hue);
  dust(ctx, 54, 28, 3, tail * .35, hue);
}

// 2 杰登 · 拳击：三重拳影 + 直线气柱 + 硬边十字（直）
function drawJaden(ctx, t, hue, hit) {
  const jab = window(t, .02, .12, .26);
  const cross = window(t, .13, .22, .40);
  const follow = window(t, .24, .34, .60);
  const base = hit ? 0 : 4;
  for (let i = 0; i < 3; i++) {
    const y = -22 + i * 10;
    line(ctx, 22, y, 34 + i * 9, y - 2, 6 - i, jab * (.65 - i * .15), hue);
  }
  gloveGhost(ctx, 36 + base, -22, 1.7, jab, hue);
  gloveGhost(ctx, 52 + base, -13, 1.65, cross, hue);
  gloveGhost(ctx, 68 + base, -3, 1.6, follow, hue);
  for (let i = 0; i < 3; i++) {
    const y = -14 + i * 10;
    line(ctx, 44 + base + i * 4, y, 56 + base + i * 4, y - 2, 2.6, cross * .5, '#fff4cc');
  }
  ring(ctx, 70 + base, -5, 13 + follow * 10, 10 + follow * 7, 1.6, follow * .4, hue);
  dust(ctx, 34, 19, 2, window(t, .28, .38, .64) * .35, hue);
}

// 3 露娜 · 卡波耶拉：一记贴胯起来的扫踢弧——细、长、末端收锋，不落到地面
function drawLuna(ctx, t, hue, hit) {
  const spin = window(t, .05, .24, .64);
  const k = ease(clamp((t - .05) / .34, 0, 1));
  const tip = 102;                    // 设计尺寸的末端；EFFECT_REACH[3] 与它对齐
  // 残影：同形两层，往后上方让开。两端一律收在腰胯高度以上，
  // 不再有垂到地面的尖尾——那几条"地上的乱弧"就是尾巴掉到地板上造成的。
  for (let i = 2; i >= 1; i--) {
    bandAlong(ctx, arcPts(20, -20 + i * 3, (tip - 26) * (1 - i * .06), 26, -.85, .45, 22),
      spikeW(22, .52, 5 - i, 1), spin * (.20 - i * .05), hue);
  }
  // 主刃：从胯前起，向外张到末端；中段最厚、两端收尖，读作"腿扫过去"
  bandAlong(ctx, arcPts(18, -18, tip - 20, 30, -.88, .5, 24),
    spikeW(24, .46, 9 + k * 2, 1), spin, hue);
  // 收锋：末端再压一小段弧，别让轨迹断在半空
  bandAlong(ctx, arcPts(tip - 26, -12, 22, 20, -.7, .55, 10), spikeW(10, .4, 3, .8), spin * .85, hue);
}

// —— 露娜普攻专用零件 ——
// 舞台坐标：原点＝攻击原点（脚下上方 17px），+x 朝对手，+y 向下。
// 月牙已从"实心厚块"改成"锥形光带"：沿线采样、按点给宽度、两端收尖，
// 末端正好落在 EFFECT_REACH[3] 上，所以缩放后光效范围＝判定范围。

// 沿线带的锥形光：pts 采样点 + 每点宽度，两端收尖，刃口压一条亮线。
export function bandAlong(ctx, pts, widths, alpha, hue, core) {
  if (alpha <= 0 || pts.length < 2) return;
  const N = pts.length - 1, out = [], inn = [];
  for (let i = 0; i <= N; i++) {
    const p = pts[i], q = pts[Math.min(N, i + 1)], b = pts[Math.max(0, i - 1)];
    const tx = q[0] - b[0], ty = q[1] - b[1], len = Math.hypot(tx, ty) || 1;
    const w = widths[i] * .5;
    out.push([p[0] - ty / len * w, p[1] + tx / len * w]);
    inn.push([p[0] + ty / len * w, p[1] - tx / len * w]);
  }
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(out[0][0], out[0][1]);
  for (let i = 1; i <= N; i++) ctx.lineTo(out[i][0], out[i][1]);
  for (let i = N; i >= 0; i--) ctx.lineTo(inn[i][0], inn[i][1]);
  ctx.closePath();
  ctx.shadowColor = hue; ctx.shadowBlur = 14;
  ctx.globalAlpha = alpha * .9; ctx.fillStyle = hue; ctx.fill();
  ctx.shadowBlur = 0;
  // 刃口：外缘白线，只走中后段，末端最亮
  ctx.beginPath();
  for (let i = 0; i <= N; i++) {
    const s = i / N;
    if (s < .18) continue;
    i === 0 ? ctx.moveTo(out[i][0], out[i][1]) : ctx.lineTo(out[i][0], out[i][1]);
  }
  ctx.globalAlpha = alpha * .85;
  ctx.strokeStyle = core || '#f4fffb';
  ctx.lineWidth = 1.2; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.stroke();
  ctx.restore();
}

// 采样椭圆/圆弧上的点，供 bandAlong 使用。
export function arcPts(cx, cy, rx, ry, a0, a1, n) {
  const pts = [];
  for (let i = 0; i <= n; i++) {
    const a = a0 + (a1 - a0) * i / n;
    pts.push([cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]);
  }
  return pts;
}

// 中线粗、两端收尖的宽度表
export function spikeW(n, peakAt, wMax, wEnd = 1.2) {
  const ws = [];
  for (let i = 0; i <= n; i++) {
    const s = i / n;
    const k = s < peakAt ? Math.pow(s / peakAt, .8) : Math.pow((1 - s) / (1 - peakAt), 1.1);
    ws.push(wEnd + (wMax - wEnd) * k);
  }
  return ws;
}

// 4 火面 · 摔角：抱摔——上下两条臂合成一把钳子夹到一点，夹住再炸开（夹）
function drawHuomian(ctx, t, hue, hit) {
  const wind = window(t, .02, .14, .36);
  const grab = window(t, .06, .24, .58);
  const burst = window(t, .20, .36, .72);
  const k = ease(clamp((t - .06) / .26, 0, 1));
  const tip = 52 + k * 20 + (hit ? 0 : 5);
  // 蓄压：贴身体外侧的一口气，不进躯干
  ring(ctx, 14, -8, 6 + wind * 6, 10 + wind * 8, 2.2, wind * .45, hue);
  // 上臂从肩后压下来、下臂从腰侧抬上来，两条楔形收到同一点——这就是"夹"
  wedge(ctx, 16, -30, tip, -12, 7 + grab * 3, grab, hue, '#f0e4ff');
  wedge(ctx, 16, 4, tip, -12, 6 + grab * 3, grab * .9, hue, '#f0e4ff');
  // 夹住的那一下：三道爪痕压在交汇点上
  claw(ctx, tip + 2, -14, burst, hue);
  ring(ctx, tip, -12, 10 + burst * 12, 8 + burst * 8, 2.2, burst * .5, hue);
  dust(ctx, tip * .5, 12, 3, burst * .45, hue);
}

// 5 娜琳 · 泰拳：正蹬——先提膝，再一脚笔直蹬到对手身上，落点一个 ×（直）
function drawNalin(ctx, t, hue, hit) {
  const knee = window(t, .02, .12, .34);
  const kick = window(t, .10, .26, .60);
  const tail = window(t, .30, .44, .80);
  const k = ease(clamp((t - .10) / .26, 0, 1));
  const tip = 56 + k * 32 + (hit ? 0 : 5);
  // 提膝：先往上一顶，把"腿起来了"交代清楚
  spike(ctx, 24, 12, 38, -22, 12, knee, hue, '#e8feff');
  splash(ctx, 40, -24, knee, knee * .8, hue);
  // 蹬：一条笔直的中线，末端一块钝脚掌（做成尖的就变刺了）
  lens(ctx, 18, -8, tip, -8, 11 + kick * 5, kick, hue, '#eaffff');
  line(ctx, 24, -8, tip - 8, -8, 2.8, kick * .9, '#ffffff');
  ctx.save();
  ctx.globalAlpha = kick * .95;
  ctx.fillStyle = '#e8feff';
  ctx.beginPath();
  ctx.ellipse(tip - 2, -8, 3.4, 8 + kick * 3, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  // 落点：泰拳的"顶到了"就是一个 ×，汗珠跟着甩出去
  crossX(ctx, tip + 1, -8, 5 + kick * 4, 2.6, kick * .9, '#ffffff');
  splash(ctx, tip + 4, -8, kick, kick * .85, hue);
  dust(ctx, tip * .5, 8, 2, tail * .3, hue);
}

// 光效名：审核页与日志用，顺带把"一套光效"钉成可命名的东西。
export const EFFECT_NAMES = ['缠丝旋刺', '撩劈交刃', '三重拳影', '细刃扫踢', '合钳抱摔', '正蹬直踹'];

const DRAWERS = [drawLiang, drawAdi, drawJaden, drawLuna, drawHuomian, drawNalin];

// 每个角色光效"画到最远"的 x（设计尺寸下的可见末端，alpha>70 的最外一列）。
// 渲染时按 真实 reach / 本表 缩放，让光效末端正好落在判定距离上——
// 光效扫过去了却没掉血，玩家只会当成 bug。
// 这六个数不是算出来的，是 /atk_lab 反解出来的：二分一个缩放比 s，使按 s 画出的
// 可见末端正好等于 range，再取 range / s。光晕和半透明叠加都不随缩放线性变化，
// 所以"设计末端 × 缩放比"这种算法会偏（阿迪就偏了 20px）。改了任何一笔画法都要重跑一遍。
export const EFFECT_REACH = [88, 122, 92, 104, 93, 120, 88];

// 在已 translate 到攻击原点、rotate 到攻击角度的 ctx 上绘制。
// reach 为真实攻击距离（像素）；缺省 0 表示按设计尺寸原样绘制（预览页用）。
export function drawAttack(ctx, role, t, hue, hit = true, reach = 0) {
  const index = clamp(Math.round(role) || 0, 0, DRAWERS.length - 1);
  // 下限定到 .45：阿迪的画法最长（136），真实射程只有 74，系数约 .54
  const s = reach > 0 ? clamp(reach / EFFECT_REACH[index], .45, 1.8) : 1;
  ctx.save();
  if (s !== 1) ctx.scale(s, s);
  DRAWERS[index](ctx, clamp(t, 0, 1), hue || '#8cccf7', !!hit);
  ctx.restore();
}

// ---------- 技能：露娜旋风踢 ----------
// 判定是压扁的地面圆 ellipse(radius, radius*SPIN_SQUASH)，光效必须同形同大小。
// 必须与 config.py 的 SKILL_TUNING[3]["spin_squash"] 一致，verify 会盯着这两个数。
export const SPIN_SQUASH = .55;

// 半径在开局就是满的：伤害在脉冲瞬间按满半径结算，光效若从小长大，
// 出手那一帧看起来只刮到脚边一小圈，玩家会以为"圈外也能被打到"。
//
// whirl = 这是第几圈（1/2/3）：服务端每圈发一个 skill_spin，一次调用只转满一整圈。
// 以前是一个实例连转 2.2 圈、0.28 秒发一个，实战里根本数不清转了几次——
// 现在三圈＝三次独立旋转，刃口每一圈都从原地重新起头，数得出"一、二、三"。
export function drawSpin(ctx, t, scale, whirl = 1) {
  t = clamp(t, 0, 1);
  const stage = clamp(Math.round(whirl || 1), 1, 3);
  const rx = scale * (1 + t * .04), ry = rx * SPIN_SQUASH;
  const fade = 1 - t * t;          // 起手最亮，收尾才淡，尾巴不会一上来就灰
  const turn = -t * Math.PI * 2;   // 一圈：0 → −360°，方向固定不抖
  // 1 判定边界：分成三段，转过第几圈就点亮几段——"三圈"这件事直接写在范围线上，
  //   不再额外加小方块（44px 的人物脚边放三格 7px 的点，玩家只会当成噪点）。
  ctx.strokeStyle = '#5fdcab';
  for (let i = 0; i < 3; i++) {
    const from = -Math.PI / 2 + i * Math.PI * 2 / 3 + .12;
    ctx.globalAlpha = (i < stage ? .95 : .3) * fade;
    ctx.lineWidth = i < stage ? 2.2 : 1.4;
    ctx.beginPath(); ctx.ellipse(0, 0, rx, ry, 0, from, from + Math.PI * 2 / 3 - .24); ctx.stroke();
  }
  // 2 刃光拖尾：白刃口在最前，后面两道渐淡渐细的旧位置
  ctx.shadowColor = '#b9ffe0'; ctx.shadowBlur = 12 + stage * 3;
  const LEN = Math.PI * .46;
  for (let i = 0; i < 3; i++) {
    const start = turn + i * LEN * .86;
    ctx.globalAlpha = fade * (.92 - i * .3);
    ctx.strokeStyle = i === 0 ? '#eafff6' : '#6ee0ae';
    ctx.lineWidth = (7 + stage * 1.2) * (1 - i * .26) * (1 - t * .35) + 1;
    ctx.beginPath(); ctx.ellipse(0, 0, rx, ry, 0, start, start + LEN); ctx.stroke();
  }
  // 3 刃口亮点：这一圈转到哪，亮点就在哪——三圈各转一整圈，眼睛跟着点走
  ctx.globalAlpha = fade;
  ctx.fillStyle = '#ffffff'; ctx.shadowBlur = 16;
  ctx.beginPath();
  ctx.ellipse(Math.cos(turn) * rx, Math.sin(turn) * ry, 4.2, 3.4, turn, 0, Math.PI * 2);
  ctx.fill();
  // 4 圈内收束涡流：佐证旋转，尺度锁在边界以内，不会被误读成范围
  ctx.shadowBlur = 0;
  ctx.globalAlpha = fade * .45; ctx.strokeStyle = '#3f9b7c'; ctx.lineWidth = 2;
  for (let i = 0; i < 2; i++) {
    const start = turn * .5 + i * Math.PI;
    ctx.beginPath(); ctx.ellipse(0, 0, rx * .58, ry * .58, 0, start, start + Math.PI * .85); ctx.stroke();
  }
  // 5 边界碎屑：正好落在椭圆上，跟着这一圈一起走
  ctx.globalAlpha = fade * .9; ctx.fillStyle = '#b9ffe0';
  for (let i = 0; i < 12; i++) {
    const q = i * Math.PI / 6 + turn;
    ctx.fillRect(Math.cos(q) * rx - 1.2, Math.sin(q) * ry - 1.2, 2.4, 2.4);
  }
  ctx.globalAlpha = 1;
}

// 拾取道具时在角色头顶飘一次「+N 能量」。
// 放在 fx 库里而不是渲染器的闭包里：核对页要用同一份代码画出来，
// 否则"预览一套、实战另一套"——这个坑之前已经踩过一次（转圈光效）。
export function drawEnergyPop(ctx, t, amount) {
  if (!(amount > 0)) return;
  ctx.save();
  ctx.globalAlpha = 1 - t;
  ctx.shadowColor = '#ffd275'; ctx.shadowBlur = 10;
  ctx.fillStyle = '#fff3c4';
  ctx.font = '700 13px "Microsoft YaHei",sans-serif';
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText('+' + Math.round(amount) + ' 能量', 0, -30 - t * 24);
  ctx.restore();
}

// 身体绕腰的刃光：turns = 已经转了几圈（0..3，可带小数）。
// 由技能剩余时间换算，三圈正好转三次；放在这里是为了让核对页画的和游戏里一模一样。
export function drawSpinBody(ctx, x, y, turns) {
  const a = clamp(turns, 0, 3) * Math.PI * 2;
  const cy = y - 24;
  ctx.save();
  ctx.shadowColor = '#b9ffe0'; ctx.shadowBlur = 12;
  for (let i = 0; i < 3; i++) {
    const s = a - i * .55;
    ctx.globalAlpha = .85 - i * .26;
    ctx.strokeStyle = i ? '#6ee0ae' : '#eafff6';
    ctx.lineWidth = 3.4 - i * .9;
    ctx.beginPath(); ctx.ellipse(x, cy, 24, 10, 0, s, s + Math.PI * .62); ctx.stroke();
  }
  ctx.globalAlpha = .95; ctx.fillStyle = '#ffffff';
  ctx.beginPath();
  ctx.ellipse(x + Math.cos(a) * 24, cy + Math.sin(a) * 10, 3.2, 2.6, a, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

// ---------- 逐帧 PNG 序列管线（垂直切片：梁小岚 = role 0） ----------
// 资产可被同名手绘 PNG 直接替换，加载与采样逻辑不变。
const STRIP_DIRS = {
  0: 'liang', 1: 'adi', 2: 'jaden', 3: 'luna', 4: 'huomian', 5: 'nalin',
  6: 'goku',
};
export const STRIP_COUNTS = {attack: 12, move: 8};
// 帧画布内精灵区的高度（画布上方/左右带留白，供出招位移使用）。
// 渲染按这个高度换算缩放，角色在屏幕上的大小与整张原图绘制时完全一致。
export const STRIP_H = 64;
// 攻击 12 帧的归一化时刻（非均匀：预备舒展、命中段更密、回正渐慢）。
const ATTACK12_TIMES = [0, .06, .12, .22, .30, .38, .46, .54, .62, .72, .84, 1];
// 有形态的角色：每个形态一套逐帧目录，下标 0 就是 STRIP_DIRS 里的基础形态。
const FORM_STRIPS = {
  6: ['goku', 'goku-f1', 'goku-f2', 'goku-f3', 'goku-f4', 'goku-f5', 'goku-f6'],
};
const stripImgs = new Map();
const key = (dir, action, i) => dir + ':' + action + ':' + i;
function dirFor(role, form = 0) {
  const forms = FORM_STRIPS[role];
  if (forms && forms[form]) return forms[form];
  return STRIP_DIRS[role];
}

export function preloadStrips(base = '') {
  const dirs = new Set(Object.values(STRIP_DIRS));
  for (const forms of Object.values(FORM_STRIPS)) forms.forEach((d) => dirs.add(d));
  for (const role of dirs) {
    for (const action of ['attack', 'move']) {
      for (let i = 0; i < STRIP_COUNTS[action]; i++) {
        const im = new Image();
        im.src = base + '/assets/anim/' + role + '/' + action + '/'
                 + String(i).padStart(2, '0') + '.png';
        stripImgs.set(key(role, action, i), im);
      }
    }
  }
}

export function hasStrip(role, form = 0) {
  return !!dirFor(role, form);
}

function attackIndex(t) {
  const tt = clamp(t, 0, 1);
  let i = 0;
  while (i < ATTACK12_TIMES.length - 2 && tt > ATTACK12_TIMES[i + 1]) i++;
  return i;
}

// 在已 translate 到脚底原点、已按 facing 镜像的 ctx 上贴当前帧。
// 返回 false 表示该角色无逐帧资产或素材未就绪，调用方回退到骨架姿态。
export function drawStrip(ctx, role, action, phase, h, form = 0) {
  const dir = dirFor(role, form);
  if (!dir) return false;
  const idx = action === 'attack'
    ? attackIndex(phase)
    : ((Math.floor(phase * STRIP_COUNTS.move) % STRIP_COUNTS.move) + STRIP_COUNTS.move) % STRIP_COUNTS.move;
  const im = stripImgs.get(key(dir, action, idx));
  if (!im || !im.complete || !im.naturalWidth) return false;
  const s = h / STRIP_H;
  const dw = im.naturalWidth * s, dh = im.naturalHeight * s;
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(im, -dw / 2, -dh, dw, dh);
  return true;
}

// 命中爆点：同一记命中，不同流派留不同的痕迹。
// style 与角色同索引；角色只有 44px 高，爆点控制在 25px 量级，靠形状和高对比表达打击。
export function drawImpact(ctx, t, hue, style = 0) {
  const s = clamp(Math.round(style) || 0, 0, 5);
  const k = 1 - Math.pow(1 - Math.min(1, t / .34), 2);   // 起爆快、外扩慢
  const fade = Math.max(0, 1 - t);
  ctx.save();
  if (s === 0) {
    // 梁小岚：气劲。同心正圆 + 中心亮点，收得干净。
    ring(ctx, 0, 0, 7 + k * 13, 7 + k * 13, 1.8, fade * .55, hue);
    ring(ctx, 0, 0, 13 + k * 20, 13 + k * 20, 1.2, fade * .3, hue);
    ctx.globalAlpha = Math.min(1, fade * 1.3);
    ctx.fillStyle = '#ffffff';
    ctx.beginPath();
    ctx.arc(0, 0, 3.4, 0, Math.PI * 2);
    ctx.fill();
  } else if (s === 1) {
    // 阿迪：刃切。两道对角薄长条，比谁都"薄"，末端甩火星。
    ctx.globalAlpha = Math.min(1, fade * 1.2);
    ctx.fillStyle = '#ffffff';
    for (const [ang, mul] of [[-.55, 1], [-.15, .78]]) {
      ctx.save();
      ctx.rotate(ang);
      ctx.fillRect(-(10 + k * 12) * mul, -1.3, (20 + k * 24) * mul, 2.6);
      ctx.restore();
    }
    ctx.globalAlpha = fade * .85;
    for (let i = 0; i < 6; i++) {
      const a = (i / 5 - .5) * 1.4;
      const d = 8 + k * 18;
      ctx.fillStyle = i % 2 ? hue : '#fff0dc';
      ctx.fillRect(Math.cos(a) * d, Math.sin(a) * d * .8, 2, 2);
    }
  } else if (s === 2) {
    // 杰登：拳击。硬边十字 + 方框，像拳台闪光灯打出来的一记。
    const L = 9 + k * 10;
    ctx.globalAlpha = Math.min(1, fade * 1.35);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(-L, -1.6, L * 2, 3.2);
    ctx.fillRect(-1.6, -L * .8, 3.2, L * 1.6);
    ctx.globalAlpha = fade * .45;
    ctx.strokeStyle = hue;
    ctx.lineWidth = 1.4;
    ctx.strokeRect(-L - 4, -L * .8 - 4, L * 2 + 8, L * 1.6 + 8);
  } else if (s === 3) {
    // 露娜：月牙。半月 + 一圈转体残影，没有一根直线。
    moon(ctx, 0, 0, 8 + k * 8, -.4, 5, Math.min(1, fade * 1.3), hue, '#f4fffb');
    ring(ctx, 0, 0, 10 + k * 14, (10 + k * 14) * .8, 1.4, fade * .4, hue);
  } else if (s === 4) {
    // 火面：摔角。放射粗三角，视觉上最重，环也最大。
    ctx.globalAlpha = Math.min(1, fade * 1.2);
    ctx.fillStyle = '#ffffff';
    for (let i = 0; i < 4; i++) {
      ctx.save();
      ctx.rotate(i * Math.PI / 2 + .4);
      ctx.beginPath();
      ctx.moveTo(4 + k * 6, -2.6);
      ctx.lineTo(12 + k * 12, 0);
      ctx.lineTo(4 + k * 6, 2.6);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }
    ring(ctx, 0, 0, 10 + k * 18, (10 + k * 18) * .85, 2.2, fade * .5, hue);
  } else {
    // 娜琳：泰拳。交叉 × 加四散的水点。
    crossX(ctx, 0, 0, 7 + k * 7, 2.6, Math.min(1, fade * 1.3), '#ffffff');
    ctx.globalAlpha = fade * .85;
    ctx.fillStyle = hue;
    for (let i = 0; i < 8; i++) {
      const a = (i / 7) * Math.PI * 2;
      const d = 8 + k * 16;
      ctx.beginPath();
      ctx.ellipse(Math.cos(a) * d, Math.sin(a) * d * .8, 1.6, 2.4, a, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  ctx.restore();
}

// ── 第 7 个角色：孙悟空（极简版，先复用第一个角色的骨架）──
ATTACKS.push(ATTACKS[0]);
MOVE_TUNING.push({lean:1, bob:2.4, leg:.40, arm:.30, armB:.68, armF:-.66});
MOVES.push(MOVES[0]);
DRAWERS.push(drawLiang);
ROLE_NAMES.push('孙悟空');
EFFECT_NAMES.push('气功冲击');
