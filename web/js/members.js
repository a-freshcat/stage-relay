// Member live status strip for the overview cockpit.
// Deduplicates dual-hatted agents (common in 2-member setups), surfaces truthful
// runtime status + active task + elapsed duration + latest activity, and preserves
// every existing management control inside a native <details> disclosure.

import { appClass } from './colors.js';

export const ROLE_SHORT = {
  planner: '监督',
  executor: '执行',
  reporter: '汇总',
};

export function formatElapsed(startDate, nowMs = Date.now()) {
  if (!startDate) return '';
  const diffMs = nowMs - startDate.getTime();
  if (!Number.isFinite(diffMs) || diffMs < 0) return '';
  const mins = Math.floor(diffMs / 60000);
  if (mins < 1) return '<1 分钟';
  if (mins < 60) return `${mins} 分钟`;
  const hours = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem ? `${hours} 小时 ${rem} 分` : `${hours} 小时`;
}

export function latestActivityFor(state, agentId, binding) {
  const list = state?.runtime?.activity || [];
  let best = null;
  for (const e of list) {
    if (e.agent !== agentId) continue;
    if (binding?.session && e.session && e.session !== binding.session) continue;
    if (!best || (typeof e.seq === 'number' && typeof best.seq === 'number' && e.seq > best.seq)) {
      best = e;
    }
  }
  if (!best) return null;
  const raw = best.data?.name || best.data?.text || best.data?.model || best.type || '';
  const text = String(raw).replace(/\s+/g, ' ').trim();
  return {
    text: text || best.type || '原生活动',
    created: best.created || best.at || null,
    type: best.type || '',
    seq: best.seq,
  };
}

function hasUnreadMentionFrom(p, agentId, mentionCount) {
  if (mentionCount(p, 'project') > 0) {
    if ((p.chat || []).some(m => !m.archived && m.actor === agentId && m.mentions_user)) {
      return true;
    }
  }
  for (const issue of (p.issues || [])) {
    if (issue.archived || issue.status !== 'open') continue;
    if (mentionCount(p, issue.id) > 0) {
      if ((issue.messages || []).some(m => !m.archived && m.actor === agentId && m.mentions_user)) {
        return true;
      }
    }
  }
  return false;
}

function pickCurrentTask(p, agentId, rolesHeld, state) {
  const visible = (p.tasks || []).filter(t => !t.archived);
  const parallel = (state?.runtime?.parallel_tasks || []).find(
    w => w.project === p.id && w.agent === agentId && ['running', 'queued', 'planning', 'creating'].includes(w.status),
  );
  if (parallel) {
    const found = visible.find(t => t.id === parallel.task);
    if (found) return found.title;
  }
  const ownedRunning = visible.find(t => t.owner === agentId && t.status === 'running');
  if (ownedRunning) return ownedRunning.title;
  const ownedQueued = visible.find(t => t.owner === agentId && t.status === 'queued');
  if (ownedQueued) return ownedQueued.title;
  if (rolesHeld.includes('planner')) {
    const pendingReview = visible.find(t => t.status === 'review');
    if (pendingReview) return `待核验：${pendingReview.title}`;
  }
  if (rolesHeld.includes('reporter') && p.summary_requested && !p.summary) {
    return '汇总交付中';
  }
  return '';
}

export function memberLiveStatus(p, agent, rolesHeld, ctx) {
  const { state, mentionCount, toDate } = ctx;
  const binding = state.runtime?.bindings?.find(b => b.project === p.id && b.agent === agent.id);
  const host = state.runtime?.hosts?.find(h => h.agent === agent.id);
  const session = (host?.sessions || []).find(s => s.id === binding?.session);
  const codex = state.codexNative?.find(h => h.agent === agent.id);
  const jobs = (state.runtime?.jobs || []).filter(j => j.project === p.id && j.agent === agent.id);
  const queuedJob = jobs.find(j => j.status === 'queued');
  const deliveredJob = jobs.find(j => j.status === 'delivered');
  const activity = latestActivityFor(state, agent.id, binding);

  const connectionError = codex?.connectionError || codex?.unavailable?.[binding?.session] || codex?.error;
  const waitingReload = agent.app === 'dsh' && binding && host?.online &&
    host.project_model_selection !== true && p.models?.[agent.id] && !p.closed;
  let urgent = '';
  if (codex?.approvals?.length) urgent = `待确认 ${codex.approvals.length}`;
  else if (connectionError) urgent = '连接需处理';
  else if (waitingReload) urgent = '插件需重载';

  const online = Boolean(host?.online || (agent.app === 'codex' && codex?.connected));
  const sessionRunning = session?.status === 'running' ||
    (session?.status?.startsWith('CASCADE_RUN_STATUS_') && session.status !== 'CASCADE_RUN_STATUS_IDLE');
  const sessionIdle = session?.status === 'idle' || session?.status === 'CASCADE_RUN_STATUS_IDLE';

  const isStandby = !p.closed && (p.standby_members || []).includes(agent.id);
  let status;
  if (p.closed) {
    status = { key: 'closed', label: '已结束' };
  } else if (p.paused) {
    status = { key: 'paused', label: '已暂停' };
  } else if (!online) {
    if (codex?.connectionStatus === 'connecting') status = { key: 'connecting', label: '连接中' };
    else if (codex?.connectionStatus === 'failed' || connectionError) status = { key: 'error', label: '连接异常' };
    else status = { key: 'offline', label: isStandby ? '休眠 · 离线' : '离线' };
  } else if (queuedJob) {
    status = { key: 'queued', label: isStandby ? '单次唤醒中' : '等待接收' };
  } else if (sessionRunning || (!session?.status && deliveredJob && activity)) {
    status = { key: 'running', label: isStandby ? '单次应答中' : '执行中' };
  } else if (isStandby) {
    status = { key: 'standby', label: '休眠中 · 省Token' };
  } else if (hasUnreadMentionFrom(p, agent.id, mentionCount)) {
    status = { key: 'waiting_user', label: '等你回复' };
  } else if (!binding) {
    status = { key: 'unbound', label: '未绑定' };
  } else if (sessionIdle) {
    status = { key: 'idle', label: '空闲' };
  } else if (!session) {
    status = { key: 'offline', label: '会话未在线' };
  } else {
    status = { key: 'unknown', label: '未知' };
  }

  let elapsed = '';
  if (status.key === 'running' || status.key === 'queued') {
    const stamp = queuedJob?.updated || deliveredJob?.updated || activity?.created;
    const parsed = toDate(stamp);
    if (parsed) elapsed = formatElapsed(parsed);
  }

  const taskTitle = p.closed ? '' : pickCurrentTask(p, agent.id, rolesHeld, state);

  const taskObj = p.closed ? null : (p.tasks || []).find(t => !t.archived && t.owner === agent.id && t.status === 'running');
  const taskProgress = taskObj?.progress;
  const actDate = toDate(activity?.created);
  const progDate = toDate(taskProgress?.updated);
  let displayActivity = activity;
  if (taskProgress && (taskProgress.step || taskProgress.note) && (!actDate || (progDate && progDate >= actDate))) {
    const summary = [taskProgress.step, taskProgress.note].filter(Boolean).join(' · ');
    displayActivity = {
      text: (taskProgress.phase === 'blocked' ? '[受阻] ' : '') + summary,
      created: taskProgress.updated,
      type: 'progress',
    };
  }

  return {
    ...status,
    binding,
    host,
    session,
    taskTitle,
    elapsed,
    activity: displayActivity,
    urgent,
  };
}

export function renderMemberStrip(p, ctx) {
  const { state, ui, roles, apps, esc, icon, btn, appIcon, member, roleStatus, nativeInfo, reportCard, presence } = ctx;
  const byAgent = new Map();
  for (const [role, label] of Object.entries(roles)) {
    const id = p.assignments?.[role];
    const agent = id ? member(id) : null;
    if (!agent) continue;
    if (!byAgent.has(agent.id)) byAgent.set(agent.id, { agent, rolesHeld: [] });
    byAgent.get(agent.id).rolesHeld.push({ role, label });
  }

  const participants = [...byAgent.values()];
  const assignedIds = new Set(participants.map(x => x.agent.id));
  const unassigned = (state.agents || []).filter(a => !assignedIds.has(a.id));

  const capsules = participants.map(({ agent, rolesHeld }) => {
    const roleKeys = rolesHeld.map(r => r.role);
    const live = memberLiveStatus(p, agent, roleKeys, ctx);
    const toneClass = appClass(agent.id, state.agents);
    const isOpen = ui.openMembers?.has(agent.id);
    const isExecutor = roleKeys.includes('executor');
    const isReporter = roleKeys.includes('reporter');
    const parallel = isExecutor && !p.demo && !p.closed && ['codex', 'dsh'].includes(agent.app)
      ? btn('parallel-configure', p.parallel_execution?.enabled ? `并行执行 · ${p.parallel_execution.limit} 个会话` : '设置并行执行', 'layers', 'ghost')
      : '';
    const followUp = isReporter ? reportCard(p) : '';
    const isStandby = !p.closed && (p.standby_members || []).includes(agent.id);
    const standbyBtn = !p.closed
      ? btn('toggle-standby', isStandby ? '恢复常规参与' : '休眠待命（省 Token）', isStandby ? 'play' : 'pause', 'ghost', `data-agent="${agent.id}" data-standby="${isStandby ? '0' : '1'}" title="休眠期间不接收日常群聊以省 Token；仅你显式 @ 或请它起草小结时单次唤醒"`)
      : '';
    const activityText = isStandby && live.key === 'standby'
      ? '不接收日常群聊；你 @ 时单次应答'
      : live.activity
        ? `最近：${live.activity.text}`
        : (live.binding ? '暂无原生活动' : '尚未绑定执行会话');

    return `<details class="member-capsule ${toneClass} live-state-${live.key}${isStandby ? ' is-standby' : ''}" data-member-capsule="${esc(agent.id)}"${isOpen ? ' open' : ''}>
      <summary class="capsule-summary">
        <div class="capsule-main">
          ${appIcon(agent.id, true)}
          <div class="capsule-identity">
            <div class="capsule-title-row">
              <strong class="capsule-name" title="${esc(agent.name)}">${esc(agent.name)}</strong>
              <span class="capsule-roles">${roleKeys.map(r => `<span class="role-pill">${ROLE_SHORT[r]}</span>`).join('')}</span>
              <span class="live-pill live-${live.key}"><i class="live-dot" aria-hidden="true"></i>${esc(live.label)}</span>
              ${live.urgent ? `<span class="urgent-pill">${esc(live.urgent)}</span>` : ''}
            </div>
            <div class="capsule-meta-row">
              ${live.taskTitle ? `<span class="capsule-task" title="${esc(live.taskTitle)}">${esc(live.taskTitle)}</span>` : ''}
              ${live.elapsed ? `<span class="capsule-elapsed">${icon('clock')}${esc(live.elapsed)}</span>` : ''}
              <span class="capsule-activity" data-member-latest-activity="${esc(agent.id)}" title="${esc(live.activity?.text || '')}">${esc(activityText)}</span>
            </div>
          </div>
          <span class="capsule-chevron" aria-hidden="true">${icon('chevron')}</span>
        </div>
      </summary>
      <div class="capsule-body">
        <div class="capsule-role-list">
          ${rolesHeld.map(({ role, label }) => `<div class="capsule-role-row"><span class="small muted">${esc(label)}</span>${roleStatus(p, role)}</div>`).join('')}
        </div>
        <div class="app-caption">工作应用：${esc(apps[agent.app]?.name || agent.app)}</div>
        <div class="native-binding">${nativeInfo(p, agent)}<div class="row wrap">${btn('bind-native', '绑定原生会话', 'link', 'ghost', `data-agent="${agent.id}"`)}${standbyBtn}${parallel}</div></div>
        ${followUp}
        <div class="member-footer">${presence(agent)}${btn('connect', '接入', 'link', 'ghost', `data-agent="${agent.id}"`)}</div>
      </div>
    </details>`;
  }).join('');

  const showCollapsedSlot = participants.length < 3;
  const collapsedSlot = showCollapsedSlot
    ? `<div class="member-unassigned" data-unassigned-slot="1">
        <span class="unassigned-label">${unassigned.length ? `未参与：${unassigned.map(a => esc(a.name)).join('、')}` : '当前为精简分工'}</span>
        ${p.closed ? '' : btn('assign', '指定分工', 'plus', 'ghost')}
      </div>`
    : '';

  return `<section class="member-strip" aria-label="成员实况" data-participant-count="${participants.length}">${capsules}${collapsedSlot}</section>`;
}

// Non-destructive update of the latest activity text in member capsules when
// only runtime.activity ticks while the chat drawer is closed.
export function syncLatestActivityDom(state, project, root = document) {
  if (!state || !project || !root?.querySelectorAll) return;
  const nodes = root.querySelectorAll('[data-member-latest-activity]');
  for (const el of nodes) {
    const agentId = el.dataset.memberLatestActivity;
    const binding = state.runtime?.bindings?.find(b => b.project === project.id && b.agent === agentId);
    const act = latestActivityFor(state, agentId, binding);
    const nextText = act ? `最近：${act.text}` : (binding ? '暂无原生活动' : '尚未绑定执行会话');
    if (el.textContent !== nextText) {
      el.textContent = nextText;
      el.title = act?.text || '';
    }
  }
}
