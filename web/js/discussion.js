// Discussion order UI helpers: pinned agenda card, sequential roundtable bar,
// stance badges, reply-to quote bubbles, and composer stance/reply controls.

import { appClass } from './colors.js';

export const STANCE_META = {
  agree: { label: '同意', symbol: '✓' },
  supplement: { label: '补充', symbol: '+' },
  disagree: { label: '反对', symbol: '!' },
  question: { label: '提问', symbol: '?' },
};

export function resolveModeratorName(project, order, ctx) {
  const spec = order?.moderator || 'planner';
  if (spec === 'user') return '我';
  if (spec === 'planner') {
    const planner = project?.assignments?.planner;
    return planner ? `${ctx.name(planner)}（监督）` : '我';
  }
  return ctx.name(spec);
}

export function renderStanceBadge(stance) {
  const meta = STANCE_META[stance];
  if (!meta) return '';
  return `<span class="stance-pill stance-${stance}" title="发言立场：${meta.label}"><span aria-hidden="true">${meta.symbol}</span>${meta.label}</span>`;
}

export function renderReplyQuote(replyToId, messages, ctx) {
  if (!replyToId) return '';
  const target = (messages || []).find(m => m.id === replyToId);
  if (!target) {
    return `<div class="reply-quote missing">↩ 引用了早期消息</div>`;
  }
  const clean = String(target.body || '').replace(/\s+/g, ' ').trim();
  const excerpt = clean.length > 56 ? clean.slice(0, 56) + '…' : clean;
  const tone = appClass(target.actor, ctx.state?.agents);
  return `<button type="button" class="reply-quote ${tone}" data-action="scroll-message" data-message="${ctx.esc(target.id)}" title="定位到被回应的消息"><span class="rq-arrow" aria-hidden="true">↩</span><strong>${ctx.esc(ctx.name(target.actor))}</strong><span class="rq-text">${ctx.esc(excerpt)}</span></button>`;
}

export function renderAgendaCard(thread, project, ctx) {
  const { esc, btn, chip } = ctx;
  const agenda = thread.agenda;
  if (!agenda) {
    if (thread.locked) return '';
    return `<div class="agenda-empty">${btn('thread-agenda', '置顶议程（明确问题、回答人与结束条件）', 'tasks', 'ghost')}</div>`;
  }
  const askChips = (agenda.ask || []).length
    ? `<div class="agenda-row"><span class="agenda-label">需回答</span><div class="agenda-chips">${agenda.ask.map(id => chip(id)).join('')}</div></div>`
    : '';
  const doneRow = agenda.done_when
    ? `<div class="agenda-row"><span class="agenda-label">结束条件</span><span class="agenda-val">${esc(agenda.done_when)}</span></div>`
    : '';
  return `<section class="agenda-card" aria-label="置顶议程">
    <div class="agenda-head">
      <span class="agenda-tag">置顶议程</span>
      ${thread.locked ? '' : btn('thread-agenda', '编辑', 'edit', 'ghost')}
    </div>
    <div class="agenda-goal">${esc(agenda.goal)}</div>
    ${askChips}
    ${doneRow}
  </section>`;
}

export function renderOrderBar(thread, project, ctx) {
  const { esc, name, btn } = ctx;
  const order = thread.order;
  const isRoundtable = order?.mode === 'roundtable';
  const modLabel = resolveModeratorName(project, order, ctx);

  let statusHtml = '';
  if (isRoundtable) {
    const rnd = order.round || 0;
    const maxRounds = order.max_rounds || 3;
    if (order.awaiting_moderator) {
      statusHtml = `<div class="rt-status awaiting">本轮（第 ${rnd}/${maxRounds} 轮）已发言完毕 · 等待主持人收敛小结或你的决定</div>`;
    } else if (order.current_speaker) {
      const queueNames = (order.queue || []).map(id => esc(name(id)));
      statusHtml = `<div class="rt-status active">第 ${rnd}/${maxRounds} 轮 · 当前轮到 <strong>${esc(name(order.current_speaker))}</strong>${queueNames.length ? ` → 随后 ${queueNames.join(' → ')}` : ''}</div>`;
    } else {
      statusHtml = `<div class="rt-status idle">圆桌就绪 · 未 @ 成员的消息默认发给主持人（${esc(modLabel)}）</div>`;
    }
  }

  return `<div class="order-bar${isRoundtable ? ' is-roundtable' : ''}" aria-label="讨论秩序">
    <div class="order-head">
      <span class="order-mode-pill">${isRoundtable ? `圆桌轮流 · 最多 ${order.max_rounds || 3} 轮` : '并行广播模式'}</span>
      <span class="order-mod">主持人：${esc(modLabel)}</span>
      <div class="order-actions">
        ${thread.locked ? '' : btn('thread-order', '秩序', 'layers', 'ghost')}
        ${thread.locked || thread.convergeDraft?.status === 'ready' ? '' : btn('thread-converge-ask', '请成员小结', 'play', 'ghost')}
        ${thread.locked ? '' : btn('thread-converge', thread.convergeDraft?.status === 'ready' ? '审改草稿' : '收敛小结', 'check', thread.convergeDraft?.status === 'ready' ? 'primary' : 'ghost')}
      </div>
    </div>
    ${statusHtml}
  </div>`;
}

export function renderConvergeDraftBanner(thread, project, ctx) {
  const { esc, name, btn } = ctx;
  const draft = thread.convergeDraft;
  if (!draft || thread.locked) return '';
  const who = name(draft.actor);
  if (draft.status === 'ready') {
    return `<div class="draft-banner ready" role="status">
      <div class="draft-banner-text"><strong>${esc(who)} 已起草收敛小结${draft.demo_simulated ? '（演示模拟）' : ''}</strong><span>可修改小结与方案后发布或直接运行</span></div>
      ${btn('thread-converge', '审改并运行', 'edit', 'primary')}
    </div>`;
  }
  if (draft.status === 'failed') {
    return `<div class="draft-banner failed" role="status">
      <div class="draft-banner-text"><strong>${esc(who)} 起草失败</strong><span>${esc(draft.error || '请重试或手写')}</span></div>
      ${btn('thread-converge', '重试 / 手写', 'edit', 'ghost')}
    </div>`;
  }
  return `<div class="draft-banner pending" role="status">
    <div class="draft-banner-text"><strong>正在等待 ${esc(who)} 起草收敛小结…</strong><span>请求已进入其信箱，提交后在这里审改</span></div>
    ${btn('thread-converge', '改手写', 'edit', 'ghost')}
  </div>`;
}

export function renderComposerExtras(thread, ui, ctx) {
  const { esc, name } = ctx;
  const replyId = ui.replyTo?.[thread.id];
  const replyTarget = replyId ? (thread.messages || []).find(m => m.id === replyId) : null;
  const curStance = ui.stance?.[thread.id] || '';

  const replyBar = replyTarget
    ? `<div class="composer-reply-bar"><span>回复 <strong>${esc(name(replyTarget.actor))}</strong>：${esc(String(replyTarget.body || '').replace(/\s+/g, ' ').slice(0, 40))}</span><button type="button" class="icon-mini-x" data-action="cancel-reply" aria-label="取消引用">×</button></div>`
    : '';

  const stanceBar = `<div class="composer-stance-bar" role="group" aria-label="选择立场标签">
    <span class="stance-bar-label">立场</span>
    ${Object.entries(STANCE_META).map(([key, meta]) => `<button type="button" class="stance-pick stance-${key}${curStance === key ? ' active' : ''}" data-action="set-stance" data-stance="${key}" aria-pressed="${curStance === key}">${meta.symbol} ${meta.label}</button>`).join('')}
  </div>`;

  return `${replyBar}${stanceBar}`;
}
