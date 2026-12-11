import {request} from './net.js';
import {startRenderer} from './render.js';
'use strict';

const $ = id => document.getElementById(id);
const teacher = location.pathname === '/teacher';
// 根路径现在是决斗大厅（web.py 路由），课堂练习页在 /play；也认 /game，方便旧链接。
const playerPage = location.pathname === '/play' || location.pathname === '/game';
const canvas = $('world');
const ctx = canvas.getContext('2d', {alpha:false});
const size = {w:1600, h:806};
const modes = {
  join:['进退房间','用学生页加入或退出。此阶段只显示在场状态。'],
  move:['同步移动','用 WASD 移动。攻击和闪避在此阶段关闭。'],
  combat:['命中练习','先在距离外攻击，再靠近测试扣血。'],
  training:['训练场','自由测试技能与数值：假人可调、能量常满、免冷却、实时倍率。'],
  match:['全班对战','30 人大乱斗：限时 2 分钟，练习分清零。击倒得 1 分。']
};
let trainingDefaults = null;
let duelToken = null, duelInfo = null, duelPickedRole = null, duelPhase = '', duelReturning = false;
const shortcuts = {ArrowUp:'up', KeyW:'up', ArrowDown:'down', KeyS:'down',
  ArrowLeft:'left', KeyA:'left', ArrowRight:'right', KeyD:'right'};
const sprites = Array.from({length:7}, (_, i) => image('/assets/fighter-'+i+'.png'));
// 孙悟空的七种形态贴图：0 不填，代表普通形态用 fighter-6.png。
const forms = [null, ...Array.from({length:6}, (_, i) => image('/assets/fighter-6-form'+(i+1)+'.png'))];
const formNames = ['普通','超赛1','超赛2','超赛3','超赛4','超蓝','自在极意'];
const ground = image('/assets/arena.jpg');
const keys = new Set();
const touch = {x:0, y:0};   // 触屏摇杆方向：与键盘方向合并后一起发给服务端
const poses = new Map();
let roles = [], stats = [], skills = [], teams = {}, players = [], state = null, reached = 0;
let player = null, revision = 0, generation = 0, attackQueued = false, dashQueued = false, skillQueued = false, ascendQueued = false, seq = 0;
let limit = 30, failures = 0, lastRank = '', logRevision = '';
let predicted = null, predictionAt = 0;

function image(path){
  const result = new Image();
  result.src = path;
  return result;
}
function color(index){return roles[index]?.[2] || '#8cccf7'}
const wait = delay => new Promise(ok=>setTimeout(ok, delay));

function connectNotice(text){
  $('connection').textContent=text;
  $('connection').hidden=!text;
}
/* 页面内确认/输入浮层：替代浏览器原生 confirm/prompt，统一竞技场风格。 */
let dialogResolve=null;
function askDialog(opts){
  const modal=$('dialog-modal'),ok=$('dialog-ok'),cancel=$('dialog-cancel'),input=$('dialog-input');
  $('dialog-title').textContent=opts.title||'提示';
  $('dialog-message').textContent=opts.message||'';
  $('dialog-error').hidden=true;
  ok.textContent=opts.confirmText||'确定';
  ok.classList.toggle('danger',!!opts.danger);
  input.hidden=!opts.input;
  input.value=opts.value||'';
  input.placeholder=opts.placeholder||'';
  modal.hidden=false;
  if(opts.input)input.focus();else ok.focus();
  return new Promise(resolve=>{
    dialogResolve=resolve;
    const finish=value=>{
      if(!dialogResolve)return;
      const done=dialogResolve;dialogResolve=null;
      modal.hidden=true;
      document.removeEventListener('keydown',onKey,true);
      done(value);
    };
    const onKey=e=>{
      if(e.key==='Escape'){e.preventDefault();finish(null)}
      else if(e.key==='Enter'&&(opts.input||document.activeElement===ok)){
        e.preventDefault();
        if(opts.input&&input.value.trim().length<6){
          $('dialog-error').textContent='密码需 6–64 位。';
          $('dialog-error').hidden=false;
          input.focus();
          return;
        }
        finish(opts.input?input.value.trim():true);
      }
    };
    document.addEventListener('keydown',onKey,true);
    ok.onclick=()=>{
      if(opts.input&&input.value.trim().length<6){
        $('dialog-error').textContent='密码需 6–64 位。';
        $('dialog-error').hidden=false;
        input.focus();
        return;
      }
      finish(opts.input?input.value.trim():true);
    };
    cancel.onclick=()=>finish(null);
    modal.querySelector('.dialog-backdrop').onclick=()=>finish(null);
  });
}
function persist(){
  try{
    if(playerPage && player)sessionStorage.setItem('arena-class',JSON.stringify({...player,seq}));
    else if(playerPage)sessionStorage.removeItem('arena-class');
    if(teacher && player)sessionStorage.setItem('arena-teacher-test',JSON.stringify({...player,seq}));
    else if(teacher)sessionStorage.removeItem('arena-teacher-test');
  }catch{}
}
function dropControls(){
  keys.clear();attackQueued=false;dashQueued=false;skillQueued=false;ascendQueued=false;
  touch.x=touch.y=0;
  const knob=$('touch-knob');
  if(knob)knob.style.transform='';
}
function joinState(identity, resume=0){
  generation++;
  predicted=null;predictionAt=0;
  player=identity;
  seq=resume;
  dropControls();
  $('welcome').hidden=!playerPage||!!player;
  $('player-controls').hidden=!player;
  $('join-error').textContent='';
  document.body.classList.toggle('playing',!!player);
  syncMobileLayout();
  $('you').textContent=identity?.name || '';
  if(player)document.activeElement?.blur();
  persist();
}
function formControls(){
 const active=dir=>[...keys].some(code=>shortcuts[code]===dir);
 const x=Number(active('right'))-Number(active('left'))+touch.x;
 const y=Number(active('down'))-Number(active('up'))+touch.y;
 return [Math.max(-1,Math.min(1,x)),Math.max(-1,Math.min(1,y))];
}

// 本机立即按按键推进位置，服务端快照只做平滑校正，避免轮询间隔造成卡顿。
function predictPosition(now){
  const own=players.find(item=>item.id===player?.id);
  if(!own){predicted=null;predictionAt=now;return}
  if(!predicted){predicted={x:own.x,y:own.y};predictionAt=now;return}
  const dt=Math.min(.06,Math.max(0,(now-predictionAt)/1000));
  predictionAt=now;
  const [dx,dy]=formControls();
  if(!dx&&!dy)return;
  const movable=['move','combat','training','match','duel'].includes(state?.mode)&&!state.finished&&!own.stunned&&own.hp>0;
  if(!movable)return;
  const magnitude=Math.hypot(dx,dy);
  const speed=(stats[own.role]?.speed||300)*(own.boosted?1.4:1);
  predicted.x=Math.max(70,Math.min(1530,predicted.x+dx*speed*dt/magnitude));
  predicted.y=Math.max(54,Math.min(762,predicted.y+dy*speed*dt/magnitude));
}

async function poll(){
  const epoch=generation;
  const started=performance.now();
  try{
    let packet;
    if(duelToken&&!player){
      // 决斗：选角阶段轮询大厅状态，战斗开始后接管席位。
      const view=await request('/api/duel?token='+encodeURIComponent(duelToken));
      await handleDuelView(view);
      packet=null;
    }else if(player){
      const [dx,dy]=formControls();
      const attack=attackQueued,dash=dashQueued,skill=skillQueued,ascend=ascendQueued;
      attackQueued=false;dashQueued=false;skillQueued=false;ascendQueued=false;
      persistSequence(++seq);
      packet=await request('/api/input',{token:player.token,seq,dx,dy,attack,dash,skill,ascend});
      if(duelToken){
        // 进场后仍需关注对局阶段，否则结算页检测不到 over，会一直停在大屏提示。
        try{await handleDuelView(await request('/api/duel?token='+encodeURIComponent(duelToken)))}
        catch{}
      }
    }else{
      packet=await request('/api/state'+(duelToken?'?token='+encodeURIComponent(duelToken):''));
    }
    if(epoch===generation){
      if(packet)accept(packet);
      if(failures)connectNotice('');
      failures=0;
    }
  }catch(error){
    if(epoch===generation){
      if(error.status===401){
        joinState(null);
        $('join-error').textContent=error.message;
        connectNotice('');
      }else if(++failures>=3){
        connectNotice('连接暂时中断，正在重试。');
      }
    }
  }finally{
    const gap=player?90:teacher?125:170;
    setTimeout(poll,Math.max(15,gap-(performance.now()-started)));
  }
}

function persistSequence(next){
  // 刷新同一个标签页时沿用席位和递增编号。
  if(next===1 || next%5===0){
    try{sessionStorage.setItem('arena-class',JSON.stringify({...player,seq:next+5}))}catch{}
  }
}

function accept(next){
  if(next.rev<revision){
    // 本机服务重启时版本会从头计数。跨回合较小跳动仍视为旧包。
    if(performance.now()-reached<2500)return;
    poses.clear();
  }
  state=next; revision=next.rev; reached=performance.now();
  players=next.players.map(row=>{
    const [id,name,role,x,y,hp,score,facing,shield,team,bonus,maxHp,combo,energy,stunned,skillActive,boosted,faceX,faceY,skillLeft,barrier,barrierLeft,slowLeft,cd,form]=row;
    return {id,name,role,x,y,hp,score,facing,shield,team,bonus,maxHp,combo,energy,stunned,skillActive,boosted,faceX,faceY,skillLeft,barrier,barrierLeft,slowLeft,cd,form:form||0};
  });
  if(player){
    const row=next.players.find(item=>item[0]===player.id);
    if(row&&predicted){
      const dx=row[3]-predicted.x,dy=row[4]-predicted.y,distance=Math.hypot(dx,dy);
      if(distance>70){predicted.x=row[3];predicted.y=row[4]}
      else{predicted.x+=dx*.3;predicted.y+=dy*.3}
    }else if(row)predicted={x:row[3],y:row[4]};
  }
  const keys=new Set();
  for(const p of players){
    keys.add(p.id);
    const pos=poses.get(p.id);
    if(!pos || Math.hypot(p.x-pos.x,p.y-pos.y)>180)poses.set(p.id,{x:p.x,y:p.y,xv:0});
  }
  for(const id of poses.keys())if(!keys.has(id))poses.delete(id);
  hud();
}

function hud(){
  const own=players.find(p=>p.id===player?.id);
  if(own)$('you').textContent=own.name+' · '+teams[own.team]+(own.form?' · '+(formNames[own.form]||('形态 '+own.form)):'')+(own.bonus?' · 武器 +'+own.bonus:'')+(own.combo?' · '+own.combo+' 连击':'')+(own.boosted?' · 加速中':'')+(own.barrier?' · 护盾 '+own.barrier:'')+(own.slowLeft?' · 减速中':'');
  const fill=$('energy-fill'), label=$('skill-state');
  if(own){
    fill.style.width=Math.min(100,own.energy)+'%';
    fill.classList.toggle('ready',own.energy>=100);
    label.textContent=own.stunned?'眩晕中':own.energy>=100?(skills[own.role]?.[2]||'技能就绪')+' 就绪':Math.floor(own.energy)+'%';
  }else{
    fill.style.width='0%';fill.classList.remove('ready');label.textContent='—';
  }
  const isDuel=state.mode==='duel';
  $('count').textContent=players.filter(p=>p.team!==0).length+' / '+limit;
  $('stage-name').textContent=isDuel?'3v3 决斗':(modes[state.mode]?.[0]||'擂台');
  $('clock').textContent=state.seconds===null?'—':formatSeconds(state.seconds);
  $('timer-caption').textContent=isDuel?'回合制 · 先胜 4 回合':state.mode==='match'?(state.finished?'本轮已结束':'本轮剩余'):'课堂练习';
  // 教师台的乱斗面板：人数与倒计时跟着状态走，开局/结束都看这里
  const brawl=$('brawl-status');
  if(brawl){
    const phase=state.mode==='match'
      ?(state.finished?'本轮已结束 · 可再开一轮':'进行中 · 剩余 '+formatSeconds(state.seconds??0))
      :(modes[state.mode]?.[0]||'未开始');
    brawl.textContent='场上 '+players.length+' / '+limit+' 人 · '+phase;
  }
  $('rank-caption').textContent=isDuel?'红蓝比分':state.mode==='match'?'小组积分前三':'小组练习积分';
  if(isDuel&&state.duel){
    const duel=state.duel;
    $('duel-hud').hidden=false;
    $('duel-round').textContent='第 '+Math.min(duel.round,duel.rounds)+' / '+duel.rounds+' 回合';
    $('duel-red').textContent=duel.wins?.['1']??0;
    $('duel-blue').textContent=duel.wins?.['2']??0;
    const revive=own?duel.revives?.[String(own.id)]??0:0;
    $('duel-revive').textContent=revive>0?'复活 ×'+revive:'复活已用';
  }else{
    $('duel-hud').hidden=true;
  }
  const training=state.mode==='training'?state.training:null;
  const hudPanel=$('train-hud');
  if(hudPanel){
    hudPanel.hidden=!training||!own;
    if(training&&own){
      const row=training.stats.find(s=>s[0]===own.id)||[0,0,0,0];
      $('train-hud-damage').textContent=row[1];
      $('train-hud-hits').textContent=row[2];
      $('train-hud-dps').textContent=row[3];
    }
  }
  $('control-state').textContent=state.finished?'本轮已结束':state.mode==='join'?'等候教师开放移动':
    state.mode==='move'?'本阶段仅开放移动':'K 沿当前移动方向闪避，松键后沿上一次移动方向';
  const rank=state.teams;
  const top=rank.slice(0,3);
  if(JSON.stringify(top)!==lastRank){
    lastRank=JSON.stringify(top);
    $('ranking').replaceChildren();
    for(const [i,[team,name,score]] of top.entries()){
      const item=document.createElement('li'),number=document.createElement('span');
      const label=document.createElement('span'),points=document.createElement('strong');
      item.className='rank';item.style.setProperty('--role-color',color(team-1));
      number.className='rank-num';number.textContent=String(i+1).padStart(2,'0');
      label.className='rank-name';label.textContent=name;points.textContent=score;
      item.append(number,label,points);$('ranking').append(item);
    }
    if(!top.length){
      const empty=document.createElement('li');empty.className='quiet rank-empty';
      empty.textContent='等候玩家加入';$('ranking').append(empty);
    }
  }
  if(isDuel&&state.duel){
    const duel=state.duel;
    if(duel.phase==='over'){
      $('message-title').textContent=DUEL_TEAM_NAMES[duel.winner]+' 获胜！';
      $('message-detail').textContent='即将返回大厅，可再次匹配';
    }else if(duel.battle_phase==='round_break'){
      const last=rank[0];
      $('message-title').textContent='本回合结束';
      $('message-detail').textContent=last?last[1]+' 拿下这一回合':'即将开始下一回合';
    }else{
      $('message-title').textContent='第 '+duel.round+' 回合';
      $('message-detail').textContent='先胜 '+duel.win_rounds+' 回合者获胜';
    }
  }else if(state.finished){
    const winning=rank[0]?.[2]||0;
    const tied=rank.filter(x=>x[2]===winning);
    const names=tied.slice(0,3).map(x=>x[0]).join('、');
    $('message-title').textContent=winning?names+(tied.length>3?' 等 '+tied.length+' 人':'')+' 领先':'本轮结束 · 无人得分';
    $('message-detail').textContent=winning?winning+' 分；同分按组号排展示名次':'教师可以重新开始一轮';
  }else if(!players.length){
    $('message-title').textContent='擂台已就绪';
    $('message-detail').textContent=teacher?'在下方教师台查看学生登录地址，或用决斗大厅预演。':'进入玩家页后选择角色。';
  }
  const duelShow=isDuel&&state.duel&&(state.duel.phase==='over'||state.duel.battle_phase==='round_break');
  $('message').hidden=duelShow?false:((!state.finished&&players.length>0)||(playerPage&&!player));
  if(teacher){
    for(const button of document.querySelectorAll('[data-mode]')){
      button.setAttribute('aria-pressed',String(button.dataset.mode===state.mode));
    }
    if($('mode-help'))$('mode-help').textContent=state.mode==='training'
      ?(modes[state.mode]?.[1]||''):'点击「进入训练场」后可调整假人、能量、冷却与实时倍率；退出后恢复常规课堂状态。';
    syncTrainingPanel(training);
  }
}

function formatSeconds(n){
  return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0');
}
function buildRoles(){
  for(const [i,[name,style,hue]] of roles.entries()){
    const label=document.createElement('label'), radio=document.createElement('input');
    const graphic=document.createElement('img'), text=document.createElement('span');
    const n=document.createElement('b'), s=document.createElement('span'), m=document.createElement('small'), k=document.createElement('small');
    label.className='role';label.style.setProperty('--role-color',hue);
    radio.type='radio';radio.name='role';radio.value=i;radio.className='sr';radio.checked=i===0;
    graphic.alt='';graphic.src='/assets/fighter-'+i+'.png';
    const st=stats[i]||{};
    n.textContent=name;s.textContent=style;
    m.textContent='血 '+st.hp+' · 伤 '+st.damage+' · 速 '+st.speed;
    const sk=skills[i]||[];
    k.textContent='被动 '+sk[0]+' / 主动 '+sk[2];
    k.title=(sk[1]||'')+'\n'+(sk[3]||'');
    // 射程与出手间隔单独一行：挤在同一行会在"·"处断成两截
    const m2=document.createElement('small');
    m2.textContent=st.range?'距 '+st.range+' · 冷 '+st.cooldown+'s':'';
    text.append(n,s,m,m2,k);
    label.append(radio,graphic,text);$('role-list').append(label);
  }
}

/* ---------- 3v3 决斗：选角与进场 ---------- */
function buildDuelRoles(){
  const list=$('duel-role-list');
  if(list.children.length)return;
  for(const [i,[name,style,hue]] of roles.entries()){
    const label=document.createElement('label'),radio=document.createElement('input');
    const graphic=document.createElement('img'),text=document.createElement('span');
    const n=document.createElement('b'),s=document.createElement('span');
    const m=document.createElement('small'),k=document.createElement('small');
    label.className='role';label.style.setProperty('--role-color',hue||'#8cccf7');
    radio.type='radio';radio.name='duel-role';radio.value=i;radio.className='sr';
    graphic.alt='';graphic.src='/assets/fighter-'+i+'.png';
    const st=stats[i]||{};
    n.textContent=name;s.textContent=style;
    m.textContent='血 '+st.hp+' · 伤 '+st.damage+' · 速 '+st.speed;
    const sk=skills[i]||[];
    k.textContent='被动 '+sk[0]+' / 主动 '+sk[2];
    k.title=(sk[1]||'')+'\n'+(sk[3]||'');
    // 射程与出手间隔单独一行：挤在同一行会在"·"处断成两截
    const m2=document.createElement('small');
    m2.textContent=st.range?'距 '+st.range+' · 冷 '+st.cooldown+'s':'';
    text.append(n,s,m,m2,k);
    label.append(radio,graphic,text);list.append(label);
    radio.addEventListener('change',()=>{
      duelPickedRole=i;
      $('duel-confirm').disabled=false;
      list.querySelectorAll('.role').forEach(x=>x.classList.remove('on'));
      label.classList.add('on');
    });
  }
}

async function handleDuelView(view){
  if(!view.valid){
    $('duel-pick-msg').textContent='席位已失效，正在返回大厅…';
    setTimeout(()=>location.replace('/home'),1200);
    return;
  }
  duelPhase=view.match?.phase||view.phase;
  if(view.phase==='lobby'||view.phase==='over'){
    if(view.phase==='over'||duelPhase==='over'){
      $('duel-pick-title').textContent='决斗结束';
      const w=view.match?.winner;
      $('duel-pick-tip').textContent=w?DUEL_TEAM_NAMES[w]+' 获胜！':'对局已结束';
      if(!duelReturning){
        duelReturning=true;
        setTimeout(async()=>{
          // 先解除房间 started、清掉战斗席位，回大厅后才能再次开局/匹配。
          try{await request('/api/duel_rematch',{token:duelToken})}catch{}
          location.replace('/home');
        },2600);
      }
    }
    return;
  }
  if(view.phase==='picking'){
    $('welcome').hidden=false;
    $('join-form').hidden=true;
    $('duel-pick').hidden=false;
    document.body.classList.remove('playing');
    buildDuelRoles();
    const left=view.match?.pick_left??0;
    $('duel-countdown').textContent=Math.ceil(left)+'s';
    $('duel-pick-title').textContent=(view.match?.side===1?'红队':'蓝队')+' · 选择角色';
    if(view.match?.picked!=null){
      duelPickedRole=view.match.picked;
      $('duel-confirm').disabled=true;
      $('duel-pick-msg').textContent='已确认 '+roles[duelPickedRole][0]+'，等待其他玩家…';
      const picked=$('duel-role-list').querySelector(`input[value="${duelPickedRole}"]`);
      if(picked){picked.checked=true;picked.closest('.role')?.classList.add('on');}
    }
    return;
  }
  if(view.phase==='fighting'&&!player){
    // 战斗已开始：服务端已建立 Player 席位，接管并进入正常战斗轮询。
    joinState({token:duelToken,id:view.id,name:view.name});
    $('welcome').hidden=true;
    $('duel-pick').hidden=true;
    $('duel-hud').hidden=false;
    connectNotice('');
  }
}

function initDuel(){
  duelToken=new URLSearchParams(location.search).get('duel');
  if(!duelToken)return false;
  $('join-form').hidden=true;
  $('duel-pick').hidden=false;
  $('welcome').hidden=false;
  document.body.classList.remove('playing');
  // 决斗页不经过 initPlayer，退出按钮要单独绑：先解除大厅席位（对局中会让本局 abort），再回大厅。
  $('leave').onclick=async ()=>{
    $('leave').disabled=true;
    $('duel-pick-msg').textContent='正在退出，返回大厅…';
    try{await request('/api/duel_action',{token:duelToken,action:'leave'})}catch{}
    location.replace('/');
  };
  $('duel-confirm').onclick=async ()=>{
    if(duelPickedRole==null)return;
    $('duel-confirm').disabled=true;
    try{
      await request('/api/duel_action',{token:duelToken,action:'pick',role:duelPickedRole});
      $('duel-pick-msg').textContent='已确认 '+roles[duelPickedRole][0]+'，等待其他玩家…';
    }catch(e){
      $('duel-pick-msg').textContent=e.message;
      $('duel-confirm').disabled=false;
    }
  };
  return true;
}

const DUEL_TEAM_NAMES={1:'红队',2:'蓝队'};

function prefillIdentity(){
  // 从启动器打开玩家页时带入已保存的身份；学生扫码进入则没有这些参数。
  const params=new URLSearchParams(location.search);
  const name=params.get('name');
  if(name)$('alias').value=name.slice(0,9);
  const team=params.get('team');
  if(team!==null&&$('team').querySelector(`option[value="${team}"]`))$('team').value=team;
  const role=params.get('role');
  if(role!==null&&Number.isInteger(Number(role))&&Number(role)>=0&&Number(role)<roles.length){
    const radio=$('role-list').querySelector(`input[name="role"][value="${role}"]`);
    if(radio)radio.checked=true;
  }
  // 从大厅「30 人大乱斗」点进来时带 brawl=1：身份已预填，直接进场，学生不用再点一次「加入」
  if(params.get('brawl')==='1'&&!player&&roles.length&&$('alias').value&&$('team').value){
    try{$('join-form').requestSubmit();}catch{$('join').click();}
  }
}

// 键盘监听必须与玩家初始化解耦：决斗模式走 initDuel，不会调用 initPlayer。
let touchReady=false;
function initTouch(){
  const stick=$('touch-stick'),knob=$('touch-knob');
  if(touchReady||!stick||!knob)return;
  touchReady=true;
  let pointer=null;
  // 竖屏强制横置时 #stage 整体 rotate(90deg)，而手指的位移永远是屏幕坐标。
  // 所以必须按舞台的旋转角把位移换算回舞台内部坐标，否则推杆方向整体偏 90°（推右角色往下走）。
  const stageAngle=()=>{
    const el=$('stage');
    const hit=el?/(?:matrix|matrix3d)\(([^)]+)\)/.exec(getComputedStyle(el).transform||''):null;
    if(!hit)return 0;
    const [a,b]=hit[1].split(',').map(Number);
    return Number.isFinite(a)&&Number.isFinite(b)?Math.atan2(b,a):0;
  };
  const toLocal=(dx,dy,angle)=>{
    if(!angle)return [dx,dy];
    const cos=Math.cos(angle),sin=Math.sin(angle);
    return [dx*cos+dy*sin,-dx*sin+dy*cos];
  };
  const apply=e=>{
    const box=stick.getBoundingClientRect();
    const [dx,dy]=toLocal(e.clientX-(box.left+box.width/2),e.clientY-(box.top+box.height/2),stageAngle());
    const max=Math.max(1,(stick.clientWidth||box.width)/2-(knob.offsetWidth||44)/2);
    const length=Math.hypot(dx,dy)||1;
    const k=Math.min(1,max/length);
    knob.style.transform='translate('+(dx*k).toFixed(1)+'px,'+(dy*k).toFixed(1)+'px)';
    const nx=dx/max,ny=dy/max,dead=.3;
    touch.x=Math.abs(nx)>dead?Math.sign(nx):0;
    touch.y=Math.abs(ny)>dead?Math.sign(ny):0;
  };
  const release=()=>{pointer=null;touch.x=touch.y=0;knob.style.transform=''};
  stick.addEventListener('pointerdown',e=>{
    if(pointer!==null)return;
    pointer=e.pointerId;
    stick.setPointerCapture(e.pointerId);
    e.preventDefault();
    apply(e);
  });
  stick.addEventListener('pointermove',e=>{
    if(e.pointerId===pointer){e.preventDefault();apply(e)}
  });
  for(const type of ['pointerup','pointercancel','lostpointercapture'])
    stick.addEventListener(type,release);
  // 右侧按钮与 J/K/L 共用同一组输入队列，服务端不需要区分来源。
  const press=field=>e=>{
    e.preventDefault();e.stopPropagation();
    if(!player||!['combat','training','match','duel'].includes(state?.mode)||state.finished)return;
    if(field==='attack')attackQueued=true;
    else if(field==='dash')dashQueued=true;
    else skillQueued=true;
  };
  $('touch-attack')?.addEventListener('pointerdown',press('attack'));
  $('touch-dash')?.addEventListener('pointerdown',press('dash'));
  $('touch-skill')?.addEventListener('pointerdown',press('skill'));
}

// 手机端：上场后切成横版紧凑布局；竖屏时把整个舞台转 90°，不依赖系统的自动旋转开关。
// ?phone=1 可以在电脑上预览手机横版（不影响真机判断）。
const phoneMedia = matchMedia('(hover:none) and (pointer:coarse)');
const portraitMedia = matchMedia('(orientation:portrait)');
const previewPhone = new URLSearchParams(location.search).get('phone') === '1';
let tipTimer = 0;
// 微信内置浏览器等环境下 100vh 会把工具条算进去，旋转后容易露出一条空白或被裁掉。
// 竖屏横置时直接按视口算像素给舞台，CSS 只保留旋转。
const stageRoot = document.getElementById('stage');
function sizeForcedStage(land){
  if(!stageRoot)return;
  if(!land){stageRoot.style.width='';stageRoot.style.height='';stageRoot.style.left='';return}
  const vv = window.visualViewport;
  const w = Math.round(vv?.width || innerWidth);
  const h = Math.round(vv?.height || innerHeight);
  stageRoot.style.width = h + 'px';
  stageRoot.style.height = w + 'px';
  stageRoot.style.left = w + 'px';
}
function syncMobileLayout(){
  const phone = previewPhone || phoneMedia.matches;
  const playing = document.body.classList.contains('playing');
  const on = phone && (playing || previewPhone);
  const was = document.body.classList.contains('force-land');
  const land = on && portraitMedia.matches;
  document.body.classList.toggle('mobile-play', on);
  document.body.classList.toggle('force-land', land);
  sizeForcedStage(land);
  if(land && !was){
    document.body.classList.remove('tip-done');
    clearTimeout(tipTimer);
    tipTimer = setTimeout(()=>document.body.classList.add('tip-done'), 3600);
  }
}

function bindControls(){
  initTouch();
  syncMobileLayout();
  addEventListener('resize', syncMobileLayout);
  addEventListener('orientationchange', ()=>setTimeout(syncMobileLayout, 120));
  portraitMedia.addEventListener?.('change', syncMobileLayout);
  // 微信/QQ 内置浏览器的工具条收起会改变 visualViewport，尺寸要跟着重算
  window.visualViewport?.addEventListener?.('resize', syncMobileLayout);
  window.addEventListener('blur',dropControls);
  window.addEventListener('keydown',e=>{
    if(!player||e.ctrlKey||e.metaKey||e.altKey||e.isComposing||
       ['INPUT','SELECT','TEXTAREA','BUTTON'].includes(document.activeElement?.tagName))return;
    if(shortcuts[e.code]){e.preventDefault();keys.add(e.code)}
    if(e.code==='KeyJ'||e.code==='KeyK'||e.code==='KeyL'||e.code==='KeyR'){
      e.preventDefault();
      if(!e.repeat&&['combat','training','match','duel'].includes(state?.mode)&&!state.finished){
        if(e.code==='KeyJ')attackQueued=true;
        else if(e.code==='KeyK')dashQueued=true;
        else if(e.code==='KeyR')ascendQueued=true;
        else skillQueued=true;
      }
    }
  });
  window.addEventListener('keyup',e=>keys.delete(e.code));
}

function initPlayer(){
  try{
    const saved=JSON.parse(sessionStorage.getItem('arena-class')||'null');
    if(saved?.token)joinState(saved,Number(saved.seq)||0);
    else joinState(null);
  }catch{joinState(null)}
  $('join').disabled=!roles.length;
  $('join-form').addEventListener('submit',async event=>{
    event.preventDefault();
    $('join').disabled=true;
    try{
      const selection=new FormData(event.currentTarget).get('role');
      if(selection===null)throw Error('请先选择角色。');
      const entry=await request('/api/join',{name:$('alias').value,role:Number(selection),team:Number($('team').value)});
      joinState(entry);
    }catch(error){$('join-error').textContent=error.message}
    finally{$('join').disabled=!roles.length}
  });
  // 退出房间＝离场并回决斗大厅。留在练习页只会看到一张“未加入”的表单，学生以为没退出去。
  const backToLobby=()=>{if(playerPage)location.replace('/')};
  $('leave').onclick=async ()=>{
    if(!player)return;
    const prior=player;
    $('leave').disabled=true;
    try{
      await request('/api/leave',{token:prior.token});
      if(player?.id===prior.id)joinState(null);
      backToLobby();
    }catch(error){
      if(error.status===401){joinState(null);backToLobby();}
      else connectNotice('退出请求还未送达。保留页面可重试。');
    }finally{$('leave').disabled=false}
  };
}

function eventText(e){
  if(e.kind==='join')return e.player+' 加入，玩家 #'+e.player_id+'，角色 '+e.role;
  if(e.kind==='leave')return e.player+' 离场 · '+e.reason;
  if(e.kind==='move')return e.player+' 发来方向 {dx:'+e.dx+', dy:'+e.dy+'} · 输入 #'+e.seq;
  if(e.kind==='crate')return e.player+' 击碎箱子';
  if(e.kind==='pickup')return e.player+' 拾取武器 · 攻击 +'+e.bonus+(e.energy?' · 能量 +'+e.energy:'');
  if(e.kind==='supply')return e.player+' 拾取补给 · 回复 '+e.healed+(e.energy?' · 能量 +'+e.energy:'');
  if(e.kind==='boost')return e.player+' 踏入加速带 · 移速 ×'+e.boost+(e.energy?' · 能量 +'+e.energy:'');
  if(e.kind==='combo')return e.player+' 达成 '+e.hits+' 连击';
  if(e.kind==='skill')return e.player+' 释放【'+e.skill+'】· 目标 '+e.target;
  if(e.kind==='ascend')return e.player+' 变身 · '+e.form_name+'（第 '+e.form+' 阶）';
  if(e.kind==='ascend_blocked')return e.player+' 变身条件未达成 · '+e.hint;
  if(e.kind==='form_low')return e.player+' 被打至残血 · 回血到三分之一可突破 '+e.form_name;
  if(e.kind==='form_ready')return e.player+' 满足突破条件 · '+e.form_name+' 可以按 R 变身';
  if(e.kind==='form_progress')return e.player+' 形态解锁进度 · '+e.reason+' · 可冲击 '+e.form_name;
  if(e.kind==='dash')return e.player+' 闪避位移 {dx:'+e.dx+', dy:'+e.dy+'}';
  if(e.kind==='hit')return e.player+' 命中 '+e.target+' · 距离 '+e.distance+' · 对方生命值 '+e.hp+' · 当前 '+e.score+' 分';
  if(e.kind==='miss')return e.player+' 攻击未命中 · 范围内没有可命中的角色';
  if(e.kind==='block')return e.player+' 攻击被 '+e.target+' 的出生护盾挡下';
  if(e.kind==='mode')return '教师切换到 '+e.label;
  if(e.kind==='training')return '训练参数已更新 · '+Object.entries(e.config||{}).map(([k,v])=>k+'='+v).join('，');
  return '本轮结束，服务端已保留本轮结果';
}
async function teacherLog(){
 while(true){
  if(!document.body.classList.contains('clean')){
    try{
      const {events}=await request('/api/log');
      const sample=events.slice(0,6);
      const stamp=sample.map(e=>e.id).join(',');
      if(stamp!==logRevision){
        logRevision=stamp;$('events').replaceChildren();
        for(const event of sample){
          const item=document.createElement('li');item.textContent=eventText(event);
          if(event.kind==='skill')item.className='skill-log';
          else if(['crate','pickup','supply','boost','combo'].includes(event.kind))item.className='loot-log';
          $('events').append(item);
        }
      }
    }catch{}
  }
  await wait(600);
 }
}

async function teacherMatches(){
 while(true){
  if(!document.body.classList.contains('clean')){
    try{
      const {matches}=await request('/api/matches');
      const panel=$('match-list');
      if(panel){
        panel.replaceChildren();
        if(!matches.length){
          const empty=document.createElement('div');empty.className='quiet';
          empty.textContent='暂无对局。玩家从决斗大厅创建房间或开始匹配后会出现在这里。';panel.append(empty);
        }
        for(const m of matches){
          const row=document.createElement('div');
          row.textContent=(m.custom?'房间 '+m.custom:'匹配 '+m.id)+' · 第 '+Math.min(m.round||1,m.rounds||7)+' 回合 · 红 '+(m.wins?.['1']??0)+' : '+(m.wins?.['2']??0)+' 蓝 · '+m.players.length+' 人';
          panel.append(row);
        }
      }
    }catch{}
  }
  await wait(1000);
 }
}
/* ---------- 教师台 · 训练场 ---------- */
function initTrainingControls(){
  const panel=$('training-panel');
  if(!panel)return;
  const roleSelect=$('train-dummy-role');
  roleSelect.replaceChildren();
  const playerRole=$('train-player-role');
  playerRole.replaceChildren();
  roles.forEach(([name],i)=>{
    const option=document.createElement('option');option.value=i;option.textContent=name;roleSelect.append(option);
    const mine=document.createElement('option');mine.value=i;mine.textContent=name;playerRole.append(mine);
  });
  const playerTeam=$('train-player-team');
  playerTeam.replaceChildren();
  for(const [id,name] of Object.entries(teams)){
    const option=document.createElement('option');option.value=id;option.textContent=name;playerTeam.append(option);
  }
  const sendTraining=async patch=>{
    try{
      const next=await request('/api/training',patch);
      accept(next);
      $('train-status').textContent='POST /api/training · 200 · 设置已生效';
    }catch(e){$('train-status').textContent=e.message;}
  };
  const number=(id,key)=>{
    const el=$(id);
    el.onchange=()=>sendTraining({[key]:Number(el.value)});
  };
  const bool=(id,key)=>{
    const el=$(id);
    el.onchange=()=>sendTraining({[key]:el.checked});
  };
  number('train-dummy-hp','dummy_hp');
  bool('train-dummy-move','dummy_move');
  bool('train-dummy-attack','dummy_attack');
  bool('train-energy','infinite_energy');
  bool('train-cooldown','no_cooldown');
  roleSelect.onchange=()=>sendTraining({dummy_role:Number(roleSelect.value)});
  for(const [id,key] of [['train-hp','hp'],['train-damage','damage'],['train-speed','speed'],['train-cd','cooldown']]){
    const el=$(id);
    el.oninput=()=>{$(id+'-out').textContent='×'+Number(el.value).toFixed(1)};
    el.onchange=()=>sendTraining({[key]:Number(el.value)});
  }
  const testStatus=text=>{$('train-player-status').textContent=text};
  const leaveTest=async ()=>{
    if(!player)return;
    const token=player.token;
    joinState(null);
    try{
      await request('/api/leave',{token});
      testStatus('已退出训练场。');
    }catch(e){testStatus('退出失败 · '+e.message)}
  };
  $('train-player-leave').onclick=leaveTest;
  $('leave').onclick=leaveTest;
  $('train-player-join').onclick=async ()=>{
    if(state?.mode!=='training'){testStatus('请先点「进入训练场」。');return;}
    const button=$('train-player-join');
    button.disabled=true;
    try{
      if(player){
        try{await request('/api/leave',{token:player.token})}catch{}
        joinState(null);
      }
      const name=$('train-player-name').value.trim()||'教师测试';
      const role=Number(playerRole.value);
      const entry=await request('/api/join',{name,role,team:Number(playerTeam.value)});
      joinState(entry);
      testStatus('已加入 · '+roles[role][0]+' · 点画面后 WASD/J/K/L 操作');
    }catch(e){testStatus(e.message)}
    finally{button.disabled=false;}
  };
  $('train-reset').onclick=async ()=>{
    try{
      const next=await request('/api/mode',{mode:'training'});
      accept(next);
      $('train-status').textContent='假人与统计已重置';
    }catch(e){$('train-status').textContent=e.message;}
  };
}

function syncTrainingPanel(training){
  const panel=$('training-panel');
  if(!panel)return;
  panel.hidden=!training;
  if(!training)return;
  const cfg=training.config;
  const set=(id,value)=>{const el=$(id);if(el&&document.activeElement!==el)el.value=value};
  set('train-dummy-role',cfg.dummy_role);
  set('train-dummy-hp',cfg.dummy_hp);
  const check=(id,value)=>{const el=$(id);if(el&&document.activeElement!==el)el.checked=value};
  check('train-dummy-move',cfg.dummy_move);
  check('train-dummy-attack',cfg.dummy_attack);
  check('train-energy',cfg.infinite_energy);
  check('train-cooldown',cfg.no_cooldown);
  const sliders=[['train-hp','hp'],['train-damage','damage'],['train-speed','speed'],['train-cd','cooldown']];
  for(const [id,key] of sliders){
    set(id,cfg[key]);
    const value=Number(cfg[key]).toFixed(1);
    $(id+'-out').textContent='×'+value;
  }
  const body=$('train-stats-table').tBodies[0];
  body.replaceChildren();
  const names=new Map(players.map(p=>[p.id,p.name]));
  for(const [id,damage,hits,dps] of training.stats){
    const row=document.createElement('tr');
    for(const text of [names.get(id)||('#'+id),String(damage),String(hits),String(dps)]){
      const cell=document.createElement('td');cell.textContent=text;row.append(cell);
    }
    body.append(row);
  }
  if(!training.stats.length){
    const row=document.createElement('tr'),cell=document.createElement('td');
    cell.colSpan=4;cell.className='quiet';cell.textContent='还没有命中记录';
    row.append(cell);body.append(row);
  }
}

/* ---------- 教师台 · 账号管理 ---------- */
const ROLE_FIELDS=[['hp','生命'],['damage','伤害'],['range','射程'],
  ['cooldown','冷却'],['speed','移速'],['dash','闪避距离'],['dash_cooldown','闪避冷却']];
let accountRows=[];
function fmtTime(ts){
  if(!ts)return '—';
  const d=new Date(ts*1000),p=n=>String(n).padStart(2,'0');
  return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
}
async function loadAccounts(){
  const status=$('account-status');
  try{
    const data=await request('/api/admin/accounts');
    accountRows=data.accounts||[];
    renderAccounts();
  }catch(e){status.textContent=e.message;}
}
function renderAccounts(){
  const body=$('account-list').querySelector('tbody');
  body.replaceChildren();
  const key=($('account-query').value||'').trim().toLowerCase();
  const rows=accountRows.filter(a=>!key||a.uid.toLowerCase().includes(key)||a.name.toLowerCase().includes(key));
  const online=rows.filter(a=>a.online).length;
  $('account-status').textContent=key
    ? '筛选出 '+rows.length+' / '+accountRows.length+' 个账号 · '+online+' 人在线'
    : '共 '+accountRows.length+' 个账号 · '+accountRows.filter(a=>a.online).length+' 人在线';
  if(!rows.length){
    const tr=document.createElement('tr'),td=document.createElement('td');
    td.colSpan=6;td.className='quiet';
    if(accountRows.length&&key){
      td.textContent='没有匹配的账号，试试其他昵称或 UID：';
      const clear=document.createElement('button');
      clear.textContent='清除筛选';
      clear.onclick=()=>{$('account-query').value='';renderAccounts();$('account-query').focus();};
      td.append(document.createElement('br'),clear);
    }else{
      td.textContent='还没有账号，玩家在大厅注册后会出现在这里。';
    }
    tr.append(td);body.append(tr);return;
  }
  for(const a of rows){
    const tr=document.createElement('tr');
    for(const text of [a.uid,a.name,fmtTime(a.created),String(a.matches||0)]){
      const td=document.createElement('td');td.textContent=text;tr.append(td);
    }
    const stateCell=document.createElement('td');
    stateCell.className=a.online?'on':'off';
    stateCell.textContent=a.online?'在线':'离线';
    tr.append(stateCell);
    const actions=document.createElement('td'),box=document.createElement('div');
    box.className='row-actions';
    const history=document.createElement('button');
    history.textContent='战绩';history.onclick=()=>showHistory(a);
    const reset=document.createElement('button');
    reset.textContent='重置密码';reset.onclick=()=>resetPassword(a);
    const del=document.createElement('button');
    del.className='danger';del.textContent='删除';del.onclick=()=>deleteAccount(a);
    box.append(history,reset,del);actions.append(box);tr.append(actions);
    body.append(tr);
  }
}
async function showHistory(a){
  $('account-list').hidden=true;$('account-history').hidden=false;
  $('history-title').textContent=a.name+'（'+a.uid+'）的对战记录';
  $('history-list').replaceChildren();
  try{
    const data=await request('/api/admin/account/history?uid='+encodeURIComponent(a.uid));
    for(const row of data.history||[]){
      const item=document.createElement('div');
      item.textContent=fmtTime(row.time)+' · '+(row.result==='win'?'胜':'负')+' · '+
        (row.role||'未选角色')+' · '+
        '比分 '+(row.wins||[]).join(':')+' / '+row.rounds+' 回合 · '+(row.custom?'房间 '+row.custom:'匹配');
      $('history-list').append(item);
    }
    if(!(data.history||[]).length){
      const empty=document.createElement('div');empty.className='quiet';
      empty.textContent='这个账号还没有对战记录。';$('history-list').append(empty);
    }
  }catch(e){$('history-list').textContent=e.message;}
}
async function resetPassword(a){
  const next=await askDialog({title:'重置密码',
    message:'为账号 '+a.name+'（'+a.uid+'）设置新密码（6–64 位）：',
    input:true,placeholder:'请输入新密码',confirmText:'重置密码'});
  if(next===null)return;
  try{
    await request('/api/admin/account',{action:'reset',uid:a.uid,password:next});
    $('account-status').textContent='已重置 '+a.name+' 的密码，原登录态已失效。';
    await loadAccounts();
  }catch(e){$('account-status').textContent=e.message;}
}
async function deleteAccount(a){
  if(!await askDialog({title:'删除账号',
    message:'确定删除账号 '+a.name+'（'+a.uid+'）？好友关系与对战记录会一并删除，无法恢复。',
    confirmText:'删除账号',danger:true}))return;
  try{
    await request('/api/admin/account',{action:'delete',uid:a.uid});
    $('account-status').textContent='已删除账号 '+a.name+'。';
    await loadAccounts();
  }catch(e){$('account-status').textContent=e.message;}
}

/* ---------- 教师台 · 角色数据 ---------- */
function renderRoles(rows){
  const body=$('role-panel').querySelector('tbody');
  body.replaceChildren();
  for(const [i,row] of rows.entries()){
    const tr=document.createElement('tr');
    const name=document.createElement('td'),label=document.createElement('b');
    label.textContent=roles[i]?.[0]||('角色 '+i);
    name.append(label);tr.append(name);
    for(const [key] of ROLE_FIELDS){
      const td=document.createElement('td'),input=document.createElement('input');
      input.type='number';input.min='0';input.step=key==='hp'||key==='damage'||key==='range'||key==='speed'||key==='dash'?'1':'0.01';
      input.value=row[key];input.dataset.role=String(i);input.dataset.key=key;
      input.setAttribute('aria-label',(roles[i]?.[0]||('角色 '+i))+' '+key);
      td.append(input);tr.append(td);
    }
    body.append(tr);
  }
}
async function loadRoleEditor(){
  try{
    const data=await request('/api/admin/roles');
    renderRoles(data.stats);
    $('role-status').textContent='已读取当前角色数据。';
  }catch(e){$('role-status').textContent=e.message;}
}
async function saveRoles(){
  const rows=roles.map((_,i)=>{
    const row={};
    for(const [key] of ROLE_FIELDS){
      const input=document.querySelector('input[data-role="'+i+'"][data-key="'+key+'"]');
      row[key]=Number(input.value);
    }
    return row;
  });
  try{
    const data=await request('/api/admin/roles',{stats:rows});
    renderRoles(data.stats);
    stats=data.stats;
    $('role-status').textContent='已保存并生效，正在对局中的玩家也会按新属性计算。';
  }catch(e){$('role-status').textContent=e.message;}
}
async function resetRoles(){
  if(!await askDialog({title:'恢复默认属性',
    message:'确定把六个角色恢复为默认属性？当前自定义数值会被覆盖。',
    confirmText:'恢复默认',danger:true}))return;
  try{
    const data=await request('/api/admin/roles',{reset:true});
    renderRoles(data.stats);stats=data.stats;
    $('role-status').textContent='已恢复默认属性。';
  }catch(e){$('role-status').textContent=e.message;}
}
function initAdmin(){
  $('account-query').oninput=renderAccounts;
  $('account-refresh').onclick=loadAccounts;
  $('history-back').onclick=()=>{$('account-history').hidden=true;$('account-list').hidden=false;};
  $('role-save').onclick=saveRoles;
  $('role-reset').onclick=resetRoles;
  loadAccounts();
  loadRoleEditor();
}

async function initTeacher(){
 $('teacher-panel').hidden=false;
 initAdmin();
 initTrainingControls();
 for(const button of document.querySelectorAll('[data-mode]')){
  button.onclick=async ()=>{
   const all=document.querySelectorAll('[data-mode]');
   all.forEach(b=>{b.disabled=true});
   try{accept(await request('/api/mode',{mode:button.dataset.mode}));}
   catch(e){$('http-log').textContent=e.message;}
   finally{all.forEach(b=>{b.disabled=false});}
  };
 }
 $('probe').onclick=async ()=>{
   try{
     const next=await request('/api/state');accept(next);
     const data=next.players.slice(0,2).map(p=>p[1]+' ('+p[3]+', '+p[4]+')').join('、');
     $('http-log').textContent='GET /api/state · 200 · '+next.players.length+' 人 · '+(data||'当前空场');
   }catch(e){$('http-log').textContent='请求失败 · '+e.message}
 };
 $('probe-404').onclick=async ()=>{
   try{await request('/不存在的页面');}
   catch(e){$('http-log').textContent='GET /不存在的页面 · '+(e.status||'连接失败')+' · '+e.message}
 };
 $('clear').onclick=async ()=>{
   try{
     await request('/api/clear',{});$('http-log').textContent='';logRevision='';$('events').replaceChildren();
   }catch(e){$('http-log').textContent=e.message}
 };
 try{
   const {urls}=await request('/api/room');
   if(!urls.length){
     $('invite-note').textContent='单机预演或尚未找到局域网地址。可先开两个玩家窗口。';
   }else{
     const select=$('lan-address');
     urls.forEach((addr,i)=>{
       const option=document.createElement('option');option.value=addr;option.textContent=addr;select.append(option);
     });
     const entry=$('join-address');
     const tip=urls.length>1?'有多个地址时，选连接课堂路由器的网卡 IPv4。':'将此地址发给学生，在电脑浏览器输入。';
     const update=()=>{entry.value=select.value;$('invite-note').textContent=tip};
     select.hidden=urls.length===1;
     select.onchange=update;update();
     $('copy-address').onclick=async()=>{
       try{await navigator.clipboard.writeText(entry.value);$('invite-note').textContent='已复制登录地址。'}
       catch{entry.focus();entry.select();$('invite-note').textContent='地址已选中，按 Ctrl+C 复制。'}
     };
     $('invite').hidden=false;
   }
 }catch(e){$('invite-note').textContent=e.message}
 teacherLog();
 teacherMatches();
 $('teacher-logout').onclick=async()=>{
   try{await request('/api/logout',{})}catch{}
   location.replace('/login');
 };
}

(async()=>{
 try{
  const info=await request('/api/info');
  roles=info.roles;stats=info.stats||[];skills=info.skills||[];teams=info.teams;limit=info.limit;
  trainingDefaults=info.trainingDefaults||null;
  buildRoles();
  for(const [id,name] of Object.entries(teams)){
    const option=document.createElement('option');option.value=id;option.textContent=name;$('team').append(option);
  }
 }catch{connectNotice('页面未连上本机服务。请确认开房窗口还在。')}
 if(playerPage||teacher)bindControls();
 if(playerPage){
   if(!initDuel()){
     initPlayer();
     prefillIdentity();
   }
 }
 if(teacher){
   try{
     const saved=JSON.parse(sessionStorage.getItem('arena-teacher-test')||'null');
     if(saved?.token)joinState(saved,Number(saved.seq)||0);
   }catch{}
   initTeacher();
 }
  if(location.pathname==='/screen')document.body.classList.add('clean');
 startRenderer({canvas,ctx,size,poses,ground,sprites,forms,color,teacher,showNames:()=>$('names').checked,onError:connectNotice,
   frame:()=>{predictPosition(performance.now());return {player,players,state,reached,predicted}}});
 poll();
})();
