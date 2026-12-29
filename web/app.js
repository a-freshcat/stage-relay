import { appClass } from './js/colors.js';
import { renderMemberStrip, syncLatestActivityDom } from './js/members.js';
import { renderProgress, renderBoard, classifyTask, detectStall } from './js/board.js';
import { renderTimeline } from './js/timeline.js';
import { renderTaskRefChips } from './js/linking.js';
import { STANCE_META, renderStanceBadge, renderReplyQuote, renderAgendaCard, renderOrderBar, renderConvergeDraftBanner, renderComposerExtras } from './js/discussion.js';
import { renderPrivateDeskPage, privateAttentionCount } from './js/private_desk.js';
import { createAlertController, renderAlertBell, renderAlertPopover } from './js/alerts.js';

const $ = (s, root = document) => root.querySelector(s);
const esc = (value = '') => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  tasks:'M8 4H5a2 2 0 0 0-2 2v14h18V6a2 2 0 0 0-2-2h-3 M8 2v5h8V2 M8 13l3 3 5-5',
  users:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M16 4a4 4 0 0 1 0 8 M22 21v-2a4 4 0 0 0-3-3.87 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  chat:'M21 11a8 8 0 0 1-8 8H8l-5 3V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z M7 9h.01 M12 9h.01 M17 9h.01',
  file:'M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V9z M14 2v7h7 M7 13h10 M7 17h7',
  folder:'M22 20H2V5h8l2 3h10z',
  plus:'M12 5v14 M5 12h14',
  minus:'M5 12h14',
  dock:'M3 4h18v16H3z M15 4v16',
  undock:'M3 4h18v16H3z M8 8h10v9H8z',
  close:'M6 6l12 12 M18 6 6 18',
  edit:'m16 3 5 5 M3 21l5-1L21 7 17 3 4 16z',
  pause:'M8 4v16 M16 4v16',
  play:'m7 4 14 8-14 8z',
  check:'m5 12 4 4L19 6',
  clock:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M12 6v6l4 2',
  circle:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  arrow:'M7 17 17 7 M7 7h10v10',
  external:'M14 3h7v7 M21 3 10 14 M10 3H3v18h18v-7',
  chevron:'m6 9 6 6 6-6',
  info:'M12 11v6 M12 7h.01 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  archive:'M3 4h18v4H3z M5 8v12h14V8 M10 12h4',
  layers:'m12 3 10 6-10 6L2 9z M2 14l10 6 10-6 M2 19l10 6 10-6',
  screen:'M2 3h20v14H2z M12 17v4 M8 21h8',
  send:'m22 2-7 20-4-9-9-4z M22 2 11 13',
  attach:'m8 12 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l9-9',
  image:'M3 3h18v18H3z M3 17l6-6 4 4 3-3 5 5 M8 7h.01',
  link:'m10 13 4-4 M8 16l-2 2a4 4 0 0 1-6-6l5-5a4 4 0 0 1 6 0 M16 8l2-2a4 4 0 0 1 6 6l-5 5a4 4 0 0 1-6 0',
  download:'M12 3v12 m-5-5 5 5 5-5 M4 17v4h16v-4',
  copy:'M8 8h13v13H8z M16 8V3H3v13h5',
  bell:'M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9 M13.73 21a2 2 0 0 1-3.46 0',
  bellOff:'M13.73 21a2 2 0 0 1-3.46 0 M18.63 13A17.89 17.89 0 0 1 18 8 A6 6 0 0 0 9.33 2.67 M6.26 6.26A5.86 5.86 0 0 0 6 8c0 7-3 9-3 9h14 M1 1l22 22',
};
const icon = name => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name] || paths.circle}"/></svg>`;
const roles = {planner:'方案设计 · 进度监督', executor:'方案执行 · 代码输出', reporter:'成果汇总'};
const apps = {codex:{name:'Codex',icon:'/assets/codex.ico'},dsh:{name:'DeepSeek Harness',icon:'/assets/dsh.svg'},antigravity:{name:'Antigravity',icon:'/assets/antigravity.svg'}};
const statuses = {todo:['待派发',''],queued:['等待应用领取','blue'],running:['进行中','green'],blocked:['受议题影响','amber'],review:['待核验','blue'],done:['已验收','green'],cancelled:['已撤销','']};
let state;
const query = new URLSearchParams(location.search);
const globalPages = ['members', 'private'];
const initialPage = query.get('page') || (!query.has('project') && !query.has('chat') && !query.has('issue')
  ? localStorage.getItem('relay.globalPage') : null);
const ui = {
  page:['overview','issues','deliveries','settings',...globalPages].includes(initialPage) ? initialPage : 'overview', project:query.get('project') || localStorage.getItem('relay.project'),
  issue:query.get('issue') || localStorage.getItem('relay.issue') || null,
  chatMode:query.get('mode') || localStorage.getItem('relay.chatMode') || 'issue',
  chat:query.get('chat') === 'popout' || localStorage.getItem('relay.chat') === '1', standalone:query.get('chat') === 'popout',
  chatDock:localStorage.getItem('relay.chatDock') === 'floating' ? 'floating' : 'docked',
  boardView:localStorage.getItem('relay.boardView') === 'list' ? 'list' : 'kanban',
  boardMember:'all', timelineActor:'all', openMembers:new Set(),
  lastSeq:0, runtimeHash:'', activityHash:'', lastSyncedAt:0, eventLoopActive:false,
  replyTo:{}, stance:{}, resolveArchive:{},
  privateFilter:'all', privateExpanded:{}, privateSettingsOpen:{},
  choices:{}, drafts:{}, files:{}, cleanupPlan:null, offline:false, polling:false, submitting:false, composing:false, pendingRender:false, execOpen:false,
};
const alerts = createAlertController({
  storage: localStorage,
  fetchFn: (...args) => fetch(...args),
  documentRef: document,
});
const isGlobalPage = () => !ui.standalone && globalPages.includes(ui.page);
const current = () => state?.projects.find(p => p.id === ui.project) || state?.projects.find(p => !p.demo) || state?.projects[0];
const member = id => state.agents.find(a => a.id === id);
const name = id => id === 'user' ? '我' : (member(id)?.name || id);
const currentIssue = () => current()?.issues.find(i => i.id === ui.issue);
const toDate = value => {
  if (value === null || value === undefined || value === '') return null;
  const parsed = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
};
const date = value => {const parsed = toDate(value);return parsed ? new Intl.DateTimeFormat('zh-CN', {hour:'2-digit',minute:'2-digit',hour12:false}).format(parsed) : '时间未知';};
const bytes = n => n >= 1073741824 ? `${(n/1073741824).toFixed(1)} GB` : n >= 1048576 ? `${(n/1048576).toFixed(1)} MB` : n >= 1024 ? `${(n/1024).toFixed(1)} KB` : `${n} B`;
const datetime = value => {const parsed = toDate(value);return parsed ? new Intl.DateTimeFormat('zh-CN', {month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}).format(parsed) : '时间未知';};
const appIcon = (id, small = false) => id === 'user' ? '<span class="avatar-user">我</span>' : `<span class="app-icon${small ? ' small' : ''}"><img src="${apps[member(id)?.app]?.icon || apps.codex.icon}" alt="${esc(apps[member(id)?.app]?.name || '')} 图标"></span>`;
// Who the server actually sent this to. Messages recorded before audiences were
// stored say so instead of being reinterpreted with today's member list.
const audienceTag = m => {
  const a = m.audience;
  if (!a || !a.kind) return '<span class="audience">目标：未记录</span>';
  const who = (a.ids || []).map(id => name(id)).join('、');
  const label = a.kind === 'member' ? `发给 ${who}`
    : a.kind === 'user' ? '发给用户'
    : a.kind === 'user_and_member' ? `发给用户与 ${who}`
    : a.kind === 'group' ? '全组'
    : '无收件人';
  return `<span class="audience ${a.kind}" title="服务端实际派发受众">${esc(label)}</span>`;
};
const btn = (action, label, ico = '', css = '', attrs = '') => `<button type="button" class="btn ${css}" data-action="${action}" ${attrs}>${ico ? icon(ico) : ''}${label}</button>`;
const badge = (label, tone = '', ico = '') => `<span class="badge ${tone}">${ico ? icon(ico) : ''}${esc(label)}</span>`;
const chip = id => `<span class="member-chip ${appClass(id, state?.agents)}">${appIcon(id, true)}${id === 'user' ? '' : esc(name(id))}</span>`;
const agentOptions = selected => state.agents.map(a => `<option value="${a.id}" ${a.id === selected ? 'selected' : ''}>${esc(a.name)}</option>`).join('');

async function request(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || '请求失败，请稍后重试。');
  return body;
}
async function mutate(action, args = {}) {
  const body = await request('/api/action', {method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({action,args:{project_id:isGlobalPage() ? undefined : current()?.id,...args}})});
  const runtime = state?.runtime;
  const codexNative = state?.codexNative;
  const appVersion = state?.app_version;
  const privateDesks = state?.private_desks;
  state = body.state;
  state.private_desks = privateDesks;
  state.app_version = appVersion;
  state.runtime = runtime;
  state.codexNative = codexNative;
  if (typeof state.revision === 'number') ui.lastSeq = Math.max(ui.lastSeq, state.revision);
  ui.lastSyncedAt = Date.now();
  render();
  return body.result;
}
function toast(message, error = false) {
  const el = document.createElement('div');
  el.className = `toast${error ? ' error' : ''}`;
  el.textContent = message;
  $('#toasts').append(el);
  setTimeout(() => el.remove(), error ? 6500 : 4200);
}

function presence(agent) {
  const host=state?.runtime?.hosts?.find(h=>h.agent===agent.id && h.online);
  if(host) return `<span class="presence"><i class="dot"></i>原生连接在线</span>`;
  const native=state?.codexNative?.find(h=>h.agent===agent.id);
  if(native?.connectionStatus==='connecting') return `<span class="presence"><i class="dot off"></i>正在后台连接</span>`;
  if(native?.connectionStatus==='failed') return `<span class="presence"><i class="dot off"></i>接入需要处理</span>`;
  if (!agent.last_seen) return `<span class="presence"><i class="dot off"></i>${agent.setup?.configured ? '等待应用确认' : '尚未接入'}</span>`;
  const recent = Date.now() - Date.parse(agent.last_seen) < 65000;
  return `<span class="presence" title="最近调用 ${esc(datetime(agent.last_seen))}"><i class="dot${recent ? '' : ' off'}"></i>${recent ? '最近有响应' : `上次响应 ${esc(date(agent.last_seen))}`}</span>`;
}
function roleStatus(p, role) {
  if (p.paused) return badge('已暂停派发','','pause');
  if (role === 'planner' && p.tasks.some(t=>t.status==='review')) {const agent=p.assignments.planner;const bound=state.runtime?.bindings?.find(b=>b.project===p.id && b.agent===agent);const host=state.runtime?.hosts?.find(h=>h.agent===agent && h.online);const native=state.codexNative?.find(h=>h.agent===agent);if(!bound || !host?.sessions?.some(s=>s.id===bound.session) || native?.unavailable?.[bound.session]) return badge('审核等待连接','amber','clock');}
  if (role === 'planner') return p.issues.some(i => i.status === 'open') ? badge('待评估议题','green','chat') : p.tasks.some(t => t.status === 'review') ? badge('待核验成果','blue','file') : badge('等待进展','','clock');
  if (role === 'reporter') return p.summary ? badge('已提交汇总','green','check') : p.summary_requested ? badge('汇总等待领取','blue','clock') : badge('等待交付材料','','circle');
  const owned = p.tasks.filter(t => t.owner === p.assignments.executor);
  if (owned.some(t => t.status === 'blocked')) return badge('等待方案决定','amber','clock');
  if (owned.some(t => t.status === 'running')) return badge('正在执行','green','circle');
  if (owned.some(t => t.status === 'queued')) return badge('等待应用领取','blue','clock');
  if (owned.length && owned.every(t => t.status === 'done')) return badge('已完成执行','green','check');
  return badge('等待任务派发','','circle');
}
function nativeInfo(p,a) {
  const binding=state.runtime?.bindings?.find(b=>b.project===p.id && b.agent===a.id);
  const host=state.runtime?.hosts?.find(h=>h.agent===a.id);
  const session=(host?.sessions || []).find(s=>s.id===binding?.session);
  const waitingForDshReload = a.app==='dsh' && binding && host?.online &&
    host.project_model_selection !== true && p.models?.[a.id] && !p.closed;
  const reloadNotice = waitingForDshReload
    ? '<p class="native-error">当前 DSH 插件不支持项目指定模型。请退出并重新打开 DSH，待新插件上线后面板会处理已排队的消息。</p>'
    : '';
  const resumeNotice = a.app==='dsh' && binding && host?.online && !session && !p.closed && !p.paused
    ? (host.resume_errors?.[binding.session] || (host.bound_session_resume
      ? 'DSH 在线，原对话未加载。有待派发消息时会尝试恢复此对话。'
      : 'DSH 在线，原对话未加载。请在 DSH 中打开已绑定的对话。'))
    : '';
  const lastEnd=state.runtime?.activity?.find(e=>e.agent===a.id && e.session===binding?.session && e.type==='turn/end');
  const fault=lastEnd?.data?.reason?.kind==='error' && session?.status!=='running' ? lastEnd.data.reason.error : null;
  const otherRunning=(host?.sessions || []).filter(s=>s.id!==binding?.session && s.status==='running' && s.workspace && p.workspace && s.workspace.toLowerCase()===p.workspace.toLowerCase()) || [];
  const codex=state.codexNative?.find(h=>h.agent===a.id);
  const connecting=codex?.connectionStatus==='connecting';
  const connectionError=codex?.connectionError || codex?.unavailable?.[binding?.session] || codex?.error;
  const problem=connectionError ? (/active writer/i.test(connectionError) ? '这个 Codex thread 已被另一个写入者持有：通常是桌面端正在运行同一会话。面板不会去删锁或关共享应用；断开本面板的 Codex 连接即可停止争用，之后可改用独立会话重连。' : 'Codex 暂未连接成功，审核材料已保留，可以重试或绑定其他会话。') : '';
  // The holder's identity is not part of the app-server protocol, so it is
  // reported as unknown rather than inferred. What *is* known is stated: the
  // exact thread, that this panel is the one contending, and where the error
  // came from.
  const writerDetail=connectionError && /active writer/i.test(connectionError)
    ? `<p>线程：<code>${esc(binding?.session || '未绑定')}</code></p><p>冲突来源：本面板的后台 Codex 与该 thread 的现有写入者（通常是桌面端会话）互相争用。</p><p>持有者：<strong>未知</strong> —— Codex app-server 协议不返回持有者标识，无法从面板侧确认是哪一方；本面板已将自己这一侧列为可释放对象。</p><p>可执行：先「断开本面板 Codex 连接」停止争用，再「使用独立审核会话」新建不与他人共用的会话。</p>`
    : '';
  const modelLabel=a.app==='codex' ? '原生配置模型：' : '原生模型：';
  const boundLine=binding ? `<div class="bound-session"><span class="small muted">绑定会话</span><strong>${esc(session ? sessionTitle(session) : '已绑定的原生会话')}</strong>${badge(`轮次 ${binding.generation || 1}`)}${session ? badge(session.status === 'running' ? '执行中' : '空闲', session.status === 'running' ? 'green' : '') : badge('会话未在线', 'amber')}<details><summary>会话 ID</summary><code>${esc(binding.session)}</code></details></div>` : '<div class="bound-session small muted">尚未绑定执行会话</div>';
  return `${boundLine}${reloadNotice}${resumeNotice?`<p class="small muted">${esc(resumeNotice)}</p>`:''}<span class="small muted">${a.app==='antigravity' ? (session ? (!host?.online ? '原生应用离线 · ' : '')+'已绑定既有会话 · 自动派发已启用 · 不支持新建会话' : '原生应用已连接 · 请绑定应用内已有会话（不支持新建）') : session ? (!host.online ? '原应用离线 · ' : '')+modelLabel+esc(session.model || '尚未确认')+(session.nextModel ? ' · 下次执行：'+esc(session.nextModel) : '') : host?.online ? '原生连接已就绪，请创建或绑定工作会话' : '原生会话未连接'}</span>${a.app==='codex' ? `<span class="small muted">独立 Codex 原生后台会话</span>${!codex?.connected || connectionError ? btn('native-connect',connecting ? '正在连接…' : '连接 / 重试 Codex','','ghost',`data-agent="${a.id}" ${connecting ? 'disabled' : ''}`) : ''}${connectionError?.includes('重新授权') ? btn('connect','更新接入配置','','ghost',`data-agent="${a.id}"`) : ''}${connecting ? '<span class="small muted">后台正在连接，其他操作可继续。</span>' : ''}${problem ? `<span class="native-error">${esc(problem)}</span><details><summary>技术详情</summary>${writerDetail}<pre>${esc(connectionError)}</pre></details>` : ''}${connectionError && /active writer/i.test(connectionError) ? btn('native-release','断开本面板 Codex 连接','','ghost',`data-agent="${a.id}"`) : ''}${(codex?.approvals || []).map(r=>btn('native-approval','原生会话需要你确认','','',`data-agent="${a.id}" data-request="${esc(r.key)}"`)).join('')}` : ''}${codex?.unavailable?.[binding?.session] ? btn('independent-native','使用独立审核会话','','ghost',`data-agent="${a.id}"`) : ''}${fault ? `<details class="small muted"><summary>上次执行记录 · ${esc(datetime(lastEnd.created || lastEnd.at || ''))}</summary><p>${/usage limit/i.test(fault.message || '') ? '上次执行遇到用量限制；这不是连接故障，当前额度需由原应用确认。' : '此前一次执行未完成，记录供排查参考。'}</p><pre>${esc(fault.message || '请在原应用查看记录')}</pre></details>` : ''}${a.app==='dsh' && binding && otherRunning.length ? `<span class="small muted">另有 ${otherRunning.length} 个同工作区会话正在运行但未绑定本职责；面板只向已绑定会话 ${esc(binding.session)} 派发。</span>` : ''}${!p.demo && !p.closed ? `<div class="row wrap">${btn('native-model',p.models?.[a.id] ? '更改项目模型' : '选择模型','', 'model-button',`data-agent="${a.id}"`)}${binding?btn('native-activity','原生活动','','ghost',`data-agent="${a.id}"`):''}</div>` : ''}${p.models?.[a.id]?`<span class="small">项目指定模型：${esc(p.models[a.id].model)}</span>`:''}`;
}
async function releaseNativeCodex(agentId) {
  openModal('断开本面板的 Codex 连接',`<p class="modal-lead">只释放面板自己持有的后台 Codex 连接，用来停止与桌面端争用同一个 thread。不会删除会话、不会改接入配置、不会关闭桌面端 Codex，也不动任何锁文件。断开后可随时重连。</p>${formActions('断开本面板连接')}`,async()=>{
    const result=await request('/api/native/codex/release',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({agent_id:agentId})});
    closeModal();state=await request('/api/state');render();toast(result.notice || '已断开本面板连接');
  });
}
function independentNative(agentId) {
  openModal('使用独立审核会话',`<p class="modal-lead">为本项目新建独立的原生工作会话，避开旧会话的占用。原聊天和成果保留，旧会话不被关闭或归档。新会话在你恢复派发后读取任务组材料继续工作，不重放旧任务。</p>${formActions('创建并绑定独立会话')}`,async()=>{
    await request('/api/runtime/create',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:current().id,agent_id:agentId,replace:true})});
    closeModal();toast('正在准备独立会话，任务暂停状态保持不变。');
  });
}
function showConnections() {
  if (ui.page === 'members') return;
  ui.page = 'members';
  render();
  if ($('.canvas')) $('.canvas').scrollTop = 0;
}

async function connectNativeCodex(agentId) {
  if(!member(agentId)?.setup?.configured) return connect(agentId);
  showConnections();
  openModal('连接本机 Codex 原生 Agent',`<p class="modal-lead">使用已安装的 Codex 自带原生 harness，在后台建立独立工作会话，沿用本机配置、登录和可用插件。它与当前桌面对话分别保存。原生权限请求会在面板中交给你确认。</p>${formActions('连接原生 Codex')}`,async()=>{
    await request('/api/native/codex/connect',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({agent_id:agentId})});closeModal();state=await request('/api/state');render();toast('已在后台尝试连接，面板仍可继续使用。');
  });
}
function nativeApproval(agentId,key) {
  const native=state.codexNative?.find(h=>h.agent===agentId)?.approvals.find(r=>r.key===key);
  if(!native) return toast('原生请求已失效，请刷新后查看。',true);
  const p=native.params;
  if(p.mode==='openai/userVerification') return openModal('需要原应用设备验证',`<p>${esc(p.description || p.message || '此请求需要设备验证，面板无法代替。')}</p>${btn('native-decline','拒绝此次请求','','',`data-agent="${agentId}" data-request="${esc(key)}"`)}`);
  const questions=p.questions || [];
  const properties=Object.entries(p.requestedSchema?.properties || {});
  let fields=questions.map((q,i)=>field(q.question || q.header,`${q.options?.length ? `<select class="input" name="answer_${i}">${q.options.map(o=>`<option value="${esc(o.label)}">${esc(o.label)}${o.description ? ' · '+esc(o.description) : ''}</option>`).join('')}</select>` : input('answer_'+i,'请输入回答','','required')}`)).join('');
  fields+=properties.map(([name,s],i)=>field(s.title || name,s.enum ? `<select class="input" name="content_${i}">${s.enum.map((v,n)=>`<option value="${n}">${esc(s.enumNames?.[n] || v)}</option>`).join('')}</select>` : s.type==='boolean' ? `<select class="input" name="content_${i}"><option value="false">否</option><option value="true">是</option></select>` : input('content_'+i,s.description || '', '',p.requestedSchema.required?.includes(name) ? 'required' : ''))).join('');
  const details=p.command || (p.permissions ? JSON.stringify(p.permissions,null,2) : '');
  const url=p.mode==='url' && /^https?:\/\//.test(p.url || '') ? `<a href="${esc(p.url)}" target="_blank" rel="noreferrer">打开原生请求的授权页面</a>` : '';
  openModal('Codex 原生会话请求',`<p class="modal-lead">${esc(p.reason || p.message || p.description || '请确认本次原生操作。')}</p>${details ? `<pre class="deliverable-evidence">${esc(details)}</pre>` : ''}${url}${fields}<p class="small muted">来自 ${esc(name(agentId))} 的原生会话；面板不会自动批准。</p>${formActions(questions.length ? '提交回答' : '允许本次请求',btn('native-decline','拒绝','','ghost',`data-agent="${agentId}" data-request="${esc(key)}"`))}`,async form=>{
    const values=new FormData(form);
    const answers=Object.fromEntries(questions.map((q,i)=>[q.id,values.get('answer_'+i)]));
    const content=Object.fromEntries(properties.map(([key,s],i)=>{const v=values.get('content_'+i);return [key,s.enum ? s.enum[Number(v)] : s.type==='boolean' ? v==='true' : ['number','integer'].includes(s.type) ? Number(v) : v];}));
    await nativeRespond(agentId,key,{decision:'accept',answers,content});
  },true);
}
async function nativeRespond(agentId,key,answer) {
  await request('/api/native/codex/respond',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({agent_id:agentId,request_key:key,answer})});closeModal();state=await request('/api/state');render();toast('已将你的决定交回原生会话。');
}
async function nativeCommand(agentId,operation,selection,projectId=current().id) {
  const job=await request('/api/runtime/model',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:projectId,agent_id:agentId,operation,selection})});
  for(let i=0;i<35;i++) {
    await new Promise(resolve=>setTimeout(resolve,800));
    const next=await request('/api/state');state=next;
    const delivered=next.runtime.jobs.find(j=>j.id===job.id);
    if(delivered?.status==='failed') throw new Error(delivered.detail.receipt || '原应用拒绝了操作');
    if(delivered?.status==='delivered') return delivered.detail.result;
    if(delivered?.status==='uncertain') break;
  }
  throw new Error('等待原应用回执超时，请在原生活动中查看结果。不会自动重复发送。');
}
async function chooseNativeModel(agentId) {
  const project = current();
  openModelForm(name(agentId) + ' · 项目模型', '<p class="modal-lead">设置此成员接到本项目下一次派发时使用的模型。</p>', '保存模型', () => [agentId], project.models, async (_, models) => {
    await mutate('project_model_set',{project_id:project.id,agent_id:agentId,selection:models[agentId] || null});
    closeModal(); toast('项目模型已保存。');
  });
}
function generatedImages(projectId, agentId) {
  const images = (state.runtime?.images || []).filter(e=>e.project===projectId && (!agentId || e.agent===agentId));
  if (!images.length) return '';
  return `<section class="native-image-gallery"><h3>生成的图片</h3>${images.map(e=>{
    const url = '/api/native/codex/image?' + new URLSearchParams({project:projectId,agent:e.agent,session:e.session,seq:e.seq,index:e.index});
    const filename = e.name;
    return `<figure><a href="${esc(url)}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(url)}" alt="${esc(filename)}"></a><figcaption>${esc(filename)} · <a href="${esc(url)}" target="_blank" rel="noopener">打开原图</a></figcaption></figure>`;
  }).join('')}</section>`;
}
function nativeActivity(agentId) {
  const binding=state.runtime?.bindings?.find(b=>b.project===current().id && b.agent===agentId);
  const events=state.runtime?.activity?.filter(e=>e.agent===agentId && e.session===binding?.session) || [];
  const jobs=state.runtime?.jobs?.filter(j=>j.project===current().id && j.agent===agentId) || [];
  openModal('原生 Agent 执行记录',`<p class="modal-lead">本项目的执行会话：<code>${esc(binding?.session || '未绑定')}</code>${binding?.generation ? `（绑定轮次 ${binding.generation}）` : ''}。这是面板实际派发的原生会话，可能不是你当前正在看的那个窗口；送达回执只表示原应用收到任务，工具活动和交付依据来自实际执行。</p>${generatedImages(current().id,agentId)}<div class="native-events">${events.map(e=>`<article><strong>${esc(e.type)}</strong><time>${esc(date(e.created))}</time><pre>${esc(e.data?.name || e.data?.model || e.data?.text || JSON.stringify(e.data || {}))}</pre></article>`).join('') || '<p>尚未收到原生活动。</p>'}<h3>任务与控制回执</h3>${jobs.map(j=>`<article><strong>${esc(j.detail.kind)} · ${esc(j.status)}</strong><pre>${esc(j.detail.receipt || '等待原应用确认')}</pre></article>`).join('')}</div>`);
}
function sessionTitle(s) {
  const title = typeof s?.title === 'string' ? s.title.trim() : '';
  return title && title !== s.id && !/^session-[0-9a-f-]{32,}$/i.test(title) ? title : '未命名会话';
}
const workspaceKey = path => String(path || '').replace(/\\/g,'/').replace(/\/+$/,'').toLowerCase();
function sessionPicker(agentId, sessions, bound, canCreate) {
  const ordered = [...sessions].sort((a,b) => Number(b.id===bound)-Number(a.id===bound));
  const options = ordered.map((s,index) => {
    const occupied = state.runtime?.bindings?.some(b=>b.session===s.id && (b.project!==current().id || b.agent!==agentId));
    const running = s.status==='running' || (s.status?.startsWith('CASCADE_RUN_STATUS_') && s.status!=='CASCADE_RUN_STATUS_IDLE');
    const updated = s.updated || s.modified;
    return `<div class="session-option"><label><input type="radio" name="native_session" value="${esc(s.id)}" required ${s.id===bound?'checked':''} ${occupied?'disabled':''}><span><strong>${esc(sessionTitle(s))}</strong><small>${[s.id===bound?'当前绑定':occupied?'已绑定其他职责':running?'运行中':'空闲', s.model, updated && datetime(updated), sessionTitle(s)==='未命名会话'?'会话 '+(index+1):''].filter(Boolean).map(esc).join(' · ')}</small>${s.workspace?`<small class="session-path" title="${esc(s.workspace)}">${esc(s.workspace)}</small>`:''}</span></label><details><summary>会话 ID</summary><code>${esc(s.id)}</code></details></div>`;
  }).join('');
  return (options ? `<fieldset class="session-picker"><legend>可绑定的对话</legend>${options}</fieldset>` : '<p class="muted">此工作区还没有可绑定的会话。</p>')
    + (canCreate && !bound ? btn('create-native','创建此项目的原生工作会话','plus','',`data-agent="${esc(agentId)}"`) : '')
    + (ordered.some(s => !state.runtime?.bindings?.some(b=>b.session===s.id && (b.project!==current().id || b.agent!==agentId))) ? formActions('确认绑定') : '');
}
function bindNative(agentId) {
  const app = member(agentId)?.app;
  if(!['dsh','codex','antigravity'].includes(app)) return toast('此应用当前仅支持协作工具信箱，原生自动唤醒尚未完成。',true);
  if(app === 'antigravity') return bindAntigravity(agentId);
  const host=state.runtime?.hosts?.find(h=>h.agent===agentId);
  if(!host?.online) return toast('原生连接尚未就绪。请先授权接入原应用，并让应用加载原生连接插件。',true);
  const project = current();
  const bound=state.runtime?.bindings?.find(b=>b.project===project.id && b.agent===agentId)?.session;
  const sessions=host.sessions.filter(s=>s.workspace && workspaceKey(s.workspace)===workspaceKey(project.workspace));
  openModal(name(agentId)+' · 绑定原生会话', sessionPicker(agentId,sessions,bound,true),async form=>{
    await request('/api/runtime/bind',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:project.id,agent_id:agentId,session_id:new FormData(form).get('native_session')})});
    state=await request('/api/state');closeModal();render();toast('已绑定真实会话，后续派发由原应用接收。');
  });
}
// Antigravity is bound to a session that already exists in the app. There is no
// create button: a fresh cascade rejects its first message on this install, and
// offering a button that cannot work would be a false capability claim.
async function bindAntigravity(agentId) {
  const project = current();
  let info;
  try {
    info = await request('/api/native/antigravity/sessions?project_id=' + encodeURIComponent(project.id));
  } catch (error) {
    return toast('读不到 Antigravity 会话：' + error.message, true);
  }
  const loop = info.loop || {};
  if (!loop.online) {
    return toast('Antigravity 原生应用未连接：' + (loop.reason || '未发现语言服务器'), true);
  }
  const sessions = info.sessions || [];
  if (!sessions.length) {
    return toast('Antigravity 暂未报告可绑定的对话。请在原应用打开已有对话，再重新读取会话。', true);
  }
  const same = sessions.filter(s => s.same_workspace);
  const selectable = project.discussion && agentId === 'antigravity'
    ? [...same, ...sessions.filter(s=>s.workspace && !s.same_workspace)]
    : same;
  if (!selectable.length) {
    const advertised = [...new Set(sessions.map(s=>s.workspace).filter(Boolean))];
    openModal('Antigravity · 需要匹配的工作区', `<p>在 Antigravity 打开下方工作区里的已有对话，再读取会话。</p><label class="field">项目工作区<input class="input" id="antigravity-workspace" readonly value="${esc(project.workspace)}"></label><div class="row wrap">${btn('copy-antigravity-workspace','复制工作区路径','copy')}${btn('bind-native','重新读取会话','','',`data-agent="${esc(agentId)}"`)}</div>${advertised.length?`<details><summary>Antigravity 当前报告的工作区</summary>${advertised.map(path=>`<p><code>${esc(path)}</code></p>`).join('')}</details>`:''}`);
    return;
  }
  if (current().id !== project.id) return;
  const bound = state.runtime?.bindings?.find(b => b.project === project.id && b.agent === agentId)?.session;
  const note = project.discussion
    ? '<p>确认后，Antigravity 会用所选对话显示的工作区参与本群讨论。其他成员继续使用各自的绑定。正式立项时，只有工作区匹配的会话会继续绑定。</p>' : '';
  openModal(name(agentId)+' · 绑定原生会话', note + sessionPicker(agentId,selectable,bound,false), async form => {
    const sessionId = new FormData(form).get('native_session');
    const selected = selectable.find(s=>s.id===sessionId);
    const workspace = project.discussion && selected && !selected.same_workspace ? selected.workspace : null;
    await request('/api/runtime/bind', {method:'POST', headers:{'Content-Type':'application/json','X-Relay-Client':'panel'}, body:JSON.stringify({project_id:project.id,agent_id:agentId,session_id:sessionId,discussion_workspace:workspace})});
    state = await request('/api/state'); closeModal(); render(); toast('已绑定既有会话，后续派发由 Antigravity 接收。');
  });
}
function overviewCtx() {
  return {
    state, ui, roles, apps, statuses, esc, icon, btn, badge, appIcon, member, name,
    date, toDate, roleStatus, nativeInfo, reportCard, presence, parallelWorkers,
    parallelLabel, mentionCount,
  };
}
function cards(p) {
  return renderMemberStrip(p, overviewCtx());
}
// The follow-up report lives on the reporter's card, because that is the member
// who writes it. Everything the panel shows about it comes from the server record:
// the button only ever asks, it never claims a report exists.
function reportCard(p) {
  const list = p.reports || [];
  const latest = list[list.length - 1];
  const running = latest && (latest.status === 'queued' || latest.status === 'generating');
  const tone = !latest ? '' : latest.status === 'submitted' ? 'green'
    : latest.status === 'failed' ? 'red' : 'blue';
  const label = !latest ? '还没有跟进汇报'
    : latest.status === 'submitted' ? '已完成 · ' + datetime(latest.submitted)
    : latest.status === 'failed' ? '生成失败，可重试'
    : '等待汇总负责人生成';
  const offline = (state.runtime?.hosts || []).find(h => h.agent === p.assignments.reporter);
  const note = !latest ? '随时可以让汇总负责人按当前进展写一份，不必等项目全部完成。'
    : latest.status === 'failed' ? (latest.error || '原因未记录') + '。可再次点击生成。'
    : latest.status === 'submitted' ? '上次汇报以来的改动、验证与部署状态都在正文里。'
    : (offline && offline.online === false ? '汇总负责人当前不在线，请求已排队，接入后生成。'
      : '请求已进入汇总负责人信箱，应用读取后生成。');
  return `<div class="report-entry"><div class="report-head">${badge(label, tone, latest?.status === 'submitted' ? 'check' : 'clock')}</div>
    <div class="report-note">${esc(note)}</div>
    <div class="report-actions">${btn('report-generate','生成跟进汇报','plus','ghost', running ? 'disabled' : '')}${btn('report-history','查看历史','layers','ghost', list.length ? '' : 'disabled')}</div></div>`;
}
function progress(p) {
  return renderProgress(p, overviewCtx());
}
const parallelStatuses = {
  waiting:'等待安排', planning:'主会话安排中', ready:'等待并发名额', creating:'创建会话中',
  queued:'等待接收', running:'原生会话执行中', review:'待核验', blocked:'受阻',
  rate_limited:'限流等待', uncertain:'需核对原生回执', integrated:'已合入', closed:'已结束',
};

function parallelWorkers(p) {
  return (state.runtime?.parallel_tasks || []).filter(w => w.project === p.id);
}

function parallelLabel(worker, task) {
  if (worker.status === 'review' && task.status === 'done') return '待合入';
  return parallelStatuses[worker.status] || worker.status;
}

function tasks(p) {
  return renderBoard(p, overviewCtx());
}
function timeline(p) {
  return renderTimeline(p, overviewCtx());
}
// Unread mentions of the user. The server counts them per issue (and per project
// chat as "project"); the panel draws a red dot and clears a mention only when
// that message has actually been on screen.
const mentionCount = (p, key) => (p?.mention_counts?.[key] || 0);
const activeProject = () => (state?.projects || []).find(x => x.id === ui.project) || (state?.projects || [])[0] || null;
function issueCard(i, full = false, project) {
  const proj = project || activeProject();
  const unread = mentionCount(proj, i.id);
  const dot = unread ? `<b class="mention-dot" data-action="open-issue-mention" data-issue="${i.id}" title="有 ${unread} 条提到你的未读消息">${unread}</b>` : '';
  const mergeBtn = i.status !== 'open' && !proj?.closed
    ? btn('issue-merge-archive', '并入主群并收起', 'archive', 'ghost', `data-issue="${i.id}" title="将结论并入项目主群聊并收起此议题，可在记录回收区找回"`)
    : '';
  return `<article class="issue-card ${unread ? 'has-mention' : ''}"><div class="row between"><button class="issue-title" data-action="open-issue" data-issue="${i.id}">${esc(i.title)}</button>${dot}${badge(i.status === 'open' ? (i.options.length ? '待决定' : '讨论中') : '已解决', i.status === 'open' ? 'amber' : 'green')}</div><div class="issue-meta">发起：${esc(name(i.creator))} <span aria-hidden="true">·</span> 群主：我${full ? ` · ${esc(datetime(i.created))}` : ''}</div><div class="issue-bottom"><div class="member-chips">${chip('user')}${i.members.map(chip).join('')}${btn('invite','邀请成员','plus','ghost',`data-issue="${i.id}"`)}${i.members.length>1?btn('remove-member','移出','minus','ghost',`data-issue="${i.id}" aria-label="移出成员"`):''}</div><div class="row wrap">${mergeBtn}${btn('open-issue',`打开群聊${full ? ` · ${i.messages.filter(m=>!m.archived).length}` : ''}`,'chat','',`data-issue="${i.id}"`)}${btn('record-archive','回收议题','close','ghost',`data-kind="issue" data-item="${i.id}"`)}</div></div></article>`;
}
function overviewIssues(p, full = false) {
  const visible = p.issues.filter(i => !i.archived);
  if (!visible.length) {
    return `<div class="empty">${icon('chat')}还没有议题。<br>遇到阻碍、分歧或新想法时，在这里一起讨论；没有议题也可以在项目群聊里交接。<div class="empty-actions">${p.closed ? '' : btn('new-issue','发起议题','plus')}${btn('open-project-chat','打开项目群聊','chat','ghost')}</div></div>`;
  }
  const openList = visible.filter(i => i.status === 'open');
  const resolvedList = visible.filter(i => i.status !== 'open');
  const openHtml = openList.map(i => issueCard(i, full, p)).join('');
  const resolvedHtml = resolvedList.length
    ? `<details class="resolved-issues-fold"><summary>已解决议题（${resolvedList.length}）· 展开查看或并入收起</summary><div class="resolved-issues-body">${resolvedList.map(i => issueCard(i, full, p)).join('')}</div></details>`
    : '';
  return (openHtml || (resolvedList.length ? '<div class="small muted">当前没有进行中的议题。</div>' : '')) + resolvedHtml;
}
function overview(p) {
  const openProject = (p.chat?.length ? `项目群聊 · ${p.chat.length}` : '项目群聊') + (mentionCount(p,'project') ? ` · @${mentionCount(p,'project')} 未读` : '');
  return `<div class="dashboard"><section class="workspace"><div class="section-heading"><div><h1>任务与分工</h1><p>指定负责人，让协作在原应用中发生</p></div>${p.closed ? '' : btn('assign','调整分工','edit')}</div><div data-region="members">${cards(p)}</div><div data-region="progress">${progress(p)}</div><div data-region="board">${tasks(p)}</div><div class="section-divider"></div><div class="section-heading"><h2>关键议题</h2><div class="row">${btn('open-project-chat',openProject,'chat','ghost')}${p.closed ? '' : btn('new-issue','发起议题','plus')}</div></div><div class="issue-list" data-region="issues">${overviewIssues(p)}</div><div class="project-goal"><strong>任务目标</strong><br>${esc(p.goal)}${!p.demo ? `<div class="workspace-binding">${icon('folder')}<code>${esc(p.workspace || '尚未指定工作区')}</code>${!p.workspace ? btn('set-workspace','指定工作区','folder','ghost') : ''}</div>` : ''}</div></section><div class="rail-slot" data-region="rail">${p.closed ? closedRail(p) : decisions(p)}</div></div>`;
}
function decisions(p) {
  const pending = p.issues.filter(i => !i.archived && i.status === 'open' && i.options.length);
  const open = p.issues.filter(i => !i.archived && i.status === 'open');
  const activeTasks=p.tasks.filter(t=>!t.archived);
  const allDone = activeTasks.length > 0 && activeTasks.every(t => t.status === 'done');
  const ready = allDone && !open.length;
  return `<aside class="decision-rail" aria-label="用户决策与汇总"><section><h2 class="rail-heading">需要我决定 ${pending.length ? `<span class="number-badge">${pending.length}</span>` : ''}</h2>${pending.map(i => {
    const choice = ui.choices[i.id] || i.options[0].id;
    const index = i.options.findIndex(o => o.id === choice);
    const affected = p.tasks.filter(t => i.task_ids.includes(t.id));
    const archiveChecked = ui.resolveArchive[i.id] !== false;
    return `<article class="decision-card"><h3>${i.convergence ? '讨论收敛 · 请你决定' : '调整实现方案'}</h3><div class="decision-context">关联议题：${esc(i.title)}</div>${i.convergence?.summary ? `<div class="decision-convergence"><div class="conv-meta"><strong>${esc(name(i.convergence.actor))}</strong> · 第 ${i.convergence.round || 1} 轮小结</div><p>${esc(i.convergence.summary)}</p></div>` : ''}${i.options.map((o,j) => `<label class="option"><input type="radio" name="option-${i.id}" value="${o.id}" data-choice="${i.id}" ${o.id === choice ? 'checked' : ''}><span><span class="option-title">${String.fromCharCode(65+j)} &nbsp; ${esc(o.title)}</span><span class="option-detail">${esc(o.detail)}</span></span></label>`).join('')}<div class="decision-impact">${affected.length ? `影响：${esc(affected.map(t => t.title).join('、'))}暂缓，其他板块可继续` : '此议题未暂停工作板块'}</div><label class="checkbox-label compact-check"><input type="checkbox" data-resolve-archive="${i.id}" ${archiveChecked ? 'checked' : ''}>确认后并入主群并收起此议题</label>${btn('resolve',`确认 ${String.fromCharCode(65+index)} · 继续任务`,'play','primary full',`data-issue="${i.id}"`)}<div class="small-actions">${btn('supplement','补充要求','','',`data-issue="${i.id}"`)}${btn('open-issue','查看讨论依据','arrow','ghost',`data-issue="${i.id}"`)}</div></article>`;
  }).join('') || `<div class="no-decision">${icon('check')}暂时没有需要你决定的事项<br>成员有分歧时会在这里提出</div>`}</section><section>${(p.stages || []).length ? `<section class="rail-section"><h2>阶段汇总</h2>${p.stages.slice(-4).reverse().map(s => `<div class="reporter-row"><span>${esc(s.title || '已验收板块')} · 第 ${s.revision} 版 ${s.status === 'submitted' ? badge('已提交', 'green', 'check') : badge('等待汇总', 'blue', 'clock')}</span>${s.status === 'submitted' ? btn('stage-view','正文','file','ghost',`data-stage="${s.id}"`) : ''}</div>`).join('')}${btn('stage-list',`全部阶段记录 · ${p.stages.length}`,'layers','ghost full')}</section>` : ''}${timeline(p)}<section class="rail-section"><h2>最终汇总</h2><div class="reporter-row"><span>负责人 &nbsp; <strong>${esc(name(p.assignments.reporter))}</strong></span>${btn('assign','更换','','')}</div><div class="checklist">${[['方案与决策记录',p.tasks.length > 0 && !open.length],['文件改动与检查结果',allDone],['未完成事项',!!p.summary]].map(([label,checked]) => `<div class="checklist-item"><span class="check-box${checked ? ' checked' : ''}">${checked ? icon('check') : ''}</span>${label}</div>`).join('')}<div class="checklist-foot">${p.summary ? '负责人已提交汇总，可查看交付记录' : ready ? '核验材料已齐全，可以派发汇总' : '材料齐全后，再交给负责人汇总'}</div></div><div class="stack rail-buttons">${p.summary ? btn('deliveries','查看交付说明','file','full') : btn('summary-request',p.summary_requested ? '汇总已派发 · 等待响应' : '交给负责人汇总','play','full',!ready || p.summary_requested || p.demo || p.paused ? 'disabled' : '')}${btn('export','导出当前记录','download','ghost full')}</div></section><div class="principle">${icon('info')}你决定方向，成员负责推进</div></aside>`;
}
function closedRail(p) {
  const resources = (state.runtime?.resources || []).filter(r => r.project === p.id);
  const labels = {active:'未处理',archiving:'已请求原应用归档',archived:'已归档',unbound:'已解绑',retry:'待重试',failed:'失败'};
  return `<aside class="decision-rail" aria-label="任务结束"><section><h2 class="rail-heading">任务已结束</h2><div class="no-decision">${icon('check')}结束时间：${esc(p.closed_at ? datetime(p.closed_at) : '未记录')}<br>保留期 ${p.retention_days || 7} 天；群聊、决定、核验依据与交付记录保留，可随时导出。</div><div class="stack rail-buttons">${btn('cleanup-preview','清理预览','layers','full')}${btn('export','导出当前记录','download','ghost full')}</div><p class="small muted">只归档面板为此项目创建的会话；手动绑定的会话只解绑；共享应用与插件保留，不按进程名关闭。</p></section><section class="rail-section"><h2>已登记资源</h2>${resources.length ? resources.map(r => `<div class="resource-row"><span class="grow"><strong>${r.origin === 'panel-created' ? '面板创建' : '手动绑定'}</strong><br><code>${esc(r.session || '—')}</code><br><span class="small muted">${esc(labels[r.status] || r.status)}${r.detail ? ` · ${esc(r.detail)}` : ''}</span></span></div>`).join('') : `<div class="no-decision">${icon('info')}没有登记的原生会话，结束时不需要归档或解绑。</div>`}</section>${timeline(p)}</aside>`;
}
function closeProject() {
  const p = current();
  if (p.closed) return toast('任务已经结束。');
  openModal('结束任务',`<p class="modal-lead">结束后停止派发并撤销未完成的工作板块。已提交的汇报、核验依据、决定与群聊记录保留，可以继续查看和导出。</p><div class="permissions"><div class="permission">${icon('tasks')}<span>只归档面板为此项目创建的原生会话</span></div><div class="permission">${icon('link')}<span>手动绑定的会话只解除本项目绑定</span></div><div class="permission">${icon('info')}<span>共享应用、插件与接入配置保留，不关闭进程</span></div></div>${field('清理保留期（天）',input('retention_days','7',String(p.retention_days || 7),'type="number" min="1" max="365" required'))}<label class="checkbox-label"><input type="checkbox" name="confirm" required>我确认结束此任务，并按登记处理会话</label>${formActions('确认结束')}`,async form => {
    const values = new FormData(form);
    const runtime = state.runtime, codexNative = state.codexNative;
    const body = await request('/api/project/close',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:p.id,retention_days:Number(values.get('retention_days'))})});
    state = body.state; state.runtime = runtime; state.codexNative = codexNative;
    closeModal(); render();
    const plan = body.plan || {};
    toast(`任务已结束：撤销 ${plan.cancelled || 0} 个待执行任务；归档请求 ${(plan.archived || []).length} 个、解绑 ${(plan.unbound || []).length} 个、待重试 ${(plan.retry || []).length} 个。`);
  });
}
async function cleanupPreview() {
  const p = current();
  const data = await request(`/api/cleanup/preview?project=${encodeURIComponent(p.id)}`);
  ui.cleanupPlan = data.id;
  const list = (items, empty) => items.length ? items.map(i => `<div class="cleanup-item"><span class="grow">${esc(i.kind || '保留')}<br><code>${esc(i.path)}</code><span class="small muted">${esc(i.reason)}</span></span><span class="cleanup-size">${i.size == null ? '不统计' : bytes(i.size)}</span></div>`).join('') : `<div class="no-decision">${empty}</div>`;
  const recoveries = await request(`/api/cleanup/recoveries?project=${encodeURIComponent(p.id)}`);
  const history = recoveries.length ? `<h3>可恢复区（${recoveries.length}）</h3><div class="cleanup-list">${recoveries.map(r => `<div class="cleanup-item"><span class="grow"><code>${esc(r.plan_id)}</code><span class="small muted">已移动 ${r.moved} 项 · 已恢复 ${r.restored} 项</span></span>${r.moved>r.restored ? btn('cleanup-restore','恢复','arrow','ghost',`data-plan="${esc(r.plan_id)}"`) : badge('已恢复')}</div>`).join('')}</div>` : '';
  openModal('清理预览',`<p class="modal-lead">保留期 ${data.retention_days} 天。候选只来自登记与固定规则；执行时移动到可恢复区并写清单，不删除数据。确认清单与预览不一致时会拒绝执行。</p><h3>候选（${data.items.length}）</h3><div class="cleanup-list">${list(data.items,'没有符合条件的清理候选。')}</div><h3>保留项（${data.retained.length}）</h3><div class="cleanup-list">${list(data.retained,'没有需要列出的保留项。')}</div><p class="small muted">合计：移动 ${data.totals.move_items} 项 / ${bytes(data.totals.move_bytes)}；保留 ${data.totals.retained_items} 项 / ${bytes(data.totals.retained_bytes)}。</p>${data.items.length ? `<button type="button" class="btn primary full" data-action="cleanup-execute">${icon('layers')}移入可恢复区</button>` : ''}${history}`);
}
async function cleanupExecute() {
  const p = current();
  const result = await request('/api/cleanup/execute',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:p.id,confirm:true,plan_id:ui.cleanupPlan})});
  closeModal();
  toast(`已移动 ${result.moved.length} 项到可恢复区${result.failed.length ? `；${result.failed.length} 项失败，可再次预览后重试` : ''}。`);
}
async function cleanupRestore(planId) {
  const result = await request('/api/cleanup/restore',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:current().id,plan_id:planId,confirm:true})});
  closeModal();
  toast(`已恢复 ${result.restored.length} 项${result.skipped.length ? `；${result.skipped.length} 项未恢复（原位置已有同名文件或已不存在）` : ''}。`);
}
function memberPage() {
  return `<section class="page"><div class="section-heading"><div><h1>成员与分工</h1><p>在这里连接本机应用。项目分工和工作会话在各项目中设置。</p></div>${btn('new-agent','添加成员','plus')}</div><div class="member-grid">${state.agents.map(a => `<article class="member-card"><div class="row">${appIcon(a.id)}<div class="grow"><div class="member-name">${esc(a.name)}</div><div class="member-role">${esc(apps[a.app].name)}</div></div>${btn('edit-agent','编辑','edit','ghost',`data-agent="${a.id}"`)}</div><div>${presence(a)}</div><div class="small muted">${a.session ? '最近会话：'+esc(a.session) : '尚无应用会话响应'}</div>${a.id==='deepseek' ? btn('private-desk',privateDeskLabel,'link','primary full') : ''}${btn('connect','连接应用会话','link','full',`data-agent="${a.id}"`)}</article>`).join('')}</div><div class="connection-note"><strong>第一版的接入方式</strong><br>点击“连接应用会话”，确认授权后由面板自动完成接入配置。应用会话可领取任务、汇报进度、发起议题并读取你的决定。面板不会自行唤醒已结束的会话，也不会代替原应用调用模型。暂停为协作通知，需要应用会话配合。</div></section>`;
}
function issuesPage(p) {
  return `<section class="page"><div class="section-heading"><div><h1>议题群聊</h1><p>围绕具体问题讨论；临时议题解决后可自动并入主群并收起，避免堆积</p></div><div class="row">${btn('open-project-chat','项目群聊','chat','ghost')}${p.closed ? '' : btn('new-issue','发起议题','plus')}</div></div><div class="issue-page-grid">${overviewIssues(p, true)}</div></section>`;
}
function settingsPage(p) {
  const isDemo = !!p.demo;
  const rows = (ui.storage || []).map(r => `<div class="storage-row"><span class="grow"><strong>${esc(r.title || r.project)}</strong>${r.live ? '' : ' ' + badge('已移入回收区', 'amber')}<br><span class="small muted">附件 ${r.uploads_count} 个 · 临时目录 ${r.scratch_files} 个文件 · 可恢复区 ${r.recovery_items} 项${r.registered ? '' : ' · 临时目录未登记'}</span></span><span class="storage-size">${bytes(r.uploads_bytes + r.scratch_bytes + r.recovery_bytes)}</span></div>`).join('');
  const total = (ui.storage || []).reduce((sum, r) => sum + r.uploads_bytes + r.scratch_bytes + r.recovery_bytes, 0);
  return `<section class="page"><div class="section-heading"><div><h1>设置与占用</h1><p>只看本应用自己创建的对象：会话库、凭据、插件与工作区都不在这里处理</p></div><div class="row">${btn('settings-refresh','刷新占用','refresh','ghost')}${btn('settings-cleanup-preview','清理预览','layers')}</div></div>
  <div class="settings-grid">
    <article class="settings-card"><h2>数据目录</h2><p class="small muted">这一页读的就是下面这个目录里的 workspace.sqlite3。面板不会再让第二个进程用别的目录占用同一个端口，所以这里显示的路径就是唯一的真实数据位置。</p><div class="storage-list"><div class="storage-row"><span class="grow"><code>${esc(state?.storage_path || '未知')}</code><br><span class="small muted">当前项目 ${state?.projects?.length || 0} 个；若列表比你预期的少，先核对这个路径</span></span>${btn('settings-refresh','重新读取','refresh','ghost')}</div></div></article>
    <article class="settings-card"><h2>存储与占用</h2><p class="small muted">按项目列出本应用登记的附件、临时目录与可恢复区容量；工作区不计入、不扫描。</p><div class="storage-list">${rows || `<div class="no-decision">${ui.storage ? '还没有登记占用。创建项目后会自动登记本应用的临时目录。' : '正在读取占用…'}</div>`}</div><p class="small muted">合计 ${bytes(total)}。会话数据库与凭据永不移动，其他非本应用创建的目录一律列为未知并保留。</p><div class="stack">${btn('settings-cleanup-preview','预览可清理对象','layers','full')}</div></article>
    <article class="settings-card"><h2>项目记录</h2><p class="small muted">把项目记录移入回收区（=${isDemo ? '演示任务不可用' : '可随时移回'}）。移入回收区会先结束项目：停止派发、撤销未完成板块、按来源归档或解绑会话；用户工作区里的文件不动。</p><div class="stack">${isDemo ? badge('演示任务不能移入回收区；重置即可') : p.closed ? `${btn('forget-project','移入回收区','archive','full')}<span class="small muted">这条记录已结束，可以直接移入回收区。</span>` : `${btn('close-project','先结束任务，再移入回收区','check','full')}<span class="small muted">结束会停止派发，并把未完成板块标记为已撤销。</span>`}</div><p class="small muted">移入后仍可在下方回收区逐条移回；不会永久清除任何真实记录。</p>
    <h3 class="small">回收区${(ui.recycled || []).length ? `（${ui.recycled.length}）` : ''}</h3><div class="storage-list">${(ui.recycled || []).map(r => `<div class="storage-row"><span class="grow"><strong>${esc(r.title || r.id)}</strong><br><span class="small muted">${r.tasks} 板块 · ${r.issues} 议题 · ${r.chat} 条群聊 · 记录 ${bytes(r.size)}</span></span>${btn('restore-project','移回列表','play','ghost',`data-project="${esc(r.id)}"`)}</div>`).join('') || '<div class="no-decision">回收区为空。</div>'}</div></article>
  </div></section>`;
}
async function refreshStorage() {
  const data = await request('/api/settings/storage');
  ui.storage = data.storage; ui.recycled = data.recycled;
  render();
}
async function restoreProject(el) {
  const id = el.dataset.project;
  const result = await request('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({action:'project_restore',args:{project_id:id}})});
  state = result.state;
  ui.project = id; ui.issue = null; ui.chat = false;
  localStorage.setItem('relay.project', id); saveChat();
  await refreshStorage();
  toast(`已把「${result.result.title}」移回列表`);
}
async function settingsCleanupPreview() {
  const data = await request('/api/settings/cleanup/preview');
  ui.cleanupPlan = data.id;
  const list = (items, empty) => items.length ? items.map(i => `<div class="cleanup-item"><span class="grow">${esc(i.kind || '保留')}<br><code>${esc(i.path)}</code><span class="small muted">${esc(i.reason)}</span></span><span class="cleanup-size">${i.size == null ? '不统计' : bytes(i.size)}</span></div>`).join('') : `<div class="no-decision">${empty}</div>`;
  openModal('应用占用预览',`<p class="modal-lead">这里只列本应用创建且已无归属的对象；会话数据库、凭据、插件与工作区一律保留。执行时移动到 data/recovery/ 并写清单。</p><h3>可清理（${data.items.length}）</h3><div class="cleanup-list">${list(data.items,'没有可清理的对象。')}</div><h3>保留项（${data.retained.length}）</h3><div class="cleanup-list">${list(data.retained,'没有需要列出的保留项。')}</div><p class="small muted">合计：移动 ${data.totals.move_items} 项 / ${bytes(data.totals.move_bytes)}。</p>${data.items.length ? `<button type="button" class="btn primary full" data-action="settings-cleanup-execute">${icon('layers')}移入可恢复区</button>` : ''}`);
}
async function settingsCleanupExecute() {
  const result = await request('/api/settings/cleanup/execute',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({plan_id:ui.cleanupPlan,confirm:true})});
  closeModal();
  toast(`已移动 ${result.moved.length} 项到 ${result.root}${result.failed.length ? `；${result.failed.length} 项失败可重试` : ''}`);
}
// The project list is where a user looks for a project, so the way to retire one
// belongs there too. Ending a project is a precondition of retiring it, and making
// the user discover that in a settings page is what made the entry look absent.
// The two steps stay separate in the record — close then forget — so the lifecycle
// rules still decide what may happen, and the user still confirms the removal.
async function projectRetire(projectId) {
  const project = state.projects.find(x => x.id === projectId);
  if (!project) return;
  if (project.demo) return toast('演示任务不能移入回收区；重置即可。', true);
  const counts = `${project.tasks.length} 板块 · ${project.issues.length} 议题 · ${project.chat.length} 群聊`;
  const step = project.closed ? 'forget' : 'close-then-forget';
  openModal('把项目记录移入回收区', `<p class="modal-lead">「${esc(project.title)}」${project.closed ? '已结束，可以直接移入回收区。' : '还没有结束，需要先结束再移入回收区——这是两步，下面一次确认。'}</p>
<p class="small muted">当前记录：${esc(counts)}</p>
<div class="permissions">
  <div class="permission">${icon('check')}<span>结束会停止派发，并把未完成板块标记为已撤销</span></div>
  <div class="permission">${icon('chat')}<span><strong>面板创建的会话会被归档</strong>到原应用（走它自己的归档接口）；你手动绑定的会话只解除本项目的绑定，会话本身留在原应用</span></div>
  <div class="permission">${icon('file')}<span>整份记录先写入 <code>data/deleted-projects/</code>，之后可从这里移回</span></div>
  <div class="permission">${icon('folder')}<span>项目工作区里的文件不会被删除</span></div>
  <div class="permission">${icon('info')}<span>共享应用与插件不会被关闭或卸载；其他项目不受影响</span></div>
</div>
<label class="checkbox-label"><input type="checkbox" name="confirm" required>我确认${project.closed ? '把这条项目记录移入回收区' : '先结束这条项目，再移入回收区'}（可随时移回）</label>${formActions(project.closed ? '移入回收区' : '结束并移入回收区')}`, async form => {
    if (new FormData(form).get('confirm') !== 'on') throw new Error('请勾选确认。');
    if (!project.closed) {
      await mutate('project_close', {project_id: projectId});
      const closed = state.projects.find(x => x.id === projectId);
      if (!closed || !closed.closed) throw new Error('结束没有生效，已停止，未移入回收区。');
    }
    let result;
    try {
      result = await request('/api/action', {method:'POST', headers:{'Content-Type':'application/json','X-Relay-Client':'panel'}, body:JSON.stringify({action:'project_forget', args:{project_id: projectId}})});
    } catch (error) {
      // The project really was ended, and that is not undone here. Report the
      // state that actually holds and leave the recovery step retryable, rather
      // than implying the whole operation failed or silently reopening it.
      state = await request('/api/state');
      render();
      const now = state.projects.find(x => x.id === projectId);
      toast(`项目已结束（停止派发、未完成板块已撤销），但移入回收区失败：${error.message}` +
            (now && now.closed ? ' 可从项目列表再次回收这一步。' : ''), true);
      throw error;
    }
    state = result.state;
    const next = state.projects.find(x => !x.demo) || state.projects[0];
    ui.project = next.id; ui.issue = null; ui.chat = false; ui.page = 'overview';
    if (p) localStorage.setItem('relay.project', ui.project); saveChat();
    closeModal(); render();
    toast(`已移入回收区；可恢复文件：${result.result.recover}`);
  });
}

function forgetProject() {
  const p = current();
  if (p.demo) return toast('演示任务不能删除。',true);
  if (!p.closed) return toast('请先结束任务。',true);
  openModal('把项目记录移入回收区',`<p class="modal-lead">将把「${esc(p.title)}」的整份记录从此面板移除：目标、板块、议题、群聊、核验依据与决定历史。</p><div class="permissions"><div class="permission">${icon('file')}<span>移除前先写一份可恢复文件到 data/deleted-projects/</span></div><div class="permission">${icon('folder')}<span>项目工作区里的文件不会被删除</span></div><div class="permission">${icon('info')}<span>共享应用、插件与其他项目不受影响</span></div></div><label class="checkbox-label"><input type="checkbox" name="confirm" required>我确认把这条项目记录移入回收区（可随时移回）</label>${formActions('移入回收区')}`,async form => {
    const values = new FormData(form);
    if (values.get('confirm') !== 'on') throw new Error('请勾选确认。');
    const result = await request('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({action:'project_forget',args:{project_id:p.id}})});
    state = result.state;
    const next = state.projects.find(x => !x.demo) || state.projects[0];
    ui.project = next.id; ui.issue = null; ui.chat = false; ui.page = 'overview';
    localStorage.setItem('relay.project',ui.project); saveChat();
    closeModal(); render();
    toast(`已移入回收区；可恢复文件：${result.result.recover}`);
  });
}
function deliveries(p) {
  const events = state.events.filter(e => e.project === p.id);
  return `<section class="page"><div class="section-heading"><div><h1>交付记录</h1><p>按项目归档交付说明、核验依据和决策历史</p></div>${btn('export','导出当前项目','download')}</div><div class="delivery-projects">${state.projects.map(project => `<button class="delivery-project ${project.id===p.id ? 'selected' : ''}" data-action="delivery-project" data-project="${project.id}">${icon('folder')}<span class="grow"><strong>${esc(project.title)}</strong><span class="small muted">${project.tasks.filter(t=>t.status==='done').length} / ${project.tasks.length} 个板块已验收${project.demo ? ' · 演示' : ''}</span></span>${badge(project.summary ? '已提交汇总' : '待交付',project.summary ? 'green' : '')}</button>`).join('')}</div><div class="delivery-project-heading"><h2>${esc(p.title)}</h2><p>${esc(p.workspace || (p.demo ? '演示项目' : '工作区尚未指定'))}</p></div><section class="delivery-panel"><h2>成果汇总</h2>${p.summary ? `<div class="row small muted">${appIcon(p.summary.actor,true)}${esc(name(p.summary.actor))} · ${esc(datetime(p.summary.created))}</div><pre>${esc(p.summary.body)}</pre>` : '<p class="page-lead">汇总负责人尚未提交。各工作板块核验通过、议题处理完毕后，可从任务总览派发汇总。</p>'}</section>${p.tasks.filter(t => t.evidence).map(t => `<section class="delivery-panel"><div class="row between"><h2>${esc(t.title)}</h2>${badge(...statuses[t.status])}</div><div class="small muted">成员汇报 · ${esc(name(t.owner))}</div><div class="deliverable-evidence">${esc(t.evidence)}</div><div class="small muted">核验依据</div><div class="deliverable-evidence">${esc(t.review || '尚未核验，成员自述不等于验收通过。')}</div></section>`).join('')}<h2 class="timeline-heading">任务时间线</h2><div class="history">${events.map(e => `<article class="history-event"><div class="small">${esc(datetime(e.created))} · ${esc(name(e.actor))}</div><p>${esc(e.detail.text || e.detail.name || e.kind)}</p>${e.detail.evidence ? `<p class="muted">${esc(e.detail.evidence)}</p>` : ''}</article>`).join('') || '<div class="empty">暂无记录</div>'}</div></section>`;
}
const projectMembers = p => [...new Set([...Object.values(p.assignments || {}), ...(p.discussion_members || []), ...(p.tasks || []).map(t => t.owner), ...(p.issues || []).flatMap(i => i.members)])].filter(id => state.agents.some(a => a.id === id));
function currentThread(p = current()) {
  if (ui.chatMode === 'project') return {id:'project', mode:'project', title:'项目群聊', messages:p.chat || [], members:projectMembers(p), locked:!!p.closed, agenda:p.chat_agenda || null, order:p.chat_order || null, convergeDraft:p.chat_converge_draft || null};
  const i = currentIssue();
  if (!i || i.archived) return null;
  return {id:i.id, mode:'issue', title:i.title, messages:i.messages, members:['user', ...i.members], locked:!!p.closed, issue:i, agenda:i.agenda || null, order:i.order || null, convergeDraft:i.converge_draft || null};
}
function chatLog(t) {
  const live = t.messages.filter(m => !m.archived);
  const gone = t.messages.filter(m => m.archived);
  const projectTasks = current()?.tasks || [];
  const linkCtx = { esc, statuses, classifyTask };
  const discCtx = { state, esc, name };
  if (!t.messages.length) return `<div class="empty">${icon('chat')}${t.mode === 'project' ? '项目群聊还没有消息。<br>可以直接说明进度、提问或交接，不必先发起议题。' : '还没有消息，先说明背景。'}</div>`;
  const body = m => `<article class="message ${appClass(m.actor, state?.agents)} ${m.actor === 'user' ? 'user' : ''} ${m.decision ? 'decision' : ''} ${m.convergence ? 'convergence-msg' : ''} ${m.stance ? 'has-stance-' + m.stance : ''} ${m.archived ? 'recycled' : ''} ${m.mentions_user ? 'mentions-user' : ''}" id="msg-${m.id}" data-message="${m.id}"${m.mentions_user ? ' data-mentions-user="1"' : ''}>${appIcon(m.actor)}<div class="message-body"><div class="message-meta"><strong>${esc(name(m.actor))}</strong>${m.stance ? renderStanceBadge(m.stance) : ''}${m.convergence ? '<span class="conv-badge">讨论小结</span>' : ''}${m.mentions_user ? '<span class="mention-tag" title="这条消息明确提到你">提到你</span>' : ''}${audienceTag(m)}<time datetime="${esc(m.created)}">${esc(date(m.created))}</time>${m.archived ? badge('已回收') : `${t.locked ? '' : btn('reply-to-message','回复','','ghost',`data-message="${m.id}" title="引用回应这条消息"`)}${btn('record-archive','回收','','ghost',`data-kind="${t.mode === 'issue' ? 'issue_message' : 'project_message'}" data-item="${m.id}" data-issue="${t.mode === 'issue' ? t.issue.id : ''}" title="移入回收区，可恢复"`)}`}</div>${m.reply_to ? renderReplyQuote(m.reply_to, t.messages, discCtx) : ''}<div class="message-text">${esc(m.body)}${(m.attachments || []).map(f => `<a class="attachment" href="/files/${f.id}" download>${icon('file')}${esc(f.name)} ${icon('arrow')}</a>`).join('')}</div>${m.archived ? '' : renderTaskRefChips(m.body, projectTasks, linkCtx)}${m.archived ? `<div class="small muted">${btn('record-restore','恢复','arrow','ghost',`data-kind="${t.mode === 'issue' ? 'issue_message' : 'project_message'}" data-item="${m.id}" data-issue="${t.mode === 'issue' ? t.issue.id : ''}"`)}</div>` : ''}</div></article>`;
  return (live.map(body).join('') || `<div class="empty">${icon('chat')}这个会话的消息都已回收，可在下方恢复。</div>`)
    + (gone.length ? `<details class="recycled-group"><summary>已回收消息 ${gone.length}</summary>${gone.map(body).join('')}</details>` : '');
}
function execLog(p) {
  const binding = state.runtime?.bindings?.find(b => b.project === p.id);
  if (!binding) return `<div class="empty">${icon('info')}还没有绑定执行会话。绑定后，这里显示该会话的实际原生输出。</div>`;
  const events = (state.runtime?.activity || []).filter(e => e.session === binding.session).slice().reverse();
  const jobs = (state.runtime?.jobs || []).filter(j => j.project === p.id && j.detail?.kind);
  const head = `<div class="exec-head">${badge(`执行会话 ${binding.session.slice(-12)}`)} ${badge(`绑定轮次 ${binding.generation || 1}`)}<div class="small muted">这是面板实际派发的原生会话，可能不是你正在看的窗口；换绑后只显示当前会话的活动，旧会话历史不会混入。</div></div>`;
  const turnRows = events.map(e => `<article class="message"><div class="message-body"><div class="message-meta"><strong>${esc(e.type)}</strong>${badge(`turn ${e.seq}`)}<time datetime="${esc(e.created)}">${esc(date(e.created))}</time></div><div class="message-text">${esc(e.data?.name || e.data?.model || e.data?.text || JSON.stringify(e.data || {}))}${e.data?.reason ? `<br>${esc(JSON.stringify(e.data.reason))}` : ''}</div></div></article>`).join('');
  const jobRows = jobs.map(j => `<article class="message"><div class="message-body"><div class="message-meta"><strong>${esc(j.detail.kind)}</strong>${badge(j.status)}${j.detail.generation ? badge(`代次 ${j.detail.generation}`) : ''}<time datetime="${esc(toDate(j.updated)?.toISOString() || '')}">${esc(date(j.updated))}</time></div><div class="message-text">${esc(j.detail.receipt || '等待原应用回执')}${j.detail.merged_events?.length ? `<br>合并事件：${j.detail.merged_events.join('、')}` : ''}</div></div></article>`).join('');
  return `${head}${generatedImages(p.id)}<div class="exec-section"><h4>原生工具与对话（${events.length}）</h4>${turnRows || '<p class="small muted">还没有收到原生活动。</p>'}</div><div class="exec-section"><h4>派发与回执（${jobs.length}）</h4>${jobRows || '<p class="small muted">还没有派发记录。</p>'}</div>`;
}
function chat(p = current()) {
  const t = currentThread(p);
  if (!t) return '';
  const project = t.mode === 'project';
  const discussion = project && p.discussion;
  const chatTitle = discussion ? '讨论群聊' : project ? '项目群聊' : '议题群聊';
  const draft = ui.drafts[t.id] || '';
  const files = ui.files[t.id] || [];
  const dockBtn = ui.standalone ? '' : `<button class="icon-btn dock-toggle" data-action="toggle-chat-dock" title="${ui.chatDock === 'docked' ? '切换为浮动抽屉' : '停靠到右侧栏（宽屏）'}" aria-label="${ui.chatDock === 'docked' ? '切换为浮动抽屉' : '停靠到右侧栏'}" aria-pressed="${ui.chatDock === 'docked'}">${icon(ui.chatDock === 'docked' ? 'undock' : 'dock')}</button>`;
  const close = ui.standalone ? btn('back','返回总览','arrow','ghost') : `${dockBtn}<button class="icon-btn" data-action="popout" title="在独立窗口打开群聊" aria-label="在独立窗口打开群聊">${icon('external')}</button><button class="icon-btn" data-action="close-chat" title="收起群聊" aria-label="收起群聊">${icon('close')}</button>`;
  const members = t.members.filter(id => id !== 'user');
  const standbySet = new Set(p.standby_members || []);
  const chatMemberChip = id => {
    const sb = standbySet.has(id);
    if (t.locked) return `<span class="member-chip ${appClass(id, state?.agents)}${sb ? ' is-standby' : ''}">${appIcon(id, true)}${esc(name(id))}${sb ? '<small class="sb-tag">休眠</small>' : ''}</span>`;
    return `<button type="button" class="member-chip chip-toggle ${appClass(id, state?.agents)}${sb ? ' is-standby' : ''}" data-action="toggle-standby" data-agent="${esc(id)}" data-standby="${sb ? '0' : '1'}" aria-pressed="${sb}" title="${sb ? '当前休眠（省 Token，仅你 @ 时单次响应）；点击恢复常规参与' : '点击设为休眠待命（留在群里、平时省 Token）'}">${appIcon(id, true)}${esc(name(id))}${sb ? '<small class="sb-tag">休眠</small>' : ''}</button>`;
  };
  const inviteBtn = project ? '' : btn('invite','','plus','ghost',`data-issue="${t.issue.id}" aria-label="邀请成员"`)+btn('remove-member','','minus','ghost',`data-issue="${t.issue.id}" aria-label="移出成员"`);
  const note = t.locked ? '<div class="chat-note">任务已结束：群聊保留为只读记录，历史消息与决定仍可导出。</div>' : p.demo ? '<div class="chat-note">演示任务：可体验交互，不会请求模型或收到真实 AI 回复。</div>' : `<div class="chat-note">${t.order?.mode === 'roundtable' ? '圆桌轮流模式：多人回答按顺序依次唤醒，未 @ 成员发给主持人。点击成员标签可切换休眠省 Token。' : project ? '消息进入成员信箱，应用读取后响应。点击成员标签可切换休眠省 Token。' : '用 @ 指定本轮执行成员。你不点名时，本轮通知全组。'} Ctrl / ⌘ + Enter 发送</div>`;
  const discCtx = { state, esc, name, btn, chip };
  const agendaHtml = renderAgendaCard(t, p, discCtx);
  const orderHtml = renderOrderBar(t, p, discCtx);
  const draftBannerHtml = renderConvergeDraftBanner(t, p, discCtx);
  const composerExtras = t.locked ? '' : renderComposerExtras(t, ui, discCtx);
  const composer = t.locked ? '' : `<div class="chat-composer">${composerExtras}<textarea id="chat-input" data-focus="chat-input" maxlength="12000" placeholder="${project ? '向项目成员说明进度、提问或交接…' : '发消息，或 @ 指定成员…'}" aria-label="群聊消息">${esc(draft)}</textarea><div class="draft-files">${files.map((f,index) => `<span class="draft-file"><span>${esc(f.name)}</span><button data-action="remove-file" data-index="${index}" aria-label="移除附件 ${esc(f.name)}">×</button></span>`).join('')}</div><div class="composer-tools"><div class="row"><button class="icon-btn" data-action="attach" aria-label="添加附件" title="添加附件（每个不超过 5 MB）">${icon('attach')}</button><button class="icon-btn" data-action="attach-image" aria-label="添加图片" title="添加图片">${icon('image')}</button><button class="icon-btn" data-action="mention" aria-label="提及成员" title="提及成员">@</button></div><button class="send-btn" data-action="send" aria-label="发送消息" title="发送消息" ${ui.submitting ? 'disabled' : ''}>${icon('send')}</button></div></div>`;
  const meta = project ? `任务：${esc(p.title)} &nbsp; · &nbsp; 群主：我` : `发起：${esc(name(t.issue.creator))} &nbsp; · &nbsp; 群主：我`;
  const resolveBtn = discussion && !t.locked ? btn('confirm-discussion','确认方案并立项','check','primary') : !project && t.issue.status === 'open' && !t.issue.options.length ? btn('resolve-discussion','确认解决并收起','check','discussion-resolve',`data-issue="${t.issue.id}"`) : '';
  const dockClass = ui.standalone ? '' : (ui.chatDock === 'docked' ? ' is-docked' : ' is-floating');
  return `<aside class="chat-drawer${dockClass}" aria-label="${chatTitle}"><section class="chat-panel"><header class="chat-header"><div class="chat-heading"><h2>${chatTitle}</h2><div class="row">${close}</div></div><div class="chat-topic">${discussion ? esc(p.title) : project ? '任务级讨论' : esc(t.title)}</div><div class="issue-meta">${meta}</div><div class="chat-members">${chip('user')}${members.map(chatMemberChip).join('')}${inviteBtn}</div>${agendaHtml}${orderHtml}${draftBannerHtml}${resolveBtn}</header><div class="chat-messages" id="chat-scroll" data-region="chat-messages">${chatLog(t)}</div>${note}${composer}<details class="exec-drawer" ${ui.execOpen ? 'open' : ''}><summary>执行会话输出与回执</summary><div data-region="exec-drawer">${execLog(p)}</div></details></section></aside>`;
}

function syncStatusText(nowMs = Date.now()) {
  if (ui.offline) return '连接中断 · 正在重连';
  if (!ui.lastSyncedAt) return '已同步';
  const secs = Math.max(0, Math.floor((nowMs - ui.lastSyncedAt) / 1000));
  if (secs < 2) return '已同步 · 刚刚';
  if (secs < 60) return `已同步 · ${secs} 秒前`;
  return `已同步 · ${Math.floor(secs / 60)} 分钟前`;
}

function updateSyncBadge() {
  const label = syncStatusText();
  const pill = $('[data-region="sync-status"]');
  if (pill) {
    pill.classList?.toggle?.('is-offline', ui.offline);
    const dot = pill.querySelector?.('.dot');
    if (dot) dot.classList?.toggle?.('off', ui.offline);
    const textEl = pill.querySelector?.('[data-sync-text]');
    if (textEl && textEl.textContent !== label) textEl.textContent = label;
  }
  const side = $('[data-sync-sidebar]');
  if (side) {
    const sideText = ui.offline ? '连接中断 · 正在重连' : `${label} · 自动保存`;
    if (side.textContent !== sideText) side.textContent = sideText;
  }
}

function projectHeader(p) {
  const visible = (p.tasks || []).filter(t => !t.archived);
  const doneCount = visible.filter(t => t.status === 'done').length;
  const reviewCount = visible.filter(t => t.status === 'review').length;
  const headerStats = !p.discussion && visible.length
    ? `<span class="header-progress" title="已完成板块 / 总板块">${doneCount}/${visible.length} 完成${reviewCount ? ` · ${reviewCount} 待核验` : ''}</span>`
    : '';
  return `<span class="top-divider"></span><span class="project-name" title="${esc(p.title)}">${p.discussion?'讨论':'项目'}：${esc(p.title)}</span>${headerStats}${p.demo ? '<button class="demo-badge demo-reset" data-action="reset-demo" title="重置演示场景">演示任务 ↺</button>' : ''}<span class="spacer"></span><span class="version">Codex + DSH${state.app_version ? ` · v${esc(state.app_version)}` : ""}</span>${btn('open-project-chat',(p.discussion?'讨论群聊':'项目群聊') + (p.chat?.length ? ' '+p.chat.length : '') + (mentionCount(p,'project') ? ` · @${mentionCount(p,'project')} 未读` : ''),'chat','ghost')}${p.closed ? `<span class="badge">已结束 · 只读</span>${!p.demo ? btn('forget-project','移入回收区','archive','ghost') : ''}` : `${btn('pause',p.paused ? '恢复派发' : '暂停全部',p.paused ? 'play' : 'pause')}${!p.demo ? btn('close-project','结束任务','check','ghost') : ''}`}`;
}

function updateDocumentTitle() {
  if (!state) return;
  const globalPage = isGlobalPage();
  const p = current();
  const globalTitle = ui.page === 'private' ? 'DSH 私密工单' : '成员与分工';
  const base = `${globalPage ? globalTitle : (p?.title || 'Stage Relay')} · Stage Relay`;
  const unread = alerts.unreadCount();
  document.title = unread ? `(${unread}) ${base}` : base;
}

function syncAlertPanel(force = false) {
  const panel = $('#alert-panel');
  if (!panel) return;
  if (!force && document.activeElement?.dataset?.alertVolume) return;
  panel.innerHTML = renderAlertPopover(alerts, { esc, icon, date });
}

function updateAlertUi(forcePanel = false) {
  const slot = $('[data-region="alert-bell"]');
  if (slot) slot.innerHTML = renderAlertBell(alerts, { icon, esc });
  syncAlertPanel(forcePanel);
  updateDocumentTitle();
}

function handleIncomingAlerts(prevState, nextState) {
  if (!prevState || !nextState) return [];
  const fresh = alerts.ingestTransition(prevState, nextState, { detectStall, toDate });
  if (fresh.length) updateAlertUi();
  return fresh;
}

function checkStallAlerts() {
  if (!state || ui.offline) return [];
  const fresh = alerts.checkStalls(state, { detectStall, toDate });
  if (fresh.length) updateAlertUi();
  return fresh;
}

function jumpToAlert(item) {
  const t = item?.target;
  if (!t || !state) return;
  if (t.kind === 'private') {
    ui.page = 'private';
    ui.privateFilter = 'all';
    if (t.ticketId && !String(t.ticketId).startsWith('draft:')) {
      ui.privateExpanded[t.ticketId] = true;
    }
    render();
    return;
  }
  if (t.projectId && state.projects.some(p => p.id === t.projectId)) {
    ui.project = t.projectId;
    localStorage.setItem('relay.project', ui.project);
  }
  ui.page = 'overview';
  if (t.kind === 'chat') {
    ui.chat = true;
    ui.chatMode = t.mode === 'issue' && t.issueId ? 'issue' : 'project';
    ui.issue = ui.chatMode === 'issue' ? t.issueId : null;
    saveChat();
    render();
    const scroller = $('#chat-scroll');
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
    settleMentions();
    return;
  }
  saveChat();
  render();
  if (t.taskId) {
    const card = document.querySelector?.(`[data-task-card="${t.taskId}"]`);
    card?.scrollIntoView?.({ block: 'center' });
  }
}

function render() {
  if (!state) return;
  const p = current();
  const globalPage = isGlobalPage();
  if (!p && !globalPage) return;
  if (!globalPage) ui.project = p.id;
  if (!ui.standalone) localStorage.setItem('relay.globalPage', globalPage ? ui.page : '');
  const focused = document.activeElement?.dataset.focus;
  const selection = focused && !ui.composing ? [document.activeElement.selectionStart,document.activeElement.selectionEnd] : null;
  const oldChat = $('#chat-scroll');
  const scroll = oldChat ? {top:oldChat.scrollTop, bottom:oldChat.scrollHeight-oldChat.clientHeight-oldChat.scrollTop < 55} : null;
  const oldCanvas = $('.canvas')?.scrollTop || 0;
  document.body.classList.toggle('standalone',ui.standalone);
  document.body.classList.toggle('is-offline',ui.offline);
  updateDocumentTitle();
  const openCount = globalPage ? 0 : p.issues.filter(i => i.status === 'open').length;
  const mentionTotal = globalPage ? 0 : p.mention_total || 0;
  if (ui.standalone) {
    $('#app').innerHTML = `<div class="layout">${chat(p) || '<div class="empty">找不到会话，请返回任务总览。</div>'}</div>`;
  } else {
    $('#app').innerHTML = `<div class="layout"><aside class="sidebar"><div class="brand"><img src="/assets/relay.svg" alt=""><span>Stage Relay</span></div><nav class="nav" aria-label="主导航">${[['overview','任务总览','tasks'],['members','成员与分工','users'],['issues','议题群聊','chat'],['deliveries','交付记录','file'],['settings','设置与占用','layers']].map(([page,label,ico]) => `<button data-action="nav" data-page="${page}" class="${ui.page === page ? 'active' : ''}" title="${label}" ${ui.page === page ? 'aria-current="page"' : ''}>${icon(ico)}<span>${label}</span>${page === 'issues' ? `<span data-region="issues-badge">${(openCount || mentionTotal) ? `<b class="count${mentionTotal ? ' mention' : ''}"${mentionTotal ? ` title="${mentionTotal} 条提到你的未读消息"` : ''}>${mentionTotal ? `@${mentionTotal}` : openCount}</b>` : ''}</span>` : ''}</button>`).join('')}<button data-action="private-desk" ${ui.page === 'private' ? 'class="active" aria-current="page"' : ''} title="${privateDeskLabel}" aria-label="${privateDeskLabel}">${icon("link")}<span>${privateDeskLabel}</span><span data-region="private-badge">${privateBadge()}</span></button></nav><div class="projects"><span class="eyebrow">${globalPage ? '项目列表' : '当前项目'}</span>${state.projects.map(project => `<div class="project-row"><button class="project-link ${!globalPage && p.id === project.id ? 'active' : ''}" data-action="project" data-project="${project.id}" title="${esc(project.title)}">${icon(project.discussion?'chat':'folder')}<span>${esc(project.title)}</span>${project.demo ? '<small class="demo-dot">演示</small>' : ''}</button>${globalPage || project.demo ? '' : `<button class="project-remove" data-action="project-retire" data-project="${project.id}" title="把这条项目记录移入回收区（可恢复）" aria-label="移入回收区">${icon('archive')}</button>`}</div>`).join('')}</div><div class="sidebar-bottom"><button class="new-project" data-action="new-project" title="新建任务">${icon('plus')}新建任务</button><button class="new-project new-discussion" data-action="new-discussion">${icon('chat')}新建讨论群聊</button><div class="local-status"><i class="dot${ui.offline ? ' off' : ''}"></i><span data-sync-sidebar>${ui.offline ? '连接中断 · 正在重连' : `${esc(syncStatusText())} · 自动保存`}</span></div></div></aside><div class="shell"><header class="topbar"><span class="topbar-title">多 Agent 协作台</span>${globalPage ? '<span class="top-divider"></span><span class="global-context">全局管理</span><span class="spacer"></span>' : `<div class="header-slot" data-region="header">${projectHeader(p)}</div>`}<span class="sync-pill${ui.offline ? ' is-offline' : ''}" data-region="sync-status" title="实时同步状态"><i class="dot${ui.offline ? ' off' : ''}" aria-hidden="true"></i><span data-sync-text>${esc(syncStatusText())}</span></span><span class="alert-bell-slot" data-region="alert-bell">${renderAlertBell(alerts, { icon, esc })}</span><span class="user"><span class="avatar-user">我</span><span>${globalPage ? '我' : '我 · 群主'}</span></span></header>${ui.offline ? '<div class="offline-banner">暂时无法连接本地服务。页面内容为上次保存的数据，正在尝试恢复连接。</div>' : ''}<div class="main-frame"><main class="canvas">${ui.page === 'private' ? privateDeskPage() : ui.page === 'members' ? memberPage() : p.discussion && ui.page !== 'settings' ? discussionPage(p) : ui.page === 'issues' ? issuesPage(p) : ui.page === 'deliveries' ? deliveries(p) : ui.page === 'settings' ? settingsPage(p) : overview(p)}</main>${!globalPage && ui.chat ? chat(p) : ''}</div></div></div>`;
  }
  syncAlertPanel();
  if ($('.canvas')) $('.canvas').scrollTop = oldCanvas;
  const newChat = $('#chat-scroll');
  if (newChat) newChat.scrollTop = !scroll || scroll.bottom ? newChat.scrollHeight : scroll.top;
  if (focused) {
    const element = $(`[data-focus="${focused}"]`);
    if (element) {element.focus({preventScroll:true}); if (selection) element.setSelectionRange(...selection);}
  }
}

const modal = $('#modal');
let modalSubmit;
function closeModal() { modal.close(); modalSubmit = null; delete modal.dataset.connectionAgent; delete modal.dataset.connectionLoading; }
function openModal(title, content, submit = null, compact = false) {
  modal.dataset.compact = String(compact);
  if (modal.open) modal.close();
  delete modal.dataset.connectionAgent;
  delete modal.dataset.connectionLoading;
  modal.innerHTML = `<header class="modal-head"><h2 id="modal-title">${esc(title)}</h2><button type="button" class="icon-btn" data-action="close-modal" aria-label="关闭">${icon('close')}</button></header><div class="modal-content">${submit ? '<form id="modal-form" class="form-grid">' : ''}${content}${submit ? '<div class="form-error" id="form-error" hidden></div></form>' : ''}</div>`;
  const footer = modal.querySelector('#modal-form > .form-actions');
  if (footer) {
    const form = footer.parentElement;
    const body = document.createElement('div');
    body.className = 'form-grid modal-fields';
    form.className = 'modal-layout';
    const error = form.querySelector('#form-error');
    for (const child of [...form.childNodes]) {
      if (child !== footer && child !== error) body.append(child);
    }
    form.replaceChildren(body, error, footer);
  }
  modalSubmit = submit;
  modal.showModal();
}
const formActions = (label = '保存', extra = '') => `<div class="form-actions">${extra}${btn('close-modal','取消')}<button type="submit" class="btn primary">${label}</button></div>`;
const field = (label, input, help = '') => `<label class="field">${label}${input}${help ? `<span>${help}</span>` : ''}</label>`;
const input = (fieldName, placeholder = '', value = '', extra = '') => `<input class="input" name="${fieldName}" placeholder="${esc(placeholder)}" value="${esc(value)}" ${extra}>`;
const textarea = (fieldName, placeholder = '', value = '', extra = '') => `<textarea class="input" name="${fieldName}" placeholder="${esc(placeholder)}" ${extra}>${esc(value)}</textarea>`;
const selectAgent = (fieldName, selected) => `<select class="input" name="${fieldName}">${agentOptions(selected)}</select>`;
const assignmentFields = assignments => Object.entries(roles).map(([role,label]) => field(label,selectAgent(role,assignments[role]))).join('');
const defaultAssignments = {planner:'codex',executor:'deepseek',reporter:'codex'};

async function projectModelCatalog(agentId) {
  if (member(agentId)?.app === 'antigravity') {
    return request('/api/native/antigravity/models',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:'{}'});
  }
  return nativeCommand(agentId,'model-catalog',null,null);
}

function projectEffortField(id, model, saved) {
  const efforts = model?.efforts || (saved?.reasoningEffort ? [saved.reasoningEffort] : []);
  if (!efforts.length) return '';
  const inherited = model?.effortDefault ? '原应用默认 · ' + model.effortDefault : '原应用默认';
  return `<label class="field">思考深度<select data-project-effort="${esc(id)}" class="input"><option value="">${esc(inherited)}</option>${efforts.map(e=>`<option value="${esc(e)}"${saved?.reasoningEffort===e?' selected':''}>${esc(e)}</option>`).join('')}</select></label>`;
}

function openModelForm(title, fields, submitLabel, memberIds, initial, submit, loadCatalog = projectModelCatalog) {
  const catalog = new Map();
  const picks = new Map(Object.entries(initial || {}).map(([id,selection]) => [id,{...selection}]));
  openModal(title,fields + '<div id="project-models" class="project-models"></div>' + formActions(submitLabel), async form => {
    const ids = [...new Set(memberIds(form))];
    const models = Object.fromEntries(ids.filter(id=>picks.has(id)).map(id=>[id,picks.get(id)]));
    await submit(new FormData(form),models);
  });
  const form = document.getElementById('modal-form');
  if (!form) return;
  const slot = form.querySelector('#project-models');
  const key = m => JSON.stringify([m.provider || '', m.model]);
  function draw() {
    const ids = [...new Set(memberIds(form))].filter(id=>member(id));
    slot.innerHTML = ids.length ? '<h3>成员模型</h3>' + ids.map(id => {
      const entry = catalog.get(id);
      const saved = picks.get(id);
      const choices = [...(entry?.models || [])];
      if (saved && !choices.some(m=>key(m)===key(saved))) choices.unshift(saved);
      const effortControl = saved ? projectEffortField(id, choices.find(m=>key(m)===key(saved)), saved) : '';
      return `<div class="project-model-card"><div class="row">${appIcon(id,true)}<strong>${esc(name(id))}</strong></div><div class="model-controls"><label><span>模型</span><select aria-label="${esc(name(id))} 的模型" class="input" data-project-model="${esc(id)}"><option value="">沿用原生会话模型</option>${choices.map(m=>`<option value="${esc(key(m))}" ${saved && key(m)===key(saved)?'selected':''}>${esc(m.label || m.model)}${m.label && m.label!==m.model?' · '+esc(m.model):''}</option>`).join('')}</select></label><button type="button" class="btn" data-model-catalog="${esc(id)}" ${entry?.loading?'disabled':''}>${entry?.loading?'读取中…':'读取模型列表'}</button></div>${effortControl}${entry?.error?`<small role="status">${esc(entry.error)}</small>`:''}</div>`;
    }).join('') : '';
  }
  form.addEventListener('change',event => {
    const select = event.target;
    if (select.dataset.projectModel) {
      const id = select.dataset.projectModel;
      if (select.value) {
        const [provider,model] = JSON.parse(select.value);
        picks.set(id,{provider,model});
      } else picks.delete(id);
      draw();
      [...slot.querySelectorAll('[data-project-model]')].find(el=>el.dataset.projectModel===id)?.focus();
    } else if (select.dataset.projectEffort) {
      const model = picks.get(select.dataset.projectEffort);
      if (model && select.value) model.reasoningEffort = select.value;
      else if (model) delete model.reasoningEffort;
    } else if (select.matches('[name="planner"],[name="executor"],[name="reporter"],[name="discussion_member"]')) draw();
  });
  slot.addEventListener('click',async event => {
    const id = event.target.closest('[data-model-catalog]')?.dataset.modelCatalog;
    if (!id || catalog.get(id)?.loading) return;
    catalog.set(id,{loading:true}); draw();
    try {
      const {models} = await loadCatalog(id);
      if (!models?.length) throw new Error('原应用未返回可用模型。');
      catalog.set(id,{models});
    } catch (error) { catalog.set(id,{error:error.message}); }
    if (form.isConnected) draw();
  });
  draw();
}

const roleMembers = form => Object.keys(roles).map(role=>form.elements.namedItem(role)?.value).filter(Boolean);
const assignmentsFrom = fields => Object.fromEntries(Object.keys(roles).map(role=>[role,fields.get(role)]));
const setupNotice = project => Object.entries(project.session_setup || {}).map(([id,status])=>name(id)+'：'+status).join('；');

function workspaceField(value = '') {
  return `<label class="field">本地工作区 <div class="workspace-chooser">${input('workspace','选择文件夹或填写完整本地路径',value,'required maxlength="1000"')}${btn('choose-workspace','选择或新建','folder')}</div><span>每个任务必须绑定一个文件夹。系统选择器中也可以新建文件夹。</span></label><label class="checkbox-label"><input type="checkbox" name="create_workspace">路径不存在时，创建此文件夹</label>`;
}
async function chooseWorkspace() {
  const field=$('#modal input[name="workspace"]');
  if (window.pywebview?.api?.choose_workspace) {
    const path=await window.pywebview.api.choose_workspace();
    if(path && field?.isConnected) field.value=path;
  } else {toast('桌面版可直接选择或新建文件夹；浏览器预览请填写本地绝对路径。');field?.focus();}
}
function setWorkspace() {
  openModal('指定任务工作区',`${workspaceField()}${formActions('绑定工作区')}`,async form => {
    const f=new FormData(form);
    await mutate('workspace_set',{workspace:f.get('workspace'),create_workspace:f.has('create_workspace')});
    closeModal();toast('工作区已绑定。');
  });
}
function newProject() {
  const project = current();
  openModelForm('新建任务', `${field('任务名称',input('title','例如：制作个人项目主页','','required maxlength="100"'))}${field('任务目标',textarea('goal','希望完成什么？交付时应该满足哪些条件？','','required maxlength="6000"'))}${workspaceField()}${assignmentFields(project.demo || project.discussion ? defaultAssignments : project.assignments)}`, '创建任务', roleMembers, {}, async (f,models) => {
    const p = await mutate('project_create',{title:f.get('title'),goal:f.get('goal'),workspace:f.get('workspace'),create_workspace:f.has('create_workspace'),assignments:assignmentsFrom(f),models,order:{mode:'roundtable',moderator:'planner',max_rounds:3}});
    closeModal(); chooseProject(p.id); toast('任务已创建（默认启用圆桌讨论秩序）。添加工作板块后可以派发。');
  });
}
function newDiscussion() {
  const fields = `${field('群聊名称（选填）',input('title','例如：复刻参考界面','','maxlength="100"'))}${field('需求或参考案例',textarea('goal','描述需求，或贴入案例链接并说明想复刻哪些部分。','','required maxlength="6000"'))}<fieldset class="session-picker"><legend>邀请讨论成员</legend><div class="check-group">${state.agents.map(a=>`<label class="checkbox-label"><input type="checkbox" name="discussion_member" value="${esc(a.id)}">${appIcon(a.id,true)}${esc(a.name)}</label>`).join('')}</div></fieldset><div id="discussion-antigravity" class="project-model-card" hidden><strong>Antigravity 对话</strong><small>选择已有对话，讨论群会沿用它的工作区并自动绑定。其他成员新建的讨论会话也会使用这个目录。</small><div class="row">${btn('load-discussion-antigravity','读取已有 Antigravity 对话','chat')}</div><div id="discussion-antigravity-sessions" aria-live="polite"></div></div><details><summary>手动指定工作区（选填）</summary>${field('本地文件夹',input('discussion_workspace','填写已有文件夹的绝对路径'),'未选择已有对话且此处留空时，面板会创建讨论专用目录。')}</details>`;
  openModelForm('新建讨论群聊',fields,'创建讨论',form=>new FormData(form).getAll('discussion_member'),{},async (f,models)=>{
    const members = f.getAll('discussion_member');
    const session = members.includes('antigravity') ? f.get('antigravity_session') : null;
    const p = await mutate('discussion_create',{title:f.get('title'),goal:f.get('goal'),members,workspace:f.get('discussion_workspace'),antigravity_session:session,models});
    closeModal(); chooseProject(p.id); openProjectChat(); toast(setupNotice(p) || '讨论已创建。');
  });
  const form = document.getElementById('modal-form');
  const native = form?.querySelector('input[name="discussion_member"][value="antigravity"]');
  if (native) native.addEventListener('change',()=> {
    form.querySelector('#discussion-antigravity').hidden = !native.checked;
    if (!native.checked) {
      const select = form.elements.namedItem('antigravity_session');
      if (select) select.value = '';
      form.elements.namedItem('discussion_workspace').disabled = false;
    }
  });
}
async function loadDiscussionAntigravity(button) {
  const form = button.closest('form');
  const target = form.querySelector('#discussion-antigravity-sessions');
  const workspace = form.elements.namedItem('discussion_workspace');
  const previous = form.elements.namedItem('antigravity_session')?.value;
  button.disabled = true;
  workspace.disabled = false;
  target.textContent = '正在读取 Antigravity 对话…';
  try {
    const {sessions} = await request('/api/native/antigravity/sessions');
    if (!target.isConnected) return;
    const bound = new Set((state.runtime?.bindings || []).map(b=>b.session));
    const available = sessions.filter(s=>s.workspace && !bound.has(s.id));
    if (!available.length) {
      target.textContent = '当前没有可用的对话。已绑定其他项目的对话会保留给原项目。';
      return;
    }
    target.innerHTML = field('已有对话',`<select class="input" name="antigravity_session"><option value="">稍后绑定</option>${available.map(s=>`<option value="${esc(s.id)}">${esc(sessionTitle(s))} · ${esc(s.workspace)}</option>`).join('')}</select>`);
    const select = form.elements.namedItem('antigravity_session');
    if (available.some(s=>s.id===previous)) { select.value = previous; workspace.disabled = true; }
    select.addEventListener('change',()=> {
      workspace.disabled = Boolean(select.value);
    });
  } catch (error) {
    if (target.isConnected) target.textContent = error.message;
  } finally { button.disabled = false; }
}
function confirmDiscussion() {
  const p = current();
  const [first, second=first, third=first] = p.discussion_members;
  const defaults = {planner:first, executor:second, reporter:third};
  const workspace = /[\\/]discussions[\\/]project_[a-f0-9]+$/i.test(p.workspace) ? '' : p.workspace;
  const fields = `${field('项目名称',input('title','',p.title,'required maxlength="100"'))}${field('最终方案与交付标准',textarea('goal','填写讨论后确认的方案、范围与验收标准。','','required maxlength="6000"'))}${field('首个工作板块',input('task_title','例如：实现已确认的首版方案','','required maxlength="150"'))}${workspaceField(workspace)}${assignmentFields(defaults)}`;
  openModelForm('确认方案并立项',fields,'确认并开始执行',roleMembers,p.models,async (f,models)=>{
    const result = await mutate('discussion_confirm',{project_id:p.id,title:f.get('title'),goal:f.get('goal'),task_title:f.get('task_title'),workspace:f.get('workspace'),create_workspace:f.has('create_workspace'),assignments:assignmentsFrom(f),models});
    closeModal(); ui.page='overview'; openProjectChat(); toast(setupNotice(result) || '已立项，首个板块已派发。');
  });
}

function discussionPage(p) {
  const cards = p.discussion_members.map(id=> {
    const a = member(id);
    return `<article class="member-card"><div class="row">${appIcon(id)}<strong>${esc(a.name)}</strong></div><div class="native-binding">${nativeInfo(p,a)}${btn('bind-native','绑定原生会话','link','',`data-agent="${esc(id)}"`)}</div><div class="member-footer">${presence(a)}${btn('connect','接入','link','',`data-agent="${esc(id)}"`)}</div></article>`;
  }).join('');
  return `<section class="discussion-page"><div class="row between wrap"><h1>${esc(p.title)}</h1>${p.closed?'':btn('confirm-discussion','确认方案并立项','check','primary')}</div><p class="discussion-goal">${esc(p.goal)}</p><div class="row wrap">${btn('open-project-chat','打开讨论群聊','chat')}${badge('立项前讨论')}</div><details class="discussion-workspace"><summary>讨论会话工作区</summary><code>${esc(p.workspace)}</code></details><div class="member-grid">${cards}</div></section>`;
}
function assign() {
  openModal('调整成员分工',`<p class="modal-lead">一个成员可以兼任多项职责。这里调整任务角色；已派发板块仍归原执行负责人。切换审核负责人会保留待审核材料；已有连接会复用，连接暂不可用时显示等待，不会重复执行原任务。</p>${assignmentFields(current().assignments)}${formActions()}`,async form => {
    const a = Object.fromEntries(new FormData(form));
    await mutate('assign',{assignments:a}); closeModal(); toast('分工已保存，并写入成员信箱。');
  });
}
function newTask(t = null) {
  const existingSteps = (t?.steps || []).map(s => s.label).join('\n');
  openModal(t ? '编辑工作板块' : '添加工作板块',`${field('板块名称',input('title','例如：接口与数据层',t?.title,'required maxlength="150"'))}${field('负责人',selectAgent('owner',t?.owner || current().assignments.executor))}${field('验收条件',textarea('acceptance','要交付哪些文件或结果？需要哪些检查依据？',t?.acceptance,'required maxlength="3000"'))}${field('子步骤清单（选填，每行一步，最多 12 项）',textarea('steps','例如：\n实现接口\n补充单元测试\n核对边界情况',existingSteps,'rows="3" maxlength="1600"'),'不填也可以；执行者在首次上报进展时可自行拆步。')}${formActions(t ? '保存修改' : '添加板块')}`,async form => {
    const values = Object.fromEntries(new FormData(form));
    const steps = String(values.steps || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    delete values.steps;
    const payload = {...values, ...(t ? {task_id:t.id, steps} : steps.length ? {steps} : {})};
    await mutate(t ? 'task_edit' : 'task_create', payload); closeModal(); toast('工作板块已保存。');
  });
}
function taskDetail(taskId) {
  const t = current().tasks.find(t => t.id === taskId);
  const phaseMap = {started:'已开工', step:'推进中', blocked:'报受阻', done:'准备提交核验'};
  const steps = Array.isArray(t.steps) ? t.steps : [];
  const stepsSection = steps.length
    ? `<h3>子步骤进度（${steps.filter(s => s.done).length}/${steps.length}）</h3><ul class="detail-steps">${steps.map(s => `<li class="${s.done ? 'done' : ''}"><span class="check-box${s.done ? ' checked' : ''}">${s.done ? icon('check') : ''}</span><span>${esc(s.label)}</span></li>`).join('')}</ul>`
    : '';
  const prog = t.progress;
  const progHistory = (prog?.history || []).slice().reverse();
  const progSection = prog
    ? `<h3>实时进展 · ${esc(phaseMap[prog.phase] || prog.phase || '更新')}</h3><div class="detail-progress${prog.phase === 'blocked' ? ' is-blocked' : ''}"><strong>${esc(prog.step || phaseMap[prog.phase] || '当前进展')}</strong><time>${esc(datetime(prog.updated))}</time>${prog.note ? `<p>${esc(prog.note)}</p>` : ''}</div>${progHistory.length > 1 ? `<details class="detail-progress-history"><summary>进展记录（${progHistory.length}）</summary>${progHistory.map(h => `<p><strong>${esc(phaseMap[h.phase] || h.phase)}</strong>${h.step ? ' · ' + esc(h.step) : ''} · <span class="muted">${esc(datetime(h.updated))}</span>${h.note ? '<br>' + esc(h.note) : ''}</p>`).join('')}</details>` : ''}`
    : '';
  openModal(t.title,`<div class="task-detail"><div class="row between"><span class="row small">${appIcon(t.owner,true)}${esc(name(t.owner))}</span>${badge(...statuses[t.status])}</div><h3>验收条件</h3><p>${esc(t.acceptance)}</p>${stepsSection}${progSection}${parallelTaskDetail(t)}<h3>成员汇报与检查结果</h3><p>${esc(t.evidence || '尚未提交。任务派发后，负责应用需要领取并汇报。')}</p><h3>核验依据</h3><p>${esc(t.review || '尚未核验')}</p>${t.review_history?.length ? `<details><summary>此前审核意见（仅供参考）</summary>${t.review_history.map(r=>`<p><strong>${esc(name(r.actor))}</strong> · ${esc(datetime(r.created))}</p><p>${esc(r.evidence)}</p>`).join('')}</details>` : ''}${t.status === 'review' ? `<div class="row wrap">${btn('accept-task','核验通过','check','primary',`data-task="${t.id}"`)}${btn('reject-task','交回返修','edit','',`data-task="${t.id}"`)}</div>` : !t.dispatched ? btn('edit-task','编辑板块','edit','',`data-task="${t.id}"`) : ''}</div>`);
}
function parallelTaskDetail(task) {
  const p = current();
  const worker = parallelWorkers(p).find(w => w.task === task.id);
  if (!worker) return '';
  const activity = (state.runtime?.activity || []).filter(e => worker.session && e.session === worker.session && e.agent === worker.agent);
  const retry = !p.closed && !p.paused && task.status === 'queued' && ['blocked','uncertain'].includes(worker.status)
    && (worker.status !== 'uncertain' || worker.session);
  return `<h3>原生工作会话 · ${esc(parallelLabel(worker,task))}</h3><p>${esc(worker.detail)}</p>
    ${worker.workspace ? `<p class="small"><code>${esc(worker.workspace)}</code></p>` : ''}
    ${worker.commit ? `<p class="small">提交 <code>${esc(worker.commit)}</code></p>` : ''}
    ${worker.session ? `<details><summary>会话记录</summary><p><code>${esc(worker.session)}</code></p>
      ${activity.map(e => `<p><strong>${esc(e.type)}</strong> · ${esc(datetime(e.created))}<br>${esc(String(e.data?.text || e.data?.name || e.data?.reason?.kind || '').slice(0,2000))}</p>`).join('') || '<p>暂无原生活动</p>'}</details>` : ''}
    ${retry ? btn('parallel-retry','安排续跑','play','ghost',`data-task="${task.id}"`) : ''}`;
}
function configureParallel() {
  const p = current(), config = p.parallel_execution || {};
  openModal('执行岗位 · 并行执行', `<p>每个工作板块使用独立 Git 工作区和可续跑的原生会话，执行主会话负责安排。</p>
    <label class="checkbox-label"><input type="checkbox" name="enabled" ${config.enabled ? 'checked' : ''}>启用并行执行</label>
    ${field('同时运行的工作会话', `<input name="limit" type="number" min="1" max="4" required value="${config.limit || 2}">`)}
    ${formActions('保存')}`, async form => {
    const values = new FormData(form);
    await mutate('parallel_configure',{enabled:values.has('enabled'),limit:Number(values.get('limit'))});
    closeModal();
  });
}
async function parallelOperation(operation, args = {}) {
  const result = await request('/api/runtime/parallel',{method:'POST',
    headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},
    body:JSON.stringify({project_id:current().id,operation,...args})});
  state.runtime = (await request('/api/state')).runtime;
  return result;
}
function parallelIntegration() {
  const p = current();
  const workers = parallelWorkers(p).filter(w => w.status === 'review' && p.tasks.some(t => t.id === w.task && t.status === 'done' && !t.archived));
  const previous = (state.runtime?.parallel_integrations || []).filter(item => item.project === p.id && item.status === 'ready');
  openModal('并行成果合入', `${p.parallel_summary ? `<p>${esc(p.parallel_summary)}</p>` : ''}
    ${workers.map(w => `<label class="checkbox-label"><input type="checkbox" name="task_ids" value="${esc(w.task)}">${esc(w.title)}</label>`).join('') || '<p>暂无通过核验的板块。</p>'}
    ${previous.map(item => btn('parallel-candidate','查看已有候选','layers','ghost',`data-candidate="${esc(item.id)}"`)).join('')}
    ${workers.length ? formActions('生成合入候选') : ''}`, workers.length ? async form => {
    const result = await parallelOperation('prepare',{task_ids:new FormData(form).getAll('task_ids')});
    showParallelCandidate(result);
  } : null);
}
function showParallelCandidate(candidate) {
  openModal(candidate.status === 'blocked' ? '合入候选受阻' : '确认合入项目分支',
    `<p>目标分支 <strong>${esc(candidate.branch)}</strong></p>
    <ol>${candidate.tasks.map(t=>`<li>${esc(t.title)} · <code>${esc(t.commit.slice(0,12))}</code></li>`).join('')}</ol>
    <pre>${esc(candidate.diff || candidate.detail || '')}</pre>
    ${candidate.status === 'ready' ? formActions('确认合入') : ''}`,candidate.status === 'ready' ? async () => {
    await parallelOperation('apply',{candidate_id:candidate.id,confirm:true});
    closeModal();
    render();
    toast('已合入项目分支。');
  } : null,true);
}
function acceptance(taskId, approved) {
  openModal(approved ? '确认核验通过' : '交回负责人返修', `${field('核验依据',textarea('evidence',approved ? '填写你实际检查过的结果、命令或交付依据。' : '填写具体未通过项与返修要求。','','required maxlength="10000"'))}${formActions(approved ? '确认通过' : '交回返修')}`,async form => {
    await mutate('accept',{task_id:taskId,approved,evidence:new FormData(form).get('evidence')}); closeModal(); toast(approved ? '核验依据已保存。' : '返修要求已进入负责人信箱。');
  });
}
function newIssue() {
  const p = current();
  openModal('发起议题',`${field('议题名称',input('title','一个具体问题或提案','','required maxlength="150"'))}${field('说明与依据',textarea('body','发生了什么？尝试过什么？希望谁提供帮助？','','required maxlength="10000"'))}${field('结束条件（置顶议程，选填）',input('done_when','例如：确认方案 A/B 后由我拍板','','maxlength="300"'),'填写后会在群聊顶部置顶为议程卡，唤醒时优先带给成员。')}<div class="columns">${field('讨论模式',`<select class="input" name="order_mode"><option value="roundtable" selected>圆桌轮流（推荐，按顺序依次唤醒）</option><option value="parallel">并行广播</option></select>`)}${field('主持人',`<select class="input" name="moderator"><option value="planner" selected>方案监督（${esc(name(p.assignments.planner))}）</option><option value="user">我自己</option></select>`)}</div><div class="field"><div class="small">邀请成员</div><div class="check-group">${state.agents.map(a => `<label class="checkbox-label"><input type="checkbox" name="members" value="${a.id}" ${Object.values(p.assignments).includes(a.id) ? 'checked' : ''}>${esc(a.name)}</label>`).join('')}</div></div><div class="field"><div class="small">暂停受影响的板块（可不选）</div><div class="check-group">${p.tasks.filter(t => t.status !== 'done').map(t => `<label class="checkbox-label"><input type="checkbox" name="tasks" value="${t.id}">${esc(t.title)}</label>`).join('') || '<span class="small muted">还没有工作板块</span>'}</div></div><label class="checkbox-label"><input type="checkbox" id="needs-decision" name="decision">需要用户选择方案</label><div id="decision-fields" class="stack" hidden><div class="columns">${field('方案 A',input('option_a','方案名称','','maxlength="150"'))}${field('方案 B',input('option_b','方案名称','','maxlength="150"'))}</div><div class="columns">${field('方案 A 的影响',textarea('detail_a','对范围、成本或交付的影响','','maxlength="2000"'))}${field('方案 B 的影响',textarea('detail_b','对范围、成本或交付的影响','','maxlength="2000"'))}</div></div>${formActions('创建议题')}`,async form => {
    const f = new FormData(form);
    const title = f.get('title');
    const members = f.getAll('members');
    const doneWhen = String(f.get('done_when') || '').trim();
    const order = {mode: f.get('order_mode') || 'roundtable', moderator: f.get('moderator') || 'planner', max_rounds: 3};
    const agenda = doneWhen ? {goal: title, ask: members, done_when: doneWhen} : null;
    const issue = await mutate('issue_create',{title,body:f.get('body'),members,task_ids:f.getAll('tasks'),options:f.has('decision') ? [{title:f.get('option_a'),detail:f.get('detail_a')},{title:f.get('option_b'),detail:f.get('detail_b')}] : [],order,...(agenda ? {agenda} : {})});
    closeModal(); openIssue(issue.id); toast('议题已创建，相关成员可从信箱读取。');
  });
}
function invite(issueId) {
  const i = current().issues.find(i => i.id === issueId);
  const remaining = state.agents.filter(a => !i.members.includes(a.id));
  if (!remaining.length) return toast('所有成员都已在这个议题中。');
  openModal('邀请成员',`${field('加入议题的成员',`<select class="input" name="agent_id">${remaining.map(a => `<option value="${a.id}">${esc(a.name)}</option>`).join('')}</select>`)}${formActions('邀请加入')}`,async form => {
    await mutate('invite',{issue_id:issueId,agent_id:new FormData(form).get('agent_id')}); closeModal(); toast('成员已加入议题。');
  });
}
function removeMember(issueId) {
  const i = current().issues.find(i => i.id === issueId);
  const project = current();
  // The supervisor runs the thread and the last member is the one who can still
  // answer, so neither is offered for removal.
  const removable = i.members.filter(a => a !== project.assignments.planner);
  if (removable.length < 1 || i.members.length <= 1) return toast('议题需要保留方案与监督成员，且至少一名成员。');
  openModal('移出议题',`${field('要从议题移出的成员',`<select class="input" name="agent_id">${removable.map(id => `<option value="${id}">${esc(name(id))}</option>`).join('')}</select>`)}
<p class="small muted">移出后该成员不能再在这个议题发言，已发过的消息保留。未派发的唤醒会被撤销，已经在原生应用里执行的不会被打断。</p>${formActions('移出')}`,async form => {
    await mutate('remove_member',{issue_id:issueId,agent_id:new FormData(form).get('agent_id')}); closeModal(); toast('成员已移出议题。');
  });
}
function supplement(issueId) {
  openModal('补充要求',`${field('给议题成员的补充说明',textarea('body','你希望补充的约束、问题或判断依据','','required maxlength="12000"'))}${formActions('发送到群聊')}`,async form => {
    await mutate('message',{issue_id:issueId,body:new FormData(form).get('body')}); closeModal(); openIssue(issueId); toast('补充要求已保存到群聊。');
  });
}
async function connectionRequest(path, body) {
  return request(`/api/connection/${path}`,{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify(body)});
}
let connectionPlan;
async function connect(agentId, remove = false) {
  showConnections();
  const a = member(agentId);
  openModal(remove ? '撤销应用接入' : `连接 ${a.name}`, '<p class="modal-lead">正在自动检测应用配置…</p>');
  const loadingId=String(performance.now());modal.dataset.connectionLoading=loadingId;
  try {
    connectionPlan = await connectionRequest('prepare',{agent_id:agentId,remove});
    if (!modal.open || modal.dataset.connectionLoading!==loadingId) return;
    const config = await request(`/api/config?agent=${encodeURIComponent(agentId)}`);
    openModal(remove ? '撤销应用接入' : `连接 ${a.name}`,`<div class="connect-identity">${appIcon(a.id)}<div><strong>${esc(a.name)}</strong><p>${connectionPlan.detected ? '已检测到本机应用配置' : '将为应用建立接入配置'}</p></div></div><div class="connect-stages"><span class="done">① 检测应用</span><span class="line"></span><span>② 你的授权</span><span class="line"></span><span>③ 应用确认</span></div><p class="modal-lead">${remove ? '移除此成员的协作入口。其他插件和工具配置会保留，并备份当前配置。' : '允许此成员通过本地协作工具参与任务。面板会自动完成配置，你无需复制代码或填写参数。'}</p>${remove ? '' : `<div class="permissions">${connectionPlan.permissions.map((line,j) => `<div class="permission">${icon(['tasks','chat','link'][j])}<span>${esc(line)}</span></div>`).join('')}</div>`}${!remove && a.app!=='codex' && connectionPlan.launch_available ? '<label class="checkbox-label launch-consent"><input type="checkbox" id="launch-after-connect" checked>配置后打开对应的本地应用</label>' : ''}<button type="button" class="btn primary full" data-action="authorize-connect">${icon(remove ? 'close' : 'link')}${remove ? '确认撤销接入' : a.setup?.configured ? '授权更新连接' : '授权并连接'}</button><p class="connect-foot">${esc(connectionPlan.notice)}</p>${a.setup?.configured && !remove ? btn('disconnect','撤销此成员接入','','ghost full',`data-agent="${a.id}"`) : ''}<details class="advanced"><summary>高级详情</summary><p class="config-path">配置位置：${esc(connectionPlan.path)}</p><pre class="config" id="bridge-config">${esc(JSON.stringify(config,null,2))}</pre><div class="row">${btn('copy-config','复制配置参考','copy')}${btn('copy-kickoff','复制会话说明','file','',`data-agent="${a.id}"`)}</div></details>`);
    modal.dataset.connectionAgent=agentId;
  } catch(error) {
    if (modal.open && modal.dataset.connectionLoading===loadingId) openModal('暂时无法自动接入',`<p class="modal-lead">${esc(error.message)}</p><div class="form-actions">${btn('close-modal','知道了')}</div>`);
  }
}
async function authorizeConnect(el) {
  if (!connectionPlan) return;
  const launch=!!$('#launch-after-connect')?.checked;
  el.disabled=true;el.textContent='正在配置，请稍候…';
  try {
    const result=await connectionRequest('commit',{plan_id:connectionPlan.plan_id,consent:true});
    let opened=false;
    let launchNotice='';
    if(result.configured && launch) {
      try {
        const openedResult=await request('/api/application/open',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({agent_id:result.agent_id})});
        opened=openedResult.opened;
        if(!opened) launchNotice=openedResult.notice || '请手动打开原应用。';
      } catch(error) {launchNotice=error.message;}
    }
    state=await request('/api/state');render();
    openModal(result.configured ? '接入状态' : '已撤销接入',`<div class="connect-result">${icon('check')}<h3 id="connection-status">${result.configured ? '配置已写入，等待原应用加载工具' : '接入配置已撤销'}</h3><p>${result.configured ? (opened ? '已请求打开本地应用。' : '')+'请在原应用重新加载协作工具。可在私密工单或项目内选择工作会话。' : '此成员已停止通过面板接收和提交工作。应用重新加载后移除工具。'}</p>${launchNotice?`<p class="native-error" role="status">${esc(launchNotice)}</p>`:''}${btn('close-modal','完成','','primary')}</div>`);
    if(result.configured) {
      modal.dataset.connectionAgent=result.agent_id;
    }
  } catch(error) {
    toast(error.message,true);el.disabled=false;el.textContent='重新授权';
  }
}

function agentForm(agentId) {
  const a = agentId ? member(agentId) : null;
  openModal(a ? '编辑成员' : '添加成员',`${field('成员名称',input('name','例如：Codex · 代码审核',a?.name,'required maxlength="60"'))}${field('所属应用',`<select class="input" name="app" ${a ? 'disabled' : ''}>${Object.entries(apps).map(([id,app]) => `<option value="${id}" ${a?.app === id ? 'selected' : ''}>${esc(app.name)}</option>`).join('')}</select>`,'使用所属应用的图标。同一应用可以登记多个成员。')}${formActions()}`,async form => {
    const f = new FormData(form);
    await mutate('agent_save',{id:a?.id,name:f.get('name'),app:a?.app || f.get('app')}); closeModal(); toast('成员已保存。');
  });
}
function pause() {
  const p = current();
  if (p.paused) return mutate('pause',{paused:false}).then(() => toast('已恢复派发，并通知任务成员。'));
  openModal('暂停当前任务',`<p class="modal-lead">暂停派发新工作，并向此任务的成员发送暂停通知。已在其他应用中运行的操作，需要对应会话读取通知后配合停止；此按钮不会强制关闭应用。</p>${formActions('暂停并通知成员')}`,async () => {
    await mutate('pause',{paused:true}); closeModal(); toast('已暂停派发，成员信箱中已加入暂停通知。');
  });
}
function saveChat() {
  localStorage.setItem('relay.chat', ui.chat ? '1' : '0');
  localStorage.setItem('relay.chatMode', ui.chatMode);
  localStorage.setItem('relay.issue', ui.issue || '');
}
function chooseProject(id) {
  ui.project = id; ui.issue = null; ui.chat = false; ui.page = 'overview';
  ui.boardMember = 'all'; ui.timelineActor = 'all';
  if (current()?.discussion) { ui.chat=true; ui.chatMode='project'; }
  localStorage.setItem('relay.project',id); saveChat(); render();
  if ($('.canvas')) $('.canvas').scrollTop = 0;
}
function openIssue(id) {
  ui.issue = id; ui.chatMode = 'issue'; ui.chat = true; saveChat(); render();
  if ($('#chat-scroll')) $('#chat-scroll').scrollTop = $('#chat-scroll').scrollHeight;
  // Only what is actually on screen is cleared; a mention above the fold stays
  // unread until the user scrolls to it.
  settleMentions();
}
// Clear the mentions the user can actually see in the open thread.
//
// Opening a thread is not reading it: the count must survive a refresh for
// everything that was never scrolled into view, and each issue keeps its own.
let settling = false;
async function settleMentions() {
  if (isGlobalPage()) return;
  const p = current(); const t = currentThread(p);
  if (!p || !t || !ui.chat || settling) return;
  // A background tab, or a thread that is not the open one, must not clear a
  // notice: the user did not see it. Both are checked before any DOM geometry.
  if (document.visibilityState === 'hidden' || !document.hasFocus()) return;
  if (currentThreadId() !== t.id) return;
  const key = t.mode === 'project' ? 'project' : t.id;
  if (!mentionCount(p, key)) return;
  const scroller = $('#chat-scroll');
  if (!scroller) return;
  const box = scroller.getBoundingClientRect();
  if (!box.height) return;
  // Each message is checked on its own, so a partly scrolled list clears only the
  // mentions that are really inside the viewport.
  const visible = [...scroller.querySelectorAll('[data-mentions-user]')]
    .filter(node => {
      const rect = node.getBoundingClientRect();
      return rect.height > 0 && rect.bottom > box.top && rect.top < box.bottom;
    })
    .map(node => node.dataset.message);
  if (!visible.length) return;
  settling = true;
  try {
    await request('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},
      body:JSON.stringify({action:'mentions_read',args:{project_id:p.id,issue_id:t.mode==='project'?null:t.id,message_ids:visible}})});
  } catch { /* a failed clear must not hide the dot; the next view retries. */ }
  finally { settling = false; }
}
// The open thread's identity, so a stale scroll event cannot clear another one.
function currentThreadId() {
  if (!ui.chat) return null;
  return ui.chatMode === 'project' ? 'project' : (ui.issue || null);
}
function openProjectChat() {
  ui.chatMode = 'project'; ui.chat = true; saveChat(); render();
  if ($('#chat-scroll')) $('#chat-scroll').scrollTop = $('#chat-scroll').scrollHeight;
  settleMentions();
}
// Jump from a red dot straight to the newest message addressed to the user.
function openMention(issueId) {
  openIssue(issueId);
  const scroller = $('#chat-scroll');
  if (!scroller) return;
  const nodes = [...scroller.querySelectorAll('[data-mentions-user]')];
  const target = nodes[nodes.length - 1];
  if (!target) return;
  target.scrollIntoView({block:'center'});
  target.classList.add('mention-flash');
  setTimeout(() => target.classList.remove('mention-flash'), 1600);
  settleMentions();
}
async function copy(value) {
  try {await navigator.clipboard.writeText(value);toast('已复制。');}
  catch {openModal('复制内容',`<p class="modal-lead">浏览器没有授予剪贴板权限，请选中下方内容手动复制。</p><textarea class="input" rows="12" readonly>${esc(value)}</textarea>`);}
}
async function sendMessage() {
  const t = currentThread();
  if (ui.submitting || !t) return;
  const body = (ui.drafts[t.id] || '').trim();
  const files = ui.files[t.id] || [];
  if (!body && !files.length) return toast('先写一条消息，或添加附件。');
  if (t.locked) return toast('任务已结束，群聊为只读记录。');
  ui.submitting = true;
  try {
    const stance = ui.stance[t.id] || undefined;
    const reply_to = ui.replyTo[t.id] || undefined;
    const message = {body:body || '分享了附件',attachments:files,...(stance ? {stance} : {}),...(reply_to ? {reply_to} : {})};
    if (t.mode === 'project') await mutate('project_message',message);
    else await mutate('message',{issue_id:t.id,...message});
    ui.drafts[t.id] = ''; ui.files[t.id] = []; delete ui.replyTo[t.id]; delete ui.stance[t.id]; saveChat(); render();
  } finally {ui.submitting = false; render();}
}
async function recordRecycle(kind,itemId,issueId){
  const label={task:'工作板块',issue:'议题',project_message:'群聊消息',issue_message:'议题消息'}[kind]||'记录';
  openModal(`回收${label}`,`<p class="modal-lead">${label}会移入记录回收区，随时可以恢复。原始内容不会被删除，导出与历史记录仍保留这条操作。</p>${kind==='issue'?'<p class="small muted">回收议题会解除它对关联板块的阻塞；若还有其它未解决议题，板块仍保持受议题影响。</p>':''}${kind==='task'?'<p class="small muted">只有待派发、已撤销或已验收的板块可以回收。</p>':''}${formActions('确认回收')}`,async () => {
    await mutate('record_archive',{kind,item_id:itemId,...(issueId?{issue_id:issueId}:{})});
    closeModal();toast(`${label}已移入回收区，可在「记录回收区」恢复。`);
  });
}
async function recordRestore(kind,itemId,issueId){
  await mutate('record_restore',{kind,item_id:itemId,...(issueId?{issue_id:issueId}:{})});
  toast('已恢复。');
}
function recordBin(){
  const p=current();
  const tasks=p.tasks.filter(t=>t.archived);
  const issues=p.issues.filter(i=>i.archived);
  const projectMsgs=(p.chat||[]).filter(m=>m.archived);
  const issueMsgs=p.issues.flatMap(i=>(i.messages||[]).filter(m=>m.archived).map(m=>({...m,issueId:i.id,issueTitle:i.title})));
  const row=(kind,item,label,extra='')=>`<div class="cleanup-item"><span class="grow"><strong>${esc(label)}</strong><br><span class="small muted">${esc(item.archived_at?datetime(item.archived_at):'')}${extra?` · ${esc(extra)}`:''}</span></span>${btn('record-restore','恢复','arrow','ghost',`data-kind="${kind}" data-item="${item.id}"${item.issueId?` data-issue="${item.issueId}"`:''}`)}</div>`;
  const section=(title,rows,empty)=>`<h3>${title}（${rows.length}）</h3><div class="cleanup-list">${rows.join('')||`<div class="no-decision">${empty}</div>`}</div>`;
  openModal('记录回收区',`<p class="modal-lead">这里只列出被回收的消息、议题和板块。恢复后会重新出现在原位置；议题恢复会重新阻塞它关联的板块。</p>`
    +section('群聊消息',projectMsgs.map(m=>row('project_message',m,m.body.slice(0,60))),'没有回收的群聊消息。')
    +section('议题消息',issueMsgs.map(m=>row('issue_message',m,m.body.slice(0,60),m.issueTitle)),'没有回收的议题消息。')
    +section('议题',issues.map(i=>row('issue',i,i.title,i.status==='open'?'曾未解决':'已解决')),'没有回收的议题。')
    +section('工作板块',tasks.map(t=>row('task',t,t.title,t.status)),'没有回收的工作板块。'));
}
function stageMeta(s) {
  const who = s.status === 'submitted' ? `${esc(name(s.actor || s.requested_by))} · ${esc(datetime(s.submitted))}` : `等待 ${esc(name(current().assignments.reporter))} 汇总 · ${esc(datetime(s.requested))}`;
  return `<div class="row small muted">${appIcon(s.actor || s.requested_by,true)}${who}${s.self_submitted ? ' · 监督自行提交' : ''}</div>`;
}
function stageBody(s) {
  return s.body ? `<pre>${esc(s.body)}</pre>` : '<p class="page-lead">这一阶段的汇总还没有正文。</p>';
}
// The rail lists recent titles only; a stage summary is a deliverable, so its
// text and the whole history must be openable without reading the project record.
function openStage(stageId) {
  const p = current();
  const s = (p.stages || []).find(s => s.id === stageId);
  if (!s) return toast('找不到这条阶段汇总，请刷新。', true);
  openModal(`阶段汇总 · ${s.title || '已验收板块'}`, `<div class="small muted">第 ${s.revision} 版 · 涉及 ${(s.task_ids || []).length} 个板块</div>${stageMeta(s)}${stageBody(s)}`);
}
// All reports for this project, oldest first, with the text each one carried.
function openReports() {
  const p = current();
  const list = (p?.reports || []);
  const rows = list.map(r => `<article class="report-item"><div class="row"><strong>${esc(r.requested_by === 'user' ? '我' : name(r.requested_by))} 请求 · ${datetime(r.requested)}</strong>${badge(r.status === 'submitted' ? '已完成' : r.status, r.status === 'submitted' ? 'green' : 'blue')}</div>
    <div class="report-note">${esc(r.status === 'submitted' ? '提交 ' + datetime(r.submitted) + ' · 覆盖到事件 #' + (r.covered_to ?? '—') : (r.status === 'failed' ? (r.error || '生成失败') : '尚未生成'))}</div>
    ${r.body ? `<pre class="report-body">${esc(r.body)}</pre>` : ''}</article>`).join('');
  openModal('跟进汇报历史', list.length ? rows : '<p class="empty">还没有生成过跟进汇报。</p>' + '');
}
function openStages() {
  const p = current();
  const stages = p.stages || [];
  const summarised = new Set(stages.filter(s => s.status === 'submitted').map(s => s.issue_id));
  const pending = p.issues.filter(i => !i.archived && i.status !== 'open' && !summarised.has(i.id));
  const rows = stages.length
    ? stages.slice().reverse().map(s => `<article class="delivery-panel"><div class="row between"><h2>${esc(s.title || '已验收板块')}</h2>${s.status === 'submitted' ? badge('已提交','green','check') : badge('等待汇总','blue','clock')}</div><div class="small muted">第 ${s.revision} 版 · 涉及 ${(s.task_ids || []).length} 个板块</div>${stageMeta(s)}${stageBody(s)}</article>`).join('')
    : '<p class="page-lead">还没有阶段汇总。监督判断某一议题或一组板块完成时，可以只汇总这一段。</p>';
  const gap = pending.length
    ? `<div class="no-decision">${icon('info')}已解决但还没有阶段汇总的议题：${pending.map(i => esc(i.title)).join('、')}</div>`
    : '';
  openModal(`阶段汇总记录 · ${p.title}`, `<div class="small muted">共 ${stages.length} 条；下面是全部历史，不只是最近几条。</div>${gap}${rows}`);
}
function privateRequest(body) {
  return request('/api/private', {method:'POST', headers:{'Content-Type':'application/json','X-Relay-Client':'panel'}, body:JSON.stringify(body)});
}

async function changePrivateDesk(body) {
  await privateRequest(body);
  state = await request('/api/state');
  if (modal.open) closeModal();
  render();
  if (body.operation === 'bind') toast('主管已绑定，可以在 DSH 原对话中派单。');
}

const privateDeskLabel = 'DSH 私密工单';

function codexSelectionText(selection) {
  return [selection?.model || '原生默认模型', '思考强度 · ' + (selection?.reasoningEffort || '默认')].map(esc).join('　');
}

function codexOrderText(info) {
  const model = info.selection?.model || info.model;
  const reasoningEffort = info.selection?.reasoningEffort || info.effort;
  return codexSelectionText({model, reasoningEffort});
}

function privateCodexSettings(el) {
  const {binding, request:requestId} = el.dataset;
  const desk = state.private_desks.find(d=>d.binding===binding);
  const draft = desk?.pending.find(item=>item.request===requestId);
  if (!desk || (requestId && !draft)) return privateDesk();
  const selection = draft?.selection ?? desk.codexDefault;
  const hint = draft ? '只用于这张工单及其返修，保存后仍需确认派发。' : '用于本主管的新工单，可在每次授权前单独调整。';
  openModelForm(draft ? '本单 Codex 模型与思考强度' : 'Codex 默认模型与思考强度',
    `<p class="modal-lead">${hint} 选择模型后可设置该模型支持的思考强度。</p>`,
    '保存设置', () => ['codex'], selection?.model ? {codex:selection} : {},
    async (_, models) => changePrivateDesk({operation:'codex-settings', binding, request:requestId, selection:models.codex || {}}),
    () => privateRequest({operation:'codex-catalog'}));
  modal.querySelector('[data-model-catalog="codex"]')?.click();
}

function privateAgSettings(el) {
  const {binding, request:requestId} = el.dataset;
  const desk = state.private_desks.find(d=>d.binding === binding);
  const draft = desk?.pending.find(item=>item.request === requestId);
  if (!desk || (requestId && !draft)) return privateDesk();
  const currentModel = draft ? draft.model : desk.agDefault;
  openModal(draft ? '本单 Antigravity 模型与思考强度' : 'Antigravity 默认模型与思考强度',
    `<p class="modal-lead">${draft ? '本单和返修沿用所选模型及档位。保存后仍需确认派发。' : '用于这条主管对话今后的 Antigravity 工单，每张单仍可以调整。'}</p>
     <input type="hidden" name="model" value="${esc(currentModel || '')}">
     ${field('模型', `<select name="agFamily" class="input" ${draft?'required':''}><option value="">${draft?'选择模型':'每张工单单独选择'}</option></select>`)}
     ${field('思考强度', `<select name="agEffort" class="input" disabled><option value="">先选择模型</option></select>`)}
     <div class="row">${btn('private-open-ag','打开 Antigravity','external')}${btn('private-ag-load','刷新模型列表')}</div>
     <p class="small muted">刷新直接读取桌面账号的可用目录，不打开窗口、不切模型、不发送消息。</p>
     <p class="muted" data-ag-status role="status"></p>${formActions('保存设置')}`,
    form=>changePrivateDesk({operation:'ag-settings',binding,request:requestId,
      selection:{model:new FormData(form).get('model')}}));
  modal.querySelector('[data-action="private-ag-load"]')?.click();
}

async function loadPrivateAg(el) {
  const family = modal.querySelector('[name="agFamily"]');
  const effort = modal.querySelector('[name="agEffort"]');
  const selected = modal.querySelector('[name="model"]');
  const status = modal.querySelector('[data-ag-status]');
  el.disabled = true;
  status.textContent = '正在读取 Antigravity 账号可用模型…';
  try {
    const {models} = await privateRequest({operation:'ag-catalog'});
    if (!family.isConnected) return;
    const saved = selected.value;
    const groups = new Map();
    for (const item of models) {
      const key = item.family || item.model;
      if (!groups.has(key)) groups.set(key, {label:item.familyLabel || item.label || item.model,items:[]});
      groups.get(key).items.push(item);
    }
    family.length = 1;
    for (const [key, group] of groups) family.add(new Option(group.label,key));
    const renderEfforts = (variant = '') => {
      const items = groups.get(family.value)?.items || [];
      effort.replaceChildren(new Option(items.length ? '选择思考强度' : '先选择模型',''));
      effort.disabled = !items.length;
      effort.required = Boolean(items.length);
      for (const item of items) effort.add(new Option(item.effortLabel || '该模型无单独档位', item.model));
      effort.value = items.some(x=>x.model === variant) ? variant : (items.length === 1 ? items[0].model : '');
      selected.value = effort.value;
    };
    family.onchange = () => renderEfforts();
    effort.onchange = () => { selected.value = effort.value; };
    const choice = models.find(m=>m.model === saved);
    family.value = choice ? (choice.family || choice.model) : '';
    renderEfforts(choice?.model);
    status.textContent = saved && !choice ? '原模型档位当前不可用，请重新选择。' : '';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    el.disabled = false;
  }
}

function markPrivateReviewed(el) {
  const desk=state.private_desks.find(d=>d.binding===el.dataset.binding);
  const order=desk?.orders.find(o=>o.id===el.dataset.order);
  if (!order || order.status!=='uncertain') return privateDesk();
  openModal('人工确认工单已完成',
    '<p>只在 SR 记录你已经在原会话看过结果。保留原来的超时回执，不会发送消息或补做工单。</p>'
    + formActions('标记为人工确认已完成'),
    ()=>changePrivateDesk({operation:'mark-reviewed',binding:desk.binding,id:order.id,version:order.version}));
}

function retryPrivateOrder(el) {
  const desk = state.private_desks.find(d=>d.binding===el.dataset.binding);
  const order = desk?.orders.find(o=>o.id===el.dataset.order);
  if (!order || order.status!=='uncertain') return privateDesk();
  openModal('重新发送工单', '<p>旧请求的送达状态可能不确定。请先核对 Antigravity 或 Codex 里的原会话，确认可以新开一轮。旧回执会保留，文件也需要重新授权。Antigravity 会沿用本单已有会话，不会自动新建。</p>' + formActions('准备重新发送'),
    () => changePrivateDesk({operation:'retry',binding:desk.binding,id:order.id,version:order.version}));
}

async function choosePrivateAgSession(el) {
  const {binding,request:requestId}=el.dataset;
  openModal('选择已有 Antigravity 会话','<p>正在读取专用项目中的会话…</p>');
  try {
    const result=await privateRequest({operation:'ag-sessions',binding,request:requestId});
    if (!modal.open || modal.querySelector('#modal-title')?.textContent !== '选择已有 Antigravity 会话') return;
    const rows=result.sessions || [];
    if (!rows.some(x=>x.idle)) {
      openModal('选择已有 Antigravity 会话','<p>没有可用的空闲会话。请在 Antigravity 打开你要用的专用项目会话，空闲后再试。SR 不会新建。</p>');
      return;
    }
    const fmt=row=>[row.title,row.updated ? new Date(row.updated).toLocaleString() : '',row.id.slice(-8),row.idle?'':'执行中'].filter(Boolean).join(' · ');
    const options=rows.map(row=>`<option value="${esc(row.id)}" ${row.idle?'':'disabled'}>${esc(fmt(row))}</option>`).join('');
    openModal('选择已有 Antigravity 会话', '<p>本单的追问和重发将沿用该会话。会话保留原来的上下文，请选专用于本工单的对话。</p>'
      + field('接收会话','<select class="input" name="conversation" required><option value="">请选择原有会话</option>'+options+'</select>')
      + formActions('确认接收会话'), form=>changePrivateDesk({operation:'ag-session-select',binding,request:requestId,...Object.fromEntries(new FormData(form))}));
  } catch (err) {
    if (modal.open && modal.querySelector('#modal-title')?.textContent === '选择已有 Antigravity 会话')
      openModal('选择已有 Antigravity 会话',`<p>${esc(err.message)}</p>`);
  }
}

function approvePrivateFile(el) {
  const {binding,request} = el.dataset;
  const desk = state.private_desks.find(d=>d.binding===binding);
  const draft = desk?.pending.find(item=>item.request===request);
  if (!draft) return privateDesk();
  const approval = {...el.dataset,selection:JSON.parse(el.dataset.selection),operation:'approve'};
  const summary = draft.task.trim().split(/\r?\n/)[0];
  const preview = Array.from(summary).slice(0,64).join('');
  const files = draft.files || [];
  const locked = Boolean(draft.retryFile);
  const suggested = draft.retryFile || (files.length === 1 ? files[0] : '');
  const accessMode = locked && draft.retryAccess === 'export' ? 'export' : 'inspect';
  const choices = !locked && files.length > 1 ? `<div class="grant-choices">${files.map(path =>
    `<button type="button" class="btn" data-file-choice="${esc(path)}">${esc(path)}</button>`).join('')}</div>` : '';
  const fileHint = locked ? '重发固定使用原文件，只需核对。' :
    suggested ? '已从工单带出，不用重新填写。' :
    files.length ? '点上方任一文件即可带入；也可填工作区内的相对路径。' :
    '填相对路径即可，例如 tools/out/example.png。若不需要读文件，请取消并选「仅派发文本」。';
  openModal(locked ? '核对原文件并重新授权' : '授权本单使用文件', `
    <div class="grant-member">${appIcon(draft.worker,true)}<strong>${esc(name(draft.worker))}</strong>
      <span>${draft.worker==='codex' ? codexSelectionText(approval.selection) : esc(draft.modelLabel || draft.model)}</span></div>
    ${draft.agSession ? '<div class="grant-scope">接收会话：' + esc(draft.agSessionTitle || draft.agSession.slice(-8)) + '</div>' : ''}
    <div class="grant-task">${esc(preview)}${summary.length>preview.length?'…':''}
      ${draft.task.trim()!==preview ? `<details><summary>查看工单全文</summary><pre tabindex="0">${esc(draft.task)}</pre></details>` : ''}</div>
    ${choices}
    ${field('来源文件（相对工作区）', input('file','例如 tools/out/example.png',suggested,
      'required autocomplete="off"' + (locked ? ' readonly' : '')), fileHint)}
    ${locked ?
      `<input type="hidden" name="access" value="${accessMode}"><div class="grant-scope">沿用原授权：<strong>${accessMode==='export'?'读取副本并交付新文件':'只读副本，仅回复文字'}</strong>。重发不能改变权限。</div>` :
      field('返回方式','<select class="input" name="access"><option value="inspect">只读副本，仅回复文字</option><option value="export">读取副本，交付新文件给 DSH</option></select>')}
    <div class="grant-scope" data-inspect-help>只读不需要输出路径，也不会交付文件。</div>
    <div class="grant-scope" data-export-help hidden>执行者在临时目录生成同格式文件，交给 DSH 验收。无需填写输出路径，不会自动覆盖原件。原应用不支持时将报告失败。</div>
    <div class="grant-scope">SR 只转交匿名副本路径。原文件内容及元数据仍可见，普通原生会话可能访问其他目录，请检查敏感信息。</div><details class="grant-scope"><summary>查看主管工作区</summary><div class="grant-workspace"><code>${esc(desk.workspace)}</code></div></details>
    ${formActions('授权只读并派发')}`, form=>changePrivateDesk({...approval,workspace:desk.workspace,...Object.fromEntries(new FormData(form))}),true);
  const fileInput=modal.querySelector('[name="file"]');
  const access=modal.querySelector('[name="access"]');
  function updateGrant() {
    const exporting=access.value==='export';
    modal.querySelector('[data-export-help]').hidden=!exporting;
    modal.querySelector('[data-inspect-help]').hidden=exporting;
    modal.querySelector('button[type="submit"]').textContent=exporting?'授权交付副本并派发':'授权只读并派发';
  }
  if (!locked) {
    access.onchange=updateGrant;
    fileInput.oninput=()=>{access.value='inspect';updateGrant();};
    for (const choice of modal.querySelectorAll('[data-file-choice]')) {
      choice.onclick=()=>{fileInput.value=choice.dataset.fileChoice;fileInput.oninput();fileInput.focus();};
    }
  }
  updateGrant();
}

async function privateHandoff(el) {
  const {binding, order:id, request:requestId} = el.dataset;
  const desk = state.private_desks.find(d=>d.binding === binding);
  const source = requestId ? desk?.pending.find(item=>item.request === requestId) : desk?.orders.find(item=>item.id === id);
  if (!source) return privateDesk();
  const target = source.worker === 'codex' ? 'antigravity' : 'codex';
  const detail = requestId ? null : await privateRequest({operation:'detail',binding,id});
  if (detail && detail.version !== source.version) throw new Error('工单已更新，请刷新后重试。');
  const task = detail ? detail.history.at(-1)?.task || '' : source.task;
  const reply = detail?.history.at(-1)?.result;
  openModal('更换执行者', `
    <div class="row">${appIcon(source.worker)}<strong>${esc(name(source.worker))}</strong> → ${appIcon(target)}<strong>${esc(name(target))}</strong></div>
    <p class="modal-lead">只交接一个匿名步骤，最多 320 字、4 行。去掉背景、用途和项目名。生成交接单后可选模型，确认派发时才切换。</p>
    ${reply ? `<details><summary>查看原执行者最近的回执（仅供参考）</summary><pre class="handoff-result">${esc(reply)}</pre></details>` : ''}
    ${field('交接内容',textarea('task','填写脱敏后的任务和进度',task,'rows="5" required maxlength="320"'))}
    ${formActions('生成交接单')}`, form=>changePrivateDesk({operation:'handoff',binding,id,request:requestId,
      version:source.version,worker:target,task:new FormData(form).get('task')}));
}

function privateBadge() {
  const count = privateAttentionCount(state.private_desks);
  return count ? `<b class="count mention">${count}</b>` : '';
}

function privateSessionOptions(sessions) {
  const titles = sessions.map(sessionTitle);
  const labels = sessions.map((s,i) => {
    const title = titles[i];
    if (title !== '未命名会话' && titles.indexOf(title) === titles.lastIndexOf(title)) return title;
    const folder = workspaceKey(s.workspace).split('/').pop();
    return [title, folder, s.createdAt && datetime(s.createdAt)].filter(Boolean).join(' · ');
  });
  return sessions.map((s,i) => {
    const label = labels[i];
    const suffix = labels.indexOf(label) !== labels.lastIndexOf(label) ? ' · 对话 ' + (i+1) : '';
    return `<option value="${esc(s.id)}">${esc(label + suffix)}</option>`;
  }).join('');
}

function privateDesk() {
  if (modal.open) closeModal();
  ui.page = 'private';
  render();
  if ($('.canvas')) $('.canvas').scrollTop = 0;
}

function privateDeskPage() {
  return renderPrivateDeskPage(state, ui, {
    esc, icon, appIcon, badge, btn, date, datetime, sessionTitle, codexSelectionText, codexOrderText,
  });
}

function bindPrivateDesk() {
  const host = state.runtime?.hosts?.find(h => h.agent === 'deepseek' && h.online);
  const desks = state.private_desks || [];
  const sessions = host?.private_orders ? host.sessions.filter(s => s.workspace &&
    !desks.some(d => d.session === s.id) && !state.runtime.bindings.some(b => b.session === s.id)) : [];
  const hint = !host ? '请在成员与分工中接入 DSH 并打开主管对话。'
    : !host.private_orders ? (host.source?.startsWith('DSH 工单加载失败') ? host.source : 'DSH 已连接，私密工单插件尚未就绪。请在 DSH 完全退出并重开后点击「刷新对话」。')
    : '请在 DSH 中打开一条独立的主对话。';
  const picker = sessions.length ? field('绑定 DSH 主管对话',
    `<select class="input" name="session" required><option value="">选择对话</option>${privateSessionOptions(sessions)}</select>`) + formActions('绑定主管')
     : `<p class="muted">${esc(hint)}</p><button type="button" class="btn primary" disabled>绑定主管</button>`;
  openModal('绑定 DSH 主管', `<p>选择你日常沟通需求的 DSH 对话。绑定后，工单会在 SR 等待你确认。</p>
    <div class="row">${btn('private-add','刷新对话','','ghost')}</div>${picker}`,
    sessions.length ? form => changePrivateDesk({operation:'bind',session:new FormData(form).get('session')}) : null);
}

function endPrivate(el) {
  const desk = state.private_desks.find(d => d.binding === el.dataset.binding);
  const order = desk?.orders.find(o => o.id === el.dataset.order);
  if (!desk || (el.dataset.order && !order)) return privateDesk();
  const label = order ? '结束工单' : '解除绑定并结束全部工单';
  openModal(label, '<p>后续返修和回传将停止。已经送达原生应用的请求可能继续运行。</p>' + formActions(label),
    () => changePrivateDesk({operation:order ? 'close' : 'unbind',binding:desk.binding,session:desk.session,
      id:order?.id,version:order?.version}));
}

const actions = {
  'private-ag':privateAgSettings,
  'private-ag-session':choosePrivateAgSession,
  'private-ag-load':loadPrivateAg,
  'private-handoff':privateHandoff,
  'private-retry':retryPrivateOrder,
  'private-mark-reviewed':markPrivateReviewed,
  'private-open-ag':async () => {
    const result = await request('/api/application/open',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({agent_id:'antigravity'})});
    modal.querySelector('[data-ag-status]').textContent = result.opened ? '打开后请刷新模型列表。' : result.notice;
  },
  'private-detail':async el => {
    const detail = await privateRequest({operation:'detail',binding:el.dataset.binding,id:el.dataset.order});
    const info = detail.history[0]?.codex;
    const files = [...(detail.prior || []).flatMap(p=>p.history), ...detail.history]
      .flatMap(h=>h.artifacts || []);
    openModal('工单与回复', `<section class="private-desk"><strong>${esc(detail.worker)}</strong>
      ${info ? `<p>${codexOrderText(info)}</p>
        ${info.thread ? `<p>原生对话 · ${esc(info.title)}</p>
          ${btn('private-copy-thread','复制会话 ID','','',`data-thread="${esc(info.thread)}"`)}
          ${btn('private-copy-thread','复制对话标题','','',`data-thread="${esc(info.title)}"`)}` : ''}`
        : detail.worker === 'codex' ? '<p>旧版临时会话 · 回复保存在 SR</p>' : ''}
      <p>普通原生会话可能读取本机其他目录。</p>
      ${detail.history.at(-1)?.manualReviewedAt ? '<p>人工确认已完成。下方保留原自动回执，未重发。</p>' : ''}
      ${detail.history.map(h=>`<div>发给执行者${h.file ? ' · 授权文件 '+esc(h.file) : ''}<pre>${esc(h.task)}</pre>执行回执<pre>${esc(h.result || '等待回复')}</pre></div>`).join('')}
      ${(detail.prior || []).map(entry=>`<details><summary>交接前 · ${esc(name(entry.worker))} · 第 ${entry.version} 轮</summary>
        ${entry.history.map(h=>`<pre>${esc(h.task)}</pre><pre>${esc(h.result || '交接时尚未收到回复')}</pre>`).join('')}</details>`).join('')}
      ${files.length ? `<h3>可下载产物（未自动执行）</h3>
        ${files.map((file,i)=>`<button type="button" data-private-download="${i}">下载 ${esc(file.name)}</button>`).join(' ')}` : ''}
      ${btn('private-desk','返回工单')}</section>`);
    for (const button of modal.querySelectorAll('[data-private-download]')) {
      button.addEventListener('click', () => {
        const file = files[Number(button.dataset.privateDownload)];
        if (!file) return;
        const url = URL.createObjectURL(new Blob([file.content], {type:'text/plain;charset=utf-8'}));
        const link = document.createElement('a');
        link.href = url; link.download = file.name; link.click();
        setTimeout(()=>URL.revokeObjectURL(url), 1000);
      });
    }
  },
  'private-desk':() => privateDesk(),
  'private-filter':el => { ui.privateFilter = el.dataset.status || 'all'; render(); },
  'private-toggle-timeline':el => {
    const id = el.dataset.ticket;
    if (!id) return;
    ui.privateExpanded[id] = !ui.privateExpanded[id];
    render();
  },
  'private-toggle-settings':el => {
    const b = el.dataset.binding;
    if (!b) return;
    ui.privateSettingsOpen[b] = !ui.privateSettingsOpen[b];
    render();
  },
  'private-set-meta':el => {
    const {binding, ticket, group = '', step = ''} = el.dataset;
    const desk = state.private_desks.find(d => d.binding === binding);
    if (!desk || !ticket) return;
    const existingGroups = [...new Set([
      ...(desk.orders || []).map(o => o.group),
      ...(desk.pending || []).map(d => d.group),
    ].filter(Boolean))];
    const datalist = existingGroups.length
      ? `<datalist id="pd-group-list">${existingGroups.map(g => `<option value="${esc(g)}"></option>`).join('')}</datalist>`
      : '';
    openModal('归入需求组（仅你和主管可见）', `<p class="modal-lead">分组名和步骤标记只显示在 SR 面板，绝不会发给 Codex 或 Antigravity 执行者。留空并保存可移回「未分组」。</p>
      ${datalist}
      ${field('需求分组名（选填，最多 60 字）', input('group', '例如：登录页重构', group, `maxlength="60"${existingGroups.length ? ' list="pd-group-list"' : ''}`))}
      ${field('步骤标记（选填，最多 24 字）', input('step', '例如：2/3', step, 'maxlength="24"'))}
      ${formActions('保存分组')}`, async form => {
      const f = new FormData(form);
      await changePrivateDesk({
        operation: 'set-meta',
        binding,
        id: ticket,
        group: String(f.get('group') || '').trim(),
        step: String(f.get('step') || '').trim(),
      });
      toast('工单分组已更新。');
    }, true);
  },
  'private-model':privateCodexSettings,
  'private-copy-thread':el=>copy(el.dataset.thread),
  'private-add':async () => {state = await request('/api/state'); bindPrivateDesk();},
  'private-copy':el => copy(`请把刚才讨论的代码需求整理为一张私密工单，去掉工程名、真实路径、业务背景和敏感数据，只提供必要接口、模拟数据和验收要求。调用 relay_private_order 新建工单交给 ${el.dataset.worker}（可附带 group 需求分组名与 step 步骤号，仅显示在面板不发给执行者），等我在 SR 确认。收到结果后由你核验并向我汇报。`),
  'private-file':approvePrivateFile,
  'private-return':el=>changePrivateDesk({...el.dataset,operation:'return-to-dsh'}),
  'private-return-cancel':el=>changePrivateDesk({...el.dataset,operation:'cancel-return'}),
  'private-revise':el=>{
    const {binding,request}=el.dataset;
    const draft=state.private_desks.find(d=>d.binding===binding)?.pending.find(p=>p.request===request);
    if (!draft) return privateDesk();
    openModal('精简子任务',`<p>只保留一个操作、局部输入和返回格式。去掉项目名、目的和背景。最多 320 字、4 行。</p>
      ${field('执行者将收到的内容',textarea('task','例如，将下列日期转换成 ISO 格式',draft.task,'rows="6" required'))}
      ${formActions('保存并返回确认')}`,form=>changePrivateDesk({operation:'revise',binding,request,task:new FormData(form).get('task')}),true);
  },
  'private-approve':el=>changePrivateDesk({...el.dataset,selection:JSON.parse(el.dataset.selection),operation:'approve'}),
  'private-reject':el=>changePrivateDesk({...el.dataset,operation:'reject'}),
  'private-end':endPrivate,
  'private-refresh':async () => {state = await request('/api/state'); privateDesk();},
  'close-project':closeProject,
  'settings-cleanup-preview':settingsCleanupPreview,
  'settings-refresh':refreshStorage,
  'restore-project':restoreProject,
  'settings-cleanup-execute':settingsCleanupExecute,
  'forget-project':forgetProject, 'project-retire':el=>projectRetire(el.dataset.project),
  'cleanup-preview':cleanupPreview,
  'cleanup-execute':cleanupExecute,
  'cleanup-restore':el=>cleanupRestore(el.dataset.plan),
  'record-archive':el=>recordRecycle(el.dataset.kind,el.dataset.item,el.dataset.issue),
  'record-restore':el=>recordRestore(el.dataset.kind,el.dataset.item,el.dataset.issue),
  'record-bin':recordBin,
  'reset-demo':async () => {await mutate('demo_reset');ui.chatMode='issue';ui.issue='demo_issue';ui.chat=true;saveChat();render();toast('演示场景已恢复。');},
  'independent-native':el=>independentNative(el.dataset.agent),
'native-release':el=>releaseNativeCodex(el.dataset.agent),
  'create-native':async el=>{if(state.runtime?.bindings?.some(b=>b.project===current().id && b.agent===el.dataset.agent)) return independentNative(el.dataset.agent);await request('/api/runtime/create',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({project_id:current().id,agent_id:el.dataset.agent})});closeModal();toast('已请求创建原生工作会话，等待应用回执。');},
  'bind-native':el=>bindNative(el.dataset.agent),
  'native-connect':el=>connectNativeCodex(el.dataset.agent),
  'native-approval':el=>nativeApproval(el.dataset.agent,el.dataset.request),
  'native-decline':el=>nativeRespond(el.dataset.agent,el.dataset.request,{decision:'decline'}),
  'native-model':el=>chooseNativeModel(el.dataset.agent),
  'native-activity':el=>nativeActivity(el.dataset.agent),
  'choose-workspace':chooseWorkspace,'set-workspace':setWorkspace,
  'new-project':newProject,'new-discussion':newDiscussion,'confirm-discussion':confirmDiscussion,'assign':assign,'new-task':() => newTask(), 'new-issue':newIssue,
  'load-discussion-antigravity':loadDiscussionAntigravity,
  'new-agent':() => agentForm(), 'edit-agent':el => agentForm(el.dataset.agent),
  'task-detail':el => taskDetail(el.dataset.task), 'edit-task':el => newTask(current().tasks.find(t => t.id === el.dataset.task)),
  'accept-task':el => acceptance(el.dataset.task,true), 'reject-task':el => acceptance(el.dataset.task,false),
  'invite':el => invite(el.dataset.issue), 'remove-member':el => removeMember(el.dataset.issue), 'supplement':el => supplement(el.dataset.issue),
  'connect':el => connect(el.dataset.agent), 'disconnect':el => connect(el.dataset.agent,true), 'authorize-connect':authorizeConnect, 'pause':pause,
  'open-issue':el => openIssue(el.dataset.issue), 'open-issue-mention':el => openMention(el.dataset.issue), 'open-project-chat':openProjectChat, 'close-chat':() => {ui.chat=false;saveChat();render();},
  'open-task-messages':el => {
    const mode = el.dataset.threadMode;
    const threadId = el.dataset.threadId;
    const messageId = el.dataset.messageId;
    if (mode === 'issue' && threadId) openIssue(threadId);
    else openProjectChat();
    if (messageId) {
      const node = $(`#msg-${messageId}`);
      if (node) {
        node.scrollIntoView?.({block:'center'});
        node.classList?.add('mention-flash');
        setTimeout(() => node.classList?.remove('mention-flash'), 1400);
      }
    }
  },
  'toggle-chat-dock':() => {
    ui.chatDock = ui.chatDock === 'docked' ? 'floating' : 'docked';
    localStorage.setItem('relay.chatDock', ui.chatDock);
    render();
  },
  'thread-agenda':() => {
    const p = current(), t = currentThread(p);
    if (!p || !t) return;
    const cur = t.agenda || {};
    const candidates = t.members.filter(id => id !== 'user');
    openModal('置顶议程', `<p class="modal-lead">置顶在群聊顶部，并在唤醒成员时优先带出，帮助各方聚焦目标、不跑题。留空目标并保存可清除议程。</p>
      ${field('要解决的问题', textarea('goal', '例如：确定缓存失效策略与前后端接口字段', cur.goal || '', 'rows="3" maxlength="500"'))}
      <div class="field"><div class="small">需要谁回答</div><div class="check-group">${candidates.map(id => `<label class="checkbox-label"><input type="checkbox" name="ask" value="${esc(id)}" ${(cur.ask || candidates).includes(id) ? 'checked' : ''}>${esc(name(id))}</label>`).join('')}</div></div>
      ${field('什么算结束', input('done_when', '例如：整理出方案 A/B 并由我确认', cur.done_when || '', 'maxlength="300"'))}
      ${formActions('保存议程')}`, async form => {
      const f = new FormData(form);
      const goal = String(f.get('goal') || '').trim();
      const agenda = goal ? {goal, ask: f.getAll('ask'), done_when: String(f.get('done_when') || '').trim()} : null;
      await mutate('thread_agenda_set', {issue_id: t.mode === 'issue' ? t.id : null, agenda});
      closeModal();
      toast(agenda ? '置顶议程已更新。' : '已清除置顶议程。');
    }, true);
  },
  'thread-order':() => {
    const p = current(), t = currentThread(p);
    if (!p || !t) return;
    const cur = t.order || {mode: 'parallel', moderator: 'planner', max_rounds: 3};
    const candidates = t.members.filter(id => id !== 'user');
    openModal('讨论秩序设置', `<p class="modal-lead">圆桌轮流模式下，多人需要回答时按顺序依次唤醒（后一位能看到前一位本轮的回复），每轮每人发言 1 次，未 @ 成员的消息只发给主持人，结束后由主持人汇总进「需要我决定」。</p>
      ${field('发言模式', `<select class="input" name="mode"><option value="roundtable"${cur.mode === 'roundtable' ? ' selected' : ''}>圆桌轮流（有序，推荐）</option><option value="parallel"${cur.mode !== 'roundtable' ? ' selected' : ''}>并行广播（同时唤醒）</option></select>`)}
      ${field('主持人', `<select class="input" name="moderator"><option value="planner"${cur.moderator === 'planner' ? ' selected' : ''}>方案监督（${esc(name(p.assignments?.planner || ''))}）</option><option value="user"${cur.moderator === 'user' ? ' selected' : ''}>我自己</option>${candidates.map(id => `<option value="${esc(id)}"${cur.moderator === id ? ' selected' : ''}>${esc(name(id))}</option>`).join('')}</select>`)}
      ${field('每段讨论最多轮次（1-10 轮）', input('max_rounds', '3', String(cur.max_rounds || 3), 'type="number" min="1" max="10" required'))}
      ${formActions('保存秩序')}`, async form => {
      const f = new FormData(form);
      await mutate('thread_order_set', {
        issue_id: t.mode === 'issue' ? t.id : null,
        order: {mode: f.get('mode'), moderator: f.get('moderator'), max_rounds: Number(f.get('max_rounds'))},
      });
      closeModal();
      toast('讨论秩序已保存。');
    }, true);
  },
  'toggle-standby':async el => {
    const agentId = el.dataset.agent;
    const standby = el.dataset.standby === '1';
    await mutate('standby_set', {agent_id: agentId, standby});
    toast(standby ? `${name(agentId)} 已设为休眠待命（省 Token，仅你 @ 时单次唤醒）。` : `${name(agentId)} 已恢复常规参与。`);
  },
  'request-converge-draft':async () => {
    const p = current(), t = currentThread(p);
    if (!p || !t) return;
    const agentId = modal.querySelector('#draft-agent')?.value;
    if (!agentId) return toast('请先选择一位起草成员。', true);
    const note = modal.querySelector('#draft-note')?.value || '';
    const reqId = 'convreq-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 6);
    const res = await mutate('converge_request', {
      agent_id: agentId,
      issue_id: t.mode === 'issue' ? t.id : null,
      request_id: reqId,
      ...(note.trim() ? {note: note.trim()} : {}),
    });
    closeModal();
    if (res?.status === 'ready') {
      toast(`演示模式已生成 ${name(agentId)} 的模拟草稿，点顶部「审改并运行」即可修改体验。`);
    } else {
      toast(`已定向请 ${name(agentId)} 起草收敛小结，提交后点顶部「审改并运行」修改确认。`);
    }
  },
  'thread-converge-ask':() => {
    const p = current(), t = currentThread(p);
    if (!p || !t) return;
    const candidates = t.members.filter(id => id !== 'user');
    if (!candidates.length) return toast('当前群聊里还没有可选成员。', true);
    const modId = (t.order?.moderator && t.order.moderator !== 'user')
      ? (t.order.moderator === 'planner' ? p.assignments?.planner : t.order.moderator)
      : p.assignments?.planner;
    const defaultDrafter = candidates.includes(modId) ? modId : candidates[0];
    const standbySet = new Set(p.standby_members || []);
    const memberRadios = candidates.map(id => {
      const tags = [];
      if (id === modId) tags.push('主持人');
      if (standbySet.has(id)) tags.push('休眠中 · 将单次唤醒');
      return `<label class="draft-member-option ${appClass(id, state?.agents)}">
        <input type="radio" name="agent_id" value="${esc(id)}"${id === defaultDrafter ? ' checked' : ''}>
        ${appIcon(id, true)}
        <span class="grow"><strong>${esc(name(id))}</strong>${tags.length ? `<span class="small muted"> · ${esc(tags.join(' / '))}</span>` : ''}</span>
      </label>`;
    }).join('');
    openModal('请成员起草收敛小结', `
      <p class="modal-lead">${p.demo ? '演示任务：点击后会立即生成一份模拟草稿，方便体验「审改草稿 → 直接运行」流程（不会调用真实模型）。' : '只定向唤醒所选成员为你起草讨论小结与 A/B 方案，不打扰其他人；草稿交回后你可以先自由修改，再决定发布或直接运行。'}</p>
      <div class="field"><div class="small">选择起草成员</div><div class="draft-member-list">${memberRadios}</div></div>
      ${field('起草侧重点（选填）', input('note', '例如：重点对比改动范围与回滚风险', '', 'maxlength="600"'))}
      ${formActions('请该成员起草小结')}`, async form => {
      const f = new FormData(form);
      const agentId = String(f.get('agent_id') || '');
      const note = String(f.get('note') || '').trim();
      const reqId = 'convreq-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 6);
      const res = await mutate('converge_request', {
        agent_id: agentId,
        issue_id: t.mode === 'issue' ? t.id : null,
        request_id: reqId,
        ...(note ? {note} : {}),
      });
      closeModal();
      if (res?.status === 'ready') {
        toast(`演示模式已生成 ${name(agentId)} 的模拟草稿，点顶部「审改并运行」即可修改体验。`);
      } else {
        toast(`已定向请 ${name(agentId)} 起草收敛小结，提交后点顶部「审改并运行」修改确认。`);
      }
    }, true);
  },
  'thread-converge':() => {
    const p = current(), t = currentThread(p);
    if (!p || !t) return;
    const draft = t.convergeDraft?.status === 'ready' ? t.convergeDraft : null;
    const candidates = t.members.filter(id => id !== 'user');
    const modId = (t.order?.moderator && t.order.moderator !== 'user')
      ? (t.order.moderator === 'planner' ? p.assignments?.planner : t.order.moderator)
      : p.assignments?.planner;
    const defaultDrafter = candidates.includes(modId) ? modId : (candidates[0] || '');
    const standbySet = new Set(p.standby_members || []);
    const optLabel = id => {
      const tags = [];
      if (id === modId) tags.push('主持人');
      if (standbySet.has(id)) tags.push('休眠中');
      return tags.length ? `${name(id)}（${tags.join(' · ')}）` : name(id);
    };
    const draftBox = candidates.length ? `<div class="draft-ask-box">
      <div class="draft-ask-head"><strong>让成员代写草稿（你修改后再运行）</strong><span class="small muted">${p.demo ? '演示模式将立即生成模拟草稿，不调用真实模型' : '只唤醒所选成员，不打扰其他人'}</span></div>
      <div class="row wrap"><select id="draft-agent" class="input grow" aria-label="选择起草收敛小结的成员">${candidates.map(id => `<option value="${esc(id)}"${id === defaultDrafter ? ' selected' : ''}>${esc(optLabel(id))}</option>`).join('')}</select>${btn('request-converge-draft', '请该成员起草', 'play', 'primary')}</div>
    </div>` : '';
    const optA = draft?.options?.[0] || {};
    const optB = draft?.options?.[1] || {};
    openModal(draft ? `审改收敛草稿（${name(draft.actor)} 起草）` : '收敛小结与方案', `${draftBox}
      ${draft ? `<p class="modal-lead">下面是 <strong>${esc(name(draft.actor))}</strong> 起草的草稿，你可以任意修改文字与方案，再选择发布或直接运行。</p>` : '<p class="modal-lead">也可直接手动填写讨论小结与 A/B 选项，发布到右栏或当场采纳运行。</p>'}
      ${t.mode === 'project' ? field('决策标题', input('title', '例如：确定缓存方案', draft?.title || t.agenda?.goal || '', 'required maxlength="150"')) : ''}
      ${field('讨论小结', textarea('summary', '汇总各方立场、共识与核心分歧', draft?.summary || '', 'rows="3" required maxlength="4000"'))}
      <div class="columns">${field('方案 A', input('opt_a', '方案名称', optA.title || '', 'required maxlength="150"'))}${field('方案 B', input('opt_b', '方案名称', optB.title || '', 'required maxlength="150"'))}</div>
      <div class="columns">${field('方案 A 说明', textarea('det_a', '优缺点与影响', optA.detail || '', 'rows="2" required maxlength="2000"'))}${field('方案 B 说明', textarea('det_b', '优缺点与影响', optB.detail || '', 'rows="2" required maxlength="2000"'))}</div>
      ${field('提交方式', `<select class="input" name="run_mode"><option value="publish">先发布到右栏「需要我决定」（稍后拍板）</option><option value="run_0"${draft ? ' selected' : ''}>修改完成，直接采用方案 A 并继续运行</option><option value="run_1">修改完成，直接采用方案 B 并继续运行</option></select>`)}
      ${t.mode === 'issue' ? '<label class="checkbox-label"><input type="checkbox" name="archive_after" checked>直接运行时，将结论并入项目主群聊并收起此议题</label>' : ''}
      ${formActions(draft ? '确认审改并执行' : '提交收敛')}`, async form => {
      const f = new FormData(form);
      const options = [
        {title: f.get('opt_a'), detail: f.get('det_a')},
        {title: f.get('opt_b'), detail: f.get('det_b')},
      ];
      const mode = f.get('run_mode');
      const resolveIdx = mode === 'run_0' ? 0 : mode === 'run_1' ? 1 : undefined;
      const archiveAfter = resolveIdx !== undefined && t.mode === 'issue' && f.has('archive_after');
      await mutate('converge', {
        issue_id: t.mode === 'issue' ? t.id : null,
        ...(t.mode === 'project' ? {title: f.get('title')} : {}),
        summary: f.get('summary'),
        options,
        ...(resolveIdx !== undefined ? {resolve_option_index: resolveIdx, merge_to_chat: archiveAfter, archive_after: archiveAfter} : {}),
      });
      closeModal();
      if (archiveAfter && ui.chatMode === 'issue' && ui.issue === t.id) {
        ui.chatMode = 'project'; ui.issue = null; saveChat(); render();
      }
      toast(resolveIdx !== undefined ? '已按你的修改采纳方案并继续运行。' : '已发布到右栏「需要我决定」。');
    }, true);
  },
  'reply-to-message':el => {
    const t = currentThread();
    if (!t) return;
    ui.replyTo[t.id] = el.dataset.message;
    render();
    $('#chat-input')?.focus();
  },
  'cancel-reply':() => {
    const t = currentThread();
    if (!t) return;
    delete ui.replyTo[t.id];
    render();
  },
  'set-stance':el => {
    const t = currentThread();
    if (!t) return;
    const val = el.dataset.stance;
    if (ui.stance[t.id] === val) delete ui.stance[t.id];
    else ui.stance[t.id] = val;
    render();
  },
  'scroll-message':el => {
    const node = $(`#msg-${el.dataset.message}`);
    if (node) {
      node.scrollIntoView?.({block:'center'});
      node.classList?.add('mention-flash');
      setTimeout(() => node.classList?.remove('mention-flash'), 1400);
    }
  },
  'board-filter':el => { ui.boardMember = el.dataset.member || 'all'; render(); },
  'board-view':el => {
    ui.boardView = el.dataset.view === 'list' ? 'list' : 'kanban';
    localStorage.setItem('relay.boardView', ui.boardView);
    render();
  },
  'stall-threshold':() => {
    const p = current();
    const cur = typeof p.stall_minutes === 'number' ? p.stall_minutes : 15;
    openModal('停滞提示阈值', `<p class="modal-lead">执行中的板块超过设定分钟数既没有进展上报也没有原生活动时，卡片会变黄并提示「可能卡住」。这只是提示，面板不会自动判定失败。</p>${field('静默多少分钟后提示（0 表示关闭）', input('minutes', '15', String(cur), 'type="number" min="0" max="240" required'))}${formActions('保存设置')}`, async form => {
      const minutes = Number(new FormData(form).get('minutes'));
      await mutate('stall_threshold_set', {minutes});
      closeModal();
      toast(minutes ? `已设置为静默 ${minutes} 分钟后提示。` : '已关闭本项目停滞提示。');
    }, true);
  },
  'stall-log':el => {
    const p = current();
    const worker = parallelWorkers(p).find(w => w.task === el.dataset.task);
    if (worker) taskDetail(el.dataset.task);
    else nativeActivity(el.dataset.agent);
  },
  'stall-nudge':el => {
    const p = current();
    const t = p.tasks.find(x => x.id === el.dataset.task);
    if (!t) return;
    const quiet = el.dataset.quiet || '';
    const ownerName = name(t.owner);
    const defaultMsg = `@${ownerName} 板块「${t.title}」已静默约 ${quiet || '一段'} 分钟，请用 relay_progress 汇报当前进展或说明是否受阻。`;
    openModal('向执行者发送进度提醒', `<p class="modal-lead">将在项目群聊发送一条定向消息提醒 <strong>${esc(ownerName)}</strong>，不会更改板块状态。</p>${field('提醒内容', textarea('body', '', defaultMsg, 'rows="4" required maxlength="2000"'))}${formActions('发送提醒')}`, async form => {
      await mutate('project_message', {body: new FormData(form).get('body')});
      closeModal();
      openProjectChat();
      toast(`已提醒 ${ownerName} 汇报进展。`);
    }, true);
  },
  'timeline-filter':el => { ui.timelineActor = el.dataset.actor || 'all'; render(); },
  'timeline-jump':el => {
    const type = el.dataset.jumpType;
    const id = el.dataset.jumpId;
    if (type === 'task' && id) taskDetail(id);
    else if (type === 'stage' && id) openStage(id);
    else if (type === 'issue' && id) openIssue(id);
    else if (type === 'chat') {
      openProjectChat();
      if (id) {
        const node = $(`#msg-${id}`);
        if (node) {
          node.scrollIntoView?.({block:'center'});
          node.classList?.add('mention-flash');
          setTimeout(() => node.classList?.remove('mention-flash'), 1400);
        }
      }
    }
  },
  'report-generate':async () => {
    const p = current();
    if (!p) return;
    // A persistent request id is what makes a double click or a retried POST land
    // on one record instead of queueing a second wake for the reporter.
    const id = 'report-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2,8);
    try {
      await mutate('report_request', {request_id: id});
      toast('已请汇总负责人生成跟进汇报。');
    } catch (error) { toast(error.message, true); }
  },
  'report-history':() => openReports(),
  'close-modal':closeModal,
  'nav':el => {ui.page=el.dataset.page;render();if ($('.canvas')) $('.canvas').scrollTop=0;if (ui.page === 'settings' && !ui.storage) refreshStorage().catch(error => toast(error.message,true));},
  'deliveries':() => {ui.page='deliveries';render();},
  'delivery-project':el => {ui.project=el.dataset.project;ui.issue=null;ui.chat=false;ui.page='deliveries';localStorage.setItem('relay.project',ui.project);render();},
  'project':el => chooseProject(el.dataset.project),
  'parallel-configure':configureParallel,
  'parallel-integrate':parallelIntegration,
  'parallel-candidate':el=>showParallelCandidate(state.runtime.parallel_integrations.find(c=>c.id===el.dataset.candidate)),
  'parallel-retry':el=>{
    const worker = parallelWorkers(current()).find(w=>w.task===el.dataset.task);
    openModal('安排板块续跑', `${field('补充指令',textarea('note','可说明本次需要继续处理的内容'))}
      ${worker.status === 'uncertain' ? '<label class="checkbox-label"><input type="checkbox" name="idle" required>我已核对原生会话，确认可以续跑</label>' : ''}
      ${formActions('交给主会话')}`,async form=>{
      const values = new FormData(form);
      await parallelOperation('retry',{task_id:worker.task,confirmed_idle:values.has('idle'),note:values.get('note')});
      closeModal();
      render();
    });
  },
  'dispatch':async () => {
    const p = current();
    if (!p.parallel_execution?.enabled) {
      await mutate('dispatch');
      toast('任务已进入成员信箱，等待应用领取。');
      return;
    }
    const pending = p.tasks.filter(t=>!t.dispatched&&!t.archived);
    openModal('选择要派发的工作板块', `${pending.map(t=>`<label class="checkbox-label"><input type="checkbox" name="task_ids" value="${esc(t.id)}" checked>${esc(t.title)} · ${esc(name(t.owner))}</label>`).join('')}
      ${formActions('确认派发')}`,async form=>{
      await mutate('dispatch',{task_ids:new FormData(form).getAll('task_ids')});
      closeModal();
      toast('所选板块已进入派发队列。');
    });
  },
  'resolve':async el => {
    const i = current().issues.find(i => i.id === el.dataset.issue);
    const archiveAfter = ui.resolveArchive[i.id] !== false;
    await mutate('resolve',{issue_id:i.id,choice:ui.choices[i.id] || i.options[0]?.id, merge_to_chat:archiveAfter, archive_after:archiveAfter});
    if (archiveAfter && ui.chatMode === 'issue' && ui.issue === i.id) {
      ui.chatMode = 'project'; ui.issue = null; saveChat(); render();
    }
    toast(archiveAfter ? '决定已生效，结论已并入主群并收起此议题。' : '你的决定已保存，并通知相关成员。');
  },
  'resolve-discussion':el => {
    const issueId = el.dataset.issue;
    const issue = current()?.issues.find(i => i.id === issueId);
    if (!issue) return;
    openModal('确认议题已解决', `<p class="modal-lead">适用于修 BUG、临时排查等阶段性议题。收起后不会真正删除历史，随时可在「记录回收区」找回。</p>
      ${field('解决结论（选填，将写入项目主群聊）', textarea('note', '例如：已修复登录态刷新竞态并通过单测', '', 'rows="3" maxlength="2000"'))}
      <label class="checkbox-label"><input type="checkbox" name="archive_after" checked>将结论并入项目主群聊，并自动收起此议题（防止议题堆积）</label>
      ${formActions('确认解决')}`, async form => {
      const f = new FormData(form);
      const archiveAfter = f.has('archive_after');
      await mutate('resolve', {issue_id: issueId, note: f.get('note') || '', merge_to_chat: archiveAfter, archive_after: archiveAfter});
      closeModal();
      if (archiveAfter && ui.chatMode === 'issue' && ui.issue === issueId) {
        ui.chatMode = 'project'; ui.issue = null; saveChat(); render();
      }
      toast(archiveAfter ? '议题已解决，结论已并入项目主群并收起。' : '议题已标记为已解决。');
    }, true);
  },
  'issue-merge-archive':async el => {
    const issueId = el.dataset.issue;
    await mutate('issue_merge_archive', {issue_id: issueId});
    if (ui.chatMode === 'issue' && ui.issue === issueId) {
      ui.chatMode = 'project'; ui.issue = null; saveChat(); render();
    }
    toast('结论已并入项目主群聊，原议题已收起（可在记录回收区恢复）。');
  },
  'summary-request':async () => {await mutate('summary_request');toast('汇总任务已加入负责人信箱。');},
  'stage-view':el => openStage(el.dataset.stage),
  'stage-list':openStages,
  'export':() => {const a=document.createElement('a');a.href=`/api/export?project=${encodeURIComponent(current().id)}`;a.download='stage-relay-report.md';a.click();},
  'popout':() => {const url=new URL(location.href);url.search=`?project=${current().id}&chat=popout&mode=${ui.chatMode}${ui.chatMode==='issue' && ui.issue ? `&issue=${ui.issue}` : ''}`;window.open(url.href,'_blank','noopener,noreferrer,width=620,height=850');},
  'back':() => {const url=new URL(location.href);url.search='';url.searchParams.set('project',current().id);location.href=url.href;},
  'copy-antigravity-workspace':() => copy($('#antigravity-workspace').value),
  'copy-config':() => copy($('#bridge-config').textContent),
  'copy-kickoff':el => copy(`你是 Stage Relay 成员 ${el.dataset.agent}（${name(el.dataset.agent)}）。请使用已登记的协作桥工具 relay_inbox 读取职责与任务，保留 cursor 并在每个工作阶段读取新消息。只执行分配给你的板块，在原应用中使用自己的工具；paused=true 时停止推进。进展通过 relay_report 汇报，完成后提交 review 和实际检查依据；遇到困难或新提案通过 relay_raise_issue 发起讨论，不代替用户决定。`),
  'send':sendMessage,
  'attach':() => {const f=$('#attachment-input');f.accept='';f.click();},
  'attach-image':() => {const f=$('#attachment-input');f.accept='image/*';f.click();},
  'remove-file':el => {const t=currentThread();if(!t)return;ui.files[t.id].splice(Number(el.dataset.index),1);render();},
  'mention':() => {
    const t = currentThread();
    if (!t) return;
    const list = t.members.filter(id => id !== 'user');
    openModal('提及成员',`<p class="modal-lead">${t.mode === 'project' ? '选择项目成员' : '选择成员'}，将名字插入消息；${t.mode === 'project' ? '项目群聊对所有任务成员可见' : '议题中的所有成员都可以读取群聊'}。</p><div class="stack">${list.length ? list.map(id => btn('insert-mention',esc(name(id)),'plus','',`data-agent="${id}"`)).join('') : '<div class="empty">当前项目还没有其他成员。</div>'}</div>`);
  },
  'insert-mention':el => {
    const t = currentThread();
    const id = el.dataset.agent;
    const label = name(id);
    const ambiguous = state.agents.some(a => a.id !== id && (a.id === label || a.name === label));
    if (t) ui.drafts[t.id] = (ui.drafts[t.id] || '') + `@${ambiguous ? id : label} `;
    closeModal(); render(); $('#chat-input')?.focus();
  },
  'alert-engine':el => {
    alerts.unlockAudio();
    alerts.updatePrefs({ engine: el.dataset.engine === 'system' ? 'system' : 'synth' });
    updateAlertUi(true);
    alerts.playTone('normal', { force: true });
  },
  'alert-test':el => {
    alerts.unlockAudio();
    alerts.playTone(el.dataset.tone || 'normal', { force: true });
  },
  'alert-clear-unread':() => {
    alerts.markAllRead();
    updateAlertUi(true);
  },
  'alert-jump':el => {
    const item = alerts.findItem(el.dataset.alertId);
    if (!item) return;
    alerts.markRead(item.id);
    jumpToAlert(item);
    updateAlertUi(true);
  },
};

// A rebuild between mousedown and mouseup removes the pressed element, so the
// click never fires and the button looks dead — the user presses again and it
// works "sometimes". Remember what was pressed on pointerdown and, if the click
// lands on something else, resolve the action from that record.
let pressedAction = null;
document.addEventListener('pointerdown',event => {
  alerts.unlockAudio();
  const el = event.target.closest?.('[data-action]');
  pressedAction = el && !el.disabled
    ? {action: el.dataset.action, dataset: {...el.dataset}, at: Date.now()}
    : null;
}, true);
document.addEventListener('click',async event => {
  let el = event.target.closest('[data-action]');
  if (!el && pressedAction && Date.now() - pressedAction.at < 1500) {
    // Only a missing target indicates replacement between down and click.
    // A disabled replacement is a fresh decision and must stay disabled.
    el = {dataset: pressedAction.dataset, disabled: false};
  }
  pressedAction = null;
  if (!el || el.disabled) return;
  const pop = el.closest?.('[popover]');
  if (pop && !el.dataset?.keepPopover && typeof pop.hidePopover === 'function') {
    try { pop.hidePopover(); } catch {}
  }
  const action = actions[el.dataset.action];
  if (action) {
    try {await action(el);} catch (error) {toast(error.message,true);}
  }
});
document.addEventListener('submit',async event => {
  if (event.target.id !== 'modal-form') return;
  event.preventDefault();
  const submit = $('button[type="submit"]',event.target);
  submit.disabled = true;
  try {await modalSubmit?.(event.target);} catch (error) {$('#form-error').hidden=false;$('#form-error').textContent=error.message;}
  finally {if (submit.isConnected) submit.disabled=false;}
});
document.addEventListener('input',event => {
  if (event.target.id === 'chat-input') {const t=currentThread();if(t)ui.drafts[t.id]=event.target.value;}
  if (event.target.dataset?.alertVolume) {
    const pct = Number(event.target.value);
    if (Number.isFinite(pct)) {
      alerts.updatePrefs({ volume: pct / 100 });
      const lbl = $('#alert-panel')?.querySelector?.('label[for="alert-vol-range"]');
      if (lbl) lbl.textContent = `音量 ${Math.round(alerts.prefs.volume * 100)}%`;
    }
  }
});
document.addEventListener('compositionstart',event => {
  if (event.target.id === 'chat-input') ui.composing=true;
});
document.addEventListener('compositionend',event => {
  if (event.target.id !== 'chat-input') return;
  ui.composing=false;
  const t=currentThread();if(t)ui.drafts[t.id]=event.target.value;
  // Keep the focused composer mounted even after the IME commit; a full
  // refresh occurs on blur or when the user explicitly opens another thread.
});
document.addEventListener('focusout',event => {
  if (event.target.id === 'chat-input' && !ui.composing && ui.pendingRender) {ui.pendingRender=false;queueMicrotask(() => {if (document.activeElement?.id !== 'chat-input') render();else ui.pendingRender=true;});}
});
document.addEventListener('toggle',event => {
  if (event.target.classList?.contains('exec-drawer')) ui.execOpen = event.target.open;
  const memberId = event.target.dataset?.memberCapsule;
  if (memberId) {
    if (event.target.open) ui.openMembers.add(memberId);
    else ui.openMembers.delete(memberId);
  }
  if (event.target.id === 'alert-panel' && event.newState === 'open') {
    alerts.unlockAudio();
    syncAlertPanel(true);
  }
  const isAnchoredPopover = event.target.classList?.contains('pd-popover-menu') || event.target.id === 'alert-panel';
  if (isAnchoredPopover && event.newState === 'open' && !globalThis.CSS?.supports?.('position-area: block-end')) {
    const pop = event.target;
    const trigger = document.querySelector(`[popovertarget="${pop.id}"]`);
    if (trigger && typeof trigger.getBoundingClientRect === 'function') {
      const tr = trigger.getBoundingClientRect();
      const pr = pop.getBoundingClientRect();
      const left = Math.max(8, Math.min(window.innerWidth - pr.width - 8, tr.right - pr.width));
      const top = (tr.bottom + pr.height + 12 > window.innerHeight && tr.top > pr.height + 12)
        ? tr.top - pr.height - 6
        : tr.bottom + 6;
      pop.style.left = `${left}px`;
      pop.style.top = `${top}px`;
    }
  }
}, true);
// Scrolling is how a message enters view without clicking anything: observe it so
// "actually looked at" is honoured, not only when a thread is first opened.
let settleTimer = null;
const queueSettle = () => {clearTimeout(settleTimer); settleTimer = setTimeout(() => {settleMentions();}, 180);};
document.addEventListener('scroll',queueSettle,true);
document.addEventListener('wheel',queueSettle,{passive:true,capture:true});
document.addEventListener('keyup',event => {if (['PageUp','PageDown','ArrowUp','ArrowDown','Home','End',' '].includes(event.key)) queueSettle();});
document.addEventListener('visibilitychange',() => {if (document.visibilityState === 'visible') queueSettle();});
window.addEventListener('focus',queueSettle);
document.addEventListener('change',event => {
  const el = event.target;
  if (el.dataset.choice) {ui.choices[el.dataset.choice]=el.value;render();}
  if (el.dataset.resolveArchive) {ui.resolveArchive[el.dataset.resolveArchive]=el.checked;}
  if (el.dataset.alertPref) {
    alerts.unlockAudio();
    alerts.updatePrefs({ [el.dataset.alertPref]: el.checked });
    updateAlertUi(true);
    if (el.dataset.alertPref === 'enabled' && el.checked) alerts.playTone('normal', { force: true });
    return;
  }
  if (el.dataset.alertCat) {
    alerts.updatePrefs({ categories: { [el.dataset.alertCat]: el.checked } });
    updateAlertUi(true);
    return;
  }
  if (el.dataset.alertVolume) {
    alerts.unlockAudio();
    alerts.playTone('normal', { force: true });
    return;
  }
  if (el.id === 'needs-decision') {
    $('#decision-fields').hidden=!el.checked;
    $('#decision-fields').querySelectorAll('input,textarea').forEach(input => input.required=el.checked);
  }
});
document.addEventListener('keydown',event => {
  alerts.unlockAudio();
  const alertOpen = $('#alert-panel')?.matches?.(':popover-open');
  if (event.key === 'Escape' && !event.isComposing && !modal.open && !alertOpen && !ui.standalone && !isGlobalPage()) {ui.chat=false;saveChat();render();}
  if (!event.isComposing && event.key === 'Enter' && (event.ctrlKey || event.metaKey) && event.target.id === 'chat-input') {event.preventDefault();sendMessage().catch(error => toast(error.message,true));}
});
$('#attachment-input').addEventListener('change',async event => {
  const input = event.target;
  const thread = currentThread();
  if (!thread || thread.locked) return;
  const issue = thread.id;
  const existing = ui.files[issue] || [];
  try {
    if (existing.length+input.files.length>5) throw new Error('一条消息最多 5 个附件。');
    for (const file of input.files) {
      if (file.size>5*1024*1024) throw new Error(`${file.name} 超过 5 MB。`);
      const data = await new Promise((resolve,reject) => {const reader=new FileReader();reader.onload=() => resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
      const result = await request('/api/upload',{method:'POST',headers:{'Content-Type':'application/json','X-Relay-Client':'panel'},body:JSON.stringify({name:file.name,data,project_id:current().id})});
      existing.push(result);ui.files[issue]=existing;
    }
  } catch(error) {toast(error.message,true);}
  finally {input.value='';render();}
});
// Volatile timestamps change on every poll without changing anything the page
// shows: a member's last contact, a host's freshness stamp, a job's updated
// field. Treating them as "state changed" rebuilt the whole panel every 2.5 s,
// which drops a click that lands between mousedown and mouseup — the user sees a
// button that "sometimes does nothing". Compare everything else.
const VOLATILE_KEYS = new Set(['last_seen', 'seen', 'updated', 'runtime_hash', 'activity_hash']);
function renderKey(value) {
  if (Array.isArray(value)) return '[' + value.map(renderKey).join(',') + ']';
  if (value && typeof value === 'object') {
    return '{' + Object.keys(value).filter(k => !VOLATILE_KEYS.has(k)).sort()
      .map(k => JSON.stringify(k) + ':' + renderKey(value[k])).join(',') + '}';
  }
  return JSON.stringify(value === undefined ? null : value);
}
// Native activity is written by a running agent on every step, so it changes on
// almost every poll. It is only rendered inside the chat drawer's execution log,
// so while that drawer is closed it cannot change anything on screen — counting
// it rebuilt the whole panel every 2.5 s under a running session, which replaced
// buttons between pointerdown and click and made them look dead.
function comparableState(data) {
  if (!data) return data;
  if ((ui.chat && !isGlobalPage()) || !data.runtime || typeof data.runtime !== 'object') return data;
  const runtime = {...data.runtime};
  delete runtime.activity;
  return {...data, runtime};
}
function patchRegions(scopes = []) {
  if (!state || ui.standalone) return false;
  const set = new Set(scopes);
  if (!set.size || set.has('full')) return false;
  if (ui.page === 'private') {
    if (!set.has('private')) return false;
    const privSlot = $('[data-region="private"]');
    if (!privSlot) return false;
    privSlot.outerHTML = privateDeskPage();
    const pb = $('[data-region="private-badge"]');
    if (pb) pb.innerHTML = privateBadge();
    updateSyncBadge();
    return true;
  }
  if (set.has('private')) {
    const pb = $('[data-region="private-badge"]');
    if (pb) pb.innerHTML = privateBadge();
  }
  if (isGlobalPage() || ui.page !== 'overview') return false;
  const p = current();
  if (!p || p.discussion) return false;

  // Verify mounted overview regions exist before attempting surgical patch.
  const membersSlot = $('[data-region="members"]');
  const boardSlot = $('[data-region="board"]');
  if (!membersSlot || !boardSlot) return false;

  let patched = false;
  if (set.has('members')) {
    membersSlot.innerHTML = cards(p);
    patched = true;
  } else if (set.has('activity')) {
    syncLatestActivityDom(state, p, document);
    patched = true;
  }
  if (set.has('progress')) {
    const el = $('[data-region="progress"]');
    if (el) { el.innerHTML = progress(p); patched = true; }
  }
  if (set.has('board')) {
    boardSlot.innerHTML = tasks(p);
    patched = true;
  }
  if (set.has('issues')) {
    const el = $('[data-region="issues"]');
    if (el) { el.innerHTML = overviewIssues(p); patched = true; }
  }
  if (set.has('rail') || set.has('timeline')) {
    const el = $('[data-region="rail"]');
    if (el) { el.innerHTML = p.closed ? closedRail(p) : decisions(p); patched = true; }
  }
  if (set.has('header')) {
    const el = $('[data-region="header"]');
    if (el) { el.innerHTML = projectHeader(p); patched = true; }
  }
  if (set.has('sidebar')) {
    const badgeSlot = $('[data-region="issues-badge"]');
    if (badgeSlot) {
      const openCount = p.issues.filter(i => i.status === 'open').length;
      const mentionTotal = p.mention_total || 0;
      badgeSlot.innerHTML = (openCount || mentionTotal)
        ? `<b class="count${mentionTotal ? ' mention' : ''}"${mentionTotal ? ` title="${mentionTotal} 条提到你的未读消息"` : ''}>${mentionTotal ? `@${mentionTotal}` : openCount}</b>`
        : '';
      patched = true;
    }
  }
  if (set.has('chat') && ui.chat) {
    const scroller = $('[data-region="chat-messages"]');
    const thread = currentThread(p);
    if (scroller && thread) {
      const atBottom = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop < 55;
      const prevTop = scroller.scrollTop;
      scroller.innerHTML = chatLog(thread);
      scroller.scrollTop = atBottom ? scroller.scrollHeight : prevTop;
      settleMentions();
      patched = true;
    }
  }
  if (set.has('exec') && ui.chat && ui.execOpen) {
    const el = $('[data-region="exec-drawer"]');
    if (el) { el.innerHTML = execLog(p); patched = true; }
  }
  updateSyncBadge();
  return patched;
}

function applyIncrementalUpdate(scopes = []) {
  const onlyActivity = scopes.length > 0 && scopes.every(s => s === 'activity' || s === 'exec');
  if (onlyActivity && !(ui.chat && ui.execOpen)) {
    if (!isGlobalPage() && ui.page === 'overview' && current()) {
      syncLatestActivityDom(state, current(), document);
    }
    updateSyncBadge();
    return 'activity-only';
  }
  if (patchRegions(scopes)) return 'patched';
  if (ui.composing || document.activeElement?.id === 'chat-input') {
    ui.pendingRender = true;
    updateSyncBadge();
    return 'deferred';
  }
  ui.pendingRender = false;
  try { render(); } catch (error) { toast(`页面渲染出错：${error.message}`, true); }
  return 'rendered';
}

function updateConnectionModalStatus() {
  if (modal.open && modal.dataset.connectionAgent && $('#connection-status')) {
    const id = modal.dataset.connectionAgent;
    const online = state.runtime?.hosts?.some(h=>h.agent===id && h.online)
      || state.codexNative?.some(h=>h.agent===id && h.connected);
    if (online) $('#connection-status').textContent='原生应用已连接';
    else if (member(id)?.last_seen) $('#connection-status').textContent='协作工具已收到调用，原生 Agent 尚未确认在线';
  }
}

async function syncEventsOnce(waitSeconds = 8) {
  const params = new URLSearchParams({
    after: String(ui.lastSeq || 0),
    runtime: ui.runtimeHash || '',
    activity: ui.activityHash || '',
    wait: String(waitSeconds),
  });
  const response = await fetch(`/api/events?${params.toString()}`);
  if (response.status === 404) return { unsupported: true };
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '同步请求失败');
  if (typeof data?.changed !== 'boolean') return { unsupported: true };

  const wasOffline = ui.offline;
  ui.offline = false;
  ui.lastSyncedAt = Date.now();
  if (typeof data.seq === 'number') ui.lastSeq = Math.max(ui.lastSeq, data.seq);
  if (data.runtime_hash) ui.runtimeHash = data.runtime_hash;
  if (data.activity_hash) ui.activityHash = data.activity_hash;

  if (wasOffline) {
    const prevState = state;
    document.body.classList?.toggle?.('is-offline', false);
    if (data.state) state = data.state;
    if (data.state && prevState) handleIncomingAlerts(prevState, state);
    if (!ui.composing && document.activeElement?.id !== 'chat-input') render();
    else ui.pendingRender = true;
    return { changed: true, mode: 'reconnected' };
  }

  if (!data.changed) {
    updateSyncBadge();
    return { changed: false, mode: 'idle' };
  }

  const deskKey = d => {
    const host = d?.runtime?.hosts?.find(h=>h.agent==='deepseek');
    return renderKey([d?.private_desks,host?.online,host?.private_orders,host?.private_returns,host?.sessions?.map(s=>[s.id,s.title])]);
  };
  const prevDesk = deskKey(state);
  const prevState = state;
  if (data.state) {
    state = data.state;
  } else if (data.activity && state?.runtime) {
    state.runtime = { ...state.runtime, activity: data.activity };
  }
  if (data.state && prevState) handleIncomingAlerts(prevState, state);
  if (modal.open && prevDesk !== deskKey(state)) {
    const title = $('#modal-title')?.textContent;
    if (title === '绑定 DSH 主管' && !modal.querySelector('select')?.value) bindPrivateDesk();
  }
  const mode = applyIncrementalUpdate(data.scopes || []);
  updateConnectionModalStatus();
  return { changed: true, mode, scopes: data.scopes || [] };
}

async function startEventLoop() {
  if (ui.eventLoopActive) return;
  ui.eventLoopActive = true;
  while (ui.eventLoopActive) {
    try {
      const res = await syncEventsOnce(8);
      if (res.unsupported) {
        ui.eventLoopActive = false;
        setInterval(poll, 2500);
        return;
      }
    } catch {
      if (!ui.offline) {
        ui.offline = true;
        document.body.classList?.toggle?.('is-offline', true);
        if (ui.composing || document.activeElement?.id === 'chat-input') {
          ui.pendingRender = true;
          updateSyncBadge();
        } else {
          try { render(); } catch (error) { toast(error.message, true); }
        }
      } else {
        updateSyncBadge();
      }
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
  }
}

async function poll() {
  if (ui.polling) return;
  ui.polling = true;
  try {
    const next = await request('/api/state');
    const changed = !state || renderKey(comparableState(state)) !== renderKey(comparableState(next)) || ui.offline;
    const deskKey = data => {
      const host = data?.runtime?.hosts?.find(h=>h.agent==='deepseek');
      return renderKey([data?.private_desks,host?.online,host?.private_orders,host?.private_returns,host?.sessions?.map(s=>[s.id,s.title])]);
    };
    const privateChanged = deskKey(state) !== deskKey(next);
    const prevState = state;
    state = next; ui.offline = false; ui.lastSyncedAt = Date.now();
    if (prevState) handleIncomingAlerts(prevState, state);
    if (typeof state.revision === 'number') ui.lastSeq = Math.max(ui.lastSeq, state.revision);
    if (state.runtime_hash) ui.runtimeHash = state.runtime_hash;
    if (state.activity_hash) ui.activityHash = state.activity_hash;
    if (privateChanged && modal.open) {
      const title = $('#modal-title')?.textContent;
      if (title === '绑定 DSH 主管' && !modal.querySelector('select')?.value) bindPrivateDesk();
    }
    if (changed) {
      if (ui.composing || document.activeElement?.id === 'chat-input') ui.pendingRender = true;
      else { ui.pendingRender = false; try {render();} catch(error) {toast(`页面渲染出错：${error.message}`,true);} }
    } else if (!isGlobalPage() && ui.page === 'overview' && current()) {
      syncLatestActivityDom(state, current(), document);
      updateSyncBadge();
    }
    updateConnectionModalStatus();
  } catch {if (!ui.offline) {ui.offline=true;if (ui.composing || document.activeElement?.id === 'chat-input') ui.pendingRender=true;else {try {render();} catch(error) {toast(error.message,true);}}}}
  finally {ui.polling=false;}
}
function bootMessage(error, override) {
  // A render fault must never be reported as "the panel is not running": that
  // sends the user to restart a service that is actually up. Show what broke.
  const offline = override ? override.offline : ui.offline;
  const loaded = override ? override.hasState : !!state;
  return !offline && loaded
    ? `<div class="boot">页面渲染出错<span>${esc(error.message)}</span><span>本地服务在线，数据已保存在 workspace.sqlite3；刷新可重试，若持续出现请把这段提示发给项目成员。</span></div>`
    : `<div class="boot">无法连接本地面板<span>${esc(error.message)}</span><span>运行“启动 Stage Relay.cmd”，然后刷新此页面。</span></div>`;
}
try {
  state = await request('/api/state');
  ui.lastSeq = typeof state.revision === 'number' ? state.revision : 0;
  ui.runtimeHash = state.runtime_hash || '';
  ui.activityHash = state.activity_hash || '';
  ui.lastSyncedAt = Date.now();
  alerts.seedBaseline(state, { detectStall, toDate });
  const p = current();
  if (!p && !ui.standalone && !isGlobalPage()) ui.page = 'private';
  ui.project=p?.id || null;
  if (p) localStorage.setItem('relay.project', ui.project);
  if (ui.issue && !currentIssue()) ui.issue = null;
  const remembered = localStorage.getItem('relay.chat');
  if (!remembered && p?.demo && !ui.issue) {ui.issue=p.issues[0]?.id;ui.chat=true;}
  if (ui.chat && ui.chatMode === 'issue' && !ui.issue) ui.chatMode = 'project';
  saveChat();
  render();
  setInterval(updateSyncBadge, 1000);
  setInterval(checkStallAlerts, 30000);
  startEventLoop();
  if (ui.page === 'settings') refreshStorage().catch(error => toast(error.message,true));
} catch(error) {
  $('#app').innerHTML = bootMessage(error);
}
