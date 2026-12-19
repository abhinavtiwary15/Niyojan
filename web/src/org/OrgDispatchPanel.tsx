import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { useOnlineStatus } from '../api/queries';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { formatIstDateTime } from '../ui/format';
import { getOrgBearerToken } from './firebaseAuth';
import { orgClient } from './orgClient';
import {
  clearOrgOfflineHandoff,
  loadOrgOfflineHandoff,
  saveOrgOfflineHandoff,
  type OrgDraftReportLine,
} from './orgOfflineHandoff';
import type { OrgRole, OrgTrip } from './orgTypes';

type TripActionKind = 'claim' | 'pickup' | 'release' | 'acknowledge';

interface OrgDispatchPanelProps {
  uid: string;
  orgId: string;
  role: OrgRole;
  shelterId?: string | null;
}

function isTripAwaitingAck(trip: OrgTrip): boolean {
  return (
    trip.instructionRevision !== undefined &&
    trip.instructionRevision !== null &&
    trip.acknowledgedRevision !== trip.instructionRevision
  );
}

function isTripAcknowledged(trip: OrgTrip): boolean {
  return (
    trip.instructionRevision !== undefined &&
    trip.instructionRevision !== null &&
    trip.acknowledgedRevision === trip.instructionRevision
  );
}

export function OrgDispatchPanel({ uid, orgId, role, shelterId }: OrgDispatchPanelProps) {
  const { locale, t } = useLocale();
  const queryClient = useQueryClient();
  const isOnline = useOnlineStatus();

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const [deliverDrafts, setDeliverDrafts] = useState<Record<string, OrgDraftReportLine[]>>({});
  const [reportReqIds, setReportReqIds] = useState<Record<string, string>>({});
  const [needsReviewTrips, setNeedsReviewTrips] = useState<Record<string, boolean>>({});
  const [receiptDrafts, setReceiptDrafts] = useState<
    Record<string, Array<{ accepted: number; damaged: number; refused: number; notes: string }>>
  >({});
  const [reconcileDrafts, setReconcileDrafts] = useState<
    Record<string, Array<{ returnedUsable: number; quarantined: number; writtenOff: number }>>
  >({});

  const actionKeyRef = useRef<
    Record<string, { action: TripActionKind; rev: number; key: string }>
  >({});
  const receiptKeyRef = useRef<Record<string, string>>({});
  const reconcileKeyRef = useRef<Record<string, string>>({});

  const locationsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'locations'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listLocations(token, orgId, signal);
    },
  });

  const tripsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'trips'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listTrips(token, orgId, signal);
    },
  });

  const trips = tripsQuery.data?.trips ?? [];

  // Reconcile offline handoff drafts when authoritative trips reload
  useEffect(() => {
    for (const trip of trips) {
      if (trip.claimedBy !== uid) continue;
      const saved = loadOrgOfflineHandoff(uid, orgId, trip.tripId);
      if (!saved) continue;
      if (
        saved.revision !== (trip.revision ?? 1) ||
        saved.instructionRevision !== (trip.instructionRevision ?? null) ||
        saved.claimedBy !== (trip.claimedBy ?? null)
      ) {
        setNeedsReviewTrips((prev) => ({ ...prev, [trip.tripId]: true }));
      }
      setDeliverDrafts((prev) => (prev[trip.tripId] ? prev : { ...prev, [trip.tripId]: saved.draftLines }));
      setReportReqIds((prev) =>
        prev[trip.tripId] ? prev : { ...prev, [trip.tripId]: saved.reportRequestId },
      );
    }
  }, [trips, uid, orgId]);

  const tripActionMutation = useMutation({
    mutationFn: async ({
      tripId,
      action,
      rev,
    }: {
      tripId: string;
      action: TripActionKind;
      rev: number;
    }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const existing = actionKeyRef.current[tripId];
      const key =
        existing && existing.action === action && existing.rev === rev
          ? existing.key
          : crypto.randomUUID();
      actionKeyRef.current[tripId] = { action, rev, key };

      switch (action) {
        case 'claim':
          return orgClient.claimTrip(token, orgId, tripId, {}, key);
        case 'pickup':
          return orgClient.pickupTrip(token, orgId, tripId, { revision: rev }, key);
        case 'release':
          return orgClient.releaseExpiredTrip(token, orgId, tripId, key);
        case 'acknowledge':
          return orgClient.acknowledgeTrip(token, orgId, tripId, { revision: rev }, key);
      }
    },
    onSuccess: async (_res, vars) => {
      delete actionKeyRef.current[vars.tripId];
      setErrorMsg(null);
      const msgMap: Record<TripActionKind, string> = {
        claim: t('org.disp.msg.claimed'),
        pickup: t('org.disp.msg.pickedUp'),
        release: t('org.disp.msg.released'),
        acknowledge: t('v2.ack.confirmedMsg'),
      };
      setStatusMsg(msgMap[vars.action]);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] }),
      ]);
    },
    onError: async (err, vars) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete actionKeyRef.current[vars.tripId];
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
      if (err instanceof ApiError && err.status === 409) {
        await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] });
      }
    },
  });

  const deliverMutation = useMutation({
    mutationFn: async (trip: OrgTrip) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const draft = getDeliverLines(trip);
      const reqId = reportReqIds[trip.tripId] ?? crypto.randomUUID();
      setReportReqIds((prev) => ({ ...prev, [trip.tripId]: reqId }));
      return orgClient.deliverTrip(
        token,
        orgId,
        trip.tripId,
        {
          revision: trip.revision ?? 1,
          lines: draft.map((l) => ({
            variant: l.variant,
            delivered: l.delivered,
            returned: l.returned,
            ...(l.damaged > 0 ? { damaged: l.damaged } : {}),
          })),
        },
        reqId,
      );
    },
    onSuccess: async (_res, trip) => {
      clearOrgOfflineHandoff(uid, orgId, trip.tripId);
      setNeedsReviewTrips((prev) => ({ ...prev, [trip.tripId]: false }));
      setErrorMsg(null);
      setStatusMsg(t('org.disp.msg.delivered'));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'requests'] }),
      ]);
    },
    onError: async (err, trip) => {
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
      if (err instanceof ApiError && err.status === 409) {
        setNeedsReviewTrips((prev) => ({ ...prev, [trip.tripId]: true }));
        await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] });
      }
    },
  });

  const receiptMutation = useMutation({
    mutationFn: async (trip: OrgTrip) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const draft = getReceiptLines(trip);
      const key = receiptKeyRef.current[trip.tripId] ?? crypto.randomUUID();
      receiptKeyRef.current[trip.tripId] = key;
      return orgClient.receiptTrip(
        token,
        orgId,
        trip.tripId,
        {
          lines: trip.lines.map((l, idx) => ({
            variant: l.variant,
            accepted: draft[idx]?.accepted ?? 0,
            damaged: draft[idx]?.damaged ?? 0,
            refused: draft[idx]?.refused ?? 0,
            ...(draft[idx]?.notes.trim() ? { notes: draft[idx]!.notes.trim() } : {}),
          })),
        },
        key,
      );
    },
    onSuccess: async (_res, trip) => {
      delete receiptKeyRef.current[trip.tripId];
      setErrorMsg(null);
      setStatusMsg(t('org.disp.msg.receiptRecorded'));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'requests'] }),
      ]);
    },
    onError: (err, trip) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete receiptKeyRef.current[trip.tripId];
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const reconcileMutation = useMutation({
    mutationFn: async (trip: OrgTrip) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const draft = getReconcileLines(trip);
      const key = reconcileKeyRef.current[trip.tripId] ?? crypto.randomUUID();
      reconcileKeyRef.current[trip.tripId] = key;
      return orgClient.reconcileTrip(
        token,
        orgId,
        trip.tripId,
        {
          lines: trip.lines.map((l, idx) => ({
            variant: l.variant,
            returnedUsable: draft[idx]?.returnedUsable ?? 0,
            quarantined: draft[idx]?.quarantined ?? 0,
            writtenOff: draft[idx]?.writtenOff ?? 0,
          })),
        },
        key,
      );
    },
    onSuccess: async (_res, trip) => {
      delete reconcileKeyRef.current[trip.tripId];
      setErrorMsg(null);
      setStatusMsg(t('org.disp.msg.reconciled'));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] }),
      ]);
    },
    onError: (err, trip) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete reconcileKeyRef.current[trip.tripId];
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const getDeliverLines = (trip: OrgTrip): OrgDraftReportLine[] => {
    if (deliverDrafts[trip.tripId]) return deliverDrafts[trip.tripId]!;
    return trip.lines.map((l) => ({
      variant: l.variant,
      delivered: l.toDeliver ?? l.quantity,
      returned: l.toReturn ?? 0,
      damaged: 0,
    }));
  };

  const getReceiptLines = (trip: OrgTrip) => {
    if (receiptDrafts[trip.tripId]) return receiptDrafts[trip.tripId]!;
    return trip.lines.map((l) => ({
      accepted: l.reportedDelivered ?? l.toDeliver ?? l.quantity,
      damaged: 0,
      refused: 0,
      notes: '',
    }));
  };

  const getReconcileLines = (trip: OrgTrip) => {
    if (reconcileDrafts[trip.tripId]) return reconcileDrafts[trip.tripId]!;
    return trip.lines.map((l) => ({
      returnedUsable: l.reportedReturned ?? l.toReturn ?? 0,
      quarantined: l.receiptDamaged ?? l.reportedDamaged ?? 0,
      writtenOff: 0,
    }));
  };

  const handleSaveOfflineDraft = (trip: OrgTrip) => {
    const reqId = reportReqIds[trip.tripId] ?? crypto.randomUUID();
    setReportReqIds((prev) => ({ ...prev, [trip.tripId]: reqId }));
    const draftLines = getDeliverLines(trip);
    saveOrgOfflineHandoff({
      uid,
      orgId,
      tripId: trip.tripId,
      revision: trip.revision ?? 1,
      instructionRevision: trip.instructionRevision ?? null,
      claimedBy: trip.claimedBy ?? null,
      status: trip.status,
      syncedAt: new Date().toISOString(),
      reportRequestId: reqId,
      draftLines,
    });
    setStatusMsg(t('org.disp.msg.draftSaved'));
  };

  const locMap = new Map(
    (locationsQuery.data?.locations ?? []).map((l) => [l.locationId, l.name]),
  );
  const isCoordinator = role === 'organizer' || role === 'coordinator';
  const isVolunteer = role === 'volunteer';
  const isShelter = role === 'shelter';
  const isIntake = role === 'intake';

  return (
    <section className="card" aria-labelledby="org-disp-heading">
      <div className="section-header">
        <h2 id="org-disp-heading">{t('org.disp.heading')}</h2>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => void tripsQuery.refetch()}
        >
          {t('v2.refreshTasksBtn')}
        </button>
      </div>

      {!isOnline && (
        <div className="alert alert-warn" role="status">
          {t('org.disp.offlineDraftNote')}
        </div>
      )}

      <div className="sr-live" role="status" aria-live="polite">
        {statusMsg ?? ''}
      </div>

      {errorMsg && (
        <div className="alert alert-error" role="alert">
          {errorMsg}
        </div>
      )}

      {trips.length === 0 ? (
        <p className="muted">{t('org.trip.empty')}</p>
      ) : (
        trips.map((trip) => {
          const fromName = trip.hubName || locMap.get(trip.hubId) || trip.hubId;
          const toName = trip.shelterName || locMap.get(trip.shelterId) || trip.shelterId;
          const awaitingAck = isTripAwaitingAck(trip);
          const acknowledged = isTripAcknowledged(trip);
          const isOpen = trip.status === 'OPEN' || trip.status === 'RESERVED';
          const isClaimed = trip.status === 'CLAIMED';
          const isInTransit = trip.status === 'IN_TRANSIT' || trip.status === 'RETURN_DUE';
          const isPendingReceipt = trip.status === 'DELIVERED_PENDING_RECEIPT';
          const isDisputed = trip.status === 'DISPUTED_PENDING_RECONCILIATION';
          const isMine = trip.claimedBy === uid;
          const rev = trip.instructionRevision ?? trip.revision ?? 1;
          const canReceipt =
            isPendingReceipt && (isCoordinator || (isShelter && shelterId === trip.shelterId));
          const canReconcile =
            (isDisputed || trip.status === 'RETURN_DUE' || isPendingReceipt) &&
            (isCoordinator || isIntake);

          return (
            <article key={trip.tripId} className="v1-ledger-group">
              <div className="v1-ledger-group-head">
                <span>
                  <strong>
                    {fromName} → {toName}
                  </strong>{' '}
                  · {trip.status}
                  {trip.claimedBy ? ` · ${trip.claimedBy}` : ''}
                  {trip.collectionWindow ? ` · ${trip.collectionWindow}` : ''}
                </span>
                <span>
                  {trip.claimExpiresAt
                    ? `${t('org.disp.expiresLabel')} ${formatIstDateTime(trip.claimExpiresAt, locale)}`
                    : ''}
                </span>
              </div>

              <div style={{ padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 10 }}>
                {awaitingAck && (
                  <div>
                    <span className="v1-status-pill v1-status-pill--held">
                      {t('v2.ack.awaiting')}
                    </span>
                  </div>
                )}
                {acknowledged && (
                  <div>
                    <span className="v1-status-pill v1-status-pill--approved">
                      {t('v2.ack.confirmedAt', {
                        time: trip.acknowledgedAt ? formatIstDateTime(trip.acknowledgedAt, locale) : '—',
                      })}
                    </span>
                  </div>
                )}

                {needsReviewTrips[trip.tripId] && (
                  <div className="alert alert-warn" role="alert">
                    <span>{t('org.disp.reviewDraftChanged')}</span>{' '}
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setNeedsReviewTrips((prev) => ({ ...prev, [trip.tripId]: false }))}
                    >
                      {t('org.disp.markReviewedBtn')}
                    </button>
                  </div>
                )}

                <ul className="completed-list" style={{ margin: 0 }}>
                  {trip.lines.map((l, i) => (
                    <li key={`${trip.tripId}-${i}`}>
                      {t(`org.variant.${l.variant}`)}: <strong>{l.quantity}</strong>
                      {(l.toDeliver !== undefined || l.toReturn !== undefined) && (
                        <span>
                          {' '}
                          (
                          {t('v2.print.deliverReturn', {
                            deliver: l.toDeliver ?? l.quantity,
                            ret: l.toReturn ?? 0,
                          })}
                          )
                        </span>
                      )}
                      {(l.reportedDelivered !== undefined || l.accepted !== undefined) && (
                        <span className="muted">
                          {' '}
                          · {t('org.disp.reportedLabel')}: {l.reportedDelivered ?? 0} ·{' '}
                          {t('org.req.colAccepted')}: {l.accepted ?? 0}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>

                {/* Primary claim / pickup / ack / release actions */}
                <div className="btn-row">
                  {isVolunteer && isOpen && (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={!isOnline || tripActionMutation.isPending}
                      onClick={() =>
                        tripActionMutation.mutate({ tripId: trip.tripId, action: 'claim', rev })
                      }
                    >
                      {t('v2.btn.claimTask')}
                    </button>
                  )}

                  {isVolunteer && isClaimed && isMine && (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={!isOnline || tripActionMutation.isPending}
                      onClick={() =>
                        tripActionMutation.mutate({
                          tripId: trip.tripId,
                          action: 'pickup',
                          rev: trip.revision ?? 1,
                        })
                      }
                    >
                      {t('v2.btn.confirmPickup')}
                    </button>
                  )}

                  {isVolunteer && isMine && awaitingAck && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      disabled={!isOnline || tripActionMutation.isPending}
                      onClick={() =>
                        tripActionMutation.mutate({
                          tripId: trip.tripId,
                          action: 'acknowledge',
                          rev: trip.instructionRevision ?? trip.revision ?? 1,
                        })
                      }
                    >
                      {t('vol.confirmUpdatedBtn')}
                    </button>
                  )}

                  {isCoordinator && isClaimed && (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={!isOnline || tripActionMutation.isPending}
                      onClick={() =>
                        tripActionMutation.mutate({
                          tripId: trip.tripId,
                          action: 'release',
                          rev: trip.revision ?? 1,
                        })
                      }
                    >
                      {t('org.disp.releaseExpiredBtn')}
                    </button>
                  )}
                </div>

                {/* Volunteer delivery report + offline draft */}
                {isVolunteer && isMine && isInTransit && (
                  <div className="custom-setup" style={{ borderTop: '1px solid var(--rule)', paddingTop: 10 }}>
                    <strong>{t('org.disp.deliveryReportHeading')}</strong>
                    {getDeliverLines(trip).map((dl, idx) => (
                      <div key={dl.variant} className="site-input-row">
                        <span>{t(`org.variant.${dl.variant}`)}</span>
                        <label>
                          {t('org.disp.deliveredLabel')}
                          <input
                            type="number"
                            min={0}
                            value={dl.delivered}
                            onChange={(e) => {
                              const next = getDeliverLines(trip).map((item, i) =>
                                i === idx ? { ...item, delivered: Number(e.target.value) } : item,
                              );
                              setDeliverDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                            }}
                          />
                        </label>
                        <label>
                          {t('org.disp.returnedLabel')}
                          <input
                            type="number"
                            min={0}
                            value={dl.returned}
                            onChange={(e) => {
                              const next = getDeliverLines(trip).map((item, i) =>
                                i === idx ? { ...item, returned: Number(e.target.value) } : item,
                              );
                              setDeliverDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                            }}
                          />
                        </label>
                        <label>
                          {t('org.disp.damagedLabel')}
                          <input
                            type="number"
                            min={0}
                            value={dl.damaged}
                            onChange={(e) => {
                              const next = getDeliverLines(trip).map((item, i) =>
                                i === idx ? { ...item, damaged: Number(e.target.value) } : item,
                              );
                              setDeliverDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                            }}
                          />
                        </label>
                      </div>
                    ))}
                    <div className="btn-row">
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => handleSaveOfflineDraft(trip)}
                      >
                        {t('org.disp.saveDraftBtn')}
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={
                          !isOnline ||
                          awaitingAck ||
                          Boolean(needsReviewTrips[trip.tripId]) ||
                          deliverMutation.isPending
                        }
                        onClick={() => deliverMutation.mutate(trip)}
                      >
                        {t('org.disp.submitDeliveryBtn')}
                      </button>
                    </div>
                  </div>
                )}

                {/* Shelter receipt confirmation */}
                {canReceipt && (
                  <div className="custom-setup" style={{ borderTop: '1px solid var(--rule)', paddingTop: 10 }}>
                    <strong>{t('org.disp.receiptHeading')}</strong>
                    {trip.lines.map((l, idx) => {
                      const rl = getReceiptLines(trip)[idx]!;
                      return (
                        <div key={l.variant} className="site-input-row">
                          <span>{t(`org.variant.${l.variant}`)}</span>
                          <label>
                            {t('org.req.colAccepted')}
                            <input
                              type="number"
                              min={0}
                              value={rl.accepted}
                              onChange={(e) => {
                                const next = getReceiptLines(trip).map((item, i) =>
                                  i === idx ? { ...item, accepted: Number(e.target.value) } : item,
                                );
                                setReceiptDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                          <label>
                            {t('org.disp.damagedLabel')}
                            <input
                              type="number"
                              min={0}
                              value={rl.damaged}
                              onChange={(e) => {
                                const next = getReceiptLines(trip).map((item, i) =>
                                  i === idx ? { ...item, damaged: Number(e.target.value) } : item,
                                );
                                setReceiptDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                          <label>
                            {t('org.disp.refusedLabel')}
                            <input
                              type="number"
                              min={0}
                              value={rl.refused}
                              onChange={(e) => {
                                const next = getReceiptLines(trip).map((item, i) =>
                                  i === idx ? { ...item, refused: Number(e.target.value) } : item,
                                );
                                setReceiptDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                        </div>
                      );
                    })}
                    <div className="btn-row">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={!isOnline || receiptMutation.isPending}
                        onClick={() => receiptMutation.mutate(trip)}
                      >
                        {t('org.disp.confirmReceiptBtn')}
                      </button>
                    </div>
                  </div>
                )}

                {/* Return & discrepancy reconciliation */}
                {canReconcile && (
                  <div className="custom-setup" style={{ borderTop: '1px solid var(--rule)', paddingTop: 10 }}>
                    <strong>{t('org.disp.reconcileHeading')}</strong>
                    {trip.lines.map((l, idx) => {
                      const rec = getReconcileLines(trip)[idx]!;
                      return (
                        <div key={l.variant} className="site-input-row">
                          <span>{t(`org.variant.${l.variant}`)}</span>
                          <label>
                            {t('org.disp.returnedUsableLabel')}
                            <input
                              type="number"
                              min={0}
                              value={rec.returnedUsable}
                              onChange={(e) => {
                                const next = getReconcileLines(trip).map((item, i) =>
                                  i === idx
                                    ? { ...item, returnedUsable: Number(e.target.value) }
                                    : item,
                                );
                                setReconcileDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                          <label>
                            {t('org.inv.colQuarantined')}
                            <input
                              type="number"
                              min={0}
                              value={rec.quarantined}
                              onChange={(e) => {
                                const next = getReconcileLines(trip).map((item, i) =>
                                  i === idx
                                    ? { ...item, quarantined: Number(e.target.value) }
                                    : item,
                                );
                                setReconcileDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                          <label>
                            {t('org.inv.colWrittenOff')}
                            <input
                              type="number"
                              min={0}
                              value={rec.writtenOff}
                              onChange={(e) => {
                                const next = getReconcileLines(trip).map((item, i) =>
                                  i === idx
                                    ? { ...item, writtenOff: Number(e.target.value) }
                                    : item,
                                );
                                setReconcileDrafts((prev) => ({ ...prev, [trip.tripId]: next }));
                              }}
                            />
                          </label>
                        </div>
                      );
                    })}
                    <div className="btn-row">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={!isOnline || reconcileMutation.isPending}
                        onClick={() => reconcileMutation.mutate(trip)}
                      >
                        {t('org.disp.reconcileBtn')}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </article>
          );
        })
      )}
    </section>
  );
}
