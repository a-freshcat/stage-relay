// Bidirectional cross-linking between chat messages and Kanban board tasks.
// Messages remain safely HTML-escaped; mentioned tasks appear as clickable chips
// beneath the message, and each board card displays a clickable related-message count.

export function findMentionedTasks(body, tasks = []) {
  if (!body || typeof body !== 'string' || !Array.isArray(tasks) || !tasks.length) return [];
  const lower = body.toLowerCase();
  const visible = tasks
    .filter(t => t && !t.archived)
    .slice()
    .sort((a, b) => String(b.title || '').length - String(a.title || '').length);

  const matched = [];
  const seen = new Set();
  for (const t of visible) {
    if (seen.has(t.id)) continue;
    const idHit = t.id && lower.includes(String(t.id).toLowerCase());
    const title = String(t.title || '').trim();
    const titleHit = title.length >= 2 && body.includes(title);
    if (idHit || titleHit) {
      seen.add(t.id);
      matched.push(t);
      if (matched.length >= 6) break;
    }
  }
  return matched;
}

export function countTaskMessages(project) {
  const map = new Map();
  if (!project) return map;
  const visibleTasks = (project.tasks || []).filter(t => !t.archived);
  if (!visibleTasks.length) return map;
  const visibleSet = new Set(visibleTasks.map(t => t.id));

  const record = (taskId, ref) => {
    if (!visibleSet.has(taskId)) return;
    const cur = map.get(taskId) || { count: 0, latest: null };
    cur.count += 1;
    if (!cur.latest || String(ref.created || '') >= String(cur.latest.created || '')) {
      cur.latest = ref;
    }
    map.set(taskId, cur);
  };

  for (const m of (project.chat || [])) {
    if (m.archived) continue;
    const hits = findMentionedTasks(m.body, visibleTasks);
    for (const t of hits) {
      record(t.id, { mode: 'project', id: 'project', messageId: m.id, created: m.created || '' });
    }
  }

  for (const issue of (project.issues || [])) {
    if (issue.archived) continue;
    const linkedIds = (issue.task_ids || []).filter(id => visibleSet.has(id));
    for (const m of (issue.messages || [])) {
      if (m.archived) continue;
      const hitIds = new Set(linkedIds);
      for (const t of findMentionedTasks(m.body, visibleTasks)) hitIds.add(t.id);
      for (const tid of hitIds) {
        record(tid, { mode: 'issue', id: issue.id, messageId: m.id, created: m.created || '' });
      }
    }
  }
  return map;
}

export function renderTaskRefChips(body, tasks, ctx) {
  const { esc, statuses, classifyTask } = ctx;
  const hits = findMentionedTasks(body, tasks);
  if (!hits.length) return '';
  return `<div class="msg-task-refs" aria-label="关联的工作板块">${hits.map(t => {
    const col = classifyTask(t);
    const label = (col === 'rework' && t.status !== 'blocked')
      ? (t.status === 'running' ? '返修执行中' : '待返修')
      : (statuses[t.status]?.[0] || t.status);
    return `<button type="button" class="task-ref-chip" data-action="task-detail" data-task="${esc(t.id)}" title="查看板块：${esc(t.title)}（${esc(label)}）"><span class="ref-dot seg-${col}" aria-hidden="true"></span><span class="ref-title">${esc(t.title)}</span><span class="ref-status">${esc(label)}</span></button>`;
  }).join('')}</div>`;
}
