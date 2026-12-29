// Private Orders (DSH supervisor) visualization module:
// Unified 6-state ticket swimlane, demand grouping (user/supervisor-only),
// visual privacy inspection with highlighted matches, inline round timeline,
// single dominant primary CTA + native popover overflow menu, and collapsed settings.

import { appClass } from './colors.js';

export const PRIVATE_STATES = [
  { key: 'pending', label: '待你确认', tone: 'amber', order: 0 },
  { key: 'returning', label: '退回拆解中', tone: 'blue', order: 1 },
  { key: 'uncertain', label: '待核实', tone: 'amber', order: 2 },
  { key: 'running', label: '执行中', tone: 'blue', order: 3 },
  { key: 'answered', label: '已回复', tone: 'green', order: 4 },
  { key: 'reviewed', label: '已确认', tone: 'green', order: 5 },
];

const STATE_MAP = Object.fromEntries(PRIVATE_STATES.map(s => [s.key, s]));
const WORKER_NAME = w => (w === 'codex' ? 'Codex' : w === 'antigravity' ? 'Antigravity' : String(w || '执行者'));
const ROUND_STATUS = {
  handed_off: ['已交接', ''],
  running: ['执行中', 'blue'],
  answered: ['已回复', 'green'],
  uncertain: ['待核实', 'amber'],
  reviewed: ['人工确认已完成', 'green'],
};

function safeDomId(prefix, raw) {
  return `${prefix}-${String(raw || '').replace(/[^a-zA-Z0-9_-]/g, '_')}`;
}

export function renderHighlightedTask(task, highlights, esc) {
  const source = String(task || '');
  const terms = (highlights || []).filter(t => typeof t === 'string' && t.length > 0);
  if (!terms.length) return esc(source);
  const escapedPatterns = [...new Set(terms)]
    .sort((a, b) => b.length - a.length)
    .map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const re = new RegExp(`(${escapedPatterns.join('|')})`, 'gi');
  let out = '';
  let last = 0;
  for (const m of source.matchAll(re)) {
    const idx = m.index ?? 0;
    if (idx > last) out += esc(source.slice(last, idx));
    out += `<mark class="privacy-hit">${esc(m[0])}</mark>`;
    last = idx + m[0].length;
  }
  if (last < source.length) out += esc(source.slice(last));
  return out;
}

export function collectPrivateTickets(desk) {
  const byId = new Map();
  for (const order of desk.orders || []) {
    const id = order.id;
    byId.set(id, {
      id,
      hasRealId: true,
      binding: desk.binding,
      order,
      draft: null,
      group: order.group || '',
      step: order.step || '',
      worker: order.worker,
      version: order.version || 1,
      rounds: Array.isArray(order.rounds) ? order.rounds : [],
      hasArtifacts: Boolean(order.hasArtifacts),
    });
  }
  for (const draft of desk.pending || []) {
    const hasRealId = Boolean(draft.id);
    const id = draft.id || `draft:${draft.request}`;
    const existing = byId.get(id);
    if (existing) {
      existing.draft = draft;
      existing.worker = draft.worker || existing.worker;
      existing.version = draft.version || existing.version;
      if (draft.group) existing.group = draft.group;
      if (draft.step) existing.step = draft.step;
    } else {
      byId.set(id, {
        id,
        hasRealId,
        binding: desk.binding,
        order: null,
        draft,
        group: draft.group || '',
        step: draft.step || '',
        worker: draft.worker,
        version: draft.version || 1,
        rounds: [],
        hasArtifacts: false,
      });
    }
  }
  const tickets = [];
  for (const t of byId.values()) {
    if (t.draft) {
      t.state = t.draft.returnState ? 'returning' : 'pending';
    } else if (t.order) {
      t.state = STATE_MAP[t.order.status] ? t.order.status : 'running';
    } else {
      t.state = 'pending';
    }
    tickets.push(t);
  }
  tickets.sort((a, b) => (STATE_MAP[a.state]?.order ?? 9) - (STATE_MAP[b.state]?.order ?? 9));
  return tickets;
}

function renderPrivacyInspect(draft, esc) {
  const check = draft.privacyCheck;
  const blocked = Boolean(draft.privacyBlocked || (check && !check.ok));
  if (blocked) {
    const issues = check?.issues || [];
    const pill = `<span class="pd-privacy-pill blocked" title="触发隐私保护规则，已拦截未派发">隐私拦截${issues.length ? ` · 命中 ${issues.length} 条` : ''}</span>`;
    const ruleRows = issues.length
      ? `<ul class="pd-privacy-rules">${issues.map(item => `<li><strong>${esc(item.label)}</strong>${item.matches?.length ? `<span class="pd-hit-chips">${item.matches.map(m => `<code>${esc(m)}</code>`).join('')}</span>` : ''}</li>`).join('')}</ul>`
      : '';
    const highlighted = renderHighlightedTask(draft.task, check?.highlights || [], esc);
    const box = `<details class="pd-privacy-box" open>
      <summary><span>触发隐私保护，未派发${issues.length ? `（命中 ${issues.length} 条规则，下方标红位置需精简）` : `（${esc(String((draft.task || '').length))} 字）`}</span></summary>
      <div class="pd-privacy-body">
        ${ruleRows}
        <pre class="pd-task-pre">${highlighted}</pre>
      </div>
    </details>`;
    return { pill, box, blocked: true };
  }
  if (check?.ok) {
    return {
      pill: `<span class="pd-privacy-pill ok" title="已通过 320 字 / 4 行与上下文脱敏检查">隐私检查通过 · ${check.chars}/${check.max_chars} 字 · ${check.lines}/${check.max_lines} 行</span>`,
      box: '',
      blocked: false,
    };
  }
  return {
    pill: `<span class="pd-privacy-pill ok">待核对匿名内容</span>`,
    box: '',
    blocked: false,
  };
}

function renderReturnStepper(draft, host, online, esc) {
  const phase = draft.returnState;
  const stepIdx = phase === 'queued' ? 1 : phase === 'claimed' ? 2 : 3;
  const message = phase === 'queued'
    ? (!online ? '等待原 DSH 主管上线' : !host?.private_returns ? '等待新版 DSH 插件连接，请重新加载插件' : '等待 DSH 空闲后领取')
    : phase === 'claimed'
      ? 'DSH 已领取，等待发送确认'
      : '已通知 DSH，等待提交匿名子任务';
  const steps = ['已退回排队', 'DSH 已领取', '等待新草稿'];
  return `<div class="pd-return-box">
    <div class="pd-stepper" aria-label="退回进度">${steps.map((label, i) => `<span class="pd-step${i + 1 < stepIdx ? ' done' : i + 1 === stepIdx ? ' active' : ''}">${i + 1}. ${label}</span>`).join('<span class="pd-step-sep" aria-hidden="true">→</span>')}</div>
    <div class="pd-return-msg"><strong>${esc(message)}</strong><span>原单已暂停派发，拆解后仍需你确认。</span></div>
    <details class="pd-inline-fold"><summary>查看退回原文</summary><pre class="pd-task-pre">${esc(draft.task)}</pre></details>
  </div>`;
}

function renderRoundTimeline(ticket, ctx) {
  const { esc, date, datetime, appIcon, badge, btn } = ctx;
  const rounds = ticket.rounds.length
    ? ticket.rounds
    : (ticket.order ? [{
        version: ticket.order.version || 1,
        turn: 1,
        worker: ticket.order.worker,
        status: ticket.order.status,
        handoff: false,
        task: ticket.order.title || '',
        resultPreview: '',
        hasMoreResult: false,
        model: ticket.order.modelLabel || ticket.order.model || '',
        file: '',
        access: '',
        sentAt: null,
        answeredAt: null,
        manualReviewedAt: null,
        artifactsCount: 0,
      }] : []);

  const nodes = rounds.map(r => {
    const [stLabel, stTone] = ROUND_STATUS[r.status] || [r.status || '进行中', ''];
    const timeParts = [];
    if (r.sentAt) timeParts.push(`派发 ${date(r.sentAt)}`);
    if (r.answeredAt) timeParts.push(`回复 ${date(r.answeredAt)}`);
    if (r.manualReviewedAt) timeParts.push(`人工确认 ${datetime(r.manualReviewedAt)}`);
    const timeStr = timeParts.length ? `<span class="pd-round-time">${esc(timeParts.join(' → '))}</span>` : '';
    const fileTag = r.file ? `<span class="pd-round-chip">授权文件：${esc(r.file)}${r.access === 'export' ? '（交付新件）' : '（只读）'}</span>` : '';
    const artTag = r.artifactsCount ? `<span class="pd-round-chip">产物 ${r.artifactsCount}</span>` : '';
    const resultHtml = r.resultPreview
      ? `<div class="pd-round-label">执行回执${r.hasMoreResult ? '（节选）' : ''}</div><pre class="pd-round-result">${esc(r.resultPreview)}${r.hasMoreResult ? '…' : ''}</pre>`
      : (r.status === 'running'
          ? '<div class="pd-round-empty">执行者正在处理本轮工单…</div>'
          : r.handoff
            ? '<div class="pd-round-empty">交接时尚未收到回复。</div>'
            : '');
    const needFullBtn = r.hasMoreResult || r.artifactsCount > 0;
    return `<li class="pd-round-node ${appClass(r.worker)}">
      <span class="pd-round-dot" aria-hidden="true"></span>
      <div class="pd-round-head">
        ${appIcon(r.worker, true)}
        <strong>第 ${r.version} 轮${r.turn > 1 ? ` · 返修 ${r.turn - 1}` : ''} · ${esc(WORKER_NAME(r.worker))}</strong>
        ${badge(stLabel, stTone)}
        ${timeStr}
        ${fileTag}${artTag}
      </div>
      ${r.task ? `<div class="pd-round-label">发给执行者</div><pre class="pd-round-task">${esc(r.task)}</pre>` : ''}
      ${resultHtml}
      ${needFullBtn && ticket.order ? `<div class="pd-round-foot">${btn('private-detail', r.artifactsCount ? `查看完整回执与下载产物（${r.artifactsCount}）` : '查看完整回执', 'file', 'ghost', `data-binding="${esc(ticket.binding)}" data-order="${esc(ticket.order.id)}"`)}</div>` : ''}
    </li>`;
  });

  if (ticket.draft && ticket.order) {
    nodes.push(`<li class="pd-round-node ${appClass(ticket.draft.worker)} is-pending">
      <span class="pd-round-dot" aria-hidden="true"></span>
      <div class="pd-round-head">
        ${appIcon(ticket.draft.worker, true)}
        <strong>第 ${ticket.draft.version || (ticket.order.version + 1)} 轮 · ${esc(WORKER_NAME(ticket.draft.worker))}</strong>
        ${badge(ticket.draft.returnState ? '退回拆解中' : ticket.draft.retry ? '重发待确认' : '交接待确认', 'amber')}
      </div>
      <div class="pd-round-empty">上方待你确认后才会切换并派发本轮。</div>
    </li>`);
  }

  return `<ol class="pd-timeline-list" aria-label="工单轮次时间线">${nodes.join('')}</ol>`;
}

function renderOverflowMenu(menuId, items) {
  const filtered = items.filter(Boolean);
  if (!filtered.length) return '';
  return `<button type="button" class="btn ghost pd-more-btn" popovertarget="${menuId}" aria-haspopup="menu" aria-label="更多操作" title="更多操作">⋯</button>
  <div id="${menuId}" class="pd-popover-menu" popover="auto">
    <div class="pd-menu-list" role="menu">${filtered.join('')}</div>
  </div>`;
}

function menuButton(action, label, ico, attrs = '', danger = false, ctx) {
  return `<button type="button" class="pd-menu-item${danger ? ' is-danger' : ''}" role="menuitem" data-action="${action}" ${attrs}>${ico ? ctx.icon(ico) : ''}${label}</button>`;
}

function renderTicketCard(ticket, desk, host, online, ui, ctx) {
  const { esc, icon, appIcon, badge, btn, codexSelectionText, codexOrderText, date } = ctx;
  const draft = ticket.draft;
  const order = ticket.order;
  const stMeta = STATE_MAP[ticket.state] || STATE_MAP.pending;
  const menuId = safeDomId('pd-menu', `${desk.binding}-${ticket.id}`);
  const expanded = Boolean(ui.privateExpanded?.[ticket.id]);

  // Sub-badges for clear context at a glance
  const subBadges = [];
  if (draft) {
    if (draft.retry) subBadges.push(badge('重新发送', 'amber'));
    else if (draft.resubmitted) subBadges.push(badge('DSH 已拆解', 'blue'));
    else if (draft.operation === 'replace') subBadges.push(badge('交接确认', 'blue'));
    else subBadges.push(badge('新工单', ''));
  }
  if (ticket.step) subBadges.push(`<span class="pd-step-tag">步骤 ${esc(ticket.step)}</span>`);
  const roundCount = ticket.rounds.length;
  if (order) {
    subBadges.push(`<span class="pd-round-tag">${roundCount > 1 ? `共 ${roundCount} 轮 · ` : ''}第 ${ticket.version} 轮</span>`);
  }

  const privacy = draft && !draft.returnState ? renderPrivacyInspect(draft, esc) : { pill: '', box: '', blocked: false };
  const selectionJson = draft ? esc(JSON.stringify(draft.selection ?? desk.codexDefault ?? {})) : '{}';
  const draftAttrs = draft
    ? `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}" data-worker="${esc(draft.worker)}" data-model="${esc(draft.model || '')}" data-conversation="${esc(draft.agSession || '')}" data-selection="${selectionJson}"`
    : '';
  const orderAttrs = order ? `data-binding="${esc(desk.binding)}" data-order="${esc(order.id)}"` : '';
  const metaAttrs = ticket.hasRealId
    ? `data-binding="${esc(desk.binding)}" data-ticket="${esc(ticket.id)}" data-group="${esc(ticket.group)}" data-step="${esc(ticket.step)}"`
    : '';

  // Determine the single dominant Primary CTA + secondary overflow menu
  let primaryCta = '';
  let secondaryQuick = '';
  const menuItems = [];

  if (ticket.state === 'returning' && draft) {
    primaryCta = btn('private-return-cancel', '撤回并恢复原单', 'arrow', 'primary', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`);
    if (ticket.hasRealId) menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
    menuItems.push('<hr aria-hidden="true">');
    menuItems.push(menuButton('private-reject', '拒绝此草稿', 'close', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, true, ctx));
  } else if (ticket.state === 'pending' && draft) {
    if (privacy.blocked) {
      primaryCta = btn('private-return', '退回 DSH 拆解', 'chat', 'primary', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`);
      menuItems.push(menuButton('private-revise', '精简子任务', 'edit', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
      if (ticket.hasRealId) menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-reject', '拒绝', 'close', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, true, ctx));
    } else {
      const agMissingModel = draft.worker === 'antigravity' && !draft.model;
      const agMissingSession = draft.worker === 'antigravity' && !draft.agSession;
      const fileDisabled = draft.worker === 'antigravity' && (!draft.agSession || !draft.model?.startsWith('desktop-model:'));
      const approveLabel = draft.retry ? '确认重新发送' : draft.operation === 'replace' ? '确认交接并派发' : '仅派发文本';

      if (agMissingModel) {
        primaryCta = btn('private-ag', '先选 AG 模型', 'edit', 'primary', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`);
      } else if (agMissingSession) {
        primaryCta = btn('private-ag-session', '选择已有会话', 'chat', 'primary', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`);
      } else if (draft.retryFile) {
        primaryCta = btn('private-file', '核对原文件并授权', 'file', 'primary', `${draftAttrs}${fileDisabled ? ' disabled' : ''}`);
      } else {
        primaryCta = btn('private-approve', approveLabel, 'check', 'primary', draftAttrs);
        if (draft.files?.length && !fileDisabled) {
          secondaryQuick = btn('private-file', '授权文件…', 'file', '', draftAttrs);
        }
      }

      if (!draft.retryFile) {
        menuItems.push(menuButton('private-file', '授权文件或媒体…', 'file', `${draftAttrs}${fileDisabled ? ' disabled' : ''}`, false, ctx));
      }
      if (draft.worker === 'codex') {
        menuItems.push(menuButton('private-model', '更改本单 Codex 模型', 'edit', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
      } else {
        menuItems.push(menuButton('private-ag', '更改本单 AG 模型', 'edit', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
        if (!draft.agSessionLocked) {
          menuItems.push(menuButton('private-ag-session', draft.agSession ? '更换接收会话' : '选择已有会话', 'chat', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
        }
      }
      menuItems.push(menuButton('private-handoff', '更换执行者', 'users', `data-binding="${esc(desk.binding)}" data-order="${esc(draft.id || '')}" data-request="${esc(draft.request)}"`, false, ctx));
      menuItems.push(menuButton('private-revise', '精简子任务', 'edit', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
      menuItems.push(menuButton('private-return', '退回 DSH 拆解', 'chat', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, false, ctx));
      if (ticket.hasRealId) menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-reject', '拒绝', 'close', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`, true, ctx));
    }
  } else if (order) {
    if (ticket.state === 'uncertain') {
      primaryCta = btn('private-mark-reviewed', '标记人工确认已完成', 'check', 'primary', orderAttrs);
      secondaryQuick = btn('private-retry', '重新发送', 'play', '', orderAttrs);
      menuItems.push(menuButton('private-toggle-timeline', expanded ? '收起轮次时间线' : '展开轮次时间线', 'layers', `data-ticket="${esc(ticket.id)}"`, false, ctx));
      menuItems.push(menuButton('private-detail', '查看完整工单与回复', 'file', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-handoff', '更换执行者', 'users', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-end', '结束工单', 'close', orderAttrs, true, ctx));
    } else if (ticket.state === 'answered') {
      primaryCta = btn('private-toggle-timeline', expanded ? '收起回复与轮次' : '展开查看回复', 'layers', 'primary', `data-ticket="${esc(ticket.id)}" aria-expanded="${expanded}"`);
      menuItems.push(menuButton('private-detail', '查看完整回复 / 下载产物', 'file', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-handoff', '更换执行者', 'users', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-end', '结束工单', 'close', orderAttrs, true, ctx));
    } else if (ticket.state === 'running') {
      primaryCta = btn('private-toggle-timeline', expanded ? '收起轮次进度' : '展开轮次进度', 'layers', '', `data-ticket="${esc(ticket.id)}" aria-expanded="${expanded}"`);
      menuItems.push(menuButton('private-detail', '查看完整详情', 'file', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-handoff', '更换执行者', 'users', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-end', '结束工单', 'close', orderAttrs, true, ctx));
    } else {
      // reviewed
      primaryCta = btn('private-toggle-timeline', expanded ? '收起历史记录' : '展开历史记录', 'layers', '', `data-ticket="${esc(ticket.id)}" aria-expanded="${expanded}"`);
      menuItems.push(menuButton('private-detail', '查看完整记录 / 产物', 'file', orderAttrs, false, ctx));
      menuItems.push(menuButton('private-set-meta', '归入需求组 / 步骤', 'layers', metaAttrs, false, ctx));
      menuItems.push('<hr aria-hidden="true">');
      menuItems.push(menuButton('private-end', '结束工单', 'close', orderAttrs, true, ctx));
    }
  }

  // Card body
  let bodyHtml = '';
  if (ticket.state === 'returning' && draft) {
    bodyHtml = renderReturnStepper(draft, host, online, esc);
  } else if (ticket.state === 'pending' && draft) {
    if (privacy.blocked) {
      bodyHtml = privacy.box;
    } else {
      const cfgStrip = draft.worker === 'codex'
        ? `<div class="pd-config-strip">
            <span class="pd-cfg-label">模型</span>
            <span class="pd-cfg-val">${codexSelectionText(draft.selection ?? desk.codexDefault)}</span>
            ${btn('private-model', '修改', 'edit', 'ghost pd-mini-btn', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`)}
          </div>`
        : `<div class="pd-config-strip">
            <span class="pd-cfg-label">模型</span>
            <span class="pd-cfg-val${draft.model ? '' : ' is-missing'}">${esc(draft.modelLabel || draft.model || '未选择 Antigravity 模型')}</span>
            ${btn('private-ag', draft.model ? '修改' : '选择', 'edit', 'ghost pd-mini-btn', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`)}
            <span class="pd-cfg-sep" aria-hidden="true">·</span>
            <span class="pd-cfg-label">会话</span>
            <span class="pd-cfg-val${draft.agSession ? '' : ' is-missing'}">${esc(draft.agSession ? (draft.agSessionTitle || draft.agSession.slice(-8)) : '未选择已有会话')}</span>
            ${draft.agSessionLocked ? '<span class="pd-lock-note">重发沿用原会话</span>' : btn('private-ag-session', draft.agSession ? '更换' : '选择', 'chat', 'ghost pd-mini-btn', `data-binding="${esc(desk.binding)}" data-request="${esc(draft.request)}"`)}
          </div>`;
      const hintParts = ['请核对子任务是否泄露项目用途，默认仅交付文本；确认后允许本单追问与返修。'];
      if (draft.retryFile) hintParts.push('本次重发须再次授权原文件与原权限。');
      bodyHtml = `<pre class="pd-task-pre">${esc(draft.task)}</pre>
        ${cfgStrip}
        <p class="pd-subtle-note">${esc(hintParts.join(' '))}</p>`;
    }
    if (order) {
      bodyHtml += `<details class="pd-inline-fold"><summary>此前 ${Math.max(1, ticket.rounds.length)} 轮历史记录（点击页内回看）</summary>${renderRoundTimeline(ticket, ctx)}</details>`;
    }
  } else if (order) {
    const latestRound = ticket.rounds.at(-1);
    const modelLine = order.worker === 'antigravity'
      ? (order.modelLabel || order.model || '')
      : (order.codex?.selection ? `${order.codex.title || '准备原生会话'} · ${codexOrderText(order.codex)}` : '');
    const timeChips = [];
    if (latestRound?.sentAt) timeChips.push(`派发 ${date(latestRound.sentAt)}`);
    if (latestRound?.answeredAt) timeChips.push(`回复 ${date(latestRound.answeredAt)}`);
    const metaLine = [modelLine, ...timeChips].filter(Boolean).map(esc).join(' · ');
    const waitHint = order.worker === 'antigravity' && order.status === 'running'
      ? '<p class="pd-subtle-note">正在等原会话回执，最多 15 分钟；不会自动重发。</p>'
      : '';
    const replySnippet = !expanded && latestRound?.resultPreview && (ticket.state === 'answered' || ticket.state === 'uncertain')
      ? `<div class="pd-reply-snippet${ticket.state === 'uncertain' ? ' is-warn' : ''}"><strong>${ticket.state === 'uncertain' ? '回执说明：' : '最新回复：'}</strong><span>${esc(latestRound.resultPreview.replace(/\s+/g, ' ').slice(0, 140))}${latestRound.resultPreview.length > 140 || latestRound.hasMoreResult ? '…' : ''}</span></div>`
      : '';
    bodyHtml = `<p class="pd-card-title">${esc(order.title || latestRound?.task || '匿名子任务')}</p>
      ${metaLine ? `<div class="pd-card-meta">${metaLine}${ticket.hasArtifacts ? ' · <span class="pd-round-chip">含产物</span>' : ''}</div>` : ''}
      ${waitHint}
      ${replySnippet}
      ${expanded ? `<div class="pd-timeline-wrap">${renderRoundTimeline(ticket, ctx)}</div>` : ''}`;
  }

  return `<article class="pd-card ${appClass(ticket.worker)} is-${ticket.state}" data-ticket-id="${esc(ticket.id)}">
    <header class="pd-card-head">
      <div class="pd-card-ident">
        ${appIcon(ticket.worker, true)}
        <strong class="pd-worker-name">${esc(WORKER_NAME(ticket.worker))}</strong>
        ${badge(stMeta.label, stMeta.tone)}
        ${subBadges.join('')}
        ${privacy.pill}
      </div>
      <div class="pd-card-actions">
        ${secondaryQuick}
        ${primaryCta}
        ${renderOverflowMenu(menuId, menuItems)}
      </div>
    </header>
    <div class="pd-card-body">${bodyHtml}</div>
  </article>`;
}

function renderGroupedTickets(tickets, desk, host, online, ui, ctx) {
  const { esc } = ctx;
  const activeFilter = ui.privateFilter || 'all';
  const filtered = activeFilter === 'all' ? tickets : tickets.filter(t => t.state === activeFilter);
  if (!filtered.length) {
    return `<div class="pd-empty-inline">${tickets.length ? '当前状态筛选下没有工单。' : '还没有工单。在这条 DSH 主管对话里指定 Codex 或 Antigravity，提交后在这里确认。'}</div>`;
  }
  const hasAnyGroup = filtered.some(t => t.group);
  if (!hasAnyGroup) {
    return `<div class="pd-ticket-list">${filtered.map(t => renderTicketCard(t, desk, host, online, ui, ctx)).join('')}</div>`;
  }
  const groups = new Map();
  const ungrouped = [];
  for (const t of filtered) {
    if (t.group) {
      if (!groups.has(t.group)) groups.set(t.group, []);
      groups.get(t.group).push(t);
    } else {
      ungrouped.push(t);
    }
  }
  const renderGroup = (label, items, isUngrouped = false) => {
    const doneCount = items.filter(t => t.state === 'answered' || t.state === 'reviewed').length;
    const pendCount = items.filter(t => t.state === 'pending' || t.state === 'returning').length;
    const runCount = items.filter(t => t.state === 'running').length;
    const uncCount = items.filter(t => t.state === 'uncertain').length;
    const pills = [
      `<span class="pd-grp-prog">${doneCount}/${items.length} 已回复/完成</span>`,
      pendCount ? `<span class="pd-grp-pill amber">${pendCount} 待确认</span>` : '',
      runCount ? `<span class="pd-grp-pill blue">${runCount} 执行中</span>` : '',
      uncCount ? `<span class="pd-grp-pill amber">${uncCount} 待核实</span>` : '',
    ].filter(Boolean).join('');
    return `<details class="pd-group${isUngrouped ? ' is-ungrouped' : ''}" open>
      <summary class="pd-group-head">
        <span class="pd-group-name">${isUngrouped ? '未分组工单' : `需求组：${esc(label)}`}</span>
        <span class="pd-group-stats">${pills}</span>
      </summary>
      <div class="pd-ticket-list">${items.map(t => renderTicketCard(t, desk, host, online, ui, ctx)).join('')}</div>
    </details>`;
  };
  return [...groups.entries()].map(([g, items]) => renderGroup(g, items, false)).join('')
    + (ungrouped.length ? renderGroup('', ungrouped, true) : '');
}

function renderDeskSection(desk, host, ui, ctx) {
  const { esc, btn, icon, sessionTitle, codexSelectionText } = ctx;
  const online = Boolean(host?.private_orders && host.sessions?.some(s => s.id === desk.session));
  const title = sessionTitle(host?.sessions?.find(s => s.id === desk.session) || { title: desk.name, id: desk.session });
  const tickets = collectPrivateTickets(desk);
  const settingsOpen = Boolean(ui.privateSettingsOpen?.[desk.binding]);
  const copyMenuId = safeDomId('pd-copy', desk.binding);
  const shortWs = String(desk.workspace || '').split(/[\\/]/).filter(Boolean).slice(-2).join('/');

  const settingsDrawer = settingsOpen ? `<div class="pd-settings-drawer" aria-label="默认模型设置">
    <div class="pd-setting-card">
      <div><strong>Codex · 独立原生对话默认</strong><p>${codexSelectionText(desk.codexDefault)}</p></div>
      ${btn('private-model', '修改默认', 'edit', '', `data-binding="${esc(desk.binding)}"`)}
    </div>
    <div class="pd-setting-card">
      <div><strong>Antigravity · 已有会话默认</strong><p>${esc(desk.agDefaultLabel || desk.agDefault || '每张工单单独选择模型')}</p></div>
      ${btn('private-ag', '修改默认', 'edit', '', `data-binding="${esc(desk.binding)}"`)}
    </div>
  </div>` : '';

  const copyMenu = `<button type="button" class="btn ghost" popovertarget="${copyMenuId}" aria-haspopup="menu">${icon('copy')}派单指令</button>
  <div id="${copyMenuId}" class="pd-popover-menu" popover="auto">
    <div class="pd-menu-list" role="menu">
      ${menuButton('private-copy', '复制 Codex 派单指令', 'copy', 'data-worker="Codex"', false, ctx)}
      ${menuButton('private-copy', '复制 Antigravity 派单指令', 'copy', 'data-worker="Antigravity"', false, ctx)}
    </div>
  </div>`;

  return `<section class="pd-desk" data-binding="${esc(desk.binding)}">
    <header class="pd-desk-head">
      <div class="pd-desk-ident">
        <span class="pd-online-pill ${online ? 'is-online' : 'is-offline'}"><span class="dot${online ? '' : ' off'}"></span>${online ? '主管在线' : '等待连接'}</span>
        <h3>${esc(title)}</h3>
        ${shortWs ? `<code class="pd-ws-pill" title="${esc(desk.workspace)}">${esc(shortWs)}</code>` : ''}
      </div>
      <div class="pd-desk-tools">
        ${copyMenu}
        ${btn('private-toggle-settings', settingsOpen ? '收起默认模型' : '默认模型设置', 'layers', settingsOpen ? 'active' : 'ghost', `data-binding="${esc(desk.binding)}" aria-expanded="${settingsOpen}"`)}
        ${btn('private-end', '解绑', '', 'ghost', `data-binding="${esc(desk.binding)}"`)}
      </div>
    </header>
    ${settingsDrawer}
    ${online ? '' : '<div class="pd-offline-banner">请在 DSH 打开上方主管对话，等待插件连接。</div>'}
    ${renderGroupedTickets(tickets, desk, host, online, ui, ctx)}
  </section>`;
}

export function privateAttentionCount(desks) {
  return (desks || []).reduce((n, d) => (
    n
    + (d.pending || []).filter(p => !p.returnState).length
    + (d.orders || []).filter(o => o.status === 'uncertain').length
  ), 0);
}

export function renderPrivateDeskPage(state, ui, ctx) {
  const { btn } = ctx;
  const desks = state.private_desks || [];
  const host = state.runtime?.hosts?.find(h => h.agent === 'deepseek' && h.online);
  const allTickets = desks.flatMap(d => collectPrivateTickets(d));
  const counts = Object.fromEntries(PRIVATE_STATES.map(s => [s.key, 0]));
  for (const t of allTickets) counts[t.state] = (counts[t.state] || 0) + 1;
  const activeFilter = ui.privateFilter || 'all';

  const summaryBar = desks.length ? `<div class="pd-summary-bar" role="group" aria-label="工单状态汇总与筛选">
    <button type="button" class="pd-filter-pill${activeFilter === 'all' ? ' active' : ''}" data-action="private-filter" data-status="all" aria-pressed="${activeFilter === 'all'}">全部 <b>${allTickets.length}</b></button>
    ${PRIVATE_STATES.map(s => `<button type="button" class="pd-filter-pill tone-${s.tone}${activeFilter === s.key ? ' active' : ''}${counts[s.key] ? '' : ' is-zero'}" data-action="private-filter" data-status="${s.key}" aria-pressed="${activeFilter === s.key}">${s.label} <b>${counts[s.key]}</b></button>`).join('')}
  </div>` : '';

  const content = desks.length
    ? `<div class="pd-desk-list">${desks.map(d => renderDeskSection(d, host, ui, ctx)).join('')}</div>`
    : `<section class="pd-empty-card">
        <h3>绑定一条 DSH 主管对话开始使用</h3>
        <p>在 DSH 中打开日常沟通需求的独立对话，点击右上角「绑定主管」。主管拆出的匿名单步工单会集中到这里等待你核对隐私并确认派发；执行者永远看不到完整需求与分组信息。</p>
        <div class="row wrap">
          ${btn('private-add', '绑定主管对话', 'plus', 'primary')}
          ${!host ? btn('nav', '去连接 DSH 应用', 'link', '', 'data-page="members"') : ''}
        </div>
      </section>`;

  return `<section class="page private-page" data-region="private">
    <div class="section-heading">
      <div><h1>DSH 私密工单</h1><p>主管知晓全貌，执行者只收匿名单步；需求分组与轮次轨迹仅你和主管可见</p></div>
      <div class="row">${btn('private-refresh', '刷新状态', '', 'ghost')}${btn('private-add', desks.length ? '另绑对话' : '绑定主管', 'plus', 'primary')}</div>
    </div>
    ${summaryBar}
    ${content}
  </section>`;
}
