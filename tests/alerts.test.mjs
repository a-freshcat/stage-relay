import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COOLDOWN_MS,
  createAlertController,
  defaultAlertPrefs,
  detectAlertEvents,
  detectStallAlerts,
  loadAlertPrefs,
  saveAlertPrefs,
} from '../web/js/alerts.js';

function memoryStorage() {
  const m = new Map();
  return {
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
  };
}

function baseState() {
  return {
    projects: [
      {
        id: 'p1',
        title: '登录态重构',
        closed: false,
        paused: false,
        stall_minutes: 15,
        summary: null,
        mention_counts: { project: 0, i1: 0 },
        chat: [{ id: 'cm1', actor: 'codex', body: '已开始' }],
        chat_order: { mode: 'roundtable', awaiting_moderator: false },
        chat_converge_draft: null,
        tasks: [
          { id: 't1', title: '重写 token 刷新', owner: 'deepseek', status: 'running', archived: false },
          { id: 't2', title: '接口限流补丁', owner: 'deepseek', status: 'running', archived: false },
        ],
        issues: [
          {
            id: 'i1',
            title: '刷新竞态',
            status: 'open',
            archived: false,
            order: { mode: 'roundtable', awaiting_moderator: false },
            converge_draft: null,
            messages: [{ id: 'im1', actor: 'codex', body: '先复现' }],
          },
        ],
      },
    ],
    codexNative: [{ agent: 'codex', connected: true, approvals: [] }],
    private_desks: [
      {
        binding: 'desk1',
        name: '核心后端主管',
        pending: [],
        orders: [
          { id: 'ord1', title: '补齐边界单测', status: 'running', version: 1, rounds: [] },
        ],
      },
    ],
  };
}

const clone = x => JSON.parse(JSON.stringify(x));

test('initial load with no prevState produces zero alerts', () => {
  const s = baseState();
  s.projects[0].tasks[0].status = 'review';
  s.projects[0].mention_counts.project = 3;
  assert.deepEqual(detectAlertEvents(null, s), []);
});

test('maps every event cleanly into the 3 priority tiers: normal, complete, alert', () => {
  const prev = baseState();
  const next = clone(prev);
  // complete tier
  next.projects[0].tasks[0].status = 'review';
  next.projects[0].summary = { actor: 'codex', body: '汇总完成' };
  next.private_desks[0].orders[0].status = 'answered';
  next.private_desks[0].orders[0].rounds = [{ version: 1, status: 'answered' }];
  // alert tier (halt / blocked / approval / privacy block)
  next.projects[0].tasks[1].status = 'cancelled';
  next.projects[0].tasks[0].progress = { phase: 'blocked', note: '缺测试账号' };
  next.codexNative[0].approvals.push({ key: 'ap1', method: 'item/permissions/requestApproval' });
  next.private_desks[0].pending.push({ request: 'req_blk', task: '含隐私信息', privacyBlocked: true });
  // normal tier (converge draft, roundtable, mention, normal private draft)
  next.projects[0].chat_converge_draft = { request_id: 'r1', status: 'ready', actor: 'deepseek' };
  next.projects[0].issues[0].order.awaiting_moderator = true;
  next.projects[0].mention_counts.i1 = 1;
  next.private_desks[0].pending.push({ request: 'req_ok', task: '写出校验函数', privacyBlocked: false });

  const events = detectAlertEvents(prev, next, { nowMs: 1000 });
  const byKey = Object.fromEntries(events.map(e => [e.key, e]));

  assert.equal(byKey['complete:p1:t1:review']?.tone, 'complete');
  assert.equal(byKey['complete:p1:summary']?.tone, 'complete');
  assert.equal(byKey['priv-order:desk1:ord1']?.tone, 'complete');

  assert.equal(byKey['halt:p1:t2:cancelled']?.tone, 'alert');
  assert.equal(byKey['blocked:p1:t1']?.tone, 'alert');
  assert.equal(byKey['approval:codex:ap1']?.tone, 'alert');
  assert.equal(byKey['priv-draft:desk1:req_blk']?.tone, 'alert');

  assert.equal(byKey['conv-draft:p1:project']?.tone, 'normal');
  assert.equal(byKey['rt-await:p1:i1']?.tone, 'normal');
  assert.equal(byKey['mention:p1:i1']?.tone, 'normal');
  assert.equal(byKey['priv-draft:desk1:req_ok']?.tone, 'normal');
});

test('ordinary chat message is off by default and uses normal tone when enabled', () => {
  const prev = baseState();
  const next = clone(prev);
  next.projects[0].chat.push({ id: 'cm2', actor: 'deepseek', body: '已提交补丁' });

  assert.equal(detectAlertEvents(prev, next).length, 0);
  const prefs = defaultAlertPrefs();
  prefs.categories.chat = true;
  const fired = detectAlertEvents(prev, next, { prefs });
  assert.equal(fired.length, 1);
  assert.equal(fired[0].category, 'chat');
  assert.equal(fired[0].tone, 'normal');
});

test('stall detection emits alert tone once per quiet window and re-arms after new progress', () => {
  const s = baseState();
  const seen = new Set();
  let lastMs = 10_000;
  const fakeDetectStall = (_p, _t) => ({ quietMins: 16, threshold: 15, lastMs });

  const first = detectStallAlerts(s, { detectStall: fakeDetectStall, alertedStalls: seen, nowMs: 1_000_000 });
  assert.equal(first.length, 2); // t1 and t2 both running
  assert.equal(first[0].tone, 'alert');

  const second = detectStallAlerts(s, { detectStall: fakeDetectStall, alertedStalls: seen, nowMs: 1_060_000 });
  assert.equal(second.length, 0);

  lastMs = 2_000_000;
  const third = detectStallAlerts(s, { detectStall: fakeDetectStall, alertedStalls: seen, nowMs: 3_000_000 });
  assert.equal(third.length, 2);
});

test('controller enforces 30s cooldown, alert > complete > normal batch priority, mute & focus gating', async () => {
  const calls = [];
  const storage = memoryStorage();
  let focused = true;
  const doc = {
    visibilityState: 'visible',
    hasFocus: () => focused,
  };
  const fetchFn = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body) });
    return { ok: true, json: async () => ({ played: true, engine: 'winsound' }) };
  };

  const ctrl = createAlertController({ storage, fetchFn, documentRef: doc });
  const prev = baseState();
  const next = clone(prev);
  next.projects[0].mention_counts.project = 1; // normal
  next.projects[0].tasks[0].status = 'review'; // complete
  next.projects[0].tasks[1].status = 'blocked'; // alert

  const accepted1 = ctrl.ingestTransition(prev, next, { nowMs: 100_000 });
  assert.equal(accepted1.length, 3);
  assert.equal(ctrl.unreadCount(), 3);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].body.tone, 'alert');

  // Within 30s cooldown, repeated mention on same thread is suppressed.
  const next2 = clone(next);
  next2.projects[0].mention_counts.project = 2;
  const accepted2 = ctrl.ingestTransition(next, next2, { nowMs: 100_000 + COOLDOWN_MS - 1000 });
  assert.equal(accepted2.length, 0);
  assert.equal(calls.length, 1);

  // After 30s cooldown, fires normal tone.
  const accepted3 = ctrl.ingestTransition(next, next2, { nowMs: 100_000 + COOLDOWN_MS + 500 });
  assert.equal(accepted3.length, 1);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].body.tone, 'normal');

  // onlyWhenUnfocused blocks sound while focused, plays when unfocused.
  ctrl.updatePrefs({ onlyWhenUnfocused: true });
  const rFocused = await ctrl.playTone('complete');
  assert.equal(rFocused.played, false);
  assert.equal(rFocused.reason, 'focused');
  focused = false;
  const rUnfocused = await ctrl.playTone('complete');
  assert.equal(rUnfocused.played, true);

  // Muted suppresses auto play, force preview still plays.
  ctrl.updatePrefs({ enabled: false });
  assert.equal((await ctrl.playTone('alert')).reason, 'muted');
  assert.equal((await ctrl.playTone('alert', { force: true })).played, true);

  // Prefs persist cleanly and default any legacy/missing tier keys safely.
  saveAlertPrefs({ enabled: false, engine: 'system', volume: 9, onlyWhenUnfocused: true, categories: { alert: false, legacy_old: false } }, storage);
  const loaded = loadAlertPrefs(storage);
  assert.equal(loaded.enabled, false);
  assert.equal(loaded.engine, 'system');
  assert.equal(loaded.volume, 1);
  assert.equal(loaded.categories.alert, false);
  assert.equal(loaded.categories.complete, true);
  assert.equal(loaded.categories.normal, true);
});
