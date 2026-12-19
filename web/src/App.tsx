import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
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
import { OrgWorkspace } from './org/OrgWorkspace';
import { hasPendingEmailSignInLink } from './org/firebaseAuth';
import { OfflineHandoffCard } from './features/volunteer/OfflineHandoffCard';
import { useOfflineHandoff } from './features/volunteer/useOfflineHandoff';
import { VolunteerView } from './features/volunteer/VolunteerView';
import { getApiErrorMessage } from './i18n/errors';
import { useLocale } from './i18n/locale';
import type { ResourceKind } from './ui/format';
import { LanguageSwitch } from './ui/LanguageSwitch';
import { WorkspaceBack } from './ui/WorkspaceBack';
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
  const [orgScreen, setOrgScreen] = useState(
    () =>
      new URLSearchParams(location.search).get('screen') === 'org' ||
      hasPendingEmailSignInLink(),
  );
  const [home, setHome] = useState(() => new URLSearchParams(location.search).get('screen') === 'home');
  const [editDirty, setEditDirty] = useState(false);
  const knownRounds = useRef(new Map<string, { session: TabSession; resource: ResourceKind }>());

  useEffect(() => {
    if (session) knownRounds.current.set(session.roundId, { session, resource: activeResource });
  }, [session, activeResource]);

  const navigateHome = () => {
    const url = new URL(location.href);
    url.searchParams.set('screen', 'home');
    history.pushState(null, '', url);
    setHome(true);
    window.scrollTo(0, 0);
    requestAnimationFrame(() => document.getElementById('start-heading')?.focus());
  };

  const canLeaveRound = () => !editDirty || window.confirm(t('nav.discardNeed'));

  function openRound(next: TabSession, resource: ResourceKind, push: boolean) {
    const url = new URL(location.href);
    url.searchParams.delete('screen');
    if (next.roundId !== session?.roundId) {
      for (const key of ['view', 'task', 'tab']) url.searchParams.delete(key);
      setEditDirty(false);
    }
    url.searchParams.set('resource', resource);
    url.searchParams.set('roundId', next.roundId);
    if (push) history.pushState(null, '', url);
    setSessions(prev => ({ ...prev, [resource]: next }));
    setActiveResource(resource);
    setHome(false);
    window.scrollTo(0, 0);
    requestAnimationFrame(() => document.querySelector<HTMLElement>('.v1-header .workspace-back')?.focus());
  }

  useEffect(() => {
    const onPop = () => {
      const params = new URLSearchParams(location.search);
      const id = params.get('roundId');
      const target = id ? knownRounds.current.get(id) : undefined;
      if (target && target.session.roundId !== session?.roundId) {
        if (editDirty && !window.confirm(t('nav.discardNeed'))) {
          if (session) syncResourceUrlParams(activeResource, session.roundId);
          return;
        }
        setEditDirty(false);
        setSessions(prev => ({ ...prev, [target.resource]: target.session }));
        setActiveResource(target.resource);
      }
      setHome(params.get('screen') === 'home' || !target);
    };
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, [session, activeResource, editDirty, t]);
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

  const offlineHandoff = useOfflineHandoff(session, snapshotQuery.data, syncStatus);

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
    if (session) knownRounds.current.delete(session.roundId);
    setActiveSession(null);
    setHome(true);
  };

  const showHome = home || !session;
  const render = (workspace?: ReactNode) => (
    <>
      <div hidden={!showHome}>
        <StartScreen
          activeResource={activeResource}
          beforeCreate={canLeaveRound}
          visible={showHome}
          onOpenOrgWorkspace={() => {
            const url = new URL(location.href);
            url.searchParams.set('screen', 'org');
            history.pushState(null, '', url);
            setOrgScreen(true);
          }}
          roundSwitcher={knownRounds.current.size > 0 && (
            <section className="round-resume" aria-label={t('nav.resume')}>
              {[...knownRounds.current.values()].map(({ session: round, resource }) => (
                <button key={round.roundId} type="button" className="v1-btn-secondary" onClick={() => {
                  if (round.roundId === session?.roundId || canLeaveRound()) openRound(round, resource, true);
                }}>
                  {t('nav.resume')} · {t(`v3.resource.${resource}`)} · {round.roundId.slice(0, 8)}
                </button>
              ))}
            </section>
          )}
          onSessionCreated={(next, resource) => openRound(next, resource, true)}
        />
      </div>
      <div hidden={showHome}>{workspace}</div>
    </>
  );

  if (orgScreen) {
    return (
      <OrgWorkspace
        onBackToDemo={() => {
          const url = new URL(location.href);
          url.searchParams.delete('screen');
          history.replaceState(null, '', url.toString());
          setOrgScreen(false);
        }}
      />
    );
  }

  if (!session) return render();

  const roleLabel =
    session.role === 'coordinator'
      ? t('role.coordinator')
      : session.role
        ? t('role.volunteer', { actor: session.role.toUpperCase() })
        : t('role.session');

  if (snapshotQuery.error?.isTerminalAuthOrRound) {
    const err = snapshotQuery.error;
    return render(
      <main className="page-shell">
        <WorkspaceBack onBack={navigateHome} />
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

  if (!snapshotQuery.data && offlineHandoff.card) {
    return render(
      <OfflineHandoffCard
        onHome={navigateHome}
        card={offlineHandoff.card}
        online={syncStatus.isOnline}
        onForget={offlineHandoff.forget}
      />
    );
  }

  if (!snapshotQuery.data && !syncStatus.isOnline && !offlineHandoff.checking) {
    return render(
      <main className="page-shell">
        <WorkspaceBack onBack={navigateHome} />
        <section className="card offline-handoff-card" aria-labelledby="offline-unavailable-heading">
          <LanguageSwitch />
          <h1 id="offline-unavailable-heading">{t('handoff.unavailable')}</h1>
          <p>{t('handoff.unavailableHelp')}</p>
        </section>
      </main>
    );
  }

  if (!snapshotQuery.data) {
    return render(
      <main className="page-shell">
        <WorkspaceBack onBack={navigateHome} />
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
    return render(
      <CoordinatorDashboard
        onHome={navigateHome}
        onEditDirty={setEditDirty}
        visible={!showHome}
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

  return render(
    <VolunteerView
      onHome={navigateHome}
      visible={!showHome}
      key={`${session.roundId}:${snapshot.actor}`}
      session={session}
      snapshot={snapshot}
      syncStatus={syncStatus}
      offlineHandoff={offlineHandoff}
    />
  );
}

export default App;
