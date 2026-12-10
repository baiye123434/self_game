/* 擂台大厅：快速匹配、自定义房间、人机补位、房主设置与跳转选角。 */
const $ = id => document.getElementById(id);
let token = null;
let info = null;
let accountData = null;
let accountPanelOpen = false;   // 账号主页展开状态，避免定时刷新把面板重置隐藏
let friendCandidate = null;     // 好友查询结果，确认后才发送申请
let urlInvite = null;   // 从好友邀请链接进入时的邀请信息
let spectatorActive = false;
let spectatorReturn = 'enter-view';
let spectatorReady = false;
let spectatorMatches = [];
let spectatorSelected = '';
let spectatorState = null;
let spectatorPlayers = [];
let spectatorPoses = new Map();
let spectatorReached = 0;
const ATOKEN_KEY = 'arena-atoken';
const CFG_KEYS = ['rounds', 'win_rounds', 'revives', 'pick_seconds',
                  'hp', 'damage', 'speed', 'energy', 'bot_level'];

function atoken() { return localStorage.getItem(ATOKEN_KEY) || ''; }
function accountOn() { return !!(accountData && accountData.authed); }
function lobbyName() { return accountData?.account?.name || ''; }

function resetFriendSearch() {
  friendCandidate = null;
  const box = $('friend-result');
  box.hidden = true;
  box.replaceChildren();
}

function setAccountPanel(open, scroll = false) {
  if (!accountOn()) {
    accountPanelOpen = false;
    $('account-view').hidden = false;
    return;
  }
  accountPanelOpen = !!open;
  $('account-view').hidden = !accountPanelOpen;
  $('btn-acct-close').hidden = !accountPanelOpen;
  document.querySelectorAll('.acct-toggle').forEach(b => {
    b.textContent = accountPanelOpen ? '收起账号' : '我的账号';
  });
  if (accountPanelOpen && scroll) {
    $('account-view').scrollIntoView({behavior: 'smooth', block: 'start'});
  }
}

function toggleAccountPanel(force) {
  if (!accountOn()) {
    $('account-view').hidden = false;
    $('account-view').scrollIntoView({behavior: 'smooth', block: 'start'});
    return;
  }
  setAccountPanel(force === undefined ? !accountPanelOpen : !!force, true);
}

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  };
  const res = await fetch(path, {...opt, cache: 'no-store'});
  const data = await res.json();
  if (!res.ok || data.error) throw Error(data.error || ('请求失败 ' + res.status));
  return data;
}

function show(view) {
  const views = ['enter-view', 'lobby-view', 'room-view', 'spectate-view', 'picking-view', 'brawl-view'];
  for (const id of views) {
    // 乱斗卡片是主大厅的玩法入口，只跟着 enter-view 一起出现
    $(id).hidden = (id !== view && !(view === 'enter-view' && id === 'brawl-view'));
  }
}

function connected() {
  $('net-pill').className = 'pill on';
  $('net-pill').querySelector('span').textContent = '已在大厅';
}

function disconnected(text) {
  $('net-pill').className = 'pill off';
  $('net-pill').querySelector('span').textContent = text;
}

function saveToken(value) {
  token = value;
  sessionStorage.setItem('duel-token', value);
}

function renderLobby(s) {
  $('slot-badge').textContent = (s.squad?.members.length || 0) + ' / 3';
  $('squad-code').textContent = s.squad?.code || '————';
  if (s.squad) {
    $('squad-list').replaceChildren();
    for (const m of s.squad.members) {
      const li = document.createElement('li');
      const tag = document.createElement('span');
      tag.className = 'tag' + (m.id === s.squad.leader ? ' leader' : '');
      tag.textContent = m.id === s.squad.leader ? '长' : '队';
      const who = document.createElement('span');
      who.className = 'who';
      who.textContent = m.name;
      li.append(tag, who);
      if (m.id === s.id) {
        const me = document.createElement('span');
        me.className = 'me'; me.textContent = '我';
        li.append(me);
      }
      $('squad-list').append(li);
    }
  }
  $('btn-queue').hidden = s.ready;
  $('btn-unqueue').hidden = !s.ready;
  $('queue-status').textContent = s.ready ? '匹配中… 找到 6 人即刻开始' : '';
}

function seatNode(room, side, seat) {
  const li = document.createElement('li');
  li.className = 'seat';
  if (!seat) {
    li.classList.add('empty');
    li.textContent = '空位 · 等待好友或人机';
    return li;
  }
  if (seat.bot) li.classList.add('bot');
  if (seat.me) li.classList.add('mine');
  const name = document.createElement('span');
  name.className = 'seat-name';
  name.textContent = seat.name;
  li.append(name);
  if (seat.token === room.leader) {
    const lead = document.createElement('span');
    lead.className = 'seat-tag'; lead.textContent = '房主';
    li.append(lead);
  }
  if (seat.me) {
    const me = document.createElement('span');
    me.className = 'seat-me'; me.textContent = '我';
    li.append(me);
  }
  if (room.is_leader && !room.started) {
    const other = side === 1 ? 2 : 1;
    const occupied = room.seats.filter(s => s.side === other).length;
    if (occupied < 3) {
      const swap = document.createElement('button');
      swap.className = 'btn tiny'; swap.textContent = '换队';
      swap.dataset.act = 'swap'; swap.dataset.token = seat.token;
      li.append(swap);
    }
    if (seat.bot) {
      const drop = document.createElement('button');
      drop.className = 'btn tiny danger'; drop.textContent = '移除';
      drop.dataset.act = 'drop'; drop.dataset.token = seat.token;
      li.append(drop);
    }
  }
  return li;
}

function fillConfig(config) {
  for (const key of CFG_KEYS) {
    const el = $('cfg-' + key);
    if (el && document.activeElement !== el) el.value = config[key];
  }
}

function readConfig() {
  const config = {};
  for (const key of CFG_KEYS) {
    const el = $('cfg-' + key);
    config[key] = key === 'bot_level' ? el.value : Number(el.value);
  }
  return config;
}

function renderRoom(s) {
  const room = s.room;
  if (!room) return;
  $('room-code-text').textContent = room.code;
  $('room-count').textContent = room.count + ' / 6';
  for (const side of [1, 2]) {
    const seats = room.seats.filter(x => x.side === side);
    const list = $(side === 1 ? 'red-seats' : 'blue-seats');
    list.replaceChildren();
    for (let i = 0; i < 3; i++) list.append(seatNode(room, side, seats[i]));
    $(side === 1 ? 'red-count' : 'blue-count').textContent = seats.length + ' / 3';
  }
  const leader = room.is_leader;
  const enough = room.count >= 2;      // 不满 6 人也能开局，2 人（红蓝各 1）即可
  $('btn-add-bot').disabled = !leader || room.started || room.count >= 6;
  $('btn-start-room').disabled = !leader || room.started || !enough;
  $('btn-save-config').disabled = !leader || room.started;
  $('config-panel').hidden = !leader;
  $('btn-leave-room').hidden = room.started;
  $('btn-add-bot').textContent = room.count >= 6 ? '房间已满' : '添加智能人机';
  $('btn-start-room').textContent = room.started ? '对局进行中'
    : (enough ? '开始对局' : '至少 2 人才能开局');
  fillConfig(room.config);
}

async function refresh() {
  if (!token || spectatorActive) return;
  try {
    const s = await api('/api/duel?token=' + encodeURIComponent(token));
    if (!s.valid) {
      disconnected('席位已失效');
      sessionStorage.removeItem('duel-token');
      token = null;
      show('enter-view');
      return;
    }
    connected();
    if (s.in_match && (s.phase === 'picking' || s.phase === 'fighting')) {
      show('picking-view');
      $('side-badge').textContent = s.match.side === 1 ? '红队' : '蓝队';
      $('side-badge').style.color = s.match.side === 1 ? '#ff6b6b' : '#5b9dff';
      $('pick-hint').textContent = '正在打开决斗页面…';
      location.replace('/play?duel=' + encodeURIComponent(token));
      return;
    }
    if (s.room) {
      show('room-view');
      renderRoom(s);
      return;
    }
    show('lobby-view');
    renderLobby(s);
    $('match-progress').textContent = '已匹配 ' + (s.ready ? '1' : '0') + ' / 6 人（含你）';
  } catch (e) {
    disconnected('连接中断，重试中');
  }
}

async function act(action, extra = {}) {
  try {
    const s = await api('/api/duel_action', {token, action, ...extra});
    if (s.room) { show('room-view'); renderRoom(s); }
    return s;
  } catch (e) {
    $('room-msg').textContent = e.message;
    $('queue-status').textContent = e.message;
    return null;
  }
}

$('btn-enter').onclick = async () => {
  const name = lobbyName();
  if (!name) { $('enter-msg').textContent = '请先登录账号。'; return; }
  $('btn-enter').disabled = true;
  $('enter-msg').textContent = '进入中…';
  try {
    const r = await api('/api/duel_join', {name, atoken: atoken()});
    saveToken(r.token);
    connected();
    show('lobby-view');
    refresh();
  } catch (e) { $('enter-msg').textContent = e.message; }
  finally { $('btn-enter').disabled = false; }
};

$('btn-enter-room').onclick = async () => {
  const name = lobbyName();
  const code = $('room-code').value.trim().toUpperCase();
  if (!name) { $('enter-msg').textContent = '请先登录账号。'; return; }
  if (code.length !== 6) { $('enter-msg').textContent = '请输入 6 位房间码。'; return; }
  $('btn-enter-room').disabled = true;
  $('enter-msg').textContent = '加入房间中…';
  try {
    const r = await api('/api/duel_join', {name, room: code, atoken: atoken()});
    saveToken(r.token);
    connected();
    $('enter-msg').textContent = '';
    show('room-view');
    refresh();
  } catch (e) { $('enter-msg').textContent = e.message; }
  finally { $('btn-enter-room').disabled = false; }
};

$('btn-create-room').onclick = async () => {
  const name = lobbyName();
  if (!name) { $('enter-msg').textContent = '请先登录账号。'; return; }
  $('btn-create-room').disabled = true;
  $('enter-msg').textContent = '创建房间中…';
  try {
    let current = token;
    if (!current) {
      const r = await api('/api/duel_join', {name, atoken: atoken()});
      current = r.token;
      saveToken(current);
    }
    const s = await api('/api/duel_action', {token: current, action: 'create_room'});
    connected();
    $('enter-msg').textContent = '';
    show('room-view');
    renderRoom(s);
  } catch (e) { $('enter-msg').textContent = e.message; }
  finally { $('btn-create-room').disabled = false; }
};

$('btn-open-room').onclick = async () => {
  const s = await act('create_room');
  if (s) $('queue-status').textContent = '';
};

$('btn-back-lobby').onclick = async () => {
  if (token) {
    try { await api('/api/duel_action', {token, action: 'leave'}); } catch {}
  }
  sessionStorage.removeItem('duel-token');
  token = null;
  $('queue-status').textContent = '';
  $('enter-msg').textContent = '';
  $('match-progress').textContent = '已匹配 0 / 6 人';
  $('net-pill').className = 'pill';
  $('net-pill').querySelector('span').textContent = '连接中';
  show('enter-view');
};

$('btn-copy-code').onclick = async () => {
  const code = $('squad-code').textContent;
  if (code === '————') return;
  try { await navigator.clipboard.writeText(code); $('btn-copy-code').textContent = '已复制'; }
  catch { $('btn-copy-code').textContent = '请手抄'; }
  setTimeout(() => $('btn-copy-code').textContent = '复制', 1500);
};

$('btn-copy-room').onclick = async () => {
  const code = $('room-code-text').textContent;
  if (code === '——————') return;
  try { await navigator.clipboard.writeText(code); $('btn-copy-room').textContent = '已复制'; }
  catch { $('btn-copy-room').textContent = '请手抄'; }
  setTimeout(() => $('btn-copy-room').textContent = '复制', 1500);
};

$('btn-join-squad').onclick = async () => {
  const code = $('join-code').value.trim().toUpperCase();
  if (!code) { $('queue-status').textContent = '请填写邀请码。'; return; }
  try {
    await api('/api/duel_action', {token, action: 'join_squad', code});
    $('join-code').value = '';
    refresh();
  } catch (e) { $('queue-status').textContent = e.message; }
};

$('btn-queue').onclick = async () => { await act('queue'); refresh(); };
$('btn-unqueue').onclick = async () => { await act('unqueue'); refresh(); };

$('btn-add-bot').onclick = async () => {
  $('room-msg').textContent = '';
  await act('add_bot');
};
$('btn-start-room').onclick = async () => {
  $('room-msg').textContent = '';
  const s = await act('start_room');
  if (s && s.match) refresh();
};
$('btn-leave-room').onclick = async () => {
  const s = await act('leave_room');
  if (s) { show('lobby-view'); refresh(); }
};
$('btn-save-config').onclick = async () => {
  $('room-msg').textContent = '';
  const s = await act('configure', {config: readConfig()});
  if (s) $('room-msg').textContent = '设置已保存，开局后生效。';
};

$('room-view').addEventListener('click', async e => {
  const btn = e.target.closest('button[data-act]');
  if (!btn) return;
  const extra = {action: btn.dataset.act === 'swap' ? 'move_seat' : 'remove_bot',
                 seat: btn.dataset.token};
  if (extra.action === 'move_seat') {
    try {
      const view = await api('/api/duel?token=' + encodeURIComponent(token));
      const seat = view.room?.seats.find(x => x.token === btn.dataset.token);
      extra.side = seat?.side === 1 ? 2 : 1;
    } catch (e) {
      $('room-msg').textContent = e.message;
      return;
    }
  }
  $('room-msg').textContent = '';
  await act(extra.action, extra);
});

/* ---------- 玩家账号中心 ---------- */
function renderAccount() {
  const pill = $('account-pill');
  const on = accountOn();
  pill.classList.toggle('on', on);
  pill.classList.toggle('clickable', on);
  $('account-label').textContent = on ? accountData.account.name : '未登录';
  // 大厅名称只跟随登录账号，用户不可手动修改。
  $('nick').value = on ? accountData.account.name : '';
  $('nick').readOnly = true;
  $('account-badge').className = 'badge ' + (on ? 'on' : '');
  $('account-badge').textContent = on ? '已登录' : '未登录';
  document.querySelectorAll('.acct-toggle').forEach(b => {
    b.hidden = !on;
    b.textContent = accountPanelOpen ? '收起账号' : '我的账号';
  });
  $('btn-acct-close').hidden = !on || !accountPanelOpen;
  // 未登录：禁止进入决斗大厅的三个入口，并展开账号面板引导登录。
  for (const id of ['btn-enter', 'btn-enter-room', 'btn-create-room']) {
    $(id).disabled = !on;
  }
  $('login-hint').hidden = on;
  if (!on) {
    accountPanelOpen = false;
    resetFriendSearch();
    $('account-view').hidden = false;
    $('account-guest').hidden = false;
    $('account-user').hidden = true;
    return;
  }
  $('account-guest').hidden = true;
  $('account-user').hidden = false;
  $('account-view').hidden = !accountPanelOpen;
  $('acct-uid').textContent = accountData.account.uid;
  const hist = accountData.account.history || [];
  const wins = hist.filter(h => h.result === 'win').length;
  $('acct-stats').textContent = '对战 ' + hist.length + ' 场 · 胜 ' + wins + ' 场';
  renderFriends(accountData.friends || []);
  renderRequests(accountData.requests || [], accountData.sent_requests || []);
  renderHistory(hist);
}

function renderFriends(rows) {
  const list = $('friend-list');
  list.replaceChildren();
  if (!rows.length) {
    const li = document.createElement('li');
    li.className = 'empty-hint';
    li.textContent = '还没有好友，输入昵称或 UID 添加。';
    list.append(li);
    return;
  }
  for (const f of rows) {
    const li = document.createElement('li');
    const dot = document.createElement('span');
    dot.className = 'dot' + (f.online ? ' online' : '');
    const who = document.createElement('span');
    who.className = 'who';
    who.textContent = f.name;
    const sub = document.createElement('small');
    sub.textContent = f.uid;
    who.append(sub);
    const state = document.createElement('span');
    state.className = 'state' + (f.online ? ' online' : '');
    state.textContent = f.online ? '在线' : '离线';
    li.append(dot, who, state);
    const rm = document.createElement('button');
    rm.className = 'btn tiny danger';
    rm.textContent = '删';
    rm.onclick = () => accountAction('/api/account/friend',
      {action: 'remove', target: f.uid}, '已删除好友');
    li.append(rm);
    list.append(li);
  }
}

function renderRequests(received, sent) {
  const badge = $('request-badge');
  badge.textContent = String(received.length);
  badge.hidden = !received.length;
  const fill = (list, rows, kind) => {
    list.replaceChildren();
    if (!rows.length) {
      const li = document.createElement('li');
      li.className = 'empty-hint';
      li.textContent = kind === 'in' ? '暂无收到的好友申请。' : '暂无发出的好友申请。';
      list.append(li);
      return;
    }
    for (const r of rows) {
      const li = document.createElement('li');
      const who = document.createElement('span');
      who.className = 'who';
      who.textContent = r.name;
      const sub = document.createElement('small');
      sub.textContent = r.uid;
      who.append(sub);
      li.append(who);
      if (kind === 'in') {
        const yes = document.createElement('button');
        yes.className = 'btn tiny primary';
        yes.textContent = '同意';
        yes.onclick = () => friendRequestAction('accept', r.id, '已添加 ' + r.name);
        const no = document.createElement('button');
        no.className = 'btn tiny';
        no.textContent = '忽略';
        no.onclick = () => friendRequestAction('decline', r.id, '已忽略申请');
        li.append(yes, no);
      } else {
        const cancel = document.createElement('button');
        cancel.className = 'btn tiny';
        cancel.textContent = '撤回';
        cancel.onclick = () => friendRequestAction('cancel', r.id, '已撤回申请');
        li.append(cancel);
      }
      list.append(li);
    }
  };
  fill($('request-list'), received, 'in');
  fill($('sent-list'), sent, 'out');
}

async function friendRequestAction(action, id, okText) {
  const paths = {
    accept: '/api/account/friend/accept',
    decline: '/api/account/friend/decline',
    cancel: '/api/account/friend/cancel'
  };
  await accountAction(paths[action], {id}, okText);
}

function renderHistory(rows) {
  const summary = $('history-summary');
  const list = $('history-list');
  const wins = (rows || []).filter(r => r.result === 'win').length;
  summary.replaceChildren();
  for (const [label, value] of [
    ['总场次', (rows || []).length], ['胜场', wins],
    ['胜率', ((rows || []).length ? Math.round(wins * 100 / rows.length) : 0) + '%']]) {
    const span = document.createElement('span');
    span.innerHTML = label + ' <b>' + value + '</b>';
    summary.append(span);
  }
  list.replaceChildren();
  if (!rows || !rows.length) {
    const li = document.createElement('li');
    li.className = 'empty-hint';
    li.textContent = '还没有对战记录，去大厅打一场吧。';
    list.append(li);
    return;
  }
  for (const r of rows) {
    const li = document.createElement('li');
    li.className = r.result === 'win' ? 'win' : 'lose';
    const who = document.createElement('span');
    who.className = 'who';
    who.textContent = (r.result === 'win' ? '胜 · ' : '负 · ') + r.role + ' · ' + r.mode;
    const sub = document.createElement('small');
    sub.textContent = r.side + ' ' + (r.wins || []).join(' : ') + ' · ' +
      new Date(r.time * 1000).toLocaleString('zh-CN',
        {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'});
    who.append(sub);
    li.append(who);
    list.append(li);
  }
}

async function loadAccount() {
  if (!atoken()) { accountData = null; renderAccount(); renderInvites([]); return; }
  try {
    accountData = await api('/api/account?atoken=' + encodeURIComponent(atoken()));
    if (!accountData.authed) { localStorage.removeItem(ATOKEN_KEY); accountData = null; }
    renderAccount();
    renderInvites(accountData?.invites || []);
  } catch { /* 擂台未启动 */ }
}

async function accountAction(path, body, okText) {
  try {
    const res = await api(path, {atoken: atoken(), ...body});
    if (okText) $('acct-msg').textContent = okText;
    await loadAccount();
    return res;
  } catch (e) { $('acct-msg').textContent = e.message; return null; }
}

$('account-pill').onclick = () => toggleAccountPanel();
$('btn-toggle-account').onclick = () => toggleAccountPanel();
$('btn-lobby-account').onclick = () => toggleAccountPanel();
$('btn-room-account').onclick = () => toggleAccountPanel();
$('btn-acct-close').onclick = () => toggleAccountPanel(false);

$('btn-acct-register').onclick = async () => {
  $('acct-msg').textContent = '注册中…';
  try {
    const res = await api('/api/account/register',
      {name: $('acct-name').value, password: $('acct-pass').value});
    localStorage.setItem(ATOKEN_KEY, res.atoken);
    await loadAccount();
    $('acct-msg').textContent = '注册成功！UID：' + res.uid;
    $('nick').value = res.account.name;
  } catch (e) { $('acct-msg').textContent = e.message; }
};

$('btn-acct-login').onclick = async () => {
  $('acct-msg').textContent = '登录中…';
  try {
    const res = await api('/api/account/login',
      {name: $('acct-name').value, password: $('acct-pass').value});
    localStorage.setItem(ATOKEN_KEY, res.atoken);
    await loadAccount();
    $('acct-msg').textContent = '登录成功。';
    $('nick').value = res.account.name;
    $('enter-msg').textContent = '';
  } catch (e) { $('acct-msg').textContent = e.message; }
};

$('btn-acct-logout').onclick = async () => {
  try { await api('/api/account/logout', {atoken: atoken()}); } catch {}
  localStorage.removeItem(ATOKEN_KEY);
  accountData = null;
  renderAccount();
  renderInvites([]);
};

function renderFriendCandidate(candidate, message) {
  const box = $('friend-result');
  box.hidden = false;
  box.replaceChildren();
  if (message || !candidate) {
    const tip = document.createElement('p');
    tip.className = 'quiet';
    tip.textContent = message || '未找到这个账号。';
    box.append(tip);
    return;
  }
  const list = document.createElement('ul');
  list.className = 'contact-list';
  const li = document.createElement('li');
  const dot = document.createElement('span');
  dot.className = 'dot' + (candidate.online ? ' online' : '');
  const who = document.createElement('span');
  who.className = 'who';
  who.textContent = candidate.name;
  const sub = document.createElement('small');
  sub.textContent = candidate.uid;
  who.append(sub);
  const state = document.createElement('span');
  state.className = 'state' + (candidate.online ? ' online' : '');
  state.textContent = candidate.online ? '在线' : '离线';
  li.append(dot, who, state);
  list.append(li);
  box.append(list);
  const note = document.createElement('p');
  note.className = 'quiet';
  note.textContent = candidate.note || '';
  box.append(note);
  if (candidate.can_request) {
    const confirm = document.createElement('button');
    confirm.id = 'btn-confirm-friend';
    confirm.className = 'btn primary';
    confirm.textContent = candidate.status === 'incoming'
      ? '确认并成为好友' : '确认发送申请';
    confirm.onclick = () => confirmFriendRequest(candidate);
    box.append(confirm);
  }
}

async function confirmFriendRequest(candidate) {
  const res = await accountAction('/api/account/friend/request',
    {target: candidate.uid}, '');
  if (!res) return;
  resetFriendSearch();
  $('friend-query').value = '';
  $('acct-msg').textContent = res.request?.accepted
    ? '你们已成为好友。'
    : '已发送申请，等待 ' + (res.request?.name || candidate.name) + ' 同意。';
}

$('btn-search-friend').onclick = async () => {
  const target = $('friend-query').value.trim();
  if (!target) { $('acct-msg').textContent = '请输入好友昵称或 UID。'; return; }
  $('acct-msg').textContent = '';
  friendCandidate = null;
  renderFriendCandidate(null, '查询中…');
  try {
    const res = await api('/api/account/friend/search',
      {atoken: atoken(), target});
    friendCandidate = res.candidate;
    renderFriendCandidate(res.candidate, '');
  } catch (e) {
    friendCandidate = null;
    renderFriendCandidate(null, e.message);
  }
};

$('friend-query').addEventListener('keydown', e => {
  if (e.key === 'Enter') $('btn-search-friend').click();
});

document.querySelectorAll('.acct-tab').forEach(tab => {
  tab.onclick = () => {
    document.querySelectorAll('.acct-tab').forEach(x => x.classList.toggle('on', x === tab));
    for (const name of ['friends', 'requests', 'history']) {
      $('acct-' + name).hidden = (tab.dataset.tab !== name);
    }
  };
});

/* ---------- 好友邀请：全局可折叠侧边栏 ---------- */
function setInviteSidebar(open) {
  const on = !!open;
  $('invite-sidebar').classList.toggle('open', on);
  $('btn-toggle-invites').setAttribute('aria-expanded', String(on));
}

$('btn-toggle-invites').onclick = () =>
  setInviteSidebar(!$('invite-sidebar').classList.contains('open'));
$('btn-close-invites').onclick = () => setInviteSidebar(false);

function renderInvites(invites) {
  const all = urlInvite ? [...invites, urlInvite] : [...invites];
  const requests = accountData?.requests || [];
  const total = all.length + requests.length;
  const count = $('invite-count');
  count.textContent = String(total);
  count.hidden = !total;

  // 收到的邀请统一放在侧边栏，接受时按 kind 进入队伍或房间。
  const box = $('sidebar-invites');
  box.replaceChildren();
  for (const inv of all) {
    const kind = inv.kind || 'squad';
    const card = document.createElement('div');
    card.className = 'invite-card';
    const who = document.createElement('span');
    who.className = 'who';
    who.innerHTML = '<b>' + inv.from_name + '</b> 邀请你加入' +
      (kind === 'room' ? '房间 ' : '队伍 ') + '<code>' + inv.code + '</code>';
    card.append(who);
    const accept = document.createElement('button');
    accept.className = 'btn tiny primary';
    accept.textContent = '接受';
    accept.onclick = () => acceptInvite(inv, kind);
    const no = document.createElement('button');
    no.className = 'btn tiny';
    no.textContent = '忽略';
    no.onclick = () => dismissInvite(inv.id);
    card.append(accept, no);
    box.append(card);
  }

  // 好友申请也进侧边栏，任何界面都能直接处理。
  const reqBox = $('sidebar-requests');
  reqBox.replaceChildren();
  if (!requests.length) {
    const li = document.createElement('li');
    li.className = 'empty-hint';
    li.textContent = '暂无好友申请';
    reqBox.append(li);
  } else {
    for (const r of requests) {
      const card = document.createElement('div');
      card.className = 'invite-card';
      const who = document.createElement('span');
      who.className = 'who';
      who.textContent = r.name + ' 想加你好友';
      card.append(who);
      const yes = document.createElement('button');
      yes.className = 'btn tiny primary';
      yes.textContent = '同意';
      yes.onclick = () => friendRequestAction('accept', r.id, '已添加 ' + r.name);
      const no = document.createElement('button');
      no.className = 'btn tiny';
      no.textContent = '忽略';
      no.onclick = () => friendRequestAction('decline', r.id, '已忽略申请');
      card.append(yes, no);
      reqBox.append(card);
    }
  }

  // 在线好友统一渲染到侧边栏。
  const friends = (accountData?.friends || []).filter(f => f.online);
  const list = $('sidebar-friends');
  list.replaceChildren();
  if (!friends.length) {
    const li = document.createElement('li');
    li.className = 'empty-hint';
    li.textContent = '暂无在线好友，好友上线后可直接邀请。';
    list.append(li);
    return;
  }
  for (const f of friends) {
    const li = document.createElement('li');
    const dot = document.createElement('span');
    dot.className = 'dot online';
    const who = document.createElement('span');
    who.className = 'who';
    who.textContent = f.name;
    li.append(dot, who);
    const inv = document.createElement('button');
    inv.className = 'btn tiny';
    inv.textContent = '邀请';
    inv.onclick = () => accountAction('/api/account/invite',
      {target: f.uid, message: '来一起打一场！'}, '已邀请 ' + f.name);
    li.append(inv);
    list.append(li);
  }
}

async function dismissInvite(id) {
  if (id && atoken()) {
    try { await api('/api/account/invite/dismiss', {atoken: atoken(), id}); } catch {}
  }
  await loadAccount();
}

async function acceptInvite(inv, kind) {
  if (inv.id) {
    try { await api('/api/account/invite/dismiss', {atoken: atoken(), id: inv.id}); } catch {}
  }
  const code = inv.code;
  if (!token) {
    // 未在大厅：用当前账号进入大厅后加入。
    const name = lobbyName();
    if (!name) { $('enter-msg').textContent = '请先登录账号。'; return; }
    const r = await api('/api/duel_join', {name, atoken: atoken()});
    saveToken(r.token);
    connected();
  }
  const action = kind === 'room' ? 'join_room' : 'join_squad';
  const s = await act(action, {code});
  if (s) {
    $('enter-msg').textContent = '已加入' + (kind === 'room' ? '房间 ' : '队伍 ') + code;
    setInviteSidebar(false);
  }
  await loadAccount();
}

/* ---------- 大厅内嵌观战 ---------- */
function currentHomeView() {
  for (const id of ['enter-view', 'lobby-view', 'room-view', 'picking-view']) {
    if (!$(id).hidden) return id;
  }
  return 'enter-view';
}

async function ensureSpectatorRenderer() {
  if (spectatorReady) return;
  const {startRenderer} = await import('/render.js');
  const canvas = $('spectate-world');
  const ctx = canvas.getContext('2d', {alpha: false});
  const ground = new Image(); ground.src = '/assets/arena.jpg';
  const sprites = Array.from({length: 7}, (_, i) => {
    const image = new Image(); image.src = '/assets/fighter-' + i + '.png'; return image;
  });
  const color = index => info?.roles?.[index]?.[2] || '#8cccf7';
  startRenderer({
    canvas, ctx, size: {w: 1600, h: 806}, poses: spectatorPoses,
    ground, sprites, color, teacher: true, showNames: () => true, onError: () => {},
    frame: () => ({player: null, players: spectatorPlayers, state: spectatorState,
                   reached: spectatorReached, predicted: null})
  });
  spectatorReady = true;
}

function unpackSpectator(payload) {
  if (!payload) return [];
  return (payload.players || []).map(row => {
    const [id, name, role, x, y, hp, score, facing, shield, team, bonus, maxHp, combo, energy,
           stunned, skillActive, boosted, faceX, faceY, skillLeft, barrier, barrierLeft, slowLeft] = row;
    return {id, name, role, x, y, hp, score, facing, shield, team, bonus, maxHp, combo, energy,
            stunned, skillActive, boosted, faceX, faceY, skillLeft, barrier, barrierLeft, slowLeft};
  });
}

function renderSpectatorTabs() {
  const tabs = $('spectate-tabs');
  tabs.replaceChildren();
  if (!spectatorMatches.length) {
    const empty = document.createElement('span');
    empty.className = 'quiet';
    empty.textContent = '当前没有进行中的决斗对局。';
    tabs.append(empty);
    return;
  }
  for (const match of spectatorMatches) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn tiny' + (match.id === spectatorSelected ? ' primary' : '');
    button.textContent = (match.custom ? '房间 ' + match.custom : '匹配 ' + match.id) +
      ' · 第 ' + Math.min(match.round || 1, match.rounds || 7) + ' 回合';
    button.onclick = () => {
      spectatorSelected = match.id;
      renderSpectatorTabs();
      refreshSpectatorState();
    };
    tabs.append(button);
  }
}

async function refreshSpectatorMatches() {
  if (!spectatorActive) return;
  try {
    const data = await api('/api/matches');
    spectatorMatches = data.matches || [];
    if (!spectatorMatches.some(m => m.id === spectatorSelected)) {
      spectatorSelected = spectatorMatches[0]?.id || '';
    }
    renderSpectatorTabs();
    $('spectate-count').textContent = spectatorMatches.length + ' 场进行中';
  } catch {}
}

async function refreshSpectatorState() {
  if (!spectatorActive || !spectatorSelected) {
    spectatorState = null;
    spectatorPlayers = [];
    return;
  }
  try {
    const payload = await api('/api/state?match=' + encodeURIComponent(spectatorSelected));
    spectatorState = payload;
    spectatorPlayers = unpackSpectator(payload);
    spectatorReached = performance.now();
    const keys = new Set(spectatorPlayers.map(p => p.id));
    for (const p of spectatorPlayers) {
      const pos = spectatorPoses.get(p.id);
      if (!pos || Math.hypot(p.x - pos.x, p.y - pos.y) > 180) {
        spectatorPoses.set(p.id, {x: p.x, y: p.y, xv: 0});
      }
    }
    for (const id of [...spectatorPoses.keys()]) {
      if (!keys.has(id)) spectatorPoses.delete(id);
    }
    const current = spectatorMatches.find(m => m.id === spectatorSelected);
    $('spectate-stage').textContent = current?.custom ?
      ('自定义房间 ' + current.custom) : '快速匹配对局';
    $('spectate-round').textContent = current ? (current.round + ' / ' + current.rounds) : '—';
    $('spectate-score').textContent = '红 ' + (current?.wins?.['1'] ?? 0) +
      ' : ' + (current?.wins?.['2'] ?? 0) + ' 蓝';
  } catch {}
}

function openSpectator() {
  spectatorReturn = currentHomeView();
  spectatorActive = true;
  show('spectate-view');
  ensureSpectatorRenderer().catch(() => {});
  refreshSpectatorMatches();
  refreshSpectatorState();
}

function closeSpectator() {
  spectatorActive = false;
  show(spectatorReturn);
  if (token) refresh();
}

for (const id of ['btn-open-spectator', 'btn-lobby-spectator', 'btn-room-spectator']) {
  $(id).onclick = openSpectator;
}
$('btn-spectate-back').onclick = closeSpectator;

/* ---------- 30 人大乱斗：大厅入口，开局与结束都由教师台控制 ---------- */
const BRAWL_MODES = {join:'等待老师开局', move:'热身移动中', combat:'命中练习中',
                     match:'大乱斗进行中', training:'训练场', duel:'3v3 决斗'};

function fillBrawlPickers() {
  const team = $('brawl-team');
  if (!team.children.length && info?.teams) {
    for (const [id, label] of Object.entries(info.teams)) {
      const option = document.createElement('option');
      option.value = id; option.textContent = label; team.append(option);
    }
  }
  const role = $('brawl-role');
  if (!role.children.length && info?.roles) {
    info.roles.forEach((row, i) => {
      const option = document.createElement('option');
      option.value = i; option.textContent = row[0] + ' · ' + row[1];
      role.append(option);
    });
  }
  if (!$('brawl-name').value && lobbyName()) $('brawl-name').value = lobbyName().slice(0, 9);
}

async function refreshBrawl() {
  fillBrawlPickers();
  try {
    const s = await api('/api/state');
    const people = s.players.length;
    const live = s.mode === 'match' && !s.finished;
    $('brawl-count').textContent = '场上 ' + people + ' / 30 人';
    $('brawl-badge').textContent = live ? '进行中' : (s.mode === 'match' ? '本轮已结束' : '未开始');
    $('brawl-badge').className = 'badge' + (live ? ' soft' : '');
    let phase = BRAWL_MODES[s.mode] || '等待老师开局';
    if (live && typeof s.seconds === 'number') phase += ' · 剩余 ' + s.seconds + ' 秒';
    const top = (s.teams || [])[0];
    if (top && people) phase += ' · ' + top[1] + ' ' + top[2] + ' 分领先';
    $('brawl-phase').textContent = phase;
  } catch {
    $('brawl-phase').textContent = '未连上擂台服务';
  }
}

$('btn-brawl-enter').onclick = () => {
  const name = ($('brawl-name').value || lobbyName()).trim().slice(0, 9);
  if (!name) { $('brawl-msg').textContent = '请先填一个场上昵称。'; return; }
  const query = new URLSearchParams({
    brawl: '1', name,
    team: $('brawl-team').value || '1',
    role: $('brawl-role').value || '0',
  });
  location.href = '/play?' + query.toString();
};

(async () => {
  try { info = await api('/api/info'); } catch {}
  const saved = sessionStorage.getItem('duel-token');
  if (saved) {
    token = saved;
    try {
      const s = await api('/api/duel?token=' + encodeURIComponent(token));
      if (s.valid) {
        $('room-code').value = s.room?.code || '';
      } else {
        sessionStorage.removeItem('duel-token');
        token = null;
      }
    } catch { sessionStorage.removeItem('duel-token'); token = null; }
  }
  // 从登录器「决斗大厅」入口进入时只带入账号登录态；名称由账号中心决定。
  const params = new URLSearchParams(location.search);
  const urlToken = params.get('atoken');
  if (urlToken) localStorage.setItem(ATOKEN_KEY, urlToken);
  const inviteCode = params.get('invite');
  if (inviteCode) {
    urlInvite = {code: inviteCode, kind: params.get('kind') || 'squad',
                 from_name: params.get('from') || '好友', id: ''};
    setInviteSidebar(true);
  } else if (params.get('invites') === 'open') {
    setInviteSidebar(true);
  }
  show('enter-view');
  renderAccount();  // 立即按登录态锁定入口，避免加载间隙可点。
  renderInvites([]);
  loadAccount();
  refresh();
  refreshBrawl();
  if (params.get('spectate') === 'open') openSpectator();
  setInterval(refresh, 2000);
  setInterval(loadAccount, 5000);
  setInterval(refreshBrawl, 3000);
  setInterval(refreshSpectatorMatches, 1500);
  setInterval(refreshSpectatorState, 180);
})();
