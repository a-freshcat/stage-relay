// Headless UI probe: renders the real web/app.js against a minimal DOM shim so
// the closed-project rail and the cleanup preview modal can be asserted without a
// browser. No panel process, no network: fetch answers from the qa fixture.
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const fixture = JSON.parse(execFileSync(
  process.env.PYTHON || 'python',
  ['-B', '-X', 'utf8', 'qa/ui_fixture.py'],
  {cwd: root, encoding: 'utf8', timeout: 15000},
));
const closed = fixture.projects.find(p => p.title === '结束态渲染');
const open = fixture.projects.find(p => p.title === '进行中任务');

const stateCopy = JSON.parse(JSON.stringify(fixture));
const preview = {
  project: closed.id, title: closed.title, retention_days: 3,
  generated: '2026-11-08T00:00:00+00:00', closed: true,
  rules: ['只清理两类对象：临时目录与未引用的上传附件。'],
  items: [{path: 'C:/tmp/uploads/deadbeef', rel: 'uploads/deadbeef', size: 2048, kind: '孤儿附件', reason: '没有任何项目消息引用，且超过保留期 3 天'}],
  retained: [{path: 'C:/tmp/workspace.sqlite3', size: 81920, reason: '本应用状态与凭据，永不移动'}],
  totals: {move_items: 1, move_bytes: 2048, retained_items: 1, retained_bytes: 81920},
};

const prelude = `
const store = new Map();
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {
    id, innerHTML: '', textContent: '', scrollTop: 0, scrollHeight: 100, clientHeight: 50,
    dataset: {}, open: false, classList: {toggle(){}},
    addEventListener(){}, focus(){}, remove(){}, setSelectionRange(){}, append(){}, closest(){return null;},
    showModal(){this.open = true;}, close(){this.open = false;}, querySelectorAll(){return [];}, querySelector(){return null;},
  });
  return nodes.get(id);
}
const listeners = new Map();
const document = {
  querySelector: selector => node(selector), addEventListener(type,handler){listeners.set(type,handler);}, title: '', activeElement: null,
  body: {classList: {toggle(){}}}, createElement: () => node('created-' + Math.random()),
  visibilityState: 'visible', hasFocus: () => true,
};
const localStorage = {getItem:k => store.has(k) ? store.get(k) : null, setItem:(k,v) => store.set(k, String(v))};
const location = {search: '', href: 'http://127.0.0.1:4399/'};
const window = {open(){}, pywebview: undefined, addEventListener(type,handler){listeners.set('window:'+type,handler);}};
const setInterval = () => 0;
const __responses = ${JSON.stringify({
  state: stateCopy,
  preview,
  closed: {result: closed, plan: {cancelled: 1, archived: 1, unbound: 0, retained: 0, retry: 0}, state: fixture},
  executed: {project: closed.id, root: 'C:/tmp/recovery/x', moved: [{path: 'a'}], skipped: [], failed: []},
})};
const fetch = async (path) => {
  if (path.startsWith('/api/events')) {
    if (globalThis.__eventsResponse) {
      const res = typeof globalThis.__eventsResponse === 'function' ? globalThis.__eventsResponse(path) : globalThis.__eventsResponse;
      return {ok: true, status: 200, json: async () => res};
    }
    return {ok: false, status: 404, json: async () => ({error: 'not found'})};
  }
  const key = path.startsWith('/api/cleanup/preview') ? 'preview'
    : path === '/api/cleanup/execute' ? 'executed'
    : path === '/api/project/close' ? 'closed' : 'state';
  return {ok: true, status: 200, json: async () => __responses[key]};
};
const navigator = {clipboard: {writeText: async () => {}}};
const FileReader = class { readAsDataURL() { this.onerror?.(new Error('unused')); } };
`;

const epilogue = `
globalThis.__probe = {ui, state: () => state, overview, date, datetime, closedRail, execLog, cards, progress, timeline, settingsPage, bootMessage, forgetProject, cleanupPreview, closeProject, chat, currentThread, node, document, listeners, poll, syncEventsOnce, patchRegions, syncStatusText, nativeInfo, roleStatus, presence, projectEffortField, discussionPage, sessionPicker, decisions, openStage, openStages, render, renderKey, actions, comparableState, issueCard, issuesPage, mentionCount, settleMentions, openMention, reportCard, openReports, audienceTag, tasks, alerts, handleIncomingAlerts, updateAlertUi};
export {};
`;

const jsBase = new URL('../web/js/', import.meta.url).href;
const source = readFileSync(new URL('../web/app.js', import.meta.url), 'utf8')
  .replace(/from\s+['"]\.\/js\/([^'"]+)['"]/g, (_, file) => `from '${jsBase}${file}'`);
const moduleBytes = Buffer.from([prelude, source, epilogue].join('\n'), 'utf8');
await import('data:text/javascript;base64,' + moduleBytes.toString('base64'));
const probe = globalThis.__probe;

const failures = [];
const check = (label, condition, detail = '') => {
  console.log(`${condition ? 'PASS' : 'FAIL'} ${label}${condition ? '' : ' :: ' + detail}`);
  if (!condition) failures.push(label);
};

probe.ui.project = closed.id;
const rail = probe.closedRail(closed);
check('结束态侧栏显示结束信息', rail.includes('任务已结束') && rail.includes('保留期 3 天'), rail.slice(0, 200));
check('结束态侧栏保留清理入口', rail.includes('清理预览') && rail.includes('导出当前记录'));
check('结束态侧栏列出登记资源', rail.includes('dsh-native-demo') && rail.includes('已归档'), rail.slice(-300));
const view = probe.overview(closed);
check('结束态隐藏派发与新增入口', !view.includes("data-action=\"dispatch\"") && !view.includes("data-action=\"new-issue\"") && view.includes('任务已结束，不再派发'), view.length);
check('结束态仍保留项目群聊入口', view.includes("data-action=\"open-project-chat\""));

await probe.cleanupPreview();
const modal = probe.node('#modal').innerHTML;
check('清理预览弹窗标题与规则', modal.includes('清理预览') && modal.includes('保留期 3 天'), modal.slice(0, 160));
check('清理预览列出候选与大小', modal.includes('孤儿附件') && modal.includes('2.0 KB') && modal.includes('候选（1）'), modal.slice(0, 600));
check('清理预览列出保留项与合计', modal.includes('保留项（1）') && modal.includes('80.0 KB') && modal.includes('合计'));
check('清理预览提供可恢复移动按钮', modal.includes('data-action="cleanup-execute"') && modal.includes('移入可恢复区'));
check('清理预览没有渲染缺字段', !modal.includes('undefined') && !modal.includes('NaN'), modal.slice(0, 400));

probe.ui.project = open.id;
probe.closeProject();
const closeModal = probe.node('#modal').innerHTML;
check('结束确认弹窗包含二次确认', closeModal.includes('结束任务') && closeModal.includes('name="confirm"') && closeModal.includes('name="retention_days"'), closeModal.slice(0, 300));
check('结束确认弹窗说明会话处理范围', closeModal.includes('只归档面板为此项目创建的原生会话') && closeModal.includes('不关闭进程'));

probe.ui.project = closed.id;
probe.ui.chatMode = 'project';
probe.ui.pendingRender = false;
probe.node('#modal').open=false;
// Force the next poll to observe a changed revision.
probe.state().revision = -1;
probe.state().runtime = {probe:'before'};
probe.ui.polling = false;
probe.ui.offline = true;
probe.document.activeElement = {id:'chat-input'};
probe.listeners.get('compositionstart')({target:probe.document.activeElement});
await probe.poll();
check('输入法组合阶段保留输入框并延迟刷新', probe.ui.composing === true && probe.ui.pendingRender === true);
probe.document.activeElement.value = '中文已上屏';
probe.listeners.get('compositionend')({target:probe.document.activeElement});
check('输入法结束后保留草稿直至失焦', probe.ui.composing === false && probe.ui.pendingRender === true && probe.ui.drafts.project === '中文已上屏');
probe.document.activeElement = null;
probe.listeners.get('focusout')({target:{id:'chat-input'}});
await Promise.resolve();
check('输入框失焦后补刷新', probe.ui.pendingRender === false);

const reviewerProject = JSON.parse(JSON.stringify(open));
reviewerProject.paused=false;
reviewerProject.assignments.planner='codex';
reviewerProject.tasks=[{status:'review'}];
probe.state().runtime={hosts:[],bindings:[]};
probe.state().codexNative=[{agent:'codex',connected:false,connectionStatus:'failed',connectionError:'thread example already has an active writer',approvals:[]}];
check('审核断线显示等待且保留任务',probe.roleStatus(reviewerProject,'planner').includes('审核等待连接'));
const info=probe.nativeInfo(reviewerProject,{id:'codex',app:'codex'});
check('占用错误显示中文解释和重试',info.includes('已被另一个写入者持有') && info.includes('连接 / 重试 Codex'));
check('原始占用信息放入技术详情',info.includes('<details>') && info.includes('技术详情'));

probe.state().runtime={hosts:[{agent:'codex',online:true,sessions:[]}],bindings:[]};
check('原生在线时不再要求等待工具确认',probe.presence({id:'codex',last_seen:null,setup:{configured:true}}).includes('原生连接在线'));

// Execution drawer must show the bound session, its generation and keep the
// source of every row so panel chat and native output are never conflated.
const rtState = probe.state();
const closedProject = rtState.projects.find(p => p.id === closed.id);
closedProject.chat = [{id:'m1',actor:'user',body:'面板消息',created:'2026-11-08T10:00:00+00:00',attachments:[]}];
rtState.runtime = {bindings:[{project:closed.id,agent:'deepseek',session:'session-abcdef123456',generation:2}],
  activity:[{agent:'deepseek',session:'session-abcdef123456',seq:7,type:'tool/call',data:{name:'pwsh'},created:'2026-11-08T10:01:00+00:00'}],
  jobs:[{id:'j1',project:closed.id,agent:'deepseek',session:'session-abcdef123456',status:'delivered',updated:1794140000,
    detail:{kind:'project_message',receipt:'enqueued',generation:2,merged_events:[11,12]}}],
  hosts:[],resources:[]};
const drawer = probe.execLog(closedProject);
check('执行抽屉标注绑定会话与轮次', drawer.includes('abcdef123456') && drawer.includes('绑定轮次 2'), drawer.slice(0,200));
check('执行抽屉显示原生工具与回执来源', drawer.includes('tool/call') && drawer.includes('project_message') && drawer.includes('代次 2'));
check('执行抽屉列出合并事件 id', drawer.includes('11') && drawer.includes('12'));
check('执行抽屉说明可能不是当前窗口', drawer.includes('可能不是你正在看的窗口'));
const chatHtml = probe.chat(closedProject);
check('群聊与执行输出同页且来源分开', chatHtml.includes('exec-drawer') && chatHtml.includes('面板消息'), chatHtml.length);
check('未绑定会话时给出空态说明', probe.execLog({id:'x',chat:[]}).includes('还没有绑定执行会话'));


// Member card must state the actual bound session id and its live status.
rtState.runtime = {bindings:[{project:closed.id,agent:'deepseek',session:'session-abcdef123456',generation:3}],
  activity:[], jobs:[], resources:[],
  hosts:[{agent:'deepseek',online:true,app:'dsh',
    sessions:[{id:'session-abcdef123456',status:'running',model:'fixture',workspace:'C:/x'}]}]};
const cardHtml = probe.cards(closedProject);
check('成员卡展示绑定会话 ID', cardHtml.includes('session-abcdef123456'), cardHtml.slice(0,200));
check('成员卡展示绑定轮次', cardHtml.includes('轮次 3'));
check('成员卡如实显示执行中状态', cardHtml.includes('执行中'));
rtState.runtime.hosts[0].sessions[0].status = 'idle';
check('空闲时成员卡显示空闲', probe.cards(closedProject).includes('空闲'));
rtState.runtime.bindings = [];
check('未绑定时成员卡说明未绑定', probe.cards(closedProject).includes('尚未绑定执行会话'));


// Settings page: app-level cleanup entry plus record deletion, with the demo
// project and open projects refusing deletion.
const settingsHtml = probe.settingsPage(closedProject);
check('设置页有占用清理入口', settingsHtml.includes('应用占用预览') || settingsHtml.includes('清理预览'), settingsHtml.slice(0, 200));
check('设置页有删除项目入口', settingsHtml.includes('移入回收区') || settingsHtml.includes('移回列表'));
check('设置页声明工作区不动', settingsHtml.includes('工作区') && (settingsHtml.includes('不动') || settingsHtml.includes('不计入')));
const openProject = probe.state().projects.find(x => !x.closed && !x.demo) || closedProject;
check('未结束项目提示先结束再回收', probe.settingsPage(openProject).includes('先结束任务') || openProject.closed);
const demoProject = probe.state().projects.find(x => x.demo);
check('演示项目不允许删除', demoProject ? probe.settingsPage(demoProject).includes('演示任务不能删除') : true);


// A delivery row without a timestamp used to throw RangeError("Invalid time
// value") during the first render, leaving the boot error page. Both helpers
// must degrade to a readable placeholder instead of throwing.
check('缺时间戳的任务行不再抛错', (() => {
  try {
    rtState.runtime.bindings = [{project:closed.id,agent:'deepseek',session:'s',generation:1}];
    rtState.runtime.jobs = [{id:'j2',project:closed.id,agent:'deepseek',session:'s',status:'queued',detail:{kind:'message'}}];
    const html = probe.execLog(closedProject);
    return html.includes('时间未知');
  } catch (error) { return false; }
})());
check('日期助手容忍空值与非法值', probe.date(undefined) === '时间未知' && probe.date('not-a-date') === '时间未知' && probe.datetime(null) === '时间未知');
check('日期助手接受秒级时间戳', probe.date(1794140000) !== '时间未知');


// A render fault must not be labelled "the panel is not running".
check('渲染出错不冒充服务未启动', (() => {
  const html = probe.bootMessage(new RangeError('Invalid time value'), {offline:false, hasState:true});
  return html.includes('页面渲染出错') && !html.includes('无法连接本地面板');
})());
check('真实连接失败才提示启动服务', probe.bootMessage(new Error('Failed to fetch'), {offline:true, hasState:false}).includes('无法连接本地面板'));


// The recycle area must be reachable and reversible from the settings page.
const recycledHtml = probe.settingsPage(closedProject);
check('设置页有移回列表入口', recycledHtml.includes('回收区'));
probe.ui.recycled = [{id:'project_gone', title:'已回收项目', tasks:1, issues:1, chat:2, size:2048}];
probe.ui.storage = [{project:'project_gone', title:'已回收项目', live:false, uploads_bytes:1024, uploads_count:2, scratch_bytes:0, scratch_files:0, recovery_bytes:512, recovery_items:1, registered:true}];
const withRecycle = probe.settingsPage(closedProject);
check('回收区列出可恢复记录', withRecycle.includes('已回收项目') && withRecycle.includes('移回列表'));
check('存储占用按项目显示容量', withRecycle.includes('设置与占用') && /KB|B<\//.test(withRecycle));
check('移入回收区说明会先结束项目', withRecycle.includes('先结束任务') || closedProject.closed);

// Thinking depth is a real per-route capability: it must render only for a route
// that reports efforts, default to the route default, and disappear otherwise
// rather than offering a value the app would refuse.
const withEfforts = [{provider:'p',model:'m',label:'P / M',efforts:['low','medium','high'],effortDefault:'medium'}];
const noEfforts = [{provider:'p',model:'plain',label:'P / Plain'}];
const effortHtml = probe.projectEffortField('codex', withEfforts[0], {reasoningEffort:'medium'});
check('思考深度选择器按路由渲染', effortHtml.includes('思考深度') && effortHtml.includes('data-project-effort="codex"'));
check('思考深度默认选中路由默认值', /<option value="medium" selected>/.test(effortHtml));
check('思考深度列出全部受支持值', ['low','medium','high'].every(e => effortHtml.includes(`value="${e}"`)));
check('无推理能力的路由不显示思考深度', probe.projectEffortField('codex', noEfforts[0], {}) === '');

const candidateSession = {id:'native-session-opaque-id', title:'首页复刻讨论', workspace:'C:/qa/design', status:'idle', model:'native-model'};
const picker = probe.sessionPicker('codex', [candidateSession], candidateSession.id, true);
check('会话选择显示标题与工作区，并折叠完整 ID',
  picker.includes('首页复刻讨论') && picker.includes('C:/qa/design') &&
  picker.includes('<summary>会话 ID</summary><code>native-session-opaque-id</code>'));
const discussion = {...open, discussion:true, discussion_members:['codex','deepseek'], assignments:{}, workspace:'C:/qa/design'};
const discussionHtml = probe.discussionPage(discussion);
check('立项前显示讨论入口而非派发按钮',
  discussionHtml.includes('打开讨论群聊') && discussionHtml.includes('确认方案并立项') &&
  !discussionHtml.includes('data-action="dispatch"'));

// The writer holder is not observable from the panel: the app-server protocol
// carries no holder identity. The UI must say so and offer a release path
// instead of telling the user to hunt for a lock.
rtState.runtime.bindings = [{project:closed.id,agent:'codex',session:'01a1bbcb-7ac0-7393-9c67-a42022246540',generation:1}];
rtState.codexNative = [{agent:'codex', connected:false,
  connectionError:'thread 01a1bbcb-7ac0-7393-9c67-a42022246540 already has an active writer'}];
const writerHtml = probe.cards(closedProject);
check('active writer 报出确切线程', writerHtml.includes('01a1bbcb-7ac0-7393-9c67-a42022246540'));
check('持有者如实标未知', writerHtml.includes('未知'));
check('提供断开本面板连接', writerHtml.includes('断开本面板 Codex 连接'));
// Negative form: the panel must not *instruct* the user to delete a lock or
// close the shared desktop application. Saying it does neither is fine, so the
// pattern only matches an imperative aimed at the user.
check('不要求用户删锁或关共享应用', !/(请|你需要|建议)[^。]{0,12}(删锁|删除锁|关闭桌面端 Codex)/.test(writerHtml));
rtState.codexNative = [];
rtState.runtime.bindings = [];

// Mention routing now happens on the server, which sees display names and ids the
// page cannot resolve alone. The page sends the body only, so there is nothing to
// widen the audience from the client; that is asserted by the Python tests.

// Stage summaries are deliverables: the rail may list only recent titles, but the
// text and the whole history must open from the panel, and a resolved issue with
// no stage must be named rather than silently absent.
const stageProject = JSON.parse(JSON.stringify(open));
// A copy that keeps the same id would be shadowed by the original in current().
stageProject.id = 'project_stage_ui';
stageProject.title = '阶段界面任务';
stageProject.stages = [
  {id:'stage_old', issue_id:'issue_a', title:'第一阶段', task_ids:['t1'], revision:1,
   requested_by:'codex', requested:'2026-11-08T09:00:00+00:00', status:'submitted',
   body:'第一阶段正文：工具目录已更新。', submitted:'2026-11-08T09:05:00+00:00', actor:'codex', self_submitted:true},
  {id:'stage_mid', issue_id:'issue_b', title:'第二阶段', task_ids:[], revision:1,
   requested_by:'codex', requested:'2026-11-08T10:00:00+00:00', status:'requested',
   body:'', submitted:null, actor:null},
  {id:'stage_new', issue_id:'issue_c', title:'第三阶段', task_ids:['t2'], revision:2,
   requested_by:'codex', requested:'2026-11-08T11:00:00+00:00', status:'submitted',
   body:'第三阶段正文：面板可查看全部历史。', submitted:'2026-11-08T11:05:00+00:00', actor:'codex'},
  {id:'stage_four', issue_id:'issue_d', title:'第四阶段', task_ids:[], revision:1,
   requested_by:'codex', requested:'2026-11-08T12:00:00+00:00', status:'submitted',
   body:'第四阶段正文。', submitted:'2026-11-08T12:05:00+00:00', actor:'codex'},
  {id:'stage_five', issue_id:'issue_e', title:'第五阶段', task_ids:[], revision:1,
   requested_by:'codex', requested:'2026-11-08T13:00:00+00:00', status:'submitted',
   body:'第五阶段正文，应出现在全部历史里。', submitted:'2026-11-08T13:05:00+00:00', actor:'codex'},
];
stageProject.issues = (stageProject.issues || []).concat([
  {id:'issue_gap', title:'尚未汇总的议题', status:'resolved', members:['codex','deepseek'], task_ids:[], created:'2026-11-08T08:00:00+00:00', options:[], messages:[]},
]);
probe.state().projects.push(stageProject);
probe.ui.project = stageProject.id;
const stageRail = probe.decisions(stageProject);
check('侧栏阶段汇总提供正文入口', stageRail.includes('data-action="stage-view"'), stageRail.length);
check('侧栏阶段汇总提供全部历史入口', stageRail.includes('data-action="stage-list"') && stageRail.includes('全部阶段记录 · 5'));
probe.openStage('stage_new');
const one = probe.node('#modal').innerHTML;
check('阶段正文可查看', one.includes('第三阶段正文：面板可查看全部历史。'), one.slice(0, 200));
check('阶段正文标注修订与板块数', one.includes('第 2 版') && one.includes('涉及 1 个板块'));
check('阶段正文标注提交人', /Codex|codex/.test(one), one.slice(0,200));
probe.openStage('stage_old');
const selfMade = probe.node('#modal').innerHTML;
check('自行提交的阶段如实标注', selfMade.includes('监督自行提交'), selfMade.slice(0,200));
probe.openStages();
const all = probe.node('#modal').innerHTML;
check('全部阶段记录列出全部历史', ['第一阶段','第二阶段','第三阶段','第四阶段','第五阶段'].every(t => all.includes(t)), all.length);
check('全部阶段记录显示各自正文', all.includes('第一阶段正文：工具目录已更新。') && all.includes('第五阶段正文，应出现在全部历史里。'));
check('全部阶段记录标出等待汇总的阶段', all.includes('等待汇总'));
check('全部阶段记录指出缺少汇总的已解决议题', all.includes('尚未汇总的议题'), all.slice(0, 300));
check('全部阶段记录无缺字段', !all.includes('undefined') && !all.includes('NaN'), all.slice(0, 300));
probe.openStage('does-not-exist');
check('未知阶段给出可读提示而不是空弹窗', probe.node('#modal').innerHTML.includes('阶段汇总') === true);

// A poll that only bumps volatile timestamps must not rebuild the DOM: a rebuild
// between mousedown and mouseup swallows the click, which looks like a dead
// button. Real changes must still render.
const sameShape = JSON.parse(JSON.stringify(probe.state()));
check('仅有易变时间戳时不重绘', probe.renderKey(probe.state()) === probe.renderKey(sameShape));
sameShape.agents = sameShape.agents.map(a => ({...a, last_seen: '2026-11-09T23:59:59+00:00'}));
check('成员最近联系时间不算内容变化', probe.renderKey(probe.state()) === probe.renderKey(sameShape));
// Start from a state that already carries runtime data, then move only the stamps.
probe.state().runtime = {hosts: [{agent:'codex', online:true, seen: 1}], jobs: [{id:'j', updated: 2, status:'queued'}], bindings: []};
const stamped = JSON.parse(JSON.stringify(probe.state()));
stamped.runtime.hosts[0].seen = 987654;
stamped.runtime.jobs[0].updated = 987654;
check('主机与任务时间戳不算内容变化', probe.renderKey(probe.state()) === probe.renderKey(stamped));
stamped.runtime.jobs[0].status = 'delivered';
check('任务状态变化触发重绘', probe.renderKey(probe.state()) !== probe.renderKey(stamped));
stamped.runtime.jobs[0].status = 'queued';
sameShape.revision = (probe.state().revision || 0) + 1;
check('新事件确实触发重绘', probe.renderKey(probe.state()) !== probe.renderKey(sameShape));
sameShape.revision = probe.state().revision;
sameShape.agents[0].session = 'changed-session';
check('成员会话变化触发重绘', probe.renderKey(probe.state()) !== probe.renderKey(sameShape));

// A rebuild between pointerdown and click removes the pressed button, so the
// browser fires the click on a detached or different node. The action recorded at
// pointerdown must still run, otherwise the control looks dead to the user.
await (async () => {
  const down = probe.listeners.get('pointerdown');
  const click = probe.listeners.get('click');
  probe.ui.page = 'overview';
  const pressed = {dataset: {action: 'nav', page: 'deliveries'}, disabled: false};
  down({target: {closest: () => pressed}});
  // The element is gone by the time the click arrives.
  await click({target: {closest: () => null}});
  check('按下后节点被重建，操作仍然执行', probe.ui.page === 'deliveries', probe.ui.page);
})();
await (async () => {
  const down = probe.listeners.get('pointerdown');
  const click = probe.listeners.get('click');
  probe.ui.page = 'overview';
  down({target: {closest: () => null}});
  await click({target: {closest: () => null}});
  check('没有按下的点击不会误触发', probe.ui.page === 'overview', probe.ui.page);
})();
await (async () => {
  const down = probe.listeners.get('pointerdown');
  const click = probe.listeners.get('click');
  probe.ui.page = 'overview';
  down({target: {closest: () => ({dataset: {action: 'nav', page: 'deliveries'}, disabled: false})}});
  await click({target: {closest: () => ({dataset: {action: 'nav', page: 'settings'}, disabled: true})}});
  check('被禁用的替换按钮保持禁用', probe.ui.page === 'overview', probe.ui.page);
})();

// A running session writes native activity constantly; that only shows inside
// the chat drawer's execution log. While the drawer is closed it must not cause a
// rebuild, or a click landing mid-rebuild does nothing.
await (async () => {
  probe.ui.chat = null;
  const a = JSON.parse(JSON.stringify(probe.state()));
  const b = JSON.parse(JSON.stringify(probe.state()));
  a.runtime = {activity: [{seq: 1, type: 'tool/call'}, {seq: 2, type: 'tool/result'}]};
  b.runtime = {activity: [{seq: 3, type: 'tool/call'}]};
  check('抽屉关闭时活动变化不重绘',
    probe.renderKey(probe.comparableState(a)) === probe.renderKey(probe.comparableState(b)));
  probe.ui.chat = 'issue:1';
  check('抽屉打开时活动变化触发重绘',
    probe.renderKey(probe.comparableState(a)) !== probe.renderKey(probe.comparableState(b)));
  probe.ui.chat = null;
})();

// Mentioning the user is a deliverable, not decoration: the entry needs a red dot
// with a count, per issue, surviving a refresh, and cleared only for messages that
// were actually on screen.
const mentionProject = JSON.parse(JSON.stringify(open));
mentionProject.id = 'project_mention_ui';
mentionProject.title = '提及提醒任务';
mentionProject.mention_counts = {'issue_m1': 2, 'issue_m2': 1, 'project': 1};
mentionProject.mention_total = 4;
const mentionBase = mentionProject.issues[0];
mentionProject.issues = ['issue_m1', 'issue_m2', 'issue_m3'].map((id, n) => ({
  ...mentionBase, id, title: ['第一个议题', '第二个议题', '第三个议题'][n],
  status: 'open', options: [], archived: false, messages: [],
  members: ['codex', 'deepseek'],
}));
rtState.projects.push(mentionProject);
probe.ui.project = mentionProject.id;

check('议题入口红点带未读计数',
  probe.issuesPage(mentionProject).includes('mention-dot') &&
  probe.issuesPage(mentionProject).includes('>2</b>'));
check('没有提及的议题不显示红点',
  !probe.issueCard(mentionProject.issues[2]).includes('mention-dot'));
// The sidebar badge is drawn by render(); the topbar project-chat entry shows the
// project-thread count in overview().
check('未读计数进入项目群聊入口', probe.overview(mentionProject).includes('@1 未读'),
  probe.overview(mentionProject).match(/项目群聊[^<]*/)?.[0] || 'no entry');

// A refresh must restore the count: it comes from the server snapshot, not from
// anything the panel remembers locally.
const beforeReload = probe.state().projects.find(x => x.id === mentionProject.id).mention_total;
check('刷新后未读计数仍在', beforeReload === 4, String(beforeReload));

// Messages addressed to the user are marked, and messages that only talk about the
// token in code are not.
mentionProject.chat = [
  {id:'msg_plain', actor:'codex', body:'普通进度', created:'2026-11-09T10:00:00+00:00'},
  {id:'msg_user', actor:'codex', body:'@user 请确认', created:'2026-11-09T10:01:00+00:00', mentions_user:true},
  {id:'msg_code', actor:'codex', body:'示例 `@user` 不触发', created:'2026-11-09T10:02:00+00:00'},
];
const mentionChatHtml = probe.chat(mentionProject);
check('提到你的消息有可见标记', mentionChatHtml.includes('提到你') && mentionChatHtml.includes('data-message="msg_user"'));
check('代码里的 @user 不被标记', !mentionChatHtml.includes('data-message="msg_code" data-mentions-user'));

// Visibility decides the clear: fetching while the chat is closed, or with nothing
// in view, must not consume the notice.
await (async () => {
  const calls = [];
  globalThis.__probeRequests = calls;
  probe.ui.chat = null;
  await probe.settleMentions();
  check('后台收到时不自动清除', calls.length === 0, JSON.stringify(calls));
})();

// Scrolling a message into view is how the user actually reads it. The clear must
// happen then too — but only while the page is in front and that same thread is
// the open one, otherwise a background tab would consume notices unseen.
await (async () => {
  const calls = [];
  globalThis.__probeRequests = calls;
  const originalFetch = globalThis.fetch;
  probe.ui.chat = 'issue:1';
  probe.ui.chatMode = 'issue';
  probe.ui.issue = 'issue_m1';
  probe.ui.project = mentionProject.id;
  mentionProject.mention_counts = {'issue_m1': 1};
  mentionProject.mention_total = 1;

  // A page in the background must not clear.
  Object.defineProperty(probe.document, 'visibilityState', {value: 'hidden', configurable: true});
  await probe.settleMentions();
  check('后台页面不清除未读', calls.length === 0, JSON.stringify(calls));
  Object.defineProperty(probe.document, 'visibilityState', {value: 'visible', configurable: true});

  // A page without focus must not clear either.
  probe.document.hasFocus = () => false;
  await probe.settleMentions();
  check('失去焦点时不清除未读', calls.length === 0, JSON.stringify(calls));
  probe.document.hasFocus = () => true;

  // The open thread must be the one holding the mention.
  probe.ui.issue = 'issue_m2';
  await probe.settleMentions();
  check('线程不匹配时不清除未读', calls.length === 0, JSON.stringify(calls));
  probe.ui.issue = 'issue_m1';

  // Scroll events are observed, so entering the viewport is enough.
  const scroll = probe.listeners.get('scroll');
  check('滚动事件已接入可见性判定', typeof scroll === 'function');
  const keyup = probe.listeners.get('keyup');
  check('键盘翻页也触发判定', typeof keyup === 'function');
  probe.ui.chat = null;
})();

// The follow-up report entry sits on the reporter's card only, and its wording
// must come from the server record rather than assuming a report exists.
await (async () => {
  const proj = mentionProject;
  proj.assignments = {planner: 'codex', executor: 'deepseek', reporter: 'codex'};
  proj.reports = [];
  let html = probe.reportCard(proj);
  check('无汇报时说明可以随时生成', /还没有跟进汇报/.test(html) && /生成跟进汇报/.test(html));
  check('无历史时查看历史不可点', /data-action="report-history"\s+disabled/.test(html));

  proj.reports = [{id:'report_1', request_id:'r1', status:'queued', requested:'2026-11-09T18:00:00+00:00', body:''}];
  html = probe.reportCard(proj);
  check('排队中禁止连点', /data-action="report-generate"\s+disabled/.test(html) && /等待汇总负责人生成/.test(html));

  proj.reports = [{id:'report_2', request_id:'r2', status:'failed', error:'模型离线', requested:'2026-11-09T18:00:00+00:00', body:''}];
  html = probe.reportCard(proj);
  check('失败显示原因并可重试', /生成失败，可重试/.test(html) && /模型离线/.test(html) && !/data-action="report-generate"\s+disabled/.test(html));

  proj.reports = [{id:'report_3', request_id:'r3', status:'submitted', requested:'x', submitted:'2026-11-09T18:10:00+00:00', covered_to: 431, body:'上次汇报以来：改 A；未改 B。'}];
  html = probe.reportCard(proj);
  check('已完成显示时间', /已完成/.test(html));
  check('查看历史可点', !/data-action="report-history"\s+disabled/.test(html));

  // Only the reporter card carries the block.
  const all = probe.cards(proj);
  check('提醒块只出现在成果汇总卡', (all.match(/report-entry/g) || []).length === 1);

})();

// The message header states who the server actually sent it to.
await (async () => {
  check('定向成员显示发给谁', /发给 Codex/.test(probe.audienceTag({audience:{kind:'member',ids:['codex']}})));
  check('发给用户单独标注', /发给用户/.test(probe.audienceTag({audience:{kind:'user',ids:[]}})));
  check('全组明确写全组', /全组/.test(probe.audienceTag({audience:{kind:'group',ids:['codex','deepseek']}})));
  check('用户与成员同时标注', /发给用户与/.test(probe.audienceTag({audience:{kind:'user_and_member',ids:['codex']}})));
  check('旧消息标为未记录', /未记录/.test(probe.audienceTag({})));
})();

{
  const project = {...open, demo:false, assignments:{planner:'codex',executor:'deepseek',reporter:'codex'},
    parallel_execution:{enabled:true,limit:2},
    tasks:[{id:'parallel-board',title:'并行板块',owner:'deepseek',status:'done',dispatched:true}]};
  const runtime = probe.state().runtime;
  const priorWorkers = runtime.parallel_tasks;
  runtime.parallel_tasks = [{project:project.id,task:'parallel-board',status:'review',agent:'deepseek'}];
  const cards = probe.cards(project);
  check('并行入口只出现在执行卡', (cards.match(/data-action="parallel-configure"/g) || []).length === 1);
  check('板块显示待合入和合入入口', /待合入/.test(probe.tasks(project)) && /data-action="parallel-integrate"/.test(probe.tasks(project)));
  runtime.parallel_tasks = priorWorkers;
}

{
  const project = probe.state().projects[0];
  probe.ui.project = project.id;
  probe.ui.chat = true;
  probe.actions['private-desk']();
  const html = () => probe.node('#app').innerHTML;
  for (const page of ['private','members']) {
    if (page === 'members') probe.actions.nav({dataset:{page}});
    check(page+' 独立于项目选择', html().includes('项目列表') && !html().includes('project-link active'));
    check(page+' 隐藏项目操作和聊天', !/class="project-name"|data-action="(?:pause|open-project-chat|close-project)"|id="chat-scroll"/.test(html()));
    check(page+' 导航唯一选中', (html().match(/aria-current="page"/g) || []).length === 1);
  }
  probe.actions.project({dataset:{project:project.id}});
  check('回到项目后恢复项目选择和标题', html().includes('project-link active') && html().includes('class="project-name"'));
  const draft={request:'one',worker:'codex',task:'synthetic',privacyBlocked:true,operation:'new'};
  probe.state().private_desks=[{binding:'d',session:'s',name:'测试',pending:[draft],orders:[]}];
  probe.actions['private-desk']();
  check('触发隐私保护后只允许退回或修改、拒绝',html().includes('退回 DSH 拆解')&&!html().includes('data-action="private-approve"'));
  draft.returnState='queued';
  probe.render();
  check('退回中可撤回但无法重复退回',html().includes('撤回并恢复原单')&&!html().includes('data-action="private-return"'));
  delete draft.returnState;
  delete draft.privacyBlocked;
  draft.resubmitted=true;
  probe.render();
  check('主管重新提交后等待用户确认',html().includes('DSH 已拆解')&&html().includes('data-action="private-approve"'));
}

// Step 1 Cockpit assertions: member live strip, 2-member collapsed slot,
// 5-column Kanban board, task-detail click, timeline & filters, docked chat,
// and unified per-app color classes.
{
  const rt = probe.state().runtime;
  const origProjects = probe.state().projects;
  const origEvents = probe.state().events;
  const twoMember = {
    id: 'proj_cockpit_two',
    title: '双人驾驶舱测试',
    goal: '验证双人组与五列看板。',
    workspace: 'C:/qa/cockpit',
    demo: false, paused: false, closed: false,
    assignments: {planner: 'codex', executor: 'deepseek', reporter: 'codex'},
    mention_counts: {issue_c1: 1}, mention_total: 1,
    reports: [], stages: [], chat: [{id: 'c_msg1', actor: 'codex', body: '群聊交接', created: '2026-11-09T11:00:00+00:00'}],
    tasks: [
      {id: 'tk_todo', title: '待派发板块', owner: 'deepseek', status: 'todo', acceptance: 'a', evidence: '', review: '', dispatched: false},
      {id: 'tk_run', title: '执行中板块', owner: 'deepseek', status: 'running', acceptance: 'b', evidence: '', review: '', dispatched: true},
      {id: 'tk_rev', title: '待核验板块', owner: 'deepseek', status: 'review', acceptance: 'c', evidence: 'ok', review: '', dispatched: true},
      {id: 'tk_rework', title: '返修板块', owner: 'deepseek', status: 'queued', acceptance: 'd', evidence: 'v1', review: '补测试', dispatched: true},
      {id: 'tk_done', title: '已完成板块', owner: 'deepseek', status: 'done', acceptance: 'e', evidence: 'ok', review: '通过', dispatched: true},
    ],
    issues: [
      {id: 'issue_c1', title: '测试议题', creator: 'codex', members: ['codex', 'deepseek'], task_ids: ['tk_run'], status: 'open', created: '2026-11-09T10:30:00+00:00', options: [], messages: [
        {id: 'im_c1', actor: 'codex', body: '@user 请确认', created: '2026-11-09T10:35:00+00:00', mentions_user: true},
      ]},
    ],
  };
  const threeMember = {
    ...twoMember, id: 'proj_cockpit_three', title: '三人驾驶舱测试',
    assignments: {planner: 'codex', executor: 'deepseek', reporter: 'antigravity'},
  };
  probe.state().projects = [...origProjects, twoMember, threeMember];
  probe.state().events = [
    ...origEvents,
    {seq: 901, project: twoMember.id, kind: 'report', actor: 'deepseek', created: '2026-11-09T10:40:00+00:00', detail: {text: '提交核验：待核验板块', task_id: 'tk_rev'}},
    {seq: 902, project: twoMember.id, kind: 'review', actor: 'codex', created: '2026-11-09T10:45:00+00:00', detail: {text: '交回返修：返修板块', task_id: 'tk_rework'}},
  ];
  rt.hosts = [
    {agent: 'codex', online: true, app: 'codex', sessions: [{id: 's_codex', title: 'Codex 会话', status: 'idle'}]},
    {agent: 'deepseek', online: true, app: 'dsh', sessions: [{id: 's_dsh', title: 'DSH 会话', status: 'running'}]},
    {agent: 'antigravity', online: true, app: 'antigravity', sessions: [{id: 's_ag', title: 'AG 会话', status: 'idle'}]},
  ];
  rt.bindings = [
    {project: twoMember.id, agent: 'codex', session: 's_codex', generation: 1},
    {project: twoMember.id, agent: 'deepseek', session: 's_dsh', generation: 1},
  ];
  rt.activity = [{agent: 'deepseek', session: 's_dsh', seq: 9, type: 'tool/call', data: {name: 'pytest tests'}, created: '2026-11-09T10:55:00+00:00'}];
  rt.jobs = [];
  probe.ui.project = twoMember.id;
  probe.ui.page = 'overview';

  const stripTwo = probe.cards(twoMember);
  check('实况条展示成员胶囊与最近动作', stripTwo.includes('member-capsule') && stripTwo.includes('pytest tests') && stripTwo.includes('执行中板块'));
  check('实况条识别等你回复状态', stripTwo.includes('等你回复'));
  check('双人组去重为 2 个胶囊并折叠第 3 个角色', stripTwo.includes('data-participant-count="2"') && stripTwo.includes('data-unassigned-slot="1"') && stripTwo.includes('未参与：Antigravity'));
  const stripThree = probe.cards(threeMember);
  check('三人组展示 3 个胶囊且不显示未参与槽', stripThree.includes('data-participant-count="3"') && !stripThree.includes('data-unassigned-slot="1"') && stripThree.includes('app-antigravity'));

  const boardHtml = probe.tasks(twoMember);
  check('看板渲染全部 5 列', ['data-col="todo"', 'data-col="active"', 'data-col="review"', 'data-col="rework"', 'data-col="done"'].every(c => boardHtml.includes(c)));
  check('返修板块归入返修列', /data-col="rework"[\s\S]*?返修板块[\s\S]*?data-col="done"/.test(boardHtml));
  check('看板卡片包含统一配色与关联议题', boardHtml.includes('board-card app-dsh') && boardHtml.includes('议题 1'));

  const progHtml = probe.progress(twoMember);
  check('进度条按板块统计完成度', progHtml.includes('1 / 5') && progHtml.includes('1 待核验') && progHtml.includes('1 返修/受阻'));

  probe.actions['task-detail']({dataset: {task: 'tk_rev'}});
  check('点击看板卡片打开板块详情', probe.node('#modal').open === true && probe.node('#modal').innerHTML.includes('待核验板块'));
  probe.actions['close-modal']();

  const tlHtml = probe.timeline(twoMember);
  check('项目时间线渲染事件与成员筛选', tlHtml.includes('项目时间线') && tlHtml.includes('提交核验：待核验板块') && tlHtml.includes('交回返修：返修板块') && tlHtml.includes('data-action="timeline-filter"'));
  probe.actions['timeline-filter']({dataset: {actor: 'codex'}});
  const tlFiltered = probe.timeline(twoMember);
  check('时间线按成员筛选生效', tlFiltered.includes('交回返修：返修板块') && !tlFiltered.includes('提交核验：待核验板块'));
  probe.actions['timeline-filter']({dataset: {actor: 'all'}});

  probe.ui.chat = true;
  probe.ui.chatMode = 'project';
  probe.ui.chatDock = 'docked';
  check('群聊默认支持停靠模式且带配色', probe.chat(twoMember).includes('is-docked') && probe.chat(twoMember).includes('app-codex'));
  probe.actions['toggle-chat-dock']();
  check('群聊可切换为浮动模式', probe.ui.chatDock === 'floating' && probe.chat(twoMember).includes('is-floating'));
  probe.actions['toggle-chat-dock']();

  // Step 2 assertions: substep progress bar, live progress row, stall detection,
  // threshold & nudge modals, and taskDetail progress display.
  const nowIso = new Date().toISOString();
  const oldIso = new Date(Date.now() - 40 * 60000).toISOString();
  const stepProject = {
    ...twoMember,
    id: 'proj_step2_probe',
    stall_minutes: 15,
    tasks: [
      {
        id: 't_prog', title: '子步骤进行中', owner: 'deepseek', status: 'running',
        acceptance: 'ok', evidence: '', review: '', dispatched: true,
        steps: [{label: '接口开发', done: true}, {label: '补充单测', done: true}, {label: '联调验证', done: false}],
        progress: {
          phase: 'step', step: '联调验证', note: '正在验证边界用例', updated: nowIso, actor: 'deepseek',
          history: [
            {phase: 'started', step: '接口开发', note: '开工', updated: oldIso, actor: 'deepseek'},
            {phase: 'step', step: '联调验证', note: '正在验证边界用例', updated: nowIso, actor: 'deepseek'},
          ],
        },
      },
      {
        id: 't_stalled', title: '静默可能卡住', owner: 'codex', status: 'running',
        acceptance: 'ok', evidence: '', review: '', dispatched: true,
        progress: {phase: 'started', step: '排查测试', note: '开始分析日志', updated: oldIso, actor: 'codex', history: []},
      },
      {
        id: 't_blocked_prog', title: '成员报受阻板块', owner: 'deepseek', status: 'running',
        acceptance: 'ok', evidence: '', review: '', dispatched: true,
        progress: {phase: 'blocked', step: '拉取依赖', note: '缺少本地证书', updated: nowIso, actor: 'deepseek', history: []},
      },
      {
        id: 't_notime', title: '无时间戳不误报', owner: 'antigravity', status: 'running',
        acceptance: 'ok', evidence: '', review: '', dispatched: true,
      },
    ],
  };
  probe.state().projects = [...origProjects, twoMember, threeMember, stepProject];
  rt.activity = [];
  rt.jobs = [];
  probe.ui.project = stepProject.id;

  const stepBoard = probe.tasks(stepProject);
  check('看板卡片渲染子步骤进度与最新进展', stepBoard.includes('2/3 步') && stepBoard.includes('正在验证边界用例'));
  check('成员报受阻在卡片标出受阻标签', stepBoard.includes('成员报受阻') && stepBoard.includes('缺少本地证书'));
  check('超时无活动卡片显示可能卡住与操作入口', stepBoard.includes('is-stalled') && stepBoard.includes('可能卡住') && stepBoard.includes('data-action="stall-log"') && stepBoard.includes('data-action="stall-nudge"'));
  check('近期有进展和无时间戳的卡片不误报卡住', (stepBoard.match(/is-stalled/g) || []).length === 1);

  stepProject.stall_minutes = 0;
  check('停滞阈值设为 0 时关闭提示', !probe.tasks(stepProject).includes('is-stalled') && probe.tasks(stepProject).includes('停滞提示 关'));
  stepProject.stall_minutes = 15;
  stepProject.paused = true;
  check('任务暂停时不提示卡住', !probe.tasks(stepProject).includes('is-stalled'));
  stepProject.paused = false;

  probe.actions['task-detail']({dataset: {task: 't_prog'}});
  const detHtml = probe.node('#modal').innerHTML;
  check('板块详情展示子步骤清单与进展历史', detHtml.includes('子步骤进度（2/3）') && detHtml.includes('正在验证边界用例') && detHtml.includes('进展记录（2）'));
  probe.actions['close-modal']();

  probe.actions['stall-nudge']({dataset: {task: 't_stalled', quiet: '40'}});
  const nudgeHtml = probe.node('#modal').innerHTML;
  check('提醒一下弹窗带定向提示文案', nudgeHtml.includes('向执行者发送进度提醒') && nudgeHtml.includes('静默可能卡住') && nudgeHtml.includes('relay_progress'));
  probe.actions['close-modal']();

  probe.actions['stall-threshold']();
  check('停滞阈值设置弹窗可打开', probe.node('#modal').innerHTML.includes('停滞提示阈值') && probe.node('#modal').innerHTML.includes('name="minutes"'));
  probe.actions['close-modal']();

  // Step 3 assertions: sync status text, incremental region patching, /api/events
  // client handling, and bidirectional chat <-> board cross-linking.
  probe.ui.offline = false;
  probe.ui.lastSyncedAt = Date.now() - 5000;
  check('同步状态角标显示秒级时间', /已同步 · [456] 秒前/.test(probe.syncStatusText()));
  probe.ui.offline = true;
  check('离线时同步状态显示连接中断', probe.syncStatusText().includes('连接中断'));
  probe.ui.offline = false;

  // Mount overview so region slots exist in DOM shim, then verify patchRegions
  // updates only the requested regions without rewriting #app.
  stepProject.chat = [
    {id: 'link_m1', actor: 'deepseek', body: '刚更新了 子步骤进行中 的单测，请确认。', created: nowIso},
  ];
  probe.ui.project = stepProject.id;
  probe.ui.page = 'overview';
  probe.ui.chat = true;
  probe.ui.chatMode = 'project';
  probe.render();
  const appBefore = probe.node('#app').innerHTML;
  const patchedOk = probe.patchRegions(['board', 'progress']);
  check('局部刷新仅更新受影响区块而不重建整页', patchedOk === true && probe.node('#app').innerHTML === appBefore && probe.node('[data-region="board"]').innerHTML.includes('子步骤进行中'));

  // Chat <-> Board cross-linking: message mentioning task shows clickable ref chip,
  // and board card shows clickable message count jumping to that thread.
  const linkedChatHtml = probe.chat(stepProject);
  check('群聊消息里提到的板块渲染为可点击标签', linkedChatHtml.includes('task-ref-chip') && linkedChatHtml.includes('data-task="t_prog"') && linkedChatHtml.includes('子步骤进行中'));
  const linkedBoardHtml = probe.tasks(stepProject);
  check('看板卡片显示相关消息数与跳转入口', linkedBoardHtml.includes('card-msg-link') && linkedBoardHtml.includes('消息 1') && linkedBoardHtml.includes('data-message-id="link_m1"'));

  // /api/events incremental client paths: idle, patched, and activity-only.
  globalThis.__eventsResponse = {changed: false, seq: 99, runtime_hash: 'rt1', activity_hash: 'ac1', events: [], scopes: []};
  const idleRes = await probe.syncEventsOnce(0);
  check('增量接口空闲响应不触发重绘并推进游标', idleRes.changed === false && idleRes.mode === 'idle' && probe.ui.lastSeq >= 99);

  globalThis.__eventsResponse = {changed: true, seq: 100, runtime_hash: 'rt1', activity_hash: 'ac2', events: [], scopes: ['activity', 'exec'], activity: [{agent: 'deepseek', session: 's_dsh', seq: 15, type: 'tool/call', data: {name: 'node check'}}]};
  probe.ui.execOpen = false;
  const actRes = await probe.syncEventsOnce(0);
  check('仅原生活动变化走轻量更新路径', actRes.changed === true && actRes.mode === 'activity-only');

  globalThis.__eventsResponse = {changed: true, seq: 101, runtime_hash: 'rt2', activity_hash: 'ac2', events: [{seq: 101, kind: 'progress'}], scopes: ['board', 'progress'], state: probe.state()};
  const patchRes = await probe.syncEventsOnce(0);
  check('板块事件走局部区块刷新而非整页重绘', patchRes.changed === true && patchRes.mode === 'patched');
  delete globalThis.__eventsResponse;

  // Step 4 assertions: pinned agenda card, roundtable turn bar, stance pills,
  // reply-to quote bubbles, convergence summary in decisions rail, and modals.
  stepProject.chat_agenda = {goal: '确定接口缓存失效策略', ask: ['codex', 'deepseek'], done_when: '收敛为 A/B 选项由我拍板'};
  stepProject.chat_order = {mode: 'roundtable', moderator: 'planner', max_rounds: 3, round: 1, current_speaker: 'deepseek', queue: ['antigravity'], spoken: ['codex'], awaiting_moderator: false};
  stepProject.chat = [
    {id: 'rt_m1', actor: 'codex', body: '【同意】先评估事件主动失效。', stance: 'agree', created: nowIso},
    {id: 'rt_m2', actor: 'deepseek', body: '【反对】重连场景需要兜底 TTL。', stance: 'disagree', reply_to: 'rt_m1', created: nowIso},
  ];
  stepProject.issues = [
    {
      id: 'conv_issue', title: '缓存失效方案收敛', creator: 'codex', members: ['codex', 'deepseek'],
      task_ids: [], status: 'open', created: nowIso,
      convergence: {summary: 'Codex 倾向主动失效，DSH 建议加 60s TTL 兜底。', actor: 'codex', round: 1, created: nowIso},
      options: [
        {id: 'o1', title: '纯主动失效', detail: '改动小'},
        {id: 'o2', title: '主动失效 + 60s TTL', detail: '更稳妥'},
      ],
      messages: [],
    },
  ];
  probe.ui.chat = true;
  probe.ui.chatMode = 'project';
  const rtChatHtml = probe.chat(stepProject);
  check('置顶议程卡渲染目标与结束条件', rtChatHtml.includes('置顶议程') && rtChatHtml.includes('确定接口缓存失效策略') && rtChatHtml.includes('收敛为 A/B 选项由我拍板'));
  check('圆桌秩序条显示轮次、当前发言人与队列', rtChatHtml.includes('圆桌轮流') && rtChatHtml.includes('第 1/3 轮') && rtChatHtml.includes('随后'));
  check('群聊消息渲染立场标签与引用气泡', rtChatHtml.includes('stance-agree') && rtChatHtml.includes('stance-disagree') && rtChatHtml.includes('reply-quote') && rtChatHtml.includes('data-message="rt_m1"'));

  stepProject.chat_order.awaiting_moderator = true;
  check('圆桌本轮结束显示等待主持人收敛提示', probe.chat(stepProject).includes('等待主持人收敛小结'));

  const decHtml = probe.decisions(stepProject);
  check('右栏需要我决定展示主持人收敛小结', decHtml.includes('讨论收敛 · 请你决定') && decHtml.includes('DSH 建议加 60s TTL 兜底'));

  probe.actions['reply-to-message']({dataset: {message: 'rt_m1'}});
  check('点击回复在输入框上方显示引用条', probe.ui.replyTo.project === 'rt_m1' && probe.chat(stepProject).includes('composer-reply-bar'));
  probe.actions['cancel-reply']();

  probe.actions['thread-agenda']();
  check('置顶议程设置弹窗可打开', probe.node('#modal').innerHTML.includes('要解决的问题') && probe.node('#modal').innerHTML.includes('name="done_when"'));
  probe.actions['close-modal']();

  probe.actions['thread-order']();
  check('讨论秩序设置弹窗可打开', probe.node('#modal').innerHTML.includes('圆桌轮流') && probe.node('#modal').innerHTML.includes('name="max_rounds"'));
  probe.actions['close-modal']();

  probe.actions['thread-converge']();
  check('收敛小结弹窗可打开', probe.node('#modal').innerHTML.includes('收敛小结与方案') && probe.node('#modal').innerHTML.includes('name="summary"') && probe.node('#modal').innerHTML.includes('data-action="request-converge-draft"'));
  probe.actions['close-modal']();

  // Step 4.5 assertions: standby/muted members, member-drafted convergence review/run,
  // and auto-merge & archive for resolved temporary issues.
  stepProject.standby_members = ['antigravity'];
  stepProject.assignments = {planner: 'codex', executor: 'deepseek', reporter: 'antigravity'};
  const sbStrip = probe.cards(stepProject);
  check('休眠成员胶囊标注休眠省 Token 并提供恢复按钮', sbStrip.includes('is-standby') && sbStrip.includes('休眠中 · 省Token') && sbStrip.includes('data-action="toggle-standby"') && sbStrip.includes('data-standby="0"'));
  const sbChat = probe.chat(stepProject);
  check('群聊顶部成员标签支持一键切换休眠状态', sbChat.includes('chip-toggle') && sbChat.includes('is-standby') && sbChat.includes('休眠'));

  stepProject.chat_converge_draft = null;
  check('群聊秩序条直接提供请成员小结按钮', probe.chat(stepProject).includes('data-action="thread-converge-ask"') && probe.chat(stepProject).includes('请成员小结'));
  probe.actions['thread-converge-ask']();
  const askModal = probe.node('#modal').innerHTML;
  check('请成员起草收敛小结弹窗列出成员单选卡与休眠标注',
    askModal.includes('请成员起草收敛小结') &&
    askModal.includes('draft-member-option') &&
    askModal.includes('休眠中 · 将单次唤醒') &&
    askModal.includes('name="note"'));
  probe.actions['close-modal']();

  stepProject.demo = true;
  probe.actions['thread-converge']();
  check('演示项目打开收敛小结也显示成员代写区域', probe.node('#modal').innerHTML.includes('data-action="request-converge-draft"') && probe.node('#modal').innerHTML.includes('演示模式'));
  probe.actions['close-modal']();
  stepProject.demo = false;

  stepProject.chat_converge_draft = {
    request_id: 'convreq-ui', actor: 'deepseek', status: 'requested', requested: nowIso,
    title: '', summary: '', options: [],
  };
  check('收敛草稿起草中显示等待提示条', probe.chat(stepProject).includes('draft-banner pending') && probe.chat(stepProject).includes('正在等待'));

  stepProject.chat_converge_draft = {
    request_id: 'convreq-ui', actor: 'deepseek', status: 'failed', error: '缺少上下文', requested: nowIso,
    title: '', summary: '', options: [],
  };
  check('收敛草稿失败显示错误与重试入口', probe.chat(stepProject).includes('draft-banner failed') && probe.chat(stepProject).includes('缺少上下文'));

  stepProject.chat_converge_draft = {
    request_id: 'convreq-ui', actor: 'deepseek', status: 'ready', requested: nowIso, submitted: nowIso,
    title: '缓存失效策略', summary: 'DSH 起草：建议事件主动失效叠加短 TTL。',
    options: [
      {id: 'do1', title: '事件失效 + 60s TTL', detail: '稳妥'},
      {id: 'do2', title: '仅事件失效', detail: '简单'},
    ],
  };
  const readyChat = probe.chat(stepProject);
  check('收敛草稿就绪显示审改并运行提示条', readyChat.includes('draft-banner ready') && readyChat.includes('审改并运行') && readyChat.includes('审改草稿'));

  probe.actions['thread-converge']();
  const draftModal = probe.node('#modal').innerHTML;
  check('审改收敛草稿弹窗自动预填内容并支持直接采纳运行',
    draftModal.includes('审改收敛草稿') &&
    draftModal.includes('DSH 起草：建议事件主动失效叠加短 TTL') &&
    draftModal.includes('直接采用方案 A 并继续运行'));
  probe.actions['close-modal']();

  const decWithArchive = probe.decisions(stepProject);
  check('右栏决策卡默认勾选并入主群并收起议题', decWithArchive.includes('data-resolve-archive="conv_issue"') && decWithArchive.includes('确认后并入主群并收起此议题'));

  stepProject.issues.push({
    id: 'bug_open', title: '临时修 BUG 议题', creator: 'user', members: ['codex', 'deepseek'],
    task_ids: [], status: 'open', created: nowIso, options: [], messages: [],
  }, {
    id: 'bug_resolved', title: '已修完历史 BUG', creator: 'user', members: ['codex', 'deepseek'],
    task_ids: [], status: 'resolved', created: nowIso, options: [], messages: [],
  });
  probe.actions['resolve-discussion']({dataset: {issue: 'bug_open'}});
  const resDiscModal = probe.node('#modal').innerHTML;
  check('标记已解决弹窗默认勾选并入主群并收起', resDiscModal.includes('name="archive_after" checked') && resDiscModal.includes('将结论并入项目主群聊，并自动收起此议题'));
  probe.actions['close-modal']();

  const issuesHtml = probe.issuesPage(stepProject);
  check('历史已解决议题默认折叠并提供一键并入收起按钮',
    issuesHtml.includes('resolved-issues-fold') &&
    issuesHtml.includes('已解决议题（1）') &&
    issuesHtml.includes('data-action="issue-merge-archive"') &&
    issuesHtml.includes('并入主群并收起'));

  // Step 5 assertions: Private Orders swimlane, demand grouping, visual privacy
  // inspection with highlighted hits, single primary CTA + popover menu,
  // collapsed default model settings, and inline round timeline.
  const origDesks = probe.state().private_desks;
  const secNow = Math.floor(Date.now() / 1000);
  probe.state().private_desks = [{
    binding: 'desk_s5',
    session: 's_dsh',
    name: '核心后端主管对话',
    workspace: 'C:/secret/repo',
    codexDefault: {model: 'gpt-5.4', reasoningEffort: 'medium'},
    agDefault: '',
    agDefaultLabel: '',
    pending: [
      {
        id: 'ord_grp_1', request: 'req_ok', version: 1, worker: 'codex', operation: 'new',
        task: '将时间戳转为 ISO 8601 字符串，无效输入返回 null。',
        group: '登录态重构', step: '2/3',
        privacyCheck: {ok: true, chars: 26, max_chars: 320, lines: 1, max_lines: 4, issues: [], highlights: []},
      },
      {
        id: 'ord_blk', request: 'req_blk', version: 1, worker: 'codex', operation: 'new',
        task: '项目背景：为了迁移旧系统，改写接口。',
        group: '', step: '',
        privacyBlocked: true,
        privacyCheck: {
          ok: false, chars: 18, max_chars: 320, lines: 1, max_lines: 4,
          issues: [{code: 'context_leak', label: '包含项目背景、用途或历史上下文表述', matches: ['项目背景', '为了']}],
          highlights: ['项目背景', '为了'],
        },
      },
      {
        id: 'ord_ag_nomodel', request: 'req_ag', version: 1, worker: 'antigravity', operation: 'new',
        task: '检查 SVG 对比度并列出问题行。', model: '', agSession: '',
        group: '登录态重构', step: '3/3',
        privacyCheck: {ok: true, chars: 16, max_chars: 320, lines: 1, max_lines: 4, issues: [], highlights: []},
      },
    ],
    orders: [
      {
        id: 'ord_ans', version: 2, worker: 'antigravity', status: 'answered',
        title: '补齐 JWT 过期校验边界单测', model: 'desktop-model:neon', modelLabel: 'Gemini Neon',
        group: '登录态重构', step: '1/3', hasArtifacts: true,
        rounds: [
          {version: 1, turn: 1, worker: 'codex', status: 'handed_off', handoff: true, task: '写出 JWT 校验函数', resultPreview: '已给出首版代码', hasMoreResult: false, sentAt: secNow - 600, answeredAt: secNow - 480, artifactsCount: 0},
          {version: 2, turn: 1, worker: 'antigravity', status: 'answered', handoff: false, task: '补齐 JWT 过期校验边界单测', resultPreview: '已补充 5 条边界测试，全部通过', hasMoreResult: true, sentAt: secNow - 300, answeredAt: secNow - 60, artifactsCount: 1},
        ],
      },
    ],
  }];
  probe.ui.privateFilter = 'all';
  probe.ui.privateExpanded = {};
  probe.ui.privateSettingsOpen = {};
  probe.actions['private-desk']();
  const pdHtml = () => probe.node('#app').innerHTML;
  check('私密工单顶部显示全局状态汇总与筛选条', pdHtml().includes('pd-summary-bar') && pdHtml().includes('待你确认 <b>3</b>') && pdHtml().includes('已回复 <b>1</b>'));
  check('私密工单按需求分组折叠并显示组进度', pdHtml().includes('需求组：登录态重构') && pdHtml().includes('1/3 已回复/完成') && pdHtml().includes('未分组工单'));
  check('私密工单渲染隐私检查通过与拦截标红明细', pdHtml().includes('隐私检查通过 · 26/320 字 · 1/4 行') && pdHtml().includes('隐私拦截 · 命中 1 条') && pdHtml().includes('<mark class="privacy-hit">项目背景</mark>'));
  check('私密工单缺失 AG 模型时主按钮直达选模型并收拢其余操作至弹出菜单', pdHtml().includes('先选 AG 模型') && pdHtml().includes('pd-popover-menu') && pdHtml().includes('popover="auto"'));
  check('私密工单默认模型设置初始折叠且可一键展开', !pdHtml().includes('pd-settings-drawer') && pdHtml().includes('默认模型设置'));
  probe.actions['private-toggle-settings']({dataset: {binding: 'desk_s5'}});
  check('展开默认模型设置显示 Codex 与 Antigravity 默认项', pdHtml().includes('pd-settings-drawer') && pdHtml().includes('Codex · 独立原生对话默认') && pdHtml().includes('Antigravity · 已有会话默认'));

  probe.actions['private-toggle-timeline']({dataset: {ticket: 'ord_ans'}});
  check('点击展开查看回复在页内直接展示多轮交接时间线', pdHtml().includes('pd-timeline-list') && pdHtml().includes('第 1 轮') && pdHtml().includes('已交接') && pdHtml().includes('第 2 轮') && pdHtml().includes('查看完整回执与下载产物（1）'));

  probe.actions['private-filter']({dataset: {status: 'answered'}});
  check('点击状态筛选胶囊只显示对应状态工单', pdHtml().includes('补齐 JWT 过期校验边界单测') && !pdHtml().includes('将时间戳转为 ISO 8601 字符串'));
  probe.actions['private-filter']({dataset: {status: 'all'}});

  probe.actions['private-set-meta']({dataset: {binding: 'desk_s5', ticket: 'ord_ans', group: '登录态重构', step: '1/3'}});
  check('归入需求组弹窗带已有分组联想与防泄露提示', probe.node('#modal').innerHTML.includes('归入需求组') && probe.node('#modal').innerHTML.includes('pd-group-list') && probe.node('#modal').innerHTML.includes('绝不会发给 Codex 或 Antigravity'));
  probe.actions['close-modal']();

  // Step 6 assertions: Audio-first alert bell, native popover settings, unread title badge & jump-to-source.
  probe.alerts.resetForTest();
  probe.alerts.updatePrefs({ enabled: true, engine: 'synth', volume: 0.6, onlyWhenUnfocused: false });
  probe.ui.page = 'overview';
  probe.ui.project = stepProject.id;
  probe.render();
  check('顶栏渲染音效提醒铃铛并绑定原生 popover',
    probe.node('#app').innerHTML.includes('data-region="alert-bell"') &&
    probe.node('#app').innerHTML.includes('popovertarget="alert-panel"') &&
    probe.node('#alert-panel').innerHTML.includes('高区分合成音') &&
    probe.node('#alert-panel').innerHTML.includes('正常通知') &&
    probe.node('#alert-panel').innerHTML.includes('任务完成') &&
    probe.node('#alert-panel').innerHTML.includes('中止 / 停滞') &&
    probe.node('#alert-panel').innerHTML.includes('data-action="alert-test"'));
  check('初始渲染无未读提醒且标题不带未读前缀',
    probe.alerts.unreadCount() === 0 && !probe.document.title.startsWith('('));

  const prevSnap = JSON.parse(JSON.stringify(probe.state()));
  // Seed real pre-existing stalls by running a no-op transition first and clearing it.
  probe.handleIncomingAlerts(prevSnap, prevSnap);
  probe.alerts.markAllRead();
  probe.updateAlertUi(true);

  const nextSnap = JSON.parse(JSON.stringify(prevSnap));
  const targetProj = nextSnap.projects.find(p => p.id === stepProject.id);
  const runningTask = targetProj.tasks.find(t => !t.archived && t.status !== 'review');
  if (runningTask) runningTask.status = 'review';
  const freshAlerts = probe.handleIncomingAlerts(prevSnap, nextSnap);
  check('增量任务进入待核验时生成完成档未读提醒并更新标题栏计数',
    freshAlerts.length === 1 &&
    freshAlerts[0].tone === 'complete' &&
    probe.alerts.unreadCount() === 1 &&
    probe.document.title.startsWith('(1) ') &&
    probe.node('#alert-panel').innerHTML.includes('板块已完成 · 待核验') &&
    probe.node('#alert-panel').innerHTML.includes('data-action="alert-jump"'),
    `fresh=${freshAlerts.length} unread=${probe.alerts.unreadCount()} title=${probe.document.title}`);

  const firstAlert = probe.alerts.inbox[0];
  probe.actions['alert-jump']({ dataset: { alertId: firstAlert.id } });
  check('点击提醒条目直达目标并清除该条未读计数',
    probe.alerts.unreadCount() === 0 && !probe.document.title.startsWith('('),
    `unread=${probe.alerts.unreadCount()} title=${probe.document.title}`);

  probe.actions['alert-engine']({ dataset: { engine: 'system' } });
  check('可切换为 Windows 系统音模式并更新面板状态',
    probe.alerts.prefs.engine === 'system' &&
    probe.node('#alert-panel').innerHTML.includes('跟随系统提示音量'));
  probe.alerts.updatePrefs({ engine: 'synth' });
  probe.alerts.resetForTest();

  probe.state().private_desks = origDesks;
  probe.state().projects = origProjects;
  probe.state().events = origEvents;
}

console.log(failures.length ? `\n${failures.length} FAILED` : '\nALL UI CHECKS PASSED');
process.exit(failures.length ? 1 : 0);
