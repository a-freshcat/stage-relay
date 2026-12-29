// Audio-first 3-tier alert & notification center for Stage Relay.
// Pure ES module (zero external dependencies):
// - 3 unmistakable priority tiers:
//     1) normal   : single crisp high ping (mentions, converge drafts, roundtable, private drafts)
//     2) complete : bright rising 4-note fanfare (task review/done, summary submitted, private answered)
//     3) alert    : low descending filtered double-pulse (stalled, blocked/cancelled, approvals, privacy block)
// - Optional / fallback Windows system sounds via POST /api/notify/sound
// - 30s per-source cooldown + unread inbox + native popover UI

export const PREFS_KEY = 'relay.notifyPrefs';
export const COOLDOWN_MS = 30_000;
export const MAX_INBOX = 8;

export const ALERT_TIERS = [
  {
    key: 'normal',
    label: '正常通知',
    desc: '@我 · 小结草稿 · 圆桌收敛 · 私密待确认',
    defaultOn: true,
    tone: 'normal',
  },
  {
    key: 'complete',
    label: '任务完成',
    desc: '板块待核验/完成 · 成果汇总 · 私密已回复',
    defaultOn: true,
    tone: 'complete',
  },
  {
    key: 'alert',
    label: '中止 / 停滞',
    desc: '停滞超时 · 受阻/中止 · 权限卡住 · 隐私拦截',
    defaultOn: true,
    tone: 'alert',
  },
];

// Keep ALERT_CATEGORIES alias exported for callers/tests inspecting toggleable keys.
export const ALERT_CATEGORIES = [
  ...ALERT_TIERS,
  {
    key: 'chat',
    label: '普通群聊消息',
    desc: '未 @我 的普通发言（归入正常通知音效）',
    defaultOn: false,
    tone: 'normal',
  },
];

export const TONE_LABELS = {
  normal: '正常通知',
  complete: '任务完成',
  alert: '中止 / 停滞',
};

const TONE_PRIORITY = { alert: 3, complete: 2, normal: 1 };

export function defaultAlertPrefs() {
  const categories = {};
  for (const c of ALERT_CATEGORIES) categories[c.key] = c.defaultOn;
  return {
    enabled: true,
    engine: 'synth', // 'synth' | 'system'
    volume: 0.65,
    onlyWhenUnfocused: false,
    categories,
  };
}

export function normalizeAlertPrefs(raw) {
  const base = defaultAlertPrefs();
  if (!raw || typeof raw !== 'object') return base;
  const enabled = typeof raw.enabled === 'boolean' ? raw.enabled : base.enabled;
  const engine = raw.engine === 'system' ? 'system' : 'synth';
  const volNum = Number(raw.volume);
  const volume = Number.isFinite(volNum) ? Math.min(1, Math.max(0.1, volNum)) : base.volume;
  const onlyWhenUnfocused = typeof raw.onlyWhenUnfocused === 'boolean'
    ? raw.onlyWhenUnfocused
    : base.onlyWhenUnfocused;
  const categories = { ...base.categories };
  if (raw.categories && typeof raw.categories === 'object') {
    for (const c of ALERT_CATEGORIES) {
      if (typeof raw.categories[c.key] === 'boolean') {
        categories[c.key] = raw.categories[c.key];
      }
    }
  }
  return { enabled, engine, volume, onlyWhenUnfocused, categories };
}

export function loadAlertPrefs(storage = globalThis.localStorage) {
  try {
    const raw = storage?.getItem?.(PREFS_KEY);
    if (!raw) return defaultAlertPrefs();
    return normalizeAlertPrefs(JSON.parse(raw));
  } catch {
    return defaultAlertPrefs();
  }
}

export function saveAlertPrefs(prefs, storage = globalThis.localStorage) {
  try {
    storage?.setItem?.(PREFS_KEY, JSON.stringify(normalizeAlertPrefs(prefs)));
  } catch {
    // Ignore quota or unavailable storage in sandboxed contexts.
  }
}

function excerpt(text, limit = 38) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit)}…` : clean;
}

function isNewDraftReady(prevDraft, nextDraft) {
  if (!nextDraft || nextDraft.status !== 'ready') return false;
  if (!prevDraft || prevDraft.status !== 'ready') return true;
  if (nextDraft.request_id && nextDraft.request_id !== prevDraft.request_id) return true;
  if (nextDraft.submitted && nextDraft.submitted !== prevDraft.submitted) return true;
  return false;
}

// Detect newly surfaced stall events across all active projects.
// Uses `${project}:${task}:${stall.lastMs}` inside alertedStalls so each quiet
// period only rings once until real new activity advances `lastMs`.
export function detectStallAlerts(state, { detectStall, toDate, alertedStalls, nowMs = Date.now(), prefs } = {}) {
  if (!state || typeof detectStall !== 'function') return [];
  const cfg = normalizeAlertPrefs(prefs);
  if (!cfg.categories.alert) return [];
  const seen = alertedStalls || new Set();
  const out = [];
  for (const p of (state.projects || [])) {
    if (p.closed || p.paused) continue;
    for (const t of (p.tasks || [])) {
      if (t.archived || t.status !== 'running') continue;
      const stall = detectStall(p, t, state, toDate, nowMs);
      if (!stall) continue;
      const stampKey = `stall:${p.id}:${t.id}:${stall.lastMs}`;
      if (seen.has(stampKey)) continue;
      seen.add(stampKey);
      out.push({
        key: `stall:${p.id}:${t.id}`,
        category: 'alert',
        tone: 'alert',
        title: '任务停滞超时',
        detail: `${p.title} · ${t.title}（已静默 ${stall.quietMins} 分钟）`,
        target: { kind: 'project', projectId: p.id, taskId: t.id },
        at: nowMs,
      });
    }
  }
  return out;
}

// Pure diff between previous and next state snapshots.
// Returns [] on initial load (when prevState is falsy) so opening the app never rings.
export function detectAlertEvents(prevState, nextState, opts = {}) {
  if (!prevState || !nextState) return [];
  const prefs = normalizeAlertPrefs(opts.prefs);
  const nowMs = typeof opts.nowMs === 'number' ? opts.nowMs : Date.now();
  const events = [];

  const prevProjects = new Map((prevState.projects || []).map(p => [p.id, p]));
  for (const p of (nextState.projects || [])) {
    const prevP = prevProjects.get(p.id);
    if (!prevP) continue;

    // 1) Task completion & halt/blocked transitions
    if (!p.closed) {
      const prevTasks = new Map((prevP.tasks || []).map(t => [t.id, t]));
      for (const t of (p.tasks || [])) {
        if (t.archived) continue;
        const prevT = prevTasks.get(t.id);

        if (t.status === 'review' && prevT?.status !== 'review') {
          events.push({
            key: `complete:${p.id}:${t.id}:review`,
            category: 'complete',
            tone: 'complete',
            title: '板块已完成 · 待核验',
            detail: `${p.title} · ${t.title}`,
            target: { kind: 'project', projectId: p.id, taskId: t.id },
            at: nowMs,
          });
        } else if (t.status === 'done' && prevT && prevT.status !== 'done') {
          events.push({
            key: `complete:${p.id}:${t.id}:done`,
            category: 'complete',
            tone: 'complete',
            title: '板块已验收完成',
            detail: `${p.title} · ${t.title}`,
            target: { kind: 'project', projectId: p.id, taskId: t.id },
            at: nowMs,
          });
        }

        if (t.status === 'blocked' && prevT && prevT.status !== 'blocked') {
          events.push({
            key: `halt:${p.id}:${t.id}:blocked`,
            category: 'alert',
            tone: 'alert',
            title: '任务受阻中止',
            detail: `${p.title} · ${t.title}`,
            target: { kind: 'project', projectId: p.id, taskId: t.id },
            at: nowMs,
          });
        } else if (t.status === 'cancelled' && prevT && ['running', 'queued', 'review'].includes(prevT.status)) {
          events.push({
            key: `halt:${p.id}:${t.id}:cancelled`,
            category: 'alert',
            tone: 'alert',
            title: '任务已中止',
            detail: `${p.title} · ${t.title}`,
            target: { kind: 'project', projectId: p.id, taskId: t.id },
            at: nowMs,
          });
        }

        if (t.progress?.phase === 'blocked' && prevT?.progress?.phase !== 'blocked') {
          const note = excerpt(t.progress.note || t.progress.step || '', 32);
          events.push({
            key: `blocked:${p.id}:${t.id}`,
            category: 'alert',
            tone: 'alert',
            title: '成员上报受阻',
            detail: `${p.title} · ${t.title}${note ? `：${note}` : ''}`,
            target: { kind: 'project', projectId: p.id, taskId: t.id },
            at: nowMs,
          });
        }
      }

      // Project summary submitted -> complete
      if (p.summary && !prevP.summary) {
        events.push({
          key: `complete:${p.id}:summary`,
          category: 'complete',
          tone: 'complete',
          title: '成果汇总已提交',
          detail: `${p.title} · 可查看最终交付`,
          target: { kind: 'project', projectId: p.id },
          at: nowMs,
        });
      }

      // 2) Normal collaboration notifications: converge drafts & roundtable awaiting
      if (isNewDraftReady(prevP.chat_converge_draft, p.chat_converge_draft)) {
        events.push({
          key: `conv-draft:${p.id}:project`,
          category: 'normal',
          tone: 'normal',
          title: '成员小结已起草',
          detail: `${p.title} · 项目群聊可审改运行`,
          target: { kind: 'chat', projectId: p.id, mode: 'project' },
          at: nowMs,
        });
      }
      if (p.chat_order?.mode === 'roundtable' && p.chat_order?.awaiting_moderator && !prevP.chat_order?.awaiting_moderator) {
        events.push({
          key: `rt-await:${p.id}:project`,
          category: 'normal',
          tone: 'normal',
          title: '圆桌本轮发言完毕',
          detail: `${p.title} · 项目群聊等待收敛`,
          target: { kind: 'chat', projectId: p.id, mode: 'project' },
          at: nowMs,
        });
      }

      // 3) Issues: converge drafts, roundtable awaiting, mentions, ordinary messages
      const prevIssues = new Map((prevP.issues || []).map(i => [i.id, i]));
      for (const i of (p.issues || [])) {
        if (i.archived || i.status !== 'open') continue;
        const prevI = prevIssues.get(i.id);
        if (isNewDraftReady(prevI?.converge_draft, i.converge_draft)) {
          events.push({
            key: `conv-draft:${p.id}:${i.id}`,
            category: 'normal',
            tone: 'normal',
            title: '成员小结已起草',
            detail: `${p.title} · ${i.title}`,
            target: { kind: 'chat', projectId: p.id, mode: 'issue', issueId: i.id },
            at: nowMs,
          });
        }
        if (i.order?.mode === 'roundtable' && i.order?.awaiting_moderator && !prevI?.order?.awaiting_moderator) {
          events.push({
            key: `rt-await:${p.id}:${i.id}`,
            category: 'normal',
            tone: 'normal',
            title: '圆桌本轮发言完毕',
            detail: `${p.title} · ${i.title}`,
            target: { kind: 'chat', projectId: p.id, mode: 'issue', issueId: i.id },
            at: nowMs,
          });
        }
        const curMention = p.mention_counts?.[i.id] || 0;
        const prevMention = prevP.mention_counts?.[i.id] || 0;
        if (curMention > prevMention) {
          events.push({
            key: `mention:${p.id}:${i.id}`,
            category: 'normal',
            tone: 'normal',
            title: '议题群聊提到你',
            detail: `${p.title} · ${i.title}（@${curMention} 未读）`,
            target: { kind: 'chat', projectId: p.id, mode: 'issue', issueId: i.id },
            at: nowMs,
          });
        } else if (prefs.categories.chat && prevI) {
          const prevIds = new Set((prevI.messages || []).map(m => m.id));
          const fresh = (i.messages || []).find(m => !m.archived && m.actor !== 'user' && !prevIds.has(m.id));
          if (fresh) {
            events.push({
              key: `chat:${p.id}:${i.id}`,
              category: 'chat',
              tone: 'normal',
              title: '议题有新发言',
              detail: `${p.title} · ${i.title}：${excerpt(fresh.body, 28)}`,
              target: { kind: 'chat', projectId: p.id, mode: 'issue', issueId: i.id },
              at: nowMs,
            });
          }
        }
      }

      // 4) Project chat mentions & ordinary messages
      const curProjMention = p.mention_counts?.project || 0;
      const prevProjMention = prevP.mention_counts?.project || 0;
      if (curProjMention > prevProjMention) {
        events.push({
          key: `mention:${p.id}:project`,
          category: 'normal',
          tone: 'normal',
          title: '项目群聊提到你',
          detail: `${p.title} · @${curProjMention} 未读`,
          target: { kind: 'chat', projectId: p.id, mode: 'project' },
          at: nowMs,
        });
      } else if (prefs.categories.chat) {
        const prevIds = new Set((prevP.chat || []).map(m => m.id));
        const fresh = (p.chat || []).find(m => !m.archived && m.actor !== 'user' && !prevIds.has(m.id));
        if (fresh) {
          events.push({
            key: `chat:${p.id}:project`,
            category: 'chat',
            tone: 'normal',
            title: '项目群聊有新发言',
            detail: `${p.title}：${excerpt(fresh.body, 30)}`,
            target: { kind: 'chat', projectId: p.id, mode: 'project' },
            at: nowMs,
          });
        }
      }
    }
  }

  // 5) Codex native approvals -> execution paused waiting for user (alert)
  const prevCodex = new Map((prevState.codexNative || []).map(h => [h.agent, h]));
  for (const host of (nextState.codexNative || [])) {
    const prevHost = prevCodex.get(host.agent);
    const prevKeys = new Set((prevHost?.approvals || []).map(a => a.key || a.id));
    for (const ap of (host.approvals || [])) {
      const k = ap.key || ap.id;
      if (!k || prevKeys.has(k)) continue;
      events.push({
        key: `approval:${host.agent}:${k}`,
        category: 'alert',
        tone: 'alert',
        title: '执行暂停 · 待权限确认',
        detail: `${host.agent} 等待你确认操作请求`,
        target: { kind: 'overview' },
        at: nowMs,
      });
    }
  }

  // 6) Private orders (DSH supervisor)
  const prevDesks = new Map((prevState.private_desks || []).map(d => [d.binding, d]));
  for (const desk of (nextState.private_desks || [])) {
    const prevDesk = prevDesks.get(desk.binding);
    const deskName = desk.name || 'DSH 主管';
    const prevPendingReqs = new Set((prevDesk?.pending || []).map(d => d.request));
    for (const draft of (desk.pending || [])) {
      if (!draft.request || prevPendingReqs.has(draft.request)) continue;
      const blocked = Boolean(draft.privacyBlocked || (draft.privacyCheck && !draft.privacyCheck.ok));
      events.push({
        key: `priv-draft:${desk.binding}:${draft.request}`,
        category: blocked ? 'alert' : 'normal',
        tone: blocked ? 'alert' : 'normal',
        title: blocked ? '私密工单被拦截中止' : '私密清单待你确认',
        detail: `${deskName} · ${excerpt(draft.task, 34)}`,
        target: { kind: 'private', binding: desk.binding, ticketId: draft.id || `draft:${draft.request}` },
        at: nowMs,
      });
    }

    const prevOrders = new Map((prevDesk?.orders || []).map(o => [o.id, o]));
    for (const order of (desk.orders || [])) {
      if (order.status !== 'answered' && order.status !== 'uncertain') continue;
      const prevO = prevOrders.get(order.id);
      const prevRounds = Array.isArray(prevO?.rounds) ? prevO.rounds.length : 0;
      const nextRounds = Array.isArray(order.rounds) ? order.rounds.length : 0;
      const statusChanged = prevO?.status !== order.status;
      const versionChanged = (order.version || 1) > (prevO?.version || 1);
      const roundsGrew = nextRounds > prevRounds;
      if (!statusChanged && !versionChanged && !roundsGrew) continue;
      const isUncertain = order.status === 'uncertain';
      events.push({
        key: `priv-order:${desk.binding}:${order.id}`,
        category: isUncertain ? 'alert' : 'complete',
        tone: isUncertain ? 'alert' : 'complete',
        title: isUncertain ? '私密工单异常待核实' : '私密工单已完成回复',
        detail: `${deskName} · ${excerpt(order.title || order.id, 34)}`,
        target: { kind: 'private', binding: desk.binding, ticketId: order.id },
        at: nowMs,
      });
    }
  }

  // 7) Optional stall check during transition
  if (typeof opts.detectStall === 'function') {
    events.push(...detectStallAlerts(nextState, {
      detectStall: opts.detectStall,
      toDate: opts.toDate,
      alertedStalls: opts.alertedStalls,
      nowMs,
      prefs,
    }));
  }

  return events.filter(ev => prefs.categories[ev.category] !== false);
}

// High-contrast 3-tier Web Audio synthesizer.
// Each tier uses a completely different pitch register, timbre, rhythm, and melodic contour:
// - normal   : single crisp glass ping (high register, 1 short pulse)
// - complete : bright rising 4-note major fanfare (mid->high ascending arpeggio)
// - alert    : low heavy descending double-pulse buzz (low register, low-pass filtered sawtooth)
function renderSynthTone(ctx, tone, volume) {
  const now = ctx.currentTime + 0.015;
  const master = Math.min(0.5, Math.max(0.05, volume * 0.42));

  if (tone === 'complete') {
    // Bright rising C5 -> E5 -> G5 -> C6 completion chime with soft harmonic shimmer.
    const notes = [
      { freq: 523.25, delay: 0.00, dur: 0.14, gain: 0.75 },
      { freq: 659.25, delay: 0.09, dur: 0.14, gain: 0.80 },
      { freq: 783.99, delay: 0.18, dur: 0.16, gain: 0.85 },
      { freq: 1046.5, delay: 0.27, dur: 0.38, gain: 0.95 },
    ];
    for (const n of notes) {
      const osc = ctx.createOscillator();
      const harm = ctx.createOscillator();
      const gain = ctx.createGain();
      const hGain = ctx.createGain();
      osc.type = 'triangle';
      harm.type = 'sine';
      osc.frequency.setValueAtTime(n.freq, now + n.delay);
      harm.frequency.setValueAtTime(n.freq * 2, now + n.delay);
      const peak = master * n.gain;
      gain.gain.setValueAtTime(0.0001, now + n.delay);
      gain.gain.linearRampToValueAtTime(peak, now + n.delay + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + n.delay + n.dur);
      hGain.gain.setValueAtTime(0.0001, now + n.delay);
      hGain.gain.linearRampToValueAtTime(peak * 0.22, now + n.delay + 0.012);
      hGain.gain.exponentialRampToValueAtTime(0.0001, now + n.delay + n.dur * 0.7);
      osc.connect(gain);
      harm.connect(hGain);
      gain.connect(ctx.destination);
      hGain.connect(ctx.destination);
      osc.start(now + n.delay);
      harm.start(now + n.delay);
      osc.stop(now + n.delay + n.dur + 0.03);
      harm.stop(now + n.delay + n.dur + 0.03);
    }
    return;
  }

  if (tone === 'alert') {
    // Low descending double-pulse warning (filtered sawtooth for unmistakable alert texture).
    const pulses = [
      { freq: 311.13, endFreq: 277.18, delay: 0.00, dur: 0.16 },
      { freq: 233.08, endFreq: 196.00, delay: 0.20, dur: 0.24 },
      { freq: 233.08, endFreq: 185.00, delay: 0.48, dur: 0.28 },
    ];
    for (const p of pulses) {
      const osc = ctx.createOscillator();
      const filter = ctx.createBiquadFilter();
      const gain = ctx.createGain();
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(p.freq, now + p.delay);
      osc.frequency.linearRampToValueAtTime(p.endFreq, now + p.delay + p.dur);
      filter.type = 'lowpass';
      filter.frequency.setValueAtTime(920, now + p.delay);
      filter.Q.setValueAtTime(1.5, now + p.delay);
      const peak = master * 0.72;
      gain.gain.setValueAtTime(0.0001, now + p.delay);
      gain.gain.linearRampToValueAtTime(peak, now + p.delay + 0.015);
      gain.gain.setValueAtTime(peak * 0.85, now + p.delay + p.dur * 0.65);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + p.delay + p.dur);
      osc.connect(filter);
      filter.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + p.delay);
      osc.stop(now + p.delay + p.dur + 0.03);
    }
    return;
  }

  // 'normal': single crisp, brief glass droplet ping (neutral, never startling).
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = 'sine';
  osc.frequency.setValueAtTime(880, now);
  osc.frequency.exponentialRampToValueAtTime(987.77, now + 0.045);
  const peak = master * 0.78;
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.linearRampToValueAtTime(peak, now + 0.008);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.14);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(now);
  osc.stop(now + 0.17);
}

function getAudioCtor() {
  return globalThis.AudioContext || globalThis.webkitAudioContext || null;
}

export function createAlertController({
  storage = globalThis.localStorage,
  fetchFn = globalThis.fetch,
  documentRef = globalThis.document,
  cooldownMs = COOLDOWN_MS,
  maxInbox = MAX_INBOX,
} = {}) {
  let prefs = loadAlertPrefs(storage);
  const cooldowns = new Map();
  const alertedStalls = new Set();
  let inbox = [];
  let audioCtx = null;
  let seq = 1;

  function ensureAudioCtx() {
    if (audioCtx) return audioCtx;
    const Ctor = getAudioCtor();
    if (!Ctor) return null;
    try {
      audioCtx = new Ctor();
      return audioCtx;
    } catch {
      return null;
    }
  }

  function unlockAudio() {
    const ctx = ensureAudioCtx();
    if (ctx && ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      ctx.resume().catch(() => {});
    }
  }

  async function playSystemSound(tone) {
    if (typeof fetchFn !== 'function') return { played: false, engine: 'none' };
    try {
      const res = await fetchFn('/api/notify/sound', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Relay-Client': 'panel' },
        body: JSON.stringify({ tone }),
      });
      if (!res?.ok) return { played: false, engine: 'system' };
      const body = await res.json().catch(() => ({}));
      return { played: Boolean(body?.played), engine: body?.engine || 'system' };
    } catch {
      return { played: false, engine: 'system' };
    }
  }

  function playSynth(tone, volume) {
    const ctx = ensureAudioCtx();
    if (!ctx) return false;
    if (ctx.state === 'suspended') {
      try { ctx.resume?.(); } catch {}
    }
    if (ctx.state !== 'running') return false;
    renderSynthTone(ctx, tone, volume);
    return true;
  }

  async function playTone(tone = 'normal', { force = false } = {}) {
    const normalized = TONE_PRIORITY[tone] ? tone : 'normal';
    if (!force && !prefs.enabled) return { played: false, reason: 'muted' };
    if (!force && prefs.onlyWhenUnfocused && documentRef) {
      const visible = documentRef.visibilityState !== 'hidden';
      const focused = typeof documentRef.hasFocus === 'function' ? documentRef.hasFocus() : true;
      if (visible && focused) return { played: false, reason: 'focused' };
    }
    if (prefs.engine === 'system') {
      return playSystemSound(normalized);
    }
    if (playSynth(normalized, prefs.volume)) {
      return { played: true, engine: 'synth' };
    }
    // Web Audio unavailable or locked before first user gesture -> fall back to local Windows sound.
    return playSystemSound(normalized);
  }

  function acceptEvents(candidates, nowMs = Date.now()) {
    const accepted = [];
    for (const ev of candidates) {
      const last = cooldowns.get(ev.key);
      if (typeof last === 'number' && (nowMs - last) < cooldownMs) continue;
      cooldowns.set(ev.key, nowMs);
      const item = { ...ev, id: `al_${seq++}`, unread: true };
      accepted.push(item);
      inbox = [item, ...inbox.filter(x => x.key !== ev.key)].slice(0, maxInbox);
    }
    if (accepted.length) {
      let topTone = accepted[0].tone || 'normal';
      for (const ev of accepted) {
        if ((TONE_PRIORITY[ev.tone] || 0) > (TONE_PRIORITY[topTone] || 0)) {
          topTone = ev.tone;
        }
      }
      playTone(topTone);
    }
    return accepted;
  }

  return {
    get prefs() { return prefs; },
    get inbox() { return inbox; },
    get alertedStalls() { return alertedStalls; },
    unreadCount() {
      return inbox.reduce((n, item) => n + (item.unread ? 1 : 0), 0);
    },
    updatePrefs(patch) {
      const next = {
        ...prefs,
        ...patch,
        categories: patch?.categories ? { ...prefs.categories, ...patch.categories } : prefs.categories,
      };
      prefs = normalizeAlertPrefs(next);
      saveAlertPrefs(prefs, storage);
      return prefs;
    },
    unlockAudio,
    playTone,
    seedBaseline(initialState, opts = {}) {
      if (!initialState || typeof opts.detectStall !== 'function') return;
      const nowMs = typeof opts.nowMs === 'number' ? opts.nowMs : Date.now();
      detectStallAlerts(initialState, {
        ...opts,
        prefs: { ...prefs, categories: { ...prefs.categories, alert: true } },
        nowMs,
        alertedStalls,
      });
    },
    ingestTransition(prevState, nextState, opts = {}) {
      const nowMs = typeof opts.nowMs === 'number' ? opts.nowMs : Date.now();
      const found = detectAlertEvents(prevState, nextState, {
        ...opts,
        prefs,
        nowMs,
        alertedStalls,
      });
      return acceptEvents(found, nowMs);
    },
    checkStalls(state, opts = {}) {
      const nowMs = typeof opts.nowMs === 'number' ? opts.nowMs : Date.now();
      const found = detectStallAlerts(state, {
        ...opts,
        prefs,
        nowMs,
        alertedStalls,
      });
      return acceptEvents(found, nowMs);
    },
    markRead(id) {
      inbox = inbox.map(item => (item.id === id ? { ...item, unread: false } : item));
    },
    markAllRead() {
      inbox = inbox.map(item => ({ ...item, unread: false }));
    },
    findItem(id) {
      return inbox.find(item => item.id === id) || null;
    },
    resetForTest() {
      cooldowns.clear();
      alertedStalls.clear();
      inbox = [];
    },
  };
}

export function renderAlertBell(controller, { icon, esc }) {
  const enabled = controller.prefs.enabled;
  const unread = controller.unreadCount();
  const title = !enabled
    ? '音效提醒已静音（点击打开提醒设置）'
    : unread
      ? `${unread} 条未读提醒（点击查看与设置音效）`
      : '音效提醒已开启（点击试听或调整设置）';
  return `<button type="button" class="alert-bell-btn${enabled ? '' : ' is-muted'}${unread ? ' has-unread' : ''}" popovertarget="alert-panel" title="${esc(title)}" aria-label="${esc(title)}">${icon(enabled ? 'bell' : 'bellOff')}${unread ? `<span class="alert-bell-count">${unread > 9 ? '9+' : unread}</span>` : ''}</button>`;
}

export function renderAlertPopover(controller, { esc, icon, date }) {
  const p = controller.prefs;
  const unread = controller.unreadCount();
  const volPct = Math.round(p.volume * 100);
  const items = controller.inbox;

  const tierRows = ALERT_TIERS.map(t => `
    <div class="alert-tier-row tone-${t.tone}">
      <label class="alert-tier-toggle">
        <input type="checkbox" switch data-alert-cat="${t.key}"${p.categories[t.key] ? ' checked' : ''}>
        <span class="alert-tier-copy">
          <strong>${esc(t.label)}</strong>
          <span>${esc(t.desc)}</span>
        </span>
      </label>
      <button type="button" class="alert-tone-chip tone-${t.tone}" data-action="alert-test" data-tone="${t.tone}" data-keep-popover="1" title="试听「${esc(t.label)}」提示音">${icon('play')}试听</button>
    </div>`).join('');

  const inboxHtml = items.length
    ? `<div class="alert-inbox-list">${items.map(item => `
        <button type="button" class="alert-inbox-item tone-${esc(item.tone || 'normal')}${item.unread ? ' is-unread' : ''}" data-action="alert-jump" data-alert-id="${esc(item.id)}">
          <span class="alert-dot" aria-hidden="true"></span>
          <span class="alert-inbox-body">
            <span class="alert-inbox-top"><strong>${esc(item.title)}</strong><time>${esc(date(item.at / 1000))}</time></span>
            <span class="alert-inbox-detail">${esc(item.detail)}</span>
          </span>
        </button>`).join('')}</div>`
    : `<div class="alert-inbox-empty">暂无新提醒。按「正常通知 / 任务完成 / 中止停滞」三档自动响铃。</div>`;

  return `<div class="alert-pop-head">
      <div class="alert-pop-title">${icon(p.enabled ? 'bell' : 'bellOff')}<strong>音效提醒</strong></div>
      <label class="alert-master-toggle"><span>${p.enabled ? '已开启' : '已静音'}</span><input type="checkbox" switch data-alert-pref="enabled"${p.enabled ? ' checked' : ''}></label>
    </div>
    <div class="alert-pop-section">
      <div class="alert-row-between">
        <span class="alert-sec-label">音效风格</span>
        <div class="alert-seg" role="group" aria-label="选择音效风格">
          <button type="button" class="alert-seg-btn${p.engine === 'synth' ? ' active' : ''}" data-action="alert-engine" data-engine="synth" data-keep-popover="1" aria-pressed="${p.engine === 'synth'}">高区分合成音</button>
          <button type="button" class="alert-seg-btn${p.engine === 'system' ? ' active' : ''}" data-action="alert-engine" data-engine="system" data-keep-popover="1" aria-pressed="${p.engine === 'system'}">Windows 系统音</button>
        </div>
      </div>
      <div class="alert-vol-row${p.engine === 'system' ? ' is-disabled' : ''}">
        <label class="alert-sec-label" for="alert-vol-range">音量 ${volPct}%</label>
        <input id="alert-vol-range" class="alert-vol-range" type="range" min="10" max="100" step="5" value="${volPct}" data-alert-volume="1"${p.engine === 'system' ? ' disabled' : ''}>
      </div>
      ${p.engine === 'system' ? '<div class="alert-hint">Windows 系统音跟随系统提示音量；3 档分别映射默认提示 / 完成和弦 / 中止告警。</div>' : ''}
      <label class="alert-cat-row alert-focus-row"><input type="checkbox" switch data-alert-pref="onlyWhenUnfocused"${p.onlyWhenUnfocused ? ' checked' : ''}><span>仅在窗口未聚焦时响铃（后台 / 副屏）</span></label>
    </div>
    <div class="alert-pop-section">
      <div class="alert-sec-label">三档提醒与试听（30 秒同类防刷屏）</div>
      <div class="alert-tier-list">${tierRows}</div>
      <label class="alert-cat-row alert-extra-chat"><input type="checkbox" switch data-alert-cat="chat"${p.categories.chat ? ' checked' : ''}><span>普通群聊新发言也归入正常通知</span></label>
    </div>
    <div class="alert-pop-section alert-inbox-section">
      <div class="alert-row-between">
        <span class="alert-sec-label">最近提醒${unread ? `（${unread} 条未读）` : ''}</span>
        ${unread ? '<button type="button" class="alert-link-btn" data-action="alert-clear-unread" data-keep-popover="1">全部已读</button>' : ''}
      </div>
      ${inboxHtml}
    </div>`;
}
