// Task progress bar (per-task proportional segments) and 5-column Kanban board
// with container-query narrow fallback, member filtering, and full action parity.

import { appClass } from './colors.js';
import { countTaskMessages } from './linking.js';

export const BOARD_COLUMNS = [
  { id: 'todo', label: '待派发', closedLabel: '未完成 / 已撤销' },
  { id: 'active', label: '执行中' },
  { id: 'review', label: '待核验' },
  { id: 'rework', label: '返修 / 受阻' },
  { id: 'done', label: '已完成' },
];

export function classifyTask(t) {
  if (t.status === 'done') return 'done';
  if (t.status === 'review') return 'review';
  if (t.status === 'blocked') return 'rework';
  if ((t.status === 'queued' || t.status === 'running') && t.review) return 'rework';
  if (t.status === 'queued' || t.status === 'running') return 'active';
  return 'todo';
}

function taskUpdatedMap(p, state) {
  const map = new Map();
  for (const e of (state?.events || [])) {
    if (e.project !== p.id || !e.detail?.task_id || !e.created) continue;
    const prev = map.get(e.detail.task_id);
    if (!prev || String(e.created) > String(prev)) map.set(e.detail.task_id, e.created);
  }
  for (const t of (p.tasks || [])) {
    const progAt = t.progress?.updated;
    if (!progAt) continue;
    const prev = map.get(t.id);
    if (!prev || String(progAt) > String(prev)) map.set(t.id, progAt);
  }
  return map;
}

export function stallThresholdMinutes(p) {
  return typeof p?.stall_minutes === 'number' ? p.stall_minutes : 15;
}

// Truthful stall hint: only fires on an actively running task when we have at
// least one real timestamp and no progress report or native activity has arrived
// within the configured threshold. Never marks a task failed.
export function detectStall(p, t, state, toDate, nowMs = Date.now()) {
  if (!p || !t || p.closed || p.paused || t.status !== 'running') return null;
  const threshold = stallThresholdMinutes(p);
  if (!threshold || threshold <= 0) return null;

  const stamps = [];
  const push = val => {
    const parsed = toDate(val);
    if (parsed) stamps.push(parsed.getTime());
  };

  push(t.progress?.updated);
  for (const e of (state?.events || [])) {
    if (e.project === p.id && e.detail?.task_id === t.id) push(e.created);
  }
  const worker = (state?.runtime?.parallel_tasks || []).find(w => w.project === p.id && w.task === t.id);
  const binding = (state?.runtime?.bindings || []).find(b => b.project === p.id && b.agent === t.owner);
  const watchSession = worker?.session || binding?.session;
  for (const act of (state?.runtime?.activity || [])) {
    if (act.agent !== t.owner) continue;
    if (watchSession && act.session && act.session !== watchSession) continue;
    push(act.created || act.at);
  }
  for (const job of (state?.runtime?.jobs || [])) {
    if (job.project === p.id && job.agent === t.owner) push(job.updated);
  }

  if (!stamps.length) return null;
  const lastMs = Math.max(...stamps);
  const quietMs = nowMs - lastMs;
  if (quietMs < threshold * 60000) return null;
  return {
    quietMins: Math.floor(quietMs / 60000),
    threshold,
    lastMs,
  };
}

export function renderProgress(p, ctx) {
  const { esc, statuses } = ctx;
  const visible = (p.tasks || []).filter(t => !t.archived);
  const counts = { todo: 0, active: 0, review: 0, rework: 0, done: 0 };
  const grouped = { done: [], review: [], active: [], rework: [], todo: [] };
  for (const t of visible) {
    const col = classifyTask(t);
    counts[col] += 1;
    grouped[col].push(t);
  }

  if (!visible.length) {
    return `<div class="progress-summary empty-progress" aria-label="板块进度">
      <div class="progress-stats"><span class="progress-primary">尚未添加工作板块</span><span class="small muted">添加板块并派发后，这里按板块实时统计进度</span></div>
    </div>`;
  }

  const pills = [
    counts.review ? `<span class="stat-chip stat-review">${counts.review} 待核验</span>` : '',
    counts.rework ? `<span class="stat-chip stat-rework">${counts.rework} 返修/受阻</span>` : '',
    counts.active ? `<span class="stat-chip stat-active">${counts.active} 执行中</span>` : '',
    counts.todo ? `<span class="stat-chip stat-todo">${counts.todo} ${p.closed ? '已撤销' : '待派发'}</span>` : '',
  ].filter(Boolean).join('');

  const ordered = [...grouped.done, ...grouped.review, ...grouped.active, ...grouped.rework, ...grouped.todo];
  const segments = ordered.map(t => {
    const col = classifyTask(t);
    const label = statuses[t.status]?.[0] || t.status;
    return `<button type="button" class="progress-seg seg-${col}" data-action="task-detail" data-task="${esc(t.id)}" title="${esc(t.title)} · ${esc(label)}" aria-label="查看板块 ${esc(t.title)}（${esc(label)}）"><span class="seg-fill"></span></button>`;
  }).join('');

  return `<div class="progress-summary" aria-label="板块进度">
    <div class="progress-stats">
      <span class="progress-primary"><strong>${counts.done} / ${visible.length}</strong> 板块完成</span>
      <div class="progress-chips">${pills}</div>
    </div>
    <div class="progress-bar" role="group" aria-label="各板块状态分布">${segments}</div>
  </div>`;
}

export function renderBoard(p, ctx) {
  const {
    state, ui, esc, icon, btn, badge, appIcon, name, date, toDate,
    parallelWorkers, parallelLabel, mentionCount,
  } = ctx;
  const visible = (p.tasks || []).filter(t => !t.archived);
  const workers = new Map(parallelWorkers(p).map(w => [w.task, w]));
  const updatedByTask = taskUpdatedMap(p, state);
  const taskMessages = countTaskMessages(p);
  const openIssues = (p.issues || []).filter(i => !i.archived && i.status === 'open');
  const plannerId = p.assignments?.planner;
  const stallMins = stallThresholdMinutes(p);

  const participantIds = [...new Set([
    ...Object.values(p.assignments || {}),
    ...visible.map(t => t.owner),
  ])].filter(id => (state.agents || []).some(a => a.id === id));

  const filterMember = ui.boardMember && participantIds.includes(ui.boardMember) ? ui.boardMember : 'all';
  const filtered = filterMember === 'all'
    ? visible
    : visible.filter(t => t.owner === filterMember || (filterMember === plannerId && t.status === 'review'));

  const byCol = Object.fromEntries(BOARD_COLUMNS.map(c => [c.id, []]));
  for (const t of filtered) byCol[classifyTask(t)].push(t);

  const viewMode = ui.boardView === 'list' ? 'list' : 'kanban';

  const filterBar = participantIds.length > 1
    ? `<div class="filter-pills" role="group" aria-label="按成员筛选板块">
        <button type="button" class="filter-pill${filterMember === 'all' ? ' active' : ''}" data-action="board-filter" data-member="all" aria-pressed="${filterMember === 'all'}">全部</button>
        ${participantIds.map(id => `<button type="button" class="filter-pill ${appClass(id, state.agents)}${filterMember === id ? ' active' : ''}" data-action="board-filter" data-member="${esc(id)}" aria-pressed="${filterMember === id}"><i class="pill-dot" aria-hidden="true"></i>${esc(name(id))}</button>`).join('')}
      </div>`
    : '';

  const viewToggle = `<div class="view-switch" role="group" aria-label="板块视图切换">
    <button type="button" class="view-btn${viewMode === 'kanban' ? ' active' : ''}" data-action="board-view" data-view="kanban" aria-pressed="${viewMode === 'kanban'}">看板</button>
    <button type="button" class="view-btn${viewMode === 'list' ? ' active' : ''}" data-action="board-view" data-view="list" aria-pressed="${viewMode === 'list'}">列表</button>
  </div>`;

  const actionBar = `<div class="board-actions">
    ${p.closed ? '' : btn('new-task', '添加板块', 'plus', 'ghost')}
    ${p.closed ? badge('任务已结束，不再派发') : !p.demo ? btn('dispatch', '派发任务', 'play', 'primary', p.paused || !visible.some(t => !t.dispatched) ? 'disabled' : '') : badge('演示数据，不派发到应用')}
    ${workers.size && !p.closed ? btn('parallel-integrate', '并行成果合入', 'layers', 'ghost', p.paused ? 'disabled' : '') : ''}
    ${p.closed ? '' : btn('stall-threshold', stallMins ? `停滞提示 ${stallMins}分` : '停滞提示 关', 'clock', 'ghost', 'title="设置执行中无活动时的停滞提示阈值"')}
    ${btn('record-bin', '记录回收区', 'layers', 'ghost')}
  </div>`;

  const colsHtml = BOARD_COLUMNS.map(col => {
    const items = byCol[col.id];
    const colTitle = (col.id === 'todo' && p.closed && items.some(t => t.status === 'cancelled'))
      ? col.closedLabel
      : col.label;
    const cardsHtml = items.map(t => {
      const ownerClass = appClass(t.owner, state.agents);
      const worker = workers.get(t.id);
      const linked = openIssues.filter(i => (i.task_ids || []).includes(t.id));
      const issueUnread = linked.reduce((sum, i) => sum + mentionCount(p, i.id), 0);
      const updated = updatedByTask.get(t.id);
      const stall = detectStall(p, t, state, toDate);
      const steps = Array.isArray(t.steps) ? t.steps : [];
      const doneSteps = steps.filter(s => s.done).length;
      const pct = steps.length ? Math.round((doneSteps / steps.length) * 100) : 0;
      const prog = t.progress;
      const progText = prog ? [prog.step, prog.note].filter(Boolean).join(' · ') : '';

      const tags = [];
      if (t.status === 'blocked') tags.push(badge('受议题影响', 'amber', 'clock'));
      else if (col.id === 'rework') tags.push(badge(t.status === 'running' ? '返修执行中' : '待返修', 'amber', 'edit'));
      else if (t.status === 'queued') tags.push(badge('等待领取', 'blue', 'clock'));
      else if (t.status === 'cancelled') tags.push(badge('已撤销'));
      if (prog?.phase === 'blocked' && t.status !== 'done') tags.push(badge('成员报受阻', 'amber', 'info'));
      if (worker) {
        const pLabel = parallelLabel(worker, t);
        tags.push(`<span class="parallel-tag">${esc(pLabel)}</span>`);
      }

      const stepsHtml = steps.length
        ? `<div class="card-steps" title="子步骤进度 ${doneSteps}/${steps.length}">
            <div class="steps-track"><span class="steps-fill" style="inline-size:${pct}%"></span></div>
            <span class="steps-count">${doneSteps}/${steps.length} 步</span>
          </div>`
        : '';

      const progHtml = progText && t.status !== 'done' && t.status !== 'cancelled'
        ? `<div class="card-progress${prog.phase === 'blocked' ? ' is-blocked' : ''}" title="${esc(progText)}">
            <span class="prog-prefix">${prog.phase === 'blocked' ? '受阻' : prog.phase === 'done' ? '待审' : '进展'}</span>
            <span class="prog-text">${esc(progText)}</span>
          </div>`
        : '';

      const stallHtml = stall
        ? `<div class="stall-banner" role="note" title="超过 ${stall.threshold} 分钟未收到进展上报或原生活动；仅作提示，不会自动判定失败">
            <div class="stall-head">${icon('clock')}<span>可能卡住 · 已静默 ${stall.quietMins} 分钟</span></div>
            <div class="stall-actions">
              <button type="button" class="stall-btn" data-action="stall-log" data-agent="${esc(t.owner)}" data-task="${esc(t.id)}">查看执行日志</button>
              <button type="button" class="stall-btn primary-hint" data-action="stall-nudge" data-task="${esc(t.id)}" data-quiet="${stall.quietMins}">提醒一下</button>
            </div>
          </div>`
        : '';

      const issueBtn = linked.length
        ? `<button type="button" class="card-issue-link${issueUnread ? ' has-mention' : ''}" data-action="open-issue" data-issue="${esc(linked[0].id)}" title="查看关联议题">${icon('chat')}议题 ${linked.length}${issueUnread ? `<b class="mini-dot">@${issueUnread}</b>` : ''}</button>`
        : '';

      const msgInfo = taskMessages.get(t.id);
      const msgBtn = msgInfo?.count
        ? `<button type="button" class="card-msg-link" data-action="open-task-messages" data-task="${esc(t.id)}" data-thread-mode="${esc(msgInfo.latest.mode)}" data-thread-id="${esc(msgInfo.latest.id)}" data-message-id="${esc(msgInfo.latest.messageId)}" title="跳转到相关群聊消息">${icon('chat')}消息 ${msgInfo.count}</button>`
        : '';

      const reviewerBadge = plannerId
        ? `<span class="card-reviewer" title="核验：${esc(name(plannerId))}"><span class="reviewer-label">审</span>${appIcon(plannerId, true)}</span>`
        : '';

      return `<article class="board-card ${ownerClass}${stall ? ' is-stalled' : ''}" data-task-card="${esc(t.id)}">
        <div class="card-top">
          <button type="button" class="card-title-btn" data-action="task-detail" data-task="${esc(t.id)}">${esc(t.title)}</button>
          <button type="button" class="card-archive-btn" data-action="record-archive" data-kind="task" data-item="${esc(t.id)}" title="回收此板块" aria-label="回收板块 ${esc(t.title)}">${icon('close')}</button>
        </div>
        ${(tags.length || issueBtn || msgBtn) ? `<div class="card-tags">${tags.join('')}${issueBtn}${msgBtn}</div>` : ''}
        ${stepsHtml}
        ${progHtml}
        ${stallHtml}
        <footer class="card-foot">
          <span class="card-owner">${appIcon(t.owner, true)}<span class="card-owner-name">${esc(name(t.owner))}</span></span>
          <div class="card-foot-right">
            ${reviewerBadge}
            ${updated ? `<time class="card-time" datetime="${esc(updated)}" title="最近更新">${esc(date(updated))}</time>` : ''}
          </div>
        </footer>
      </article>`;
    }).join('');

    return `<section class="kanban-col col-${col.id}${items.length ? '' : ' is-empty'}" data-col="${col.id}">
      <header class="col-head">
        <span class="col-dot" aria-hidden="true"></span>
        <h3>${esc(colTitle)}</h3>
        <span class="col-count">${items.length}</span>
      </header>
      <div class="col-cards">${cardsHtml || '<div class="col-empty">暂无</div>'}</div>
    </section>`;
  }).join('');

  const emptyNote = !visible.length
    ? '<div class="board-empty-hint">暂无可见工作板块，可点击「添加板块」新建，或从「记录回收区」恢复。</div>'
    : (!filtered.length ? '<div class="board-empty-hint">当前筛选成员名下暂无板块。</div>' : '');

  return `<section class="board-section" aria-label="工作板块看板">
    <div class="board-toolbar">
      <div class="board-toolbar-left">
        <h2>工作板块 <span class="count-pill">${visible.length}</span></h2>
        ${filterBar}
        ${viewToggle}
      </div>
      ${actionBar}
    </div>
    ${emptyNote}
    <div class="board-wrap" data-view="${viewMode}">
      <div class="kanban-board">${colsHtml}</div>
    </div>
    <div class="board-foot-hint">执行结果提交后，由方案监督独立核验；点击任意卡片查看验收条件与依据。</div>
  </section>`;
}
