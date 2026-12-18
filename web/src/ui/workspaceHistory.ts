// Count entries created by this document so its Back control stays in this tab's workspace.
const documentKey = crypto.randomUUID();
let initialized = false;
const listeners = new Set<() => void>();
let lastPosition = 0;

function position(): number {
  return history.state?.niyojanDocument === documentKey ? history.state.niyojanPosition : 0;
}

export function markWorkspaceEntry(): void {
  if (initialized) return;
  initialized = true;
  history.replaceState({ ...history.state, niyojanDocument: documentKey, niyojanPosition: 0 }, '');
}

export function pushWorkspaceEntry(url: URL): void {
  if (url.href === location.href) return;
  const next = position() + 1;
  history.pushState({ niyojanDocument: documentKey, niyojanPosition: next }, '', url);
  lastPosition = next;
  for (const listener of listeners) listener();
}

export function replaceWorkspaceEntry(url: URL): void {
  if (url.href === location.href) return;
  history.replaceState(history.state, '', url);
}

export function workspacePopDistance(): number {
  const current = position();
  const distance = current - lastPosition;
  lastPosition = current;
  return distance;
}

export function subscribeToWorkspaceHistory(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener('popstate', listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('popstate', listener);
  };
}

export function hasWorkspaceBack(): boolean {
  return position() > 0;
}

export function backWithinWorkspace(): boolean {
  if (!hasWorkspaceBack()) return false;
  history.back();
  return true;
}
