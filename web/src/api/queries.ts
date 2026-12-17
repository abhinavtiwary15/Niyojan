import { useEffect, useRef, useState } from 'react';
import {
  useInfiniteQuery,
  useIsMutating,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import type { Actor, EventsResponse, Snapshot } from './types';
import { ApiError, apiClient } from './client';
import type { TabSession } from './auth';

export const POLL_INTERVAL_MS = 2_000;
export const STALE_THRESHOLD_MS = 6_000;

export const roundQueryKeys = {
  all: ['round'] as const,
  snapshot: (roundId: string, role: Actor | null) =>
    ['round', roundId, role ?? 'pending', 'snapshot'] as const,
  ledger: (roundId: string) =>
    ['round', roundId, 'coordinator', 'ledger'] as const,
};

export function useOnlineStatus(): boolean {
  const [online, setOnline] = useState<boolean>(() =>
    typeof navigator !== 'undefined' ? navigator.onLine : true,
  );

  useEffect(() => {
    const handleOnline = () => setOnline(true);
    const handleOffline = () => setOnline(false);
    window.addEventListener('online', handleOnline);
    window.addEventListener('offline', handleOffline);
    return () => {
      window.removeEventListener('online', handleOnline);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  return online;
}

export function useSnapshotQuery(
  session: TabSession | null,
  onActorResolved?: (actor: Actor, expiresAt: string) => void,
) {
  const isOnline = useOnlineStatus();
  const highestRef = useRef<{ roundId: string; version: number; snapshot: Snapshot | null }>({
    roundId: '',
    version: -1,
    snapshot: null,
  });

  const activeFetchRef = useRef<{ key: string; controller: AbortController } | null>(null);

  if (session && highestRef.current.roundId !== session.roundId) {
    highestRef.current = {
      roundId: session.roundId,
      version: -1,
      snapshot: null,
    };
  }

  const currentKey = session ? `${session.roundId}:${session.role ?? 'pending'}` : 'none';
  if (activeFetchRef.current && activeFetchRef.current.key !== currentKey) {
    activeFetchRef.current.controller.abort();
    activeFetchRef.current = null;
  }

  const query = useQuery<Snapshot, ApiError>({
    queryKey: session
      ? roundQueryKeys.snapshot(session.roundId, session.role)
      : ['round', 'none', 'snapshot'],
    enabled: Boolean(session),
    queryFn: async () => {
      if (!session) {
        throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'No active session' });
      }
      const controller = new AbortController();
      activeFetchRef.current = { key: currentKey, controller };
      let snap: Snapshot;
      try {
        snap = await apiClient.getSnapshot(session.roundId, session.token, controller.signal);
      } finally {
        if (activeFetchRef.current?.controller === controller) {
          activeFetchRef.current = null;
        }
      }
      if (snap.roundId !== session.roundId) {
        throw new ApiError({ status: 409, code: 'ROUND_MISMATCH', message: 'Discarded snapshot for previous round.' });
      }
      if (
        highestRef.current.roundId === snap.roundId &&
        snap.version < highestRef.current.version &&
        highestRef.current.snapshot
      ) {
        return highestRef.current.snapshot;
      }
      highestRef.current = {
        roundId: snap.roundId,
        version: snap.version,
        snapshot: snap,
      };
      return snap;
    },
    refetchInterval: (q) => {
      if (!isOnline) return false;
      const err = q.state.error;
      if (err instanceof ApiError && err.isTerminalAuthOrRound) {
        return false;
      }
      return POLL_INTERVAL_MS;
    },
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: 'always',
    refetchOnReconnect: 'always',
    retry: (failureCount, err) => {
      if (err instanceof ApiError && (err.isTerminalAuthOrRound || err.status === 400 || err.status === 409 || err.status === 422)) {
        return false;
      }
      return failureCount < 1;
    },
  });

  useEffect(() => {
    if (query.data && session && session.role !== query.data.actor && onActorResolved) {
      onActorResolved(query.data.actor, query.data.expiresAt);
    }
  }, [query.data, session, onActorResolved]);

  return query;
}

export function useLedgerQuery(session: TabSession | null, enabled: boolean) {
  const isOnline = useOnlineStatus();

  return useInfiniteQuery<EventsResponse, ApiError>({
    queryKey: session
      ? roundQueryKeys.ledger(session.roundId)
      : ['round', 'none', 'ledger'],
    enabled: Boolean(session) && enabled && session?.role === 'coordinator',
    initialPageParam: undefined as number | undefined,
    queryFn: async ({ pageParam, signal }) => {
      if (!session) {
        throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'No active session' });
      }
      return apiClient.getLedger(
        session.roundId,
        session.token,
        typeof pageParam === 'number' ? pageParam : undefined,
        signal,
      );
    },
    getNextPageParam: (lastPage) => lastPage.nextBeforeVersion,
    refetchOnWindowFocus: isOnline ? 'always' : false,
    refetchOnReconnect: 'always',
    retry: (failureCount, err) => {
      if (err instanceof ApiError && (err.isTerminalAuthOrRound || err.status === 400 || err.status === 409 || err.status === 422)) {
        return false;
      }
      return failureCount < 1;
    },
  });
}

export type SyncBlockCode = 'offline' | 'terminal' | 'waiting' | 'stale' | 'mutating';

export interface SyncStatus {
  isOnline: boolean;
  isStale: boolean;
  writesBlocked: boolean;
  blockReason: string | null;
  blockReasonCode: SyncBlockCode | null;
  terminalError: ApiError | null;
  lastRefreshMs: number | null;
  ageSeconds: number | null;
}

export function useSyncStatus(
  dataUpdatedAt: number,
  isError: boolean,
  error: ApiError | null,
): SyncStatus {
  const isOnline = useOnlineStatus();
  const mutatingCount = useIsMutating();
  const [now, setNow] = useState<number>(() => Date.now());

  useEffect(() => {
    const id = window.setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => window.clearInterval(id);
  }, []);

  const hasSnapshot = dataUpdatedAt > 0;
  const ageMs = hasSnapshot ? Math.max(0, now - dataUpdatedAt) : null;
  const staleByAge = ageMs !== null && ageMs > STALE_THRESHOLD_MS;
  const isTerminal = error instanceof ApiError && error.isTerminalAuthOrRound;

  let blockReason: string | null = null;
  let blockReasonCode: SyncBlockCode | null = null;
  if (!isOnline) {
    blockReason = 'Offline — writes disabled until connection returns.';
    blockReasonCode = 'offline';
  } else if (isTerminal && error) {
    blockReason = error.message;
    blockReasonCode = 'terminal';
  } else if (!hasSnapshot) {
    blockReason = 'Waiting for initial snapshot…';
    blockReasonCode = 'waiting';
  } else if (staleByAge || isError) {
    blockReason = 'Snapshot is stale (>6s). Refreshing before enabling actions…';
    blockReasonCode = 'stale';
  } else if (mutatingCount > 0) {
    blockReason = 'Action in progress…';
    blockReasonCode = 'mutating';
  }

  const isStale = !isOnline || !hasSnapshot || staleByAge || isError;
  const writesBlocked = isStale || mutatingCount > 0;

  return {
    isOnline,
    isStale,
    writesBlocked,
    blockReason,
    blockReasonCode,
    terminalError: isTerminal && error ? error : null,
    lastRefreshMs: hasSnapshot ? dataUpdatedAt : null,
    ageSeconds: ageMs !== null ? Math.floor(ageMs / 1000) : null,
  };
}

export function useClearRoundCache() {
  const queryClient = useQueryClient();
  return () => {
    queryClient.removeQueries({ queryKey: roundQueryKeys.all });
  };
}
