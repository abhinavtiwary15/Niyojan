import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { getOrgBearerToken } from './firebaseAuth';
import { ORG_VARIANTS } from './OrgInventoryPanel';
import type { TripPrefill } from './OrgRequestsPanel';
import { orgClient } from './orgClient';
import type { OrgVariant, TripLineInput } from './orgTypes';

interface OrgTripsPanelProps {
  uid: string;
  orgId: string;
  prefill?: TripPrefill | null;
}

export function OrgTripsPanel({ uid, orgId, prefill }: OrgTripsPanelProps) {
  const { t } = useLocale();
  const queryClient = useQueryClient();

  const [hubId, setHubId] = useState('');
  const [shelterId, setShelterId] = useState('');
  const [requestId, setRequestId] = useState('');
  const [lines, setLines] = useState<TripLineInput[]>([
    { variant: 'blanket', quantity: 8 },
    { variant: 'jacket:M', quantity: 4 },
  ]);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!prefill) return;
    setHubId(prefill.hubId);
    setShelterId(prefill.shelterId);
    setRequestId(prefill.requestId);
    if (prefill.lines.length > 0) {
      setLines(prefill.lines);
    }
  }, [prefill]);

  const createTripKeyRef = useRef<{ sig: string; key: string } | null>(null);
  const cancelTripKeyRef = useRef<Record<string, string>>({});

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

  const locations = locationsQuery.data?.locations ?? [];
  const hubs = locations.filter((l) => l.type === 'hub');
  const shelters = locations.filter((l) => l.type === 'shelter');
  const effectiveFrom = hubId || hubs[0]?.locationId || '';
  const effectiveTo = shelterId || shelters[0]?.locationId || '';
  const trips = tripsQuery.data?.trips ?? [];

  const validateLines = (): string | null => {
    for (const line of lines) {
      if (!Number.isInteger(line.quantity) || line.quantity < 1) {
        return t('org.inv.err.invalidQty');
      }
      if (line.variant === 'hygiene_kit:pack5' && line.quantity % 5 !== 0) {
        return t('org.trip.err.kitMultiple');
      }
      if (line.substitutionOf && !line.substitutionConsentBy?.trim()) {
        return t('org.trip.err.consentRequired');
      }
    }
    return null;
  };

  const createTripMutation = useMutation({
    mutationFn: async () => {
      const validationErr = validateLines();
      if (validationErr) {
        throw new Error(validationErr);
      }
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const cleanedLines: TripLineInput[] = lines.map((l) => ({
        variant: l.variant,
        quantity: l.quantity,
        ...(l.substitutionOf ? { substitutionOf: l.substitutionOf } : {}),
        ...(l.substitutionOf && l.substitutionConsentBy?.trim()
          ? { substitutionConsentBy: l.substitutionConsentBy.trim() }
          : {}),
      }));
      const body = {
        hubId: effectiveFrom,
        shelterId: effectiveTo,
        ...(requestId.trim() ? { requestId: requestId.trim() } : {}),
        lines: cleanedLines,
      };
      const sig = JSON.stringify(body);
      const existing = createTripKeyRef.current;
      const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
      createTripKeyRef.current = { sig, key };
      return orgClient.createTrip(token, orgId, body, key);
    },
    onSuccess: async () => {
      createTripKeyRef.current = null;
      setErrorMsg(null);
      setStatusMsg(t('org.trip.msg.created'));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] }),
      ]);
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        createTripKeyRef.current = null;
      }
      setErrorMsg(
        err instanceof ApiError
          ? formatApiErrorBanner(err, t, 'org.err.actionFailed')
          : err instanceof Error
            ? err.message
            : t('org.err.actionFailed'),
      );
    },
  });

  const cancelTripMutation = useMutation({
    mutationFn: async (tripId: string) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const key = cancelTripKeyRef.current[tripId] ?? crypto.randomUUID();
      cancelTripKeyRef.current[tripId] = key;
      return orgClient.cancelTrip(token, orgId, tripId, key);
    },
    onSuccess: async (_res, tripId) => {
      delete cancelTripKeyRef.current[tripId];
      setErrorMsg(null);
      setStatusMsg(t('org.trip.msg.cancelled'));
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'trips'] }),
        queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] }),
      ]);
    },
    onError: (err, tripId) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete cancelTripKeyRef.current[tripId];
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  return (
    <section className="card" aria-labelledby="org-trips-heading">
      <h2 id="org-trips-heading">{t('org.trip.heading')}</h2>

      <div className="sr-live" role="status" aria-live="polite">
        {statusMsg ?? ''}
      </div>

      {errorMsg && (
        <div className="alert alert-error" role="alert">
          {errorMsg}
        </div>
      )}

      <form
        className="custom-setup"
        onSubmit={(e) => {
          e.preventDefault();
          createTripMutation.mutate();
        }}
      >
        <h3>{t('org.trip.createHeading')}</h3>
        <div className="policy-grid">
          <label htmlFor="org-trip-from">
            {t('org.trip.fromHubLabel')}
            <select
              id="org-trip-from"
              value={effectiveFrom}
              onChange={(e) => setHubId(e.target.value)}
            >
              {hubs.map((h) => (
                <option key={h.locationId} value={h.locationId}>
                  {h.name}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="org-trip-to">
            {t('org.trip.toShelterLabel')}
            <select
              id="org-trip-to"
              value={effectiveTo}
              onChange={(e) => setShelterId(e.target.value)}
            >
              {shelters.map((s) => (
                <option key={s.locationId} value={s.locationId}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="org-trip-req">
            {t('org.trip.requestIdLabel')}
            <input
              id="org-trip-req"
              type="text"
              value={requestId}
              onChange={(e) => setRequestId(e.target.value)}
            />
          </label>
        </div>

        {lines.map((line, idx) => (
          <div key={idx} className="site-input-row">
            <label>
              {t('org.variantLabel')}
              <select
                value={line.variant}
                onChange={(e) =>
                  setLines((prev) =>
                    prev.map((item, i) =>
                      i === idx ? { ...item, variant: e.target.value as OrgVariant } : item,
                    ),
                  )
                }
              >
                {ORG_VARIANTS.map((v) => (
                  <option key={v} value={v}>
                    {t(`org.variant.${v}`)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t('org.quantityLabel')}
              <input
                type="number"
                min={1}
                step={line.variant === 'hygiene_kit:pack5' ? 5 : 1}
                value={line.quantity}
                onChange={(e) =>
                  setLines((prev) =>
                    prev.map((item, i) =>
                      i === idx ? { ...item, quantity: Number(e.target.value) } : item,
                    ),
                  )
                }
              />
            </label>
            <label>
              {t('org.trip.subOfLabel')}
              <select
                value={line.substitutionOf ?? ''}
                onChange={(e) =>
                  setLines((prev) =>
                    prev.map((item, i) =>
                      i === idx
                        ? {
                            ...item,
                            substitutionOf: (e.target.value || undefined) as OrgVariant | undefined,
                          }
                        : item,
                    ),
                  )
                }
              >
                <option value="">{t('org.trip.noneOption')}</option>
                {ORG_VARIANTS.map((v) => (
                  <option key={v} value={v}>
                    {t(`org.variant.${v}`)}
                  </option>
                ))}
              </select>
            </label>
            {line.substitutionOf && (
              <label>
                {t('org.trip.consentByLabel')}
                <input
                  type="text"
                  required
                  value={line.substitutionConsentBy ?? ''}
                  onChange={(e) =>
                    setLines((prev) =>
                      prev.map((item, i) =>
                        i === idx ? { ...item, substitutionConsentBy: e.target.value } : item,
                      ),
                    )
                  }
                />
              </label>
            )}
            <button
              type="button"
              className="btn btn-danger btn-sm"
              disabled={lines.length <= 1}
              onClick={() => setLines((prev) => prev.filter((_, i) => i !== idx))}
            >
              {t('start.removeBtn')}
            </button>
          </div>
        ))}

        <div className="btn-row">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setLines((prev) => [...prev, { variant: 'hygiene_kit:pack5', quantity: 5 }])}
          >
            {t('org.addLineBtn')}
          </button>
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={createTripMutation.isPending || !effectiveFrom || !effectiveTo}
          >
            {t('org.trip.reserveBtn')}
          </button>
        </div>
      </form>

      <div style={{ marginTop: 20 }}>
        {trips.length === 0 ? (
          <p className="muted">{t('org.trip.empty')}</p>
        ) : (
          trips.map((trip) => (
            <article key={trip.tripId} className="v1-ledger-group">
              <div className="v1-ledger-group-head">
                <span>
                  <strong>{trip.tripId.slice(0, 8)}</strong> · {trip.hubName || trip.hubId} →{' '}
                  {trip.shelterName || trip.shelterId} · {trip.status}
                </span>
                {(trip.status === 'RESERVED' || trip.status === 'OPEN') && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={cancelTripMutation.isPending}
                    onClick={() => cancelTripMutation.mutate(trip.tripId)}
                  >
                    {t('org.trip.cancelBtn')}
                  </button>
                )}
              </div>
              <ul className="completed-list" style={{ padding: '8px 28px' }}>
                {trip.lines.map((l, i) => (
                  <li key={`${trip.tripId}-${i}`}>
                    {t(`org.variant.${l.variant}`)}: <strong>{l.quantity}</strong>
                    {l.substitutionOf
                      ? ` (${t('org.trip.subNote', {
                          orig: t(`org.variant.${l.substitutionOf}`),
                          by: l.substitutionConsentBy ?? '—',
                        })})`
                      : ''}
                  </li>
                ))}
              </ul>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
