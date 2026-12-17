import { useCallback, useEffect, useState } from 'react';
import {
  parseAndClearFragmentSession,
  type TabSession,
} from './api/auth';
import {
  useClearRoundCache,
  useSnapshotQuery,
  useSyncStatus,
} from './api/queries';
import type { Actor } from './api/types';
import { CoordinatorDashboard } from './features/coordinator/CoordinatorDashboard';
import { StartScreen } from './features/coordinator/StartScreen';
import { VolunteerView } from './features/volunteer/VolunteerView';
import { getApiErrorMessage } from './i18n/errors';
import { useLocale } from './i18n/locale';
import type { ResourceKind } from './ui/format';
import { TopBar } from './ui/TopBar';

function readInitialResource(): ResourceKind {
  if (typeof window === 'undefined') return 'blankets';
  const raw = new URLSearchParams(window.location.search).get('resource');
  return raw === 'hygiene_kits' ? 'hygiene_kits' : 'blankets';
}

function syncResourceUrlParams(resource: ResourceKind, roundId: string | null): void {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  url.searchParams.set('resource', resource);
  if (roundId) {
    url.searchParams.set('roundId', roundId);
  } else {
    url.searchParams.delete('roundId');
  }
  window.history.replaceState(null, '', url.toString());
}

export function App() {
  const { t } = useLocale();
  const [activeResource, setActiveResource] = useState<ResourceKind>(() => readInitialResource());
  const [sessions, setSessions] = useState<Record<ResourceKind, TabSession | null>>(() => {
    const initialSession = parseAndClearFragmentSession();
    const initialRes = readInitialResource();
    return {
      blankets: initialRes === 'blankets' ? initialSession : null,
      hygiene_kits: initialRes === 'hygiene_kits' ? initialSession : null,
    };
  });

  const session = sessions[activeResource];
  const clearRoundCache = useClearRoundCache();

  useEffect(() => {
    syncResourceUrlParams(activeResource, session?.roundId ?? null);
  }, [activeResource, session?.roundId]);

  const setActiveSession = useCallback(
    (next: TabSession | null) => {
      setSessions((prev) => ({
        ...prev,
        [activeResource]: next,
      }));
    },
    [activeResource],
  );

  const handleActorResolved = useCallback(
    (actor: Actor, expiresAt: string) => {
      setSessions((prev) => {
        const cur = prev[activeResource];
        if (!cur) return prev;
        if (cur.role === actor && cur.expiresAt === expiresAt) return prev;
        return {
          ...prev,
          [activeResource]: { ...cur, role: actor, expiresAt },
        };
      });
    },
    [activeResource],
  );

  const snapshotQuery = useSnapshotQuery(session, handleActorResolved);
  const syncStatus = useSyncStatus(
    snapshotQuery.dataUpdatedAt,
    snapshotQuery.isError,
    snapshotQuery.error,
  );

  // Sync resource bucket if the resolved snapshot reports a different resourceType
  const snapData = snapshotQuery.data;
  useEffect(() => {
    const snap = snapData as (typeof snapData & { resourceType?: ResourceKind }) | undefined;
    if (snap?.resourceType && snap.resourceType !== activeResource && session) {
      const targetRes = snap.resourceType;
      setSessions((prev) => ({
        ...prev,
        [activeResource]: null,
        [targetRes]: session,
      }));
      setActiveResource(targetRes);
    }
  }, [snapData, activeResource, session]);

  const handleExitSession = () => {
    clearRoundCache();
    setActiveSession(null);
  };

  if (!session) {
    return (
      <StartScreen
        activeResource={activeResource}
        onSwitchResource={setActiveResource}
        onSessionCreated={setActiveSession}
      />
    );
  }

  const roleLabel =
    session.role === 'coordinator'
      ? t('role.coordinator')
      : session.role
        ? t('role.volunteer', { actor: session.role.toUpperCase() })
        : t('role.session');

  if (snapshotQuery.error?.isTerminalAuthOrRound) {
    const err = snapshotQuery.error;
    return (
      <main className="page-shell">
        <TopBar
          roleLabel={roleLabel}
          expiresAt={session.expiresAt}
          syncStatus={syncStatus}
        />
        <section className="card" role="alert">
          <h2>{t('app.unavailableTitle', { status: err.status })}</h2>
          <p>
            <strong>{err.code}:</strong> {getApiErrorMessage(err, t)}
          </p>
          {err.requestId && (
            <p className="muted">{t('app.requestId', { id: err.requestId })}</p>
          )}
          <p className="muted">{t('app.unavailableHelp')}</p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleExitSession}
          >
            {t('app.startFreshBtn')}
          </button>
        </section>
      </main>
    );
  }

  if (!snapshotQuery.data) {
    return (
      <main className="page-shell">
        <TopBar
          roleLabel={session.role ? roleLabel : t('role.connecting')}
          expiresAt={session.expiresAt}
          syncStatus={syncStatus}
        />
        <div className="v1-sheet-card" aria-busy="true">
          <section className="v1-section">
            <div className="v1-section-head">
              <h2 className="v1-section-heading">{t('app.loadingSnapshot')}</h2>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="v1-skeleton" style={{ width: '60%' }} />
              <div className="v1-skeleton" style={{ width: '100%', height: 32 }} />
              <div className="v1-skeleton" style={{ width: '85%' }} />
            </div>
            {snapshotQuery.error && (
              <div className="alert alert-error" role="alert" style={{ marginTop: 16 }}>
                <p style={{ margin: '0 0 8px' }}>
                  <strong>{t('v1.loadError.title')}</strong> ·{' '}
                  {getApiErrorMessage(snapshotQuery.error, t)}
                </p>
                <button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={() => void snapshotQuery.refetch()}
                >
                  {t('v1.loadError.retryBtn')}
                </button>
              </div>
            )}
          </section>
        </div>
      </main>
    );
  }

  const snapshot = snapshotQuery.data;

  if (snapshot.actor === 'coordinator') {
    return (
      <CoordinatorDashboard
        key={`${session.roundId}:${activeResource}`}
        session={session}
        snapshot={snapshot}
        syncStatus={syncStatus}
        activeResource={activeResource}
        onSwitchResource={setActiveResource}
        onSessionReplaced={(next) => setActiveSession(next)}
      />
    );
  }

  return (
    <VolunteerView
      key={`${session.roundId}:${snapshot.actor}`}
      session={session}
      snapshot={snapshot}
      syncStatus={syncStatus}
    />
  );
}

export default App;
