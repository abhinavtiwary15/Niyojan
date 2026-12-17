import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { TabSession } from '../../api/auth';
import { ApiError, apiClient } from '../../api/client';
import { roundQueryKeys, type SyncStatus } from '../../api/queries';
import type { Load, Snapshot } from '../../api/types';
import {
  formatApiErrorBanner,
  getApiErrorMessage,
} from '../../i18n/errors';
import { useLocale } from '../../i18n/locale';
import {
  formatIstDateTime,
  formatIstTime,
  formatLoadStatus,
  formatUnitWord,
  formatUnitsAndPacks,
  type ResourceKind,
} from '../../ui/format';
import { DispatchConfirmDialog } from './DispatchConfirmDialog';

type CoordinatorTab =
  | 'all'
  | 'unclaimed'
  | 'inTransit'
  | 'delivered'
  | 'unacknowledged'
  | 'surplusDue';
type VolunteerTab = 'available' | 'myTasks' | 'completed';
type DispatchTab = CoordinatorTab | VolunteerTab;
type LoadActionKind = 'claim' | 'pickup' | 'deliver' | 'return' | 'acknowledge';

interface DispatchViewProps {
  session: TabSession;
  snapshot: Snapshot;
  syncStatus: SyncStatus;
  onAnnouncement?: (msg: string) => void;
}

interface LastConfirmedInstruction {
  site: string;
  version: number;
  timestampMs: number;
  units: number;
  toDeliver: number;
  toReturn: number;
  status: Load['status'];
}

const VALID_COORD_TABS = new Set<CoordinatorTab>([
  'all',
  'unclaimed',
  'inTransit',
  'delivered',
  'unacknowledged',
  'surplusDue',
]);
const VALID_VOL_TABS = new Set<VolunteerTab>(['available', 'myTasks', 'completed']);

function readInitialDispatchQuery(isCoordinator: boolean): {
  tab: DispatchTab;
  task: string | null;
} {
  if (typeof window === 'undefined') {
    return { tab: isCoordinator ? 'all' : 'available', task: null };
  }
  const params = new URLSearchParams(window.location.search);
  const rawTab = params.get('tab');
  const rawTask = params.get('task');
  const tab: DispatchTab = isCoordinator
    ? VALID_COORD_TABS.has(rawTab as CoordinatorTab)
      ? (rawTab as CoordinatorTab)
      : 'all'
    : VALID_VOL_TABS.has(rawTab as VolunteerTab)
      ? (rawTab as VolunteerTab)
      : 'available';
  return { tab, task: rawTask || null };
}

function syncDispatchQueryParams(tab: DispatchTab, taskId: string | null): void {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  url.searchParams.set('view', 'dispatch');
  url.searchParams.set('tab', tab);
  if (taskId) {
    url.searchParams.set('task', taskId);
  } else {
    url.searchParams.delete('task');
  }
  window.history.replaceState(null, '', url.toString());
}

function isLoadUnacknowledged(load: Load): boolean {
  return (
    load.instructionRevision !== undefined &&
    load.instructionRevision !== null &&
    load.acknowledgedRevision !== load.instructionRevision
  );
}

function isLoadAcknowledged(load: Load): boolean {
  return (
    load.instructionRevision !== undefined &&
    load.instructionRevision !== null &&
    load.acknowledgedRevision === load.instructionRevision
  );
}

export function DispatchView({
  session,
  snapshot,
  syncStatus,
  onAnnouncement,
}: DispatchViewProps) {
  const { locale, t } = useLocale();
  const queryClient = useQueryClient();
  const actor = snapshot.actor;
  const isCoordinator = actor === 'coordinator';
  const snapMeta = snapshot as Snapshot & { resourceType?: ResourceKind; packSize?: number };
  const resourceType: ResourceKind =
    snapMeta.resourceType === 'hygiene_kits' ? 'hygiene_kits' : 'blankets';
  const packSize =
    typeof snapMeta.packSize === 'number' && snapMeta.packSize > 1 ? snapMeta.packSize : 1;

  const initial = useMemo(() => readInitialDispatchQuery(isCoordinator), [isCoordinator]);
  const [activeTab, setActiveTab] = useState<DispatchTab>(initial.tab);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(initial.task);
  const [pendingDialog, setPendingDialog] = useState<'pickup' | 'deliver' | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [localStatus, setLocalStatus] = useState<string | null>(null);

  // Track initial seen revision per owned load (fallback for legacy loads without instructionRevision)
  const baselineRevRef = useRef<Record<string, number>>({});
  const [confirmedRev, setConfirmedRev] = useState<Record<string, number>>({});
  const [lastConfirmedByLoad, setLastConfirmedByLoad] = useState<
    Record<string, LastConfirmedInstruction>
  >({});

  useEffect(() => {
    for (const load of snapshot.loads) {
      if (load.owner === actor && baselineRevRef.current[load.loadId] === undefined) {
        baselineRevRef.current[load.loadId] = load.revision;
        setConfirmedRev((prev) =>
          prev[load.loadId] !== undefined ? prev : { ...prev, [load.loadId]: load.revision },
        );
      }
    }
  }, [snapshot.loads, actor]);

  // Preserve last confirmed instruction snapshot when fresh (for offline/stale display)
  useEffect(() => {
    if (syncStatus.isStale) return;
    setLastConfirmedByLoad((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const load of snapshot.loads) {
        if (load.status === 'CLOSED' || load.status === 'CANCELLED') continue;
        const existing = next[load.loadId];
        if (!existing || existing.version !== snapshot.version) {
          next[load.loadId] = {
            site: load.site,
            version: snapshot.version,
            timestampMs: syncStatus.lastRefreshMs ?? Date.now(),
            units: load.units,
            toDeliver: load.toDeliver,
            toReturn: load.toReturn,
            status: load.status,
          };
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [snapshot.loads, snapshot.version, syncStatus.isStale, syncStatus.lastRefreshMs]);

  useEffect(() => {
    syncDispatchQueryParams(activeTab, selectedTaskId);
  }, [activeTab, selectedTaskId]);

  const actionKeyRef = useRef<
    Record<string, { action: LoadActionKind; revision: number; key: string }>
  >({});

  const refreshSnapshot = async () => {
    await queryClient.invalidateQueries({
      queryKey: roundQueryKeys.snapshot(session.roundId, actor),
    });
  };

  const loadMutation = useMutation({
    mutationFn: async ({
      loadId,
      action,
      revision,
    }: {
      loadId: string;
      action: LoadActionKind;
      revision: number;
    }) => {
      const existing = actionKeyRef.current[loadId];
      const key =
        existing && existing.action === action && existing.revision === revision
          ? existing.key
          : crypto.randomUUID();
      actionKeyRef.current[loadId] = { action, revision, key };

      const body = { revision };
      switch (action) {
        case 'claim':
          return apiClient.claimLoad(session.roundId, session.token, loadId, body, key);
        case 'pickup':
          return apiClient.pickupLoad(session.roundId, session.token, loadId, body, key);
        case 'deliver':
          return apiClient.deliverLoad(session.roundId, session.token, loadId, body, key);
        case 'return':
          return apiClient.returnLoad(session.roundId, session.token, loadId, body, key);
        case 'acknowledge':
          return apiClient.acknowledgeLoad(session.roundId, session.token, loadId, body, key);
      }
    },
    onSuccess: async (receipt, vars) => {
      delete actionKeyRef.current[vars.loadId];
      setPendingDialog(null);
      setDialogError(null);
      setDetailError(null);

      // acknowledgeLoad keeps load.revision unchanged; claim/pickup/deliver/return bump it
      const nextRev = vars.action === 'acknowledge' ? vars.revision : vars.revision + 1;
      baselineRevRef.current[vars.loadId] = nextRev;
      setConfirmedRev((prev) => ({ ...prev, [vars.loadId]: nextRev }));

      if (vars.action === 'claim' && !isCoordinator) {
        setActiveTab('myTasks');
        setSelectedTaskId(vars.loadId);
      } else if (vars.action === 'deliver' && !isCoordinator) {
        setSelectedTaskId(vars.loadId);
      }

      const labels: Record<LoadActionKind, string> = {
        claim: t('vol.msg.claim'),
        pickup: t('vol.msg.pickup'),
        deliver: t('vol.msg.deliver'),
        return: t('vol.msg.return'),
        acknowledge: t('v2.ack.confirmedMsg'),
      };
      const msg = `${labels[vars.action]} (v${receipt.version})`;
      setLocalStatus(msg);
      onAnnouncement?.(msg);
      await refreshSnapshot();
    },
    onError: async (err, vars) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete actionKeyRef.current[vars.loadId];
      }

      if (
        err instanceof ApiError &&
        (err.status === 409 ||
          err.code === 'ALREADY_CLAIMED' ||
          err.code === 'STALE_INSTRUCTION' ||
          err.code === 'INVALID_STATE')
      ) {
        const msg = t('v2.err.taskChanged');
        setPendingDialog(null);
        setDialogError(null);
        setDetailError(msg);
        setLocalStatus(msg);
        onAnnouncement?.(msg);
        await refreshSnapshot();
        return;
      }

      const msg =
        err instanceof ApiError
          ? formatApiErrorBanner(err, t, 'vol.err.actionFailed')
          : t('vol.err.actionFailed');

      if (pendingDialog !== null) {
        setDialogError(msg);
      } else {
        setDetailError(msg);
      }
      setLocalStatus(err instanceof ApiError ? getApiErrorMessage(err, t) : msg);
      if (err instanceof ApiError && err.isTerminalAuthOrRound) {
        await refreshSnapshot();
      }
    },
  });

  const sitesByCode = useMemo(
    () => new Map(snapshot.sites.map((s) => [s.site, s])),
    [snapshot.sites],
  );

  const loadsById = useMemo(
    () => new Map(snapshot.loads.map((l) => [l.loadId, l])),
    [snapshot.loads],
  );

  const myActiveCount = useMemo(
    () =>
      snapshot.loads.filter(
        (l) => l.owner === actor && l.status !== 'CLOSED' && l.status !== 'CANCELLED',
      ).length,
    [snapshot.loads, actor],
  );

  const filteredLoads: Load[] = useMemo(() => {
    const sorted = snapshot.loads
      .slice()
      .sort((a, b) => a.site.localeCompare(b.site) || a.loadId.localeCompare(b.loadId));

    if (isCoordinator) {
      switch (activeTab) {
        case 'unclaimed':
          return sorted.filter((l) => l.status === 'OPEN');
        case 'inTransit':
          return sorted.filter((l) => l.status === 'OUT' || l.status === 'RETURN_DUE');
        case 'delivered':
          return sorted.filter((l) => l.status === 'CLOSED');
        case 'unacknowledged':
          return sorted.filter((l) => isLoadUnacknowledged(l));
        case 'surplusDue':
          return sorted.filter(
            (l) => l.status === 'RETURN_DUE' || (l.status === 'OUT' && l.toReturn > 0),
          );
        default:
          return sorted.filter((l) => l.status !== 'CANCELLED');
      }
    }

    switch (activeTab) {
      case 'myTasks':
        return sorted.filter(
          (l) => l.owner === actor && l.status !== 'CLOSED' && l.status !== 'CANCELLED',
        );
      case 'completed':
        return sorted.filter(
          (l) => l.owner === actor && (l.status === 'CLOSED' || l.status === 'CANCELLED'),
        );
      default:
        return sorted.filter((l) => l.status === 'OPEN');
    }
  }, [snapshot.loads, isCoordinator, activeTab, actor]);

  const selectedLoad = selectedTaskId ? (loadsById.get(selectedTaskId) ?? null) : null;
  const selectedSite = selectedLoad ? sitesByCode.get(selectedLoad.site) : undefined;

  const isOwnedByMe = selectedLoad !== null && selectedLoad.owner === actor;
  const hasServerAck =
    selectedLoad !== null &&
    selectedLoad.instructionRevision !== undefined &&
    selectedLoad.instructionRevision !== null;
  const isAwaitingServerAck = selectedLoad !== null && isLoadUnacknowledged(selectedLoad);
  const isServerAcknowledged = selectedLoad !== null && isLoadAcknowledged(selectedLoad);
  const lastConfirmed = selectedLoad
    ? (confirmedRev[selectedLoad.loadId] ?? selectedLoad.revision)
    : 0;
  const instructionNeedsAck =
    selectedLoad !== null &&
    isOwnedByMe &&
    (isAwaitingServerAck ||
      (!hasServerAck &&
        (selectedLoad.status === 'CLAIMED' || selectedLoad.status === 'OUT') &&
        selectedLoad.revision > lastConfirmed));

  const lastConfirmedSnapshot = selectedLoad
    ? lastConfirmedByLoad[selectedLoad.loadId]
    : undefined;

  const emptyListText =
    activeTab === 'available' || activeTab === 'unclaimed'
      ? t('v2.emptyAvailable')
      : t('v2.emptyActive');

  const tabs: Array<{ id: DispatchTab; label: string }> = isCoordinator
    ? [
        { id: 'all', label: t('v2.tab.allTasks') },
        { id: 'unclaimed', label: t('v2.tab.unclaimed') },
        { id: 'inTransit', label: t('v2.tab.inTransit') },
        { id: 'delivered', label: t('v2.tab.delivered') },
        { id: 'unacknowledged', label: t('v2.tab.unacknowledged') },
        { id: 'surplusDue', label: t('v2.tab.surplusDue') },
      ]
    : [
        { id: 'available', label: t('v2.tab.available') },
        { id: 'myTasks', label: t('v2.tab.myTasks', { count: myActiveCount }) },
        { id: 'completed', label: t('v2.tab.completed') },
      ];

  const renderAckBadge = (load: Load) => {
    if (isLoadUnacknowledged(load)) {
      return <span className="v1-status-pill v1-status-pill--held">{t('v2.ack.awaiting')}</span>;
    }
    if (isLoadAcknowledged(load)) {
      const timeStr = load.acknowledgedAt ? formatIstDateTime(load.acknowledgedAt, locale) : '—';
      return (
        <span className="v1-status-pill v1-status-pill--approved">
          {t('v2.ack.confirmedAt', { time: timeStr })}
        </span>
      );
    }
    return <span className="muted">{t('v2.ack.notRevised')}</span>;
  };

  return (
    <section className="v1-sheet-card" aria-labelledby="dispatch-heading">
      <div className="v1-section">
        <div className="v1-section-head">
          <h2 id="dispatch-heading" className="v1-section-heading">
            {t('v1.nav.dispatch')}
          </h2>
          <div className="btn-row v2-no-print">
            {selectedLoad && (
              <button
                type="button"
                className="v1-btn-secondary"
                onClick={() => window.print()}
              >
                {t('v2.print.btn')}
              </button>
            )}
            <button
              type="button"
              className="v1-btn-secondary"
              onClick={() => void refreshSnapshot()}
            >
              {t('v2.refreshTasksBtn')}
            </button>
          </div>
        </div>

        <div className="sr-live" role="status" aria-live="polite">
          {localStatus ?? ''}
        </div>

        {selectedLoad && (
          <div className="v2-print-only">
            <h3>{t('v2.print.title')}</h3>
            <p>
              <strong>{t('coord.siteLabel', { site: selectedLoad.site })}</strong> ·{' '}
              {formatUnitsAndPacks(selectedLoad.units, resourceType, packSize, t)} (
              {t('coord.revLabel', { rev: selectedLoad.revision })})
            </p>
            <p>
              {t('v2.print.deliverReturn', {
                deliver: selectedLoad.toDeliver,
                ret: selectedLoad.toReturn,
              })}
            </p>
            <p>
              {t('v2.print.snapshotMeta', {
                version: snapshot.version,
                time: syncStatus.lastRefreshMs ? formatIstTime(syncStatus.lastRefreshMs, locale) : '—',
              })}
            </p>
            <p>{renderAckBadge(selectedLoad)}</p>
          </div>
        )}

        <div className="v2-tabs" role="tablist" aria-label={t('v1.nav.dispatch')}>
          {tabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
              className={`v2-tab-btn ${activeTab === tab.id ? 'active' : ''}`}
              onClick={() => {
                setActiveTab(tab.id);
                setDetailError(null);
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="v2-dispatch-split">
          {/* Left 58%: Queue Table */}
          <div className="v2-queue-col">
            {filteredLoads.length === 0 ? (
              <div className="v2-empty-state">
                <p className="muted" style={{ margin: 0 }}>
                  {emptyListText}
                </p>
                <button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={() => void refreshSnapshot()}
                >
                  {t('v2.refreshTasksBtn')}
                </button>
              </div>
            ) : (
              <table className="v2-queue-table">
                <thead>
                  <tr>
                    <th scope="col">{t('v2.col.destination')}</th>
                    <th scope="col">{t('v2.col.load')}</th>
                    <th scope="col">{t('v2.col.status')}</th>
                    {isCoordinator && <th scope="col">{t('v2.col.assignee')}</th>}
                  </tr>
                </thead>
                <tbody>
                  {filteredLoads.map((load) => {
                    const isSelected = selectedLoad?.loadId === load.loadId;
                    return (
                      <tr
                        key={load.loadId}
                        className={`v2-queue-row ${isSelected ? 'selected' : ''}`}
                      >
                        <td>
                          <button
                            type="button"
                            className="v2-queue-row-btn"
                            aria-current={isSelected ? 'true' : undefined}
                            onClick={() => {
                              setSelectedTaskId(load.loadId);
                              setDetailError(null);
                            }}
                          >
                            <span className="v2-selected-marker" aria-hidden="true" />
                            <strong>{t('coord.siteLabel', { site: load.site })}</strong>
                          </button>
                        </td>
                        <td className="v2-queue-cell tabular-nums">
                          {formatUnitsAndPacks(load.units, resourceType, packSize, t)}
                        </td>
                        <td className="v2-queue-cell">
                          <span className={`badge status-${load.status.toLowerCase()}`}>
                            {formatLoadStatus(load.status, t)}
                          </span>
                        </td>
                        {isCoordinator && (
                          <td className="v2-queue-cell">
                            {load.owner === 'none'
                              ? t('coord.unclaimed')
                              : load.owner.toUpperCase()}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>

          {/* Right 42%: Detail Panel */}
          <div className="v2-detail-col">
            {!selectedLoad ? (
              <p className="muted" style={{ margin: 0 }}>
                {t('v2.emptySelect')}
              </p>
            ) : (
              <>
                <div>
                  <h3 className="v1-decision-headline" style={{ marginBottom: 4 }}>
                    {t('coord.siteLabel', { site: selectedLoad.site })} ·{' '}
                    {formatUnitsAndPacks(selectedLoad.units, resourceType, packSize, t)}
                  </h3>
                  {selectedSite && (
                    <p className="v1-decision-body">
                      {t('v2.oneTripRequired', { min: selectedSite.minimum })}
                    </p>
                  )}
                </div>

                {/* Server-backed instruction acknowledgement status */}
                {(isCoordinator || hasServerAck) && (
                  <div className="v2-ack-row">{renderAckBadge(selectedLoad)}</div>
                )}

                {detailError && (
                  <div className="alert alert-error" role="alert">
                    {detailError}
                  </div>
                )}

                {syncStatus.isStale && lastConfirmedSnapshot && (
                  <div className="instruction-box instruction-warn" role="status">
                    <div className="instruction-label">
                      {t('v2.offline.lastConfirmed', {
                        version: lastConfirmedSnapshot.version,
                        time: formatIstTime(lastConfirmedSnapshot.timestampMs, locale),
                      })}
                    </div>
                    <div className="instruction-main">
                      {t('vol.deliverInstruction', {
                        deliver: lastConfirmedSnapshot.toDeliver,
                        site: lastConfirmedSnapshot.site,
                      })}
                      {lastConfirmedSnapshot.toReturn > 0
                        ? t('vol.bringBackSuffix', { ret: lastConfirmedSnapshot.toReturn })
                        : ''}
                    </div>
                  </div>
                )}

                <ul className="v2-checklist">
                  <li
                    className={`v2-checklist-item ${
                      selectedLoad.owner !== 'none' ? 'done' : 'current'
                    }`}
                  >
                    <span aria-hidden="true">{selectedLoad.owner !== 'none' ? '✓' : '○'}</span>
                    <span>
                      {selectedLoad.owner === 'none'
                        ? t('coord.unclaimed')
                        : selectedLoad.owner === actor
                          ? t('v2.step.claimedByYou')
                          : t('v2.step.claimedByOther', {
                              owner: selectedLoad.owner.toUpperCase(),
                            })}
                    </span>
                  </li>
                  <li
                    className={`v2-checklist-item ${
                      selectedLoad.status === 'OUT' ||
                      selectedLoad.status === 'RETURN_DUE' ||
                      selectedLoad.status === 'CLOSED'
                        ? 'done'
                        : selectedLoad.status === 'CLAIMED'
                          ? 'current'
                          : ''
                    }`}
                  >
                    <span aria-hidden="true">
                      {selectedLoad.status === 'OUT' ||
                      selectedLoad.status === 'RETURN_DUE' ||
                      selectedLoad.status === 'CLOSED'
                        ? '✓'
                        : '○'}
                    </span>
                    <span>
                      {selectedLoad.status === 'OUT' ||
                      selectedLoad.status === 'RETURN_DUE' ||
                      selectedLoad.status === 'CLOSED'
                        ? t('v2.step.pickupDone')
                        : t('v2.step.pickupPending')}
                    </span>
                  </li>
                  <li
                    className={`v2-checklist-item ${
                      selectedLoad.status === 'CLOSED'
                        ? 'done'
                        : selectedLoad.status === 'OUT' || selectedLoad.status === 'RETURN_DUE'
                          ? 'current'
                          : ''
                    }`}
                  >
                    <span aria-hidden="true">
                      {selectedLoad.status === 'CLOSED' ? '✓' : '○'}
                    </span>
                    <span>
                      {selectedLoad.status === 'CLOSED'
                        ? t('v2.step.deliveryDone')
                        : selectedLoad.status === 'RETURN_DUE'
                          ? t('v2.step.returnDue', { ret: selectedLoad.toReturn })
                          : t('v2.step.deliveryPending')}
                    </span>
                  </li>
                </ul>

                {selectedLoad.status === 'OUT' && (
                  <div className="instruction-box">
                    <div className="instruction-label">{t('vol.currentInstruction')}</div>
                    <div className="instruction-main">
                      {t('vol.deliverInstruction', {
                        deliver: selectedLoad.toDeliver,
                        site: selectedLoad.site,
                      })}
                      {selectedLoad.toReturn > 0
                        ? t('vol.bringBackSuffix', { ret: selectedLoad.toReturn })
                        : ''}
                    </div>
                  </div>
                )}

                {selectedLoad.status === 'RETURN_DUE' && (
                  <div className="instruction-box instruction-warn">
                    <div className="instruction-label">{t('vol.surplusReturnLabel')}</div>
                    <div className="instruction-main">
                      {t('vol.stillWithYou', { count: selectedLoad.toReturn })}
                    </div>
                  </div>
                )}

                {instructionNeedsAck && (
                  <div className="updated-banner" role="alert">
                    <p>
                      {selectedLoad.status === 'OUT'
                        ? selectedLoad.toReturn > 0
                          ? t('vol.updatedOutWithReturn', {
                              deliver: selectedLoad.toDeliver,
                              site: selectedLoad.site,
                              ret: selectedLoad.toReturn,
                            })
                          : t('vol.updatedOut', {
                              deliver: selectedLoad.toDeliver,
                              site: selectedLoad.site,
                            })
                        : t('vol.updatedClaimed', {
                            units: selectedLoad.units,
                            site: selectedLoad.site,
                          })}
                    </p>
                    <button
                      type="button"
                      className="v1-btn-secondary"
                      disabled={syncStatus.writesBlocked || loadMutation.isPending}
                      onClick={() => {
                        if (hasServerAck) {
                          loadMutation.mutate({
                            loadId: selectedLoad.loadId,
                            action: 'acknowledge',
                            revision: selectedLoad.revision,
                          });
                        } else {
                          setConfirmedRev((prev) => ({
                            ...prev,
                            [selectedLoad.loadId]: selectedLoad.revision,
                          }));
                          setLocalStatus(
                            t('vol.announcedConfirmed', {
                              text: `${selectedLoad.site} rev ${selectedLoad.revision}`,
                            }),
                          );
                        }
                      }}
                    >
                      {loadMutation.isPending && hasServerAck
                        ? t('v2.ack.confirmingBtn')
                        : t('vol.confirmUpdatedBtn')}
                    </button>
                  </div>
                )}

                {!isCoordinator && (
                  <div className="v1-decision-actions">
                    {selectedLoad.status === 'OPEN' && (
                      <button
                        type="button"
                        className="v1-btn-primary-lg"
                        disabled={syncStatus.writesBlocked || loadMutation.isPending}
                        onClick={() =>
                          loadMutation.mutate({
                            loadId: selectedLoad.loadId,
                            action: 'claim',
                            revision: selectedLoad.revision,
                          })
                        }
                      >
                        {loadMutation.isPending ? t('vol.claimingBtn') : t('v2.btn.claimTask')}
                      </button>
                    )}

                    {selectedLoad.status === 'CLAIMED' && isOwnedByMe && (
                      <button
                        type="button"
                        className="v1-btn-primary-lg"
                        disabled={
                          syncStatus.writesBlocked ||
                          loadMutation.isPending ||
                          instructionNeedsAck
                        }
                        onClick={() => {
                          setDialogError(null);
                          setPendingDialog('pickup');
                        }}
                      >
                        {t('v2.btn.confirmPickup')}
                      </button>
                    )}

                    {selectedLoad.status === 'OUT' && isOwnedByMe && (
                      <button
                        type="button"
                        className="v1-btn-primary-lg"
                        disabled={
                          syncStatus.writesBlocked ||
                          loadMutation.isPending ||
                          instructionNeedsAck
                        }
                        onClick={() => {
                          setDialogError(null);
                          setPendingDialog('deliver');
                        }}
                      >
                        {t('v2.btn.confirmDelivery')}
                      </button>
                    )}

                    {selectedLoad.status === 'RETURN_DUE' && isOwnedByMe && (
                      <button
                        type="button"
                        className="v1-btn-primary-lg"
                        disabled={
                          syncStatus.writesBlocked ||
                          loadMutation.isPending ||
                          isAwaitingServerAck
                        }
                        onClick={() =>
                          loadMutation.mutate({
                            loadId: selectedLoad.loadId,
                            action: 'return',
                            revision: selectedLoad.revision,
                          })
                        }
                      >
                        {loadMutation.isPending
                          ? t('vol.returningBtn')
                          : t('vol.returnBtn', { ret: selectedLoad.toReturn })}
                      </button>
                    )}
                  </div>
                )}

                {isServerAcknowledged && (
                  <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                    {t('v2.ack.confirmedAt', {
                      time: selectedLoad.acknowledgedAt
                        ? formatIstDateTime(selectedLoad.acknowledgedAt, locale)
                        : '—',
                    })}
                  </p>
                )}
              </>
            )}
          </div>
        </div>
      </div>

      {pendingDialog && selectedLoad && (
        <DispatchConfirmDialog
          title={
            pendingDialog === 'pickup'
              ? t('v2.dialog.pickupTitle')
              : t('v2.dialog.deliveryTitle')
          }
          body={
            pendingDialog === 'pickup'
              ? resourceType === 'hygiene_kits'
                ? t('v2.dialog.pickupBodyGeneric', {
                    units: selectedLoad.units,
                    unit: formatUnitWord(resourceType, selectedLoad.units, t),
                    site: selectedLoad.site,
                  })
                : t('v2.dialog.pickupBody', {
                    units: selectedLoad.units,
                    site: selectedLoad.site,
                  })
              : resourceType === 'hygiene_kits'
                ? t('v2.dialog.deliveryBodyGeneric', {
                    toDeliver: selectedLoad.toDeliver,
                    unit: formatUnitWord(resourceType, selectedLoad.toDeliver, t),
                    site: selectedLoad.site,
                  })
                : t('v2.dialog.deliveryBody', {
                    toDeliver: selectedLoad.toDeliver,
                    site: selectedLoad.site,
                  })
          }
          confirmLabel={
            pendingDialog === 'pickup'
              ? t('v2.btn.confirmPickup')
              : t('v2.btn.confirmDelivery')
          }
          confirmingLabel={
            pendingDialog === 'pickup' ? t('vol.pickingUpBtn') : t('vol.deliveringBtn')
          }
          isPending={loadMutation.isPending}
          isDisabled={syncStatus.writesBlocked}
          errorText={dialogError}
          onBack={() => {
            setPendingDialog(null);
            setDialogError(null);
          }}
          onConfirm={() => {
            loadMutation.mutate({
              loadId: selectedLoad.loadId,
              action: pendingDialog,
              revision: selectedLoad.revision,
            });
          }}
        />
      )}
    </section>
  );
}
