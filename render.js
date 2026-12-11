import {drawFeatures} from './feature_views.js';
import {bodyAt, moveAt, drawAttack, drawFighter, drawImpact, drawSpin, drawSpinBody, drawEnergyPop, hasStrip, drawStrip, preloadStrips} from './attack_frames.js';
// Canvas only: accepts server state, draws it, never changes game rules.
export function startRenderer({canvas, ctx, size, poses, ground, sprites, forms, color, teacher, showNames, onError, frame}){
 let player,players,state,reached,predicted,clock=performance.now(),sourceError='';
 let hitstop={until:0,start:0,seen:''};   // 命中顿帧状态：冻结动画时间并震屏，不动伤害判定
 preloadStrips();
 function changeResolution(){
  const dpr=Math.min(devicePixelRatio||1,1.5);
  // 取布局尺寸（clientWidth/Height），不用 getBoundingClientRect：
  // 手机竖屏强制横置时整块舞台是 rotate(90deg) 的，rect 拿到的是旋转后的包围盒（宽高互换），
  // 画面会按错误比例缩到中间一条。clientWidth 不受 transform 影响。
  const cw=canvas.clientWidth||canvas.getBoundingClientRect().width;
  const ch=canvas.clientHeight||canvas.getBoundingClientRect().height;
  const w=Math.max(1,Math.round(cw*dpr)), h=Math.max(1,Math.round(ch*dpr));
  if(w!==canvas.width || h!==canvas.height){canvas.width=w;canvas.height=h}
}
new ResizeObserver(changeResolution).observe(canvas);

function camera(dt){
  const blend=Math.max(.12,1-Math.exp(-dt/65));
  for(const p of players){
    const spot=poses.get(p.id);
    const local=p.id===player?.id&&predicted;
    const tx=local?predicted.x:p.x, ty=local?predicted.y:p.y;
    const dx=tx-spot.x;
    spot.x += dx*blend;spot.y += (ty-spot.y)*blend;
    spot.xv=dx;
  }
  const scale=Math.min(canvas.width/size.w,canvas.height/size.h);
  return {x:0,y:0,scale,dx:(canvas.width-scale*size.w)/2,dy:(canvas.height-scale*size.h)/2};
}

function circle(x,y,rx,ry){
  ctx.beginPath();ctx.ellipse(x,y,rx,ry,0,0,Math.PI*2);
}
function glow(x,y,r,hue,opacity=1){
  ctx.save();ctx.globalAlpha=opacity;ctx.shadowColor=hue;ctx.shadowBlur=15;
  circle(x,y,r,r*.32);ctx.strokeStyle=hue;ctx.lineWidth=2.5;ctx.stroke();ctx.restore();
}
function hexOutline(cx,cy,r,squash){
  ctx.beginPath();
  for(let i=0;i<6;i++){
    const a=i*Math.PI/3-Math.PI/2;
    const px=cx+Math.cos(a)*r,py=cy+Math.sin(a)*r*squash;
    if(i===0)ctx.moveTo(px,py);else ctx.lineTo(px,py);
  }
  ctx.closePath();
}
// 能量穹顶罩：back 层在角色身后铺色/蜂窝/流光，front 层在角色身前勾边与底环。
function shieldDome(x,y,barrier,now,front){
  const s=Math.min(1,barrier/65),rx=27+s*4,ry=28+s*4,cy=y-20;
  if(!front){
    ctx.save();
    const grad=ctx.createLinearGradient(x,cy-ry,x,cy+ry);
    grad.addColorStop(0,`rgba(140,236,255,${.26*s})`);
    grad.addColorStop(.55,`rgba(90,190,240,${.12*s})`);
    grad.addColorStop(1,`rgba(60,140,210,${.04*s})`);
    ctx.fillStyle=grad;
    ctx.beginPath();ctx.ellipse(x,cy,rx,ry,0,0,Math.PI*2);ctx.fill();
    ctx.save();ctx.clip();
    ctx.strokeStyle=`rgba(168,246,255,${.22*s})`;ctx.lineWidth=1;
    const drift=(now/2600)%12;
    for(let row=0;row<5;row++)for(let col=-3;col<=3;col++){
      hexOutline(x+col*12+(row%2?6:0)+drift,cy-ry+8+row*11,7,.6);
      ctx.stroke();
    }
    ctx.globalAlpha=.2*s;ctx.fillStyle='#eaffff';
    const band=x-rx-26+((now/1200)%(rx*2+52));
    ctx.beginPath();ctx.moveTo(band,cy-ry);ctx.lineTo(band+10,cy-ry);
    ctx.lineTo(band+24,cy+ry);ctx.lineTo(band+14,cy+ry);
    ctx.closePath();ctx.fill();
    ctx.restore();ctx.restore();
  }else{
    const pulse=.6+.4*Math.sin(now/160);
    ctx.save();
    ctx.shadowColor='#7ce9ff';ctx.shadowBlur=10+s*12;
    ctx.strokeStyle=`rgba(152,240,255,${.5+.25*pulse})`;ctx.lineWidth=2+s;
    ctx.beginPath();ctx.ellipse(x,cy,rx,ry,0,Math.PI,Math.PI*2);ctx.stroke();
    ctx.globalAlpha=.35+.2*pulse;ctx.lineWidth=1.5;
    ctx.beginPath();ctx.ellipse(x,cy,rx,ry,0,0,Math.PI);ctx.stroke();
    ctx.shadowBlur=0;ctx.globalAlpha=.5+.2*pulse;ctx.lineWidth=2;
    ctx.setLineDash([5,5]);ctx.lineDashOffset=-now/90;
    ctx.beginPath();ctx.ellipse(x,cy+ry*.72,rx*.85,ry*.16,0,0,Math.PI*2);ctx.stroke();
    ctx.restore();
  }
}

// 用攻击特效反查当前角色的动作帧；伤害数据完全由服务端决定，这里只取时间轴。
function attackFor(p, now){
  if(!state?.fx)return null;
  let best=null,bestT=0,bestDist=Infinity;
  const offset=(now-reached)/1000;
  for(const fx of state.fx){
    if(fx[0]!=='attack'||fx[4]!==p.role)continue;
    const t=(fx[1]+offset)/fx[7];
    if(t<0||t>=1)continue;
    const dx=fx[2]-p.x,dy=fx[3]-(p.y-17),dist=dx*dx+dy*dy;
    if(dist<bestDist){bestDist=dist;best=fx;bestT=t;}
  }
  if(!best||bestDist>40*40)return null;
  return {t:bestT,hit:best[6]<1.5};
}

// 受击白闪：命中后 120ms 内把角色整体提亮。用“亮一下”替代震屏表达打击力。
function hitFlash(p, now){
  if(!state?.fx)return 0;
  let best=0;
  for(const fx of state.fx){
    if(fx[0]!=='hit')continue;
    const age=(now-reached)/1000-fx[1];
    if(age<0||age>.12)continue;
    if(Math.hypot(fx[2]-p.x,fx[3]+25-p.y)>46)continue;
    best=Math.max(best,1-age/.12);
  }
  return best;
}

function sprite(p, now, animNow){
  const v=poses.get(p.id), {x,y}=v;
  if(!p.hp)return;
  const formImg=forms && forms[p.form];
  const hue=color(p.role), img=formImg||sprites[p.role], self=p.id===player?.id, dummy=p.team===0;
  circle(x,y+2,22,5);ctx.fillStyle='#080d16b3';ctx.fill();
  if(dummy){
    ctx.save();ctx.strokeStyle='#ff9c5c';ctx.lineWidth=2;
    circle(x,y+2,26,9);ctx.stroke();
    ctx.globalAlpha=.55;circle(x,y+2,32,12);ctx.stroke();
    ctx.restore();
  }
  if(self||p.bonus)glow(x,y+2,23,p.bonus?'#ffd481':hue,.75);
  if(p.shield){
    ctx.save();ctx.setLineDash([3,4]);circle(x,y+1,24,7);
    ctx.strokeStyle='#88effe';ctx.lineWidth=1.5;ctx.stroke();ctx.restore();
  }
  if(p.skillActive)glow(x,y+2,27,'#ffd481',.5);
  if(p.barrier>0)shieldDome(x,y,p.barrier,now,false);
  if(p.slowLeft>0){
    ctx.save();ctx.strokeStyle='#a8b0c8';ctx.lineWidth=2;ctx.setLineDash([4,5]);
    ctx.globalAlpha=.75;circle(x,y+3,20,6);ctx.stroke();ctx.restore();
  }
  if(p.boosted){
    ctx.save();ctx.strokeStyle='#78e8f1';ctx.lineWidth=2;
    ctx.globalAlpha=.55+.25*Math.sin(now/120);
    for(let i=0;i<3;i++){
      const yy=y-8+i*8;
      ctx.beginPath();
      ctx.moveTo(x-p.facing*(18+i*9),yy);ctx.lineTo(x-p.facing*(30+i*9),yy);
      ctx.stroke();
    }
    ctx.restore();
  }
  if(p.skillActive&&p.role===2){
    const left=p.skillLeft||0,t=now/1000;
    ctx.save();
    ctx.strokeStyle='#ffd275';ctx.lineWidth=3;ctx.globalAlpha=.9;
    ctx.beginPath();ctx.ellipse(x,y+2,25,9,0,-Math.PI/2,-Math.PI/2+Math.PI*2*Math.min(1,left/4.5));ctx.stroke();
    ctx.lineWidth=2;ctx.globalAlpha=.55;
    for(let i=0;i<3;i++){
      const a=t*4+i*Math.PI*2/3;
      ctx.beginPath();ctx.ellipse(x+Math.cos(a)*27,y-20+Math.sin(a)*11,10,4,a,0,Math.PI*2);ctx.stroke();
    }
    for(const side of [-1,1]){
      const a=t*6+(side<0?Math.PI:0);
      const gx=x+side*Math.cos(a)*20*(p.facing||1),gy=y-22+Math.sin(a)*7;
      ctx.globalAlpha=.95;ctx.shadowColor='#ffd275';ctx.shadowBlur=14;
      ctx.fillStyle='#fff1ba';ctx.beginPath();ctx.ellipse(gx,gy,8,6,0,0,Math.PI*2);ctx.fill();
    }
    ctx.restore();
  }else if(p.skillActive&&p.role===5){
    const left=p.skillLeft||0,t=now/1000;
    ctx.save();
    ctx.strokeStyle='#ffd275';ctx.lineWidth=2;ctx.setLineDash([12,8]);
    ctx.lineDashOffset=-t*40;ctx.globalAlpha=.55+.2*Math.sin(t*4);
    ctx.beginPath();ctx.ellipse(x,y+2,115,62,0,0,Math.PI*2);ctx.stroke();
    ctx.setLineDash([]);ctx.globalAlpha=.85;ctx.lineWidth=3;ctx.strokeStyle='#fff1ba';
    ctx.beginPath();ctx.ellipse(x,y+2,38,20,0,-Math.PI/2,-Math.PI/2+Math.PI*2*Math.min(1,left/4.5));ctx.stroke();
    ctx.globalAlpha=.7+.3*Math.sin(t*8);
    ctx.shadowColor='#ffd275';ctx.shadowBlur=16;ctx.fillStyle='#fff1ba';
    ctx.beginPath();ctx.ellipse(x+(p.facing||1)*8,y-5,7,5,0,0,Math.PI*2);ctx.fill();
    ctx.restore();
  }else if(p.skillActive&&p.role===3){
    // 连转三圈：身体每 0.5 秒转满一整圈，圈数和时长来自 config.SKILL_TUNING[3]
    // （spin_whirls / spin_interval）。刃光绕着腰转满三圈，数得清"转了几次"。
    const left=p.skillLeft||0, TOTAL=1.5, WHIRL=.5;
    drawSpinBody(ctx,x,y,Math.max(0,Math.min(3,(TOTAL-left)/WHIRL)));
  }
  if(p.stunned){
    ctx.save();ctx.strokeStyle='#ffb3b3';ctx.lineWidth=2;ctx.setLineDash([2,3]);
    circle(x,y-40,10,4);ctx.stroke();ctx.restore();
  }
  const h=self?48:44;
  const speed=Math.hypot(v.xv||0,p.y-v.y||0);
  const attack=attackFor(p,animNow);
  const moving=speed>1.2;
  const action=attack?'attack':'move';
  // 660ms 一圈：比原来(560)慢 15%，跑动帧不至于翻得太快。
  const phase=attack?attack.t:(moving?(animNow/660)%1:0);
  // 逐帧优先，素材未就绪回退骨架姿态；残影取稍早相位形成运动拖尾（次级运动）。
  const drawBody=(ph)=>{
    // 站着不动：直接画站立立绘（不套骨架姿态），原图不做任何变形。
    if(!attack && !moving){
      if(img && img.naturalHeight){
        const s=h/img.naturalHeight;
        ctx.imageSmoothingEnabled=false;
        ctx.drawImage(img,-img.naturalWidth*s/2,-img.naturalHeight*s,img.naturalWidth*s,img.naturalHeight*s);
      }
      return;   // 贴图没加载好就这帧不画，绝不能算出 Infinity 把整帧绘制打断
    }
    // 每个形态都有自己的逐帧目录；没有素材就退回形态贴图（静图）。
    if(drawStrip(ctx,p.role,action,ph,h,p.form||0))return;
    const pose=attack?bodyAt(p.role,ph):moveAt(p.role,ph);
    drawFighter(ctx,img,p.role,pose,h,hue);
  };
  ctx.save();
  ctx.translate(Math.round(x),Math.round(y));
  ctx.scale(p.facing,1);
  if(attack&&attack.t>.06&&attack.t<.52){
    ctx.save();ctx.globalAlpha=.22*(1-attack.t);
    ctx.translate(-p.facing*(8+attack.t*16),2);
    drawBody(Math.max(0,phase-.06));ctx.restore();
  }else if(!attack&&speed>6){
    ctx.save();ctx.globalAlpha=.14;
    ctx.translate(-p.facing*7,1);
    drawBody((phase-.08+1)%1);ctx.restore();
  }
  drawBody(phase);
  // 受击白闪：同一帧再叠一层提亮绘制，形状与当前帧完全一致，不会错位。
  const flash=hitFlash(p,now);
  if(flash>0){
    ctx.save();
    ctx.globalAlpha=flash*.9;
    ctx.filter='brightness(3.2) saturate(0)';
    drawBody(phase);
    ctx.restore();
  }
  ctx.restore();
  if(p.barrier>0)shieldDome(x,y,p.barrier,now,true);
  const fx=p.faceX||0,fy=p.faceY||0;
  if(fx||fy){
    const n=Math.hypot(fx,fy)||1,ux=fx/n,uy=fy/n;
    const ax=x+ux*30,ay=y+uy*17;
    ctx.save();ctx.globalAlpha=.85;ctx.fillStyle=hue;
    ctx.beginPath();
    ctx.moveTo(ax+ux*8,ay+uy*5);
    ctx.lineTo(ax-uy*5-ux*2,ay+ux*5-uy*2);
    ctx.lineTo(ax+uy*5-ux*2,ay-ux*5-uy*2);
    ctx.closePath();ctx.fill();ctx.restore();
  }
  ctx.fillStyle='#0a111d';ctx.fillRect(x-17,y-h-10,34,6);
  ctx.fillStyle=hue;ctx.fillRect(x-16,y-h-9,32*p.hp/(p.maxHp||100),4);
  // 攻击冷却：血条正下方一条 2px 进度条，满了才能再出手。
  // 冷却期间才画，满格时整条消失——不常驻、不抢血量条的注意力。
  if(typeof p.cd==='number'&&p.cd<.995){
    const cw=32*Math.max(0,Math.min(1,p.cd));
    ctx.fillStyle='#0a111d';ctx.fillRect(x-16,y-h-3,32,2);
    ctx.fillStyle=p.cd<.35?'#ff9c5c':'#cfe6ff';ctx.fillRect(x-16,y-h-3,cw,2);
  }
  if(p.barrier>0){
    ctx.save();
    ctx.fillStyle='#0b1b2acc';ctx.fillRect(x-17,y-h-20,34,9);
    ctx.fillStyle='#9fefff';ctx.font='700 8px "Microsoft YaHei",sans-serif';
    ctx.textAlign='center';ctx.textBaseline='middle';
    ctx.fillText('盾 '+Math.round(p.barrier),x,y-h-15.5);
    ctx.restore();
  }
  ctx.fillStyle='#10192b';
  ctx.fillRect(x+20,y-h-15,17,16);
  const duel=state?.mode==='duel';
  ctx.fillStyle=dummy?'#ff9c5c':duel?(p.team===1?'#ff6b6b':'#5b9dff'):color(p.team-1);
  ctx.textAlign='center';ctx.textBaseline='middle';ctx.font='700 12px "Microsoft YaHei",sans-serif';
  ctx.fillText(dummy?'靶':duel?(p.team===1?'红':'蓝'):String(p.team),x+28.5,y-h-7);
  if(dummy || self || teacher&&showNames()){
    ctx.textAlign='center';ctx.textBaseline='top';ctx.font='700 13px "Microsoft YaHei",sans-serif';
    const wide=ctx.measureText(p.name).width+8;
    ctx.fillStyle='#10192bea';ctx.fillRect(x-wide/2,y+8,wide,17);
    ctx.fillStyle='#edf6ff';ctx.fillText(p.name,x,y+9);
  }
}

// 道具拾取时飘一次「+N 能量」：把"捡东西"和"攒大招"在画面上连起来，
// 否则玩家只会看到回血/加速，意识不到技能条为什么突然涨了一截。
// 画法放在 fx 库里（drawEnergyPop），核对页才能用同一份代码复现。

function visual(event, now){
  const [kind,age,x,y,role,angle,scale=1,life=.68]=event;
  const t=(age+(now-reached)/1000)/life;
  if(t>=1)return;
  const hue=color(role);
  if(kind==='spawn'||kind==='leave'){
    glow(x,y+2,12+t*36,kind==='spawn'?'#5deaff':'#a8b6e5',1-t);
    ctx.save();ctx.globalAlpha=(1-t)*.62;ctx.fillStyle='#76e6ff';
    for(const n of [-12,0,12])ctx.fillRect(x+n,y-12-20*t,2,12+8*t);
    ctx.restore();
    return;
  }
  ctx.save();
  ctx.translate(x,y);ctx.rotate(angle);
  if(kind==='hit'){
    ctx.globalAlpha=1;
    // scale 由伤害决定：重击爆点更大，轻击保持小巧不糊屏。
    ctx.scale(scale,scale);
    // 爆点形状按角色分支：同一记命中，六个流派留下不同痕迹。
    drawImpact(ctx,t,hue,role);
    ctx.restore();
    return;
  }
  ctx.globalAlpha=1-Math.min(1,t*1.7);
  if(kind==='dash'){
    ctx.shadowColor='#78e8f1';ctx.shadowBlur=12;ctx.fillStyle='#a9f6ff';
    for(const [y,w,offset] of [[-12,49,11],[0,88,0],[12,62,9]])ctx.fillRect(offset+t*85,y,w,3);
  }else if(kind==='attack'){
    ctx.globalAlpha=1;
    // 光效长度由真实 reach 决定（drawAttack 内部按角色设计射程缩放），
    // 所以这里不再乘固定收敛系数——乘了光效就够不到判定范围。
    drawAttack(ctx,role,t,hue,scale<1.5,event[8]||0);
  }else if(kind==='skill_burst'){
    // scale 为段序 1/2/3：环数、亮度、粒子随段递增，末段最盛。
    const stage=Math.min(3,Math.max(1,Math.round(scale)));
    const reach=40; // 每段实际位移，仅用于残影长度
    const tone=['#ffe08a','#ffd36a','#ffbe4d'][stage-1];
    ctx.shadowColor=tone;ctx.shadowBlur=14+stage*5;ctx.strokeStyle=tone;
    for(let i=0;i<2+stage;i++){
      const a=t-i*.13;if(a<=0)continue;
      ctx.globalAlpha=(1-a)*(.6+stage*.1);ctx.lineWidth=4*(1-a)+2;
      ctx.beginPath();ctx.ellipse(a*reach,0,9+a*20,22+a*(8+stage*3),0,-Math.PI/2,Math.PI/2);ctx.stroke();
    }
    ctx.globalAlpha=1-t;
    ctx.fillStyle='#fffbe0';ctx.beginPath();
    ctx.ellipse(0,0,(8+stage*3)+t*(8+stage*4),(5+stage)+t*(4+stage*2),0,0,Math.PI*2);ctx.fill();
    ctx.fillStyle='#fff6d0';
    for(let i=0;i<3+stage;i++)ctx.fillRect(t*reach-i*20,-4+i*4,26*(1-t)+8,2);
    const dots=6+stage*3;
    for(let i=0;i<dots;i++){
      const q=i*Math.PI*2/dots+t*2,r=(12+stage*4)+t*(30+stage*8);
      ctx.globalAlpha=(1-t)*.9;ctx.fillRect(Math.cos(q)*r,Math.sin(q)*r*.6,3,3);
    }
  }else if(kind==='skill_stomp'){
    ctx.globalAlpha=1-t;
    for(let i=0;i<3;i++){
      const a=Math.max(0,t-i*.14);
      ctx.strokeStyle=i===0?'#ffd9a0':'#ff9c5c';ctx.lineWidth=4*(1-a)+1;
      ctx.beginPath();ctx.ellipse(0,4,scale*(.12+a*.88),scale*(.05+a*.35),0,0,Math.PI*2);ctx.stroke();
    }
    // 地面裂纹：由中心放射并带分叉
    ctx.strokeStyle='#ffcf8a';ctx.lineWidth=2;
    for(let i=0;i<8;i++){
      const q=i*Math.PI/4,inner=scale*.2*t,outer=scale*(.35+.6*t);
      ctx.beginPath();ctx.moveTo(Math.cos(q)*inner,Math.sin(q)*inner*.4);
      ctx.lineTo(Math.cos(q)*outer,Math.sin(q)*outer*.4);ctx.stroke();
      ctx.globalAlpha=(1-t)*.6;ctx.lineWidth=1;
      const bx=Math.cos(q)*outer,by=Math.sin(q)*outer*.4;
      ctx.beginPath();ctx.moveTo(bx,by);
      ctx.lineTo(bx+Math.cos(q+.5)*10,by+Math.sin(q+.5)*5);ctx.stroke();
      ctx.globalAlpha=1-t;ctx.lineWidth=2;
    }
    ctx.fillStyle='#ffd9a0';
    for(let i=0;i<12;i++){
      const q=i*Math.PI/6,r=scale*(.2+.8*t);
      ctx.fillRect(Math.cos(q)*r,4+Math.sin(q)*r*.4-t*8,3,3);
    }
  }else if(kind==='zone_hit'){
    // 震波区内持续伤害：脚下橙色震颤环 + 向上飘的伤害数字（scale 为伤害值）。
    ctx.globalAlpha=1-t;ctx.shadowColor='#ff9c5c';ctx.shadowBlur=10;
    ctx.strokeStyle='#ffd9a0';ctx.lineWidth=3*(1-t)+1;
    ctx.beginPath();ctx.ellipse(0,18,10+t*16,4+t*6,0,0,Math.PI*2);ctx.stroke();
    ctx.shadowBlur=0;ctx.fillStyle='#fff2d6';
    ctx.font='700 14px "Microsoft YaHei",sans-serif';
    ctx.textAlign='center';ctx.textBaseline='middle';
    ctx.fillText('−'+Math.round(scale),(Math.random()-.5)*4,-t*22);
  }else if(kind==='skill_spin'){
    // 旋踢光效搬到 attack_frames.js 的 drawSpin：判定与光效必须同形同大小，
    // 放在 fx 库里才能被预览页用同一份代码画出来（不会再各画各的）。
    // event[8] 对技能光是"第几圈"（1..3），三圈各自转满一整圈。
    drawSpin(ctx,t,scale,event[8]||1);
  }else if(kind==='skill_charge'){
    // 摔角冲刺：紫色碎屑 + 地面裂纹 + 护盾充能环。
    ctx.globalAlpha=1-t;ctx.shadowColor='#c69cff';ctx.shadowBlur=18;
    ctx.fillStyle='#f3d9ff';
    for(let i=0;i<4;i++)ctx.fillRect(t*scale-i*24,-9+i*6,34*(1-t)+10,3);
    ctx.strokeStyle='#d9a8ff';ctx.lineWidth=2;
    for(let i=0;i<5;i++){
      const off=i*24;
      ctx.beginPath();ctx.moveTo(off,-6);ctx.lineTo(off+9,-14);ctx.lineTo(off+18,-5);ctx.stroke();
    }
    ctx.shadowBlur=0;ctx.fillStyle='#fff';
    ctx.beginPath();ctx.ellipse(0,0,12+t*18,7+t*10,0,0,Math.PI*2);ctx.fill();
    ctx.shadowColor='#fff';ctx.shadowBlur=14;ctx.strokeStyle='#fff';ctx.lineWidth=3;
    for(let i=0;i<6;i++){
      const q=i*Math.PI/3,r=12+t*30;
      ctx.beginPath();ctx.moveTo(Math.cos(q)*r,Math.sin(q)*r*.7);
      ctx.lineTo(Math.cos(q)*(r+12),Math.sin(q)*(r+12)*.7);ctx.stroke();
    }
    ctx.shadowBlur=0;ctx.fillStyle='#e7c4ff';
    for(let i=0;i<10;i++){
      const q=i*Math.PI/5+t*3,r=18+t*34;
      ctx.fillRect(Math.cos(q)*r,Math.sin(q)*r*.6,3,3);
    }
    // 护盾充能：六边形能量环由内向外展开
    ctx.globalAlpha=(1-t)*.9;ctx.strokeStyle='#9fefff';ctx.lineWidth=2.5;
    ctx.shadowColor='#7ce9ff';ctx.shadowBlur=12;
    ctx.beginPath();
    for(let i=0;i<=6;i++){
      const a=i*Math.PI/3-Math.PI/2, r=16+t*28;
      const px=Math.cos(a)*r, py=Math.sin(a)*r*.55;
      if(i===0)ctx.moveTo(px,py);else ctx.lineTo(px,py);
    }
    ctx.stroke();
  }else if(kind==='reflect'){
    ctx.globalAlpha=1-t;ctx.shadowColor='#ff8a7a';ctx.shadowBlur=14;
    ctx.strokeStyle='#ffb3a0';ctx.lineWidth=3;
    for(let i=0;i<6;i++){
      const q=i*Math.PI/3+t*3,r=8+t*22;
      ctx.beginPath();ctx.moveTo(Math.cos(q)*r,Math.sin(q)*r*.7);
      ctx.lineTo(Math.cos(q)*(r+9),Math.sin(q)*(r+9)*.7);ctx.stroke();
    }
    ctx.fillStyle='#ffd0c0';ctx.beginPath();ctx.ellipse(0,0,6+t*10,4+t*6,0,0,Math.PI*2);ctx.fill();
  }else if(kind==='shield_gain'){
    // 穹顶展开：六边形能量从脚下升起，撑起半透明力场并向外扩散光环。
    ctx.shadowColor='#7ce9ff';ctx.shadowBlur=16;ctx.strokeStyle='#9fefff';ctx.lineWidth=2.5;
    for(let i=0;i<2;i++){
      const a=Math.max(0,t-i*.14);ctx.globalAlpha=(1-a)*.85;
      ctx.beginPath();ctx.ellipse(0,0,10+a*30,6+a*17,0,0,Math.PI*2);ctx.stroke();
    }
    ctx.globalAlpha=(1-t)*.3;ctx.fillStyle='#8ce8ff';
    ctx.beginPath();ctx.ellipse(0,0,12+t*20,8+t*11,0,Math.PI,Math.PI*2);ctx.fill();
    ctx.globalAlpha=(1-t)*.9;ctx.lineWidth=2;ctx.strokeStyle='#c8f6ff';
    hexOutline(0,-2,14+t*16,.6);ctx.stroke();
    ctx.fillStyle='#eaffff';
    for(let i=0;i<6;i++){
      const a=i*Math.PI/3+t*4, r=20*(1-t)+8;
      ctx.fillRect(Math.cos(a)*r,Math.sin(a)*r*.6,2.5,2.5);
    }
  }else if(kind==='skill_finish'){
    // 技能收势的重音：崩（梁）与重拳（杰登）共用。
    // 一圈炸开的白环 + 八根短芒 + 中心亮点，读作"这一下特别重"，不需要角色差异。
    ctx.globalAlpha=1-t;ctx.shadowColor='#fff3c4';ctx.shadowBlur=22;
    ctx.strokeStyle='#fff8dc';ctx.lineWidth=5*(1-t)+1.5;
    ctx.beginPath();ctx.ellipse(0,0,6+t*34,5+t*24,0,0,Math.PI*2);ctx.stroke();
    ctx.globalAlpha=(1-t)*.85;ctx.lineWidth=3*(1-t)+1;
    for(let i=0;i<8;i++){
      const q=i*Math.PI/4+t*.6,r0=8+t*16,r1=r0+18*(1-t)+6;
      ctx.beginPath();ctx.moveTo(Math.cos(q)*r0,Math.sin(q)*r0*.7);
      ctx.lineTo(Math.cos(q)*r1,Math.sin(q)*r1*.7);ctx.stroke();
    }
    ctx.globalAlpha=1-t;ctx.fillStyle='#fffdf0';
    ctx.beginPath();ctx.ellipse(0,0,7*(1-t)+2,5*(1-t)+1.5,0,0,Math.PI*2);ctx.fill();
  }else if(kind==='spin_release'){
    // 旋风踢收势：地面圈向外扩散的离心环，配合把人甩出去。
    ctx.globalAlpha=1-t;ctx.shadowColor='#6ee0ae';ctx.shadowBlur=16;
    ctx.strokeStyle='#b8ffdf';ctx.lineWidth=4*(1-t)+1;
    ctx.beginPath();ctx.ellipse(0,0,scale*(.25+t*.75),scale*(.14+t*.42),0,0,Math.PI*2);ctx.stroke();
    ctx.globalAlpha=(1-t)*.6;ctx.lineWidth=2;
    for(let i=0;i<10;i++){
      const q=i*Math.PI/5,r=scale*(.3+t*.7);
      ctx.beginPath();ctx.moveTo(Math.cos(q)*r,Math.sin(q)*r*.55);
      ctx.lineTo(Math.cos(q)*(r+10),Math.sin(q)*(r+10)*.55);ctx.stroke();
    }
  }else if(kind==='vuln'){
    // 破甲：护甲裂纹 + 下坠的碎屑，颜色比受击更"冷"，避免和爆点混在一起。
    ctx.globalAlpha=1-t;ctx.shadowColor='#9ad7ff';ctx.shadowBlur=10;
    ctx.strokeStyle='#cfeaff';ctx.lineWidth=2;
    for(let i=0;i<5;i++){
      const q=i*Math.PI*2/5-.4,r=6+t*12;
      ctx.beginPath();ctx.moveTo(Math.cos(q)*r,Math.sin(q)*r*.8);
      ctx.lineTo(Math.cos(q+.35)*(r+9),Math.sin(q+.35)*(r+9)*.8);ctx.stroke();
    }
    ctx.fillStyle='#bfe6ff';
    for(let i=0;i<6;i++){
      const q=i*Math.PI/3,r=8+t*18;
      ctx.fillRect(Math.cos(q)*r,Math.sin(q)*r*.6+t*10,2.5,3.5);
    }
  }else if(kind==='barrier'){
    // 护盾受击：撞击点六边形裂纹 + 能量涟漪，与穹顶同色系。
    ctx.globalAlpha=1-t;ctx.shadowColor='#9fefff';ctx.shadowBlur=16;
    ctx.strokeStyle='#d8f8ff';ctx.lineWidth=3*(1-t)+1;
    for(let i=0;i<3;i++){
      const a=Math.max(0,t-i*.1);ctx.globalAlpha=(1-a)*.8;
      ctx.beginPath();ctx.ellipse(0,0,9+a*22,6+a*13,0,0,Math.PI*2);ctx.stroke();
    }
    ctx.globalAlpha=1-t;ctx.lineWidth=2;ctx.strokeStyle='#eaffff';
    for(let i=0;i<6;i++){
      const q=i*Math.PI/3+t*2;
      ctx.beginPath();ctx.moveTo(Math.cos(q)*7,Math.sin(q)*4);
      ctx.lineTo(Math.cos(q)*(11+t*16),Math.sin(q)*(5+t*9));ctx.stroke();
    }
  }else if(kind==='pierce'){
    ctx.globalAlpha=1-t;ctx.strokeStyle='#ffefb0';ctx.lineWidth=3;
    ctx.shadowColor='#ffd275';ctx.shadowBlur=12;
    ctx.beginPath();ctx.moveTo(10,0);ctx.lineTo(scale,0);ctx.stroke();
    ctx.globalAlpha=(1-t)*.8;
    ctx.beginPath();ctx.moveTo(scale*.7,-10);ctx.lineTo(scale,-18);ctx.stroke();
    ctx.beginPath();ctx.moveTo(scale*.7,10);ctx.lineTo(scale,18);ctx.stroke();
  }else if(kind==='crate'){
    ctx.globalAlpha=1-t;ctx.fillStyle='#e3aa63';
    for(let i=0;i<7;i++){
      const q=i*Math.PI*2/7,r=6+t*26;
      ctx.save();ctx.translate(Math.cos(q)*r,Math.sin(q)*r*.6-t*12);
      ctx.rotate(q+t*4);ctx.fillRect(-3,-2,6,4);ctx.restore();
    }
  }else if(kind==='pickup'){
    ctx.globalAlpha=1-t;ctx.strokeStyle='#ffe9a9';ctx.lineWidth=2;
    ctx.beginPath();ctx.ellipse(0,0,12+t*22,(12+t*22)*.4,0,0,Math.PI*2);ctx.stroke();
    ctx.fillStyle='#fff6d3';
    for(let i=0;i<5;i++){
      const q=i*Math.PI*2/5+ t*2,r=10+t*16;
      ctx.fillRect(Math.cos(q)*r,Math.sin(q)*r*.5-t*16,3,3);
    }
    drawEnergyPop(ctx,t,event[8]);
  }else if(kind==='supply'){
    ctx.globalAlpha=1-t;ctx.strokeStyle='#7dffc0';ctx.lineWidth=3;
    ctx.beginPath();ctx.ellipse(0,0,14+t*20,(14+t*20)*.4,0,0,Math.PI*2);ctx.stroke();
    const cy=-8-t*18;ctx.fillStyle='#eafff2';
    ctx.fillRect(-2,cy-7,4,14);ctx.fillRect(-7,cy-2,14,4);
    drawEnergyPop(ctx,t,event[8]);
  }else if(kind==='heal'){
    // 生命回复（rules/regen.py）：只回血、不回能，所以不挂能量飘字。
    ctx.globalAlpha=(1-t)*.9;ctx.strokeStyle='#8affc9';ctx.lineWidth=2;
    ctx.beginPath();ctx.ellipse(0,0,10+t*10,(10+t*10)*.4,0,0,Math.PI*2);ctx.stroke();
    const hy=-6-t*16;ctx.fillStyle='#c9ffe4';
    ctx.fillRect(-1.6,hy-5,3.2,10);ctx.fillRect(-5,hy-1.6,10,3.2);
  }else if(kind==='boost'){
    ctx.globalAlpha=1-t;ctx.strokeStyle='#a9f6ff';ctx.lineWidth=3;
    for(let i=0;i<5;i++){
      const yy=-t*26+i*6;
      ctx.beginPath();ctx.moveTo(-10,yy);ctx.lineTo(0,yy-7);ctx.lineTo(10,yy);ctx.stroke();
    }
    drawEnergyPop(ctx,t,event[8]);
  }else{
    ctx.strokeStyle='#fff5cf';ctx.lineWidth=4;ctx.beginPath();
    for(let i=0;i<6;i++){
      const q=i*Math.PI/3, a=8+18*t, b=a+11;
      ctx.moveTo(Math.cos(q)*a,Math.sin(q)*a);ctx.lineTo(Math.cos(q)*b,Math.sin(q)*b);
    }
    ctx.stroke();
  }
  ctx.restore();
}

// 命中即触发 75ms 顿帧：动画时间冻结在命中瞬间。画面不移动、不震屏。
function updateHitstop(now){
  if(state?.fx)for(const fx of state.fx){
    if(fx[0]==='hit'){
      const k=fx[1]+':'+Math.round(fx[2])+':'+Math.round(fx[3]);
      if(k!==hitstop.seen){hitstop.seen=k;hitstop.start=now;hitstop.until=now+75;}
    }
  }
  return now<hitstop.until;
}

function animate(now){
  ({player,players,state,reached,predicted}=frame());
  const elapsed=Math.max(1,Math.min(150,now-clock));clock=now;
  const frozen=updateHitstop(now);
  const animNow=frozen?hitstop.start:now;
  const view=camera(elapsed);
  ctx.setTransform(1,0,0,1,0,0);
  ctx.fillStyle='#131a25';ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.translate(view.dx,view.dy);ctx.scale(view.scale,view.scale);ctx.translate(-view.x,-view.y);
  if(ground.naturalWidth)ctx.drawImage(ground,0,0,size.w,size.h);
  else{
    ctx.fillStyle='#282e39';ctx.fillRect(0,0,size.w,size.h);
    if(ground.complete&&!sourceError){sourceError='场地图加载失败';onError(sourceError);}
  }
  drawFeatures(ctx,state?.features,glow);
  if(state?.zones)for(const [zx,zy,left,role] of state.zones){
    const hue=color(role),fade=Math.min(1,left/.3),pulse=.6+.4*Math.sin(now/110);
    ctx.save();
    ctx.globalAlpha=.18*fade*pulse;ctx.fillStyle=hue;circle(zx,zy,110,58);ctx.fill();
    ctx.globalAlpha=.7*fade;ctx.strokeStyle=hue;ctx.lineWidth=3;
    ctx.setLineDash([12,8]);ctx.lineDashOffset=-now/35;circle(zx,zy,110,58);ctx.stroke();
    ctx.setLineDash([]);ctx.lineWidth=2;ctx.globalAlpha=.45*fade;circle(zx,zy,72,38);ctx.stroke();
    ctx.restore();
  }
  for(const p of [...players].sort((a,b)=>a.y-b.y))sprite(p,now,animNow);
  if(state)for(const effect of state.fx)visual(effect,now);
  requestAnimationFrame(animate);
}


 requestAnimationFrame(animate);
}
