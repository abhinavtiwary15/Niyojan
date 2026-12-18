import { useEffect, useState } from 'react';
import { sha256Hex, type TabSession } from '../../api/auth';
import type { SyncStatus } from '../../api/queries';
import type { Load, Snapshot } from '../../api/types';
import type { ResourceKind } from '../../ui/format';

const STORAGE_KEY = 'niyojan.volunteer.handoff.v1';

export interface SavedHandoff {
  inviteDigest: string;
  roundId: string;
  loadId: string;
  site: string;
  resource: ResourceKind;
  packSize: number;
  units: number;
  toDeliver: number;
  toReturn: number;
  status: 'CLAIMED' | 'OUT' | 'RETURN_DUE';
  version: number;
  syncedAt: number;
  expiresAt: number;
}

function readCard(): SavedHandoff | null {
  try {
    const saved: SavedHandoff | null = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? 'null');
    if (!saved || !Number.isFinite(saved.expiresAt) || saved.expiresAt <= Date.now()) {
      if (saved) localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return saved;
  } catch {
    return null;
  }
}

function writeCard(card: SavedHandoff): boolean {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(card));
    return true;
  } catch {
    return false;
  }
}

function removeCard(inviteDigest: string) {
  if (readCard()?.inviteDigest !== inviteDigest) return;
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // The online flow remains usable when storage is unavailable.
  }
}

export function isHandoffLoad(load: Load, actor: Snapshot['actor']) {
  return actor !== 'coordinator' && load.owner === actor &&
    (load.status === 'CLAIMED' || load.status === 'OUT' || load.status === 'RETURN_DUE');
}

function makeCard(snapshot: Snapshot, load: Load, inviteDigest: string, syncedAt: number): SavedHandoff | null {
  const expiresAt = Date.parse(snapshot.expiresAt);
  if (
    !isHandoffLoad(load, snapshot.actor) ||
    load.status === 'OPEN' || load.status === 'CANCELLED' || load.status === 'CLOSED' ||
    !Number.isFinite(expiresAt) || expiresAt <= Date.now()
  ) return null;

  return {
    inviteDigest,
    roundId: snapshot.roundId,
    loadId: load.loadId,
    site: load.site,
    resource: snapshot.resourceType === 'hygiene_kits' ? 'hygiene_kits' : 'blankets',
    packSize: snapshot.packSize ?? 1,
    units: load.units,
    toDeliver: load.toDeliver,
    toReturn: load.toReturn,
    status: load.status,
    version: snapshot.version,
    syncedAt,
    expiresAt,
  };
}

export function useOfflineHandoff(
  session: TabSession | null,
  snapshot: Snapshot | undefined,
  syncStatus: SyncStatus,
) {
  const token = session?.role === 'coordinator' ? undefined : session?.token;
  const roundId = token ? session?.roundId : undefined;
  const [identity, setIdentity] = useState<{ token: string; digest: string | null }>();
  const [cached, setCached] = useState(readCard);
  const [shellReady, setShellReady] = useState(
    () => Boolean(navigator.serviceWorker?.controller),
  );
  const digest = identity?.token === token ? identity?.digest : undefined;
  const card = digest && cached?.inviteDigest === digest &&
    cached.roundId === roundId && cached.expiresAt > Date.now()
    ? cached
    : null;
  const { isStale, lastRefreshMs, terminalError } = syncStatus;

  useEffect(() => {
    if (!token) return;
    let active = true;
    void sha256Hex(token).then((digest) => {
      if (active) setIdentity({ token, digest });
    }).catch(() => {
      if (active) setIdentity({ token, digest: null });
    });
    return () => { active = false; };
  }, [token]);

  useEffect(() => {
    const workers = navigator.serviceWorker;
    const refresh = () => setShellReady(Boolean(workers?.controller));
    workers?.addEventListener('controllerchange', refresh);
    refresh();
    return () => workers?.removeEventListener('controllerchange', refresh);
  }, []);

  useEffect(() => {
    const refresh = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY || event.key === null) setCached(readCard());
    };
    window.addEventListener('storage', refresh);
    return () => window.removeEventListener('storage', refresh);
  }, []);

  useEffect(() => {
    if (!card) return;
    if (terminalError) {
      removeCard(card.inviteDigest);
      setCached(null);
      return;
    }
    if (isStale || !lastRefreshMs || snapshot?.roundId !== card.roundId ||
        snapshot.version <= card.version) return;
    // A different volunteer tab may have replaced the one saved card on this device.
    if (readCard()?.inviteDigest !== card.inviteDigest) return;
    const load = snapshot.loads.find((item) => item.loadId === card.loadId);
    const updated = load && makeCard(snapshot, load, card.inviteDigest, lastRefreshMs);
    if (updated) {
      if (writeCard(updated)) setCached(updated);
    } else {
      removeCard(card.inviteDigest);
      setCached(null);
    }
  }, [card, isStale, lastRefreshMs, snapshot, terminalError]);

  return {
    card,
    checking: Boolean(token && identity?.token !== token),
    canSave: Boolean(shellReady && digest && !isStale && lastRefreshMs),
    save(load: Load) {
      if (!shellReady || !digest || !snapshot || !lastRefreshMs || isStale) return false;
      const next = makeCard(snapshot, load, digest, lastRefreshMs);
      if (!next || !writeCard(next)) return false;
      setCached(next);
      return true;
    },
    forget() {
      if (!card) return;
      removeCard(card.inviteDigest);
      setCached(null);
    },
  };
}

export type OfflineHandoff = ReturnType<typeof useOfflineHandoff>;
