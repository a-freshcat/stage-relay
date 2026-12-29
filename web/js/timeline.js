// Project activity timeline for the right rail: merges project events and key
// project chat messages, supports filtering by member, and jumps straight to
// the referenced task, issue, stage summary, or chat message.

import { appClass } from './colors.js';

const KIND_LABELS = {
  project_create: '建项',
  demo_create: '演示',
  dispatch: '派发',
  task_create: '新增板块',
  task_edit: '编辑板块',
  task_queued: '入队',
  progress: '进展',
  report: '汇报',
  review: '核验',
  accept: '核验',
  review_reference: '审核参考',
  issue_create: '发起议题',
  resolve: '用户决定',
  stage_summary: '阶段汇总',
  request_summary: '请求汇总',
  summary_request: '请求总汇',
  summary_submit: '最终汇总',
  project_message: '群聊',
  message: '议题消息',
  assign: '调整分工',
  pause: '暂停状态',
  stall_threshold_set: '停滞阈值',
  thread_agenda_set: '议程',
  thread_order_set: '讨论秩序',
  converge: '收敛小结',
  converge_request: '请起草小结',
  standby_set: '休眠状态',
  issue_merge_archive: '并入归档',
  project_close: '结束任务',
  discussion_confirm: '确认立项',
  record_archive: '回收记录',
  record_restore: '恢复记录',
  report_request: '跟进汇报',
};

function eventTimeMs(entry, toDate) {
  const parsed = toDate(entry.created);
  return parsed ? parsed.getTime() : 0;
}

export function collectTimeline(p, state, toDate) {
  const events = (state?.events || []).filter(e => e.project === p.id);
  const seenMsgIds = new Set(events.map(e => e.detail?.message_id).filter(Boolean));
  const merged = events.map(e => ({ ...e, _source: 'event' }));

  for (const m of (p.chat || [])) {
    if (m.archived || seenMsgIds.has(m.id)) continue;
    merged.push({
      seq: -1,
      project: p.id,
      kind: 'project_message',
      actor: m.actor,
      created: m.created,
      detail: {
        text: String(m.body || '').slice(0, 140),
        message_id: m.id,
        thread: 'project',
        mentions_user: m.mentions_user,
      },
      _source: 'chat',
    });
  }

  merged.sort((a, b) => {
    const dt = eventTimeMs(b, toDate) - eventTimeMs(a, toDate);
    if (dt !== 0) return dt;
    return (b.seq || 0) - (a.seq || 0);
  });
  return merged;
}

export function resolveJumpTarget(entry, p) {
  const d = entry.detail || {};
  if (d.task_id && (p.tasks || []).some(t => t.id === d.task_id && !t.archived)) {
    return { type: 'task', id: d.task_id };
  }
  if (d.stage_id && (p.stages || []).some(s => s.id === d.stage_id)) {
    return { type: 'stage', id: d.stage_id };
  }
  if (d.issue_id && (p.issues || []).some(i => i.id === d.issue_id && !i.archived)) {
    return { type: 'issue', id: d.issue_id };
  }
  if (entry.kind === 'project_message' || d.thread === 'project') {
    return { type: 'chat', id: d.message_id || '' };
  }
  return null;
}

export function renderTimeline(p, ctx) {
  const { state, ui, esc, name, date, toDate } = ctx;
  const all = collectTimeline(p, state, toDate);
  const actorIds = [...new Set([
    ...Object.values(p.assignments || {}),
    ...all.map(e => e.actor),
  ])].filter(id => id === 'user' || (state.agents || []).some(a => a.id === id));

  const selected = ui.timelineActor && actorIds.includes(ui.timelineActor) ? ui.timelineActor : 'all';
  const filtered = (selected === 'all' ? all : all.filter(e => e.actor === selected)).slice(0, 30);

  const filters = actorIds.length > 1
    ? `<div class="timeline-filters" role="group" aria-label="按成员筛选时间线">
        <button type="button" class="filter-pill${selected === 'all' ? ' active' : ''}" data-action="timeline-filter" data-actor="all" aria-pressed="${selected === 'all'}">全部</button>
        ${actorIds.map(id => `<button type="button" class="filter-pill ${appClass(id, state.agents)}${selected === id ? ' active' : ''}" data-action="timeline-filter" data-actor="${esc(id)}" aria-pressed="${selected === id}"><i class="pill-dot" aria-hidden="true"></i>${esc(name(id))}</button>`).join('')}
      </div>`
    : '';

  const rows = filtered.map(entry => {
    const tone = appClass(entry.actor, state.agents);
    const kindLabel = KIND_LABELS[entry.kind] || entry.kind;
    const text = entry.detail?.text || entry.detail?.name || kindLabel;
    const target = resolveJumpTarget(entry, p);
    const inner = `<div class="tl-head">
        <span class="tl-actor">${esc(name(entry.actor))}</span>
        <span class="tl-kind">${esc(kindLabel)}</span>
        <time class="tl-time" datetime="${esc(entry.created || '')}">${esc(date(entry.created))}</time>
      </div>
      <div class="tl-text">${esc(text)}</div>`;
    return `<li class="timeline-item ${tone}">
      <span class="tl-dot" aria-hidden="true"></span>
      ${target
        ? `<button type="button" class="tl-body tl-link" data-action="timeline-jump" data-jump-type="${esc(target.type)}" data-jump-id="${esc(target.id)}">${inner}</button>`
        : `<div class="tl-body">${inner}</div>`}
    </li>`;
  }).join('');

  return `<section class="rail-section timeline-section" aria-label="项目时间线">
    <div class="timeline-head-row">
      <h2>项目时间线</h2>
      <span class="small muted">${filtered.length}${all.length > 30 ? ' / ' + all.length : ''}</span>
    </div>
    ${filters}
    ${rows
      ? `<ol class="timeline-list">${rows}</ol>`
      : '<div class="timeline-empty">暂无匹配的项目动态。</div>'}
  </section>`;
}
