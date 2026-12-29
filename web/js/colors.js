// Unified per-application color identity across member strip, board, chat, and timeline.
// Colors are paired with icons/labels everywhere (never relying on color alone).

export const APP_KEYS = new Set(['codex', 'dsh', 'antigravity']);

export function appKey(agentId, agents = []) {
  if (!agentId || agentId === 'user') return 'user';
  const found = agents.find(a => a.id === agentId);
  if (found && APP_KEYS.has(found.app)) return found.app;
  if (APP_KEYS.has(agentId)) return agentId;
  if (agentId === 'deepseek') return 'dsh';
  return 'neutral';
}

export function appClass(agentId, agents = []) {
  return `app-${appKey(agentId, agents)}`;
}
