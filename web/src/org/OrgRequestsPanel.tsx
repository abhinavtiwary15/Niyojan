import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { formatIstDateTime } from '../ui/format';
import { getOrgBearerToken } from './firebaseAuth';
import { ORG_VARIANTS } from './OrgInventoryPanel';
import { orgClient } from './orgClient';
import type {
  OrgRequest,
  OrgRole,
  OrgVariant,
  PickupMatch,
  RequestUrgency,
  TripLineInput,
} from './orgTypes';

export interface TripPrefill {
  hubId: string;
  shelterId: string;
  requestId: string;
  lines: TripLineInput[];
}

interface OrgRequestsPanelProps {
  uid: string;
  orgId: string;
  role: OrgRole;
  shelterId?: string | null;
  onPrefillTrip?: (prefill: TripPrefill) => void;
}

const URGENCIES: readonly RequestUrgency[] = ['low', 'normal', 'high', 'critical'];

export function OrgRequestsPanel({
  uid,
  orgId,
  role,
  shelterId,
  onPrefillTrip,
}: OrgRequestsPanelProps) {
  const { locale, t } = useLocale();
  const queryClient = useQueryClient();

  const [editingRequest, setEditingRequest] = useState<OrgRequest | null>(null);
  const [formShelterId, setFormShelterId] = useState(shelterId ?? '');
  const [urgency, setUrgency] = useState<RequestUrgency>('high');
  const [deliveryWindow, setDeliveryWindow] = useState('');
  const [lines, setLines] = useState<Array<{ variant: OrgVariant; requested: number }>>([
    { variant: 'blanket', requested: 10 },
  ]);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [matchesByRequest, setMatchesByRequest] = useState<Record<string, PickupMatch[]>>({});
  const [matchingRequestId, setMatchingRequestId] = useState<string | null>(null);

  const upsertKeyRef = useRef<{ sig: string; key: string } | null>(null);
  const closeKeyRef = useRef<Record<string, string>>({});

  const requestsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'requests'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listRequests(token, orgId, signal);
    },
  });

  const locationsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'locations'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listLocations(token, orgId, signal);
    },
  });

  const shelters = (locationsQuery.data?.locations ?? []).filter((l) => l.type === 'shelter');
  const requests = requestsQuery.data?.requests ?? [];
  const effectiveShelterId =
    role === 'shelter'
      ? (shelterId ?? '')
      : formShelterId || shelters[0]?.locationId || '';

  const upsertMutation = useMutation({
    mutationFn: async () => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const effectiveWindow = deliveryWindow.trim() || '20:00-23:00 IST';
      if (editingRequest) {
        const body = {
          version: editingRequest.version,
          urgency,
          deliveryWindow: effectiveWindow,
          lines,
        };
        const sig = `edit:${editingRequest.requestId}:${JSON.stringify(body)}`;
        const existing = upsertKeyRef.current;
        const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
        upsertKeyRef.current = { sig, key };
        return orgClient.updateRequest(token, orgId, editingRequest.requestId, body, key);
      }
      const body = {
        shelterId: effectiveShelterId,
        urgency,
        deliveryWindow: effectiveWindow,
        lines,
      };
      const sig = `new:${JSON.stringify(body)}`;
      const existing = upsertKeyRef.current;
      const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
      upsertKeyRef.current = { sig, key };
      return orgClient.createRequest(token, orgId, body, key);
    },
    onSuccess: async () => {
      upsertKeyRef.current = null;
      setEditingRequest(null);
      setDeliveryWindow('');
      setErrorMsg(null);
      setStatusMsg(t('org.req.msg.saved'));
      await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'requests'] });
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        upsertKeyRef.current = null;
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const closeMutation = useMutation({
    mutationFn: async (req: OrgRequest) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const key = closeKeyRef.current[req.requestId] ?? crypto.randomUUID();
      closeKeyRef.current[req.requestId] = key;
      return orgClient.closeRequest(token, orgId, req.requestId, { version: req.version }, key);
    },
    onSuccess: async (_res, req) => {
      delete closeKeyRef.current[req.requestId];
      setErrorMsg(null);
      setStatusMsg(t('org.req.msg.closed'));
      await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'requests'] });
    },
    onError: (err, req) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        delete closeKeyRef.current[req.requestId];
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const handleFindMatches = async (requestId: string) => {
    setMatchingRequestId(requestId);
    setErrorMsg(null);
    try {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const res = await orgClient.getRequestMatches(token, orgId, requestId);
      setMatchesByRequest((prev) => ({ ...prev, [requestId]: res.matches }));
    } catch (err) {
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    } finally {
      setMatchingRequestId(null);
    }
  };

  const startEdit = (req: OrgRequest) => {
    setEditingRequest(req);
    setFormShelterId(req.shelterId);
    setUrgency(req.urgency);
    setDeliveryWindow(req.deliveryWindow ?? '');
    setLines(req.lines.map((l) => ({ variant: l.variant, requested: l.requested })));
  };

  return (
    <section className="card" aria-labelledby="org-req-heading">
      <h2 id="org-req-heading">{t('org.req.heading')}</h2>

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
          upsertMutation.mutate();
        }}
      >
        <h3>{editingRequest ? t('org.req.reviseHeading') : t('org.req.createHeading')}</h3>
        <div className="policy-grid">
          {role !== 'shelter' && !editingRequest && (
            <label htmlFor="org-req-shelter">
              {t('org.shelterIdLabel')}
              {shelters.length > 0 ? (
                <select
                  id="org-req-shelter"
                  value={effectiveShelterId}
                  onChange={(e) => setFormShelterId(e.target.value)}
                >
                  {shelters.map((s) => (
                    <option key={s.locationId} value={s.locationId}>
                      {s.name}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  id="org-req-shelter"
                  type="text"
                  required
                  value={formShelterId}
                  onChange={(e) => setFormShelterId(e.target.value)}
                />
              )}
            </label>
          )}
          <label htmlFor="org-req-urgency">
            {t('org.req.urgencyLabel')}
            <select
              id="org-req-urgency"
              value={urgency}
              onChange={(e) => setUrgency(e.target.value as RequestUrgency)}
            >
              {URGENCIES.map((u) => (
                <option key={u} value={u}>
                  {t(`org.req.urgency.${u === 'normal' ? 'medium' : u}`)}
                </option>
              ))}
            </select>
          </label>
          <label htmlFor="org-req-window">
            {t('org.req.windowLabel')}
            <input
              id="org-req-window"
              type="text"
              value={deliveryWindow}
              onChange={(e) => setDeliveryWindow(e.target.value)}
              placeholder="20:00-23:00 IST"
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
              {t('org.req.colRequested')}
              <input
                type="number"
                min={0}
                value={line.requested}
                onChange={(e) =>
                  setLines((prev) =>
                    prev.map((item, i) =>
                      i === idx ? { ...item, requested: Number(e.target.value) } : item,
                    ),
                  )
                }
              />
            </label>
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
            onClick={() => setLines((prev) => [...prev, { variant: 'jacket:M', requested: 4 }])}
          >
            {t('org.addLineBtn')}
          </button>
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            disabled={upsertMutation.isPending}
          >
            {editingRequest ? t('org.req.updateBtn') : t('org.req.submitBtn')}
          </button>
          {editingRequest && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setEditingRequest(null)}
            >
              {t('coord.cancelBtn')}
            </button>
          )}
        </div>
      </form>

      <div style={{ marginTop: 20 }}>
        {requests.length === 0 ? (
          <p className="muted">{t('org.req.empty')}</p>
        ) : (
          requests.map((req) => (
            <article key={req.requestId} className="v1-ledger-group">
              <div className="v1-ledger-group-head">
                <span>
                  <strong>{req.shelterName || req.shelterId}</strong> ·{' '}
                  {t(`org.req.urgency.${req.urgency === 'normal' ? 'medium' : req.urgency}`)} ·{' '}
                  {req.status}
                  {req.deliveryWindow ? ` · ${req.deliveryWindow}` : ''}
                </span>
                <span>
                  {req.confirmedAt ? formatIstDateTime(req.confirmedAt, locale) : '—'}
                </span>
              </div>
              <table className="v1-ledger-table">
                <thead>
                  <tr>
                    <th scope="col">{t('org.variantLabel')}</th>
                    <th scope="col" className="num">{t('org.req.colRequested')}</th>
                    <th scope="col" className="num">{t('org.req.colCommitted')}</th>
                    <th scope="col" className="num">{t('org.req.colAccepted')}</th>
                    <th scope="col" className="num">{t('org.req.colUnmet')}</th>
                  </tr>
                </thead>
                <tbody>
                  {req.lines.map((l) => (
                    <tr key={l.variant}>
                      <td>{t(`org.variant.${l.variant}`)}</td>
                      <td className="num">{l.requested}</td>
                      <td className="num">{l.committed}</td>
                      <td className="num">{l.accepted}</td>
                      <td className="num">{l.unmet}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {req.status === 'OPEN' && (
                <div className="btn-row" style={{ padding: '8px 12px' }}>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => startEdit(req)}
                  >
                    {t('org.req.reviseBtn')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={matchingRequestId === req.requestId}
                    onClick={() => void handleFindMatches(req.requestId)}
                  >
                    {t('org.match.findBtn')}
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={closeMutation.isPending}
                    onClick={() => closeMutation.mutate(req)}
                  >
                    {t('org.req.closeBtn')}
                  </button>
                </div>
              )}
              {matchesByRequest[req.requestId] && (
                <div style={{ padding: '8px 12px', borderTop: '1px solid var(--rule)' }}>
                  <strong>{t('org.match.resultsHeading')}</strong>
                  {matchesByRequest[req.requestId]!.length === 0 ? (
                    <p className="muted" style={{ margin: '4px 0 0' }}>
                      {t('org.match.empty')}
                    </p>
                  ) : (
                    <ul className="completed-list" style={{ marginTop: 6 }}>
                      {matchesByRequest[req.requestId]!.map((m) => (
                        <li key={m.hubId} style={{ marginBottom: 6 }}>
                          <strong>{m.hubName || m.hubId}</strong>
                          {m.distanceKm !== undefined && m.distanceKm !== null
                            ? ` (${m.distanceKm.toFixed(1)} km)`
                            : ''}
                          {' — '}
                          <span>{m.reason}</span>
                          <div className="muted" style={{ fontSize: 13 }}>
                            {m.fulfillableLines
                              .map((fl) => `${t(`org.variant.${fl.variant}`)}: ${fl.fulfillable}`)
                              .join(' · ')}
                          </div>
                          {onPrefillTrip && (
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              style={{ marginTop: 4 }}
                              onClick={() =>
                                onPrefillTrip({
                                  hubId: m.hubId,
                                  shelterId: req.shelterId,
                                  requestId: req.requestId,
                                  lines: m.fulfillableLines
                                    .filter((fl) => fl.fulfillable > 0)
                                    .map((fl) => ({
                                      variant: fl.variant,
                                      quantity: fl.fulfillable,
                                    })),
                                })
                              }
                            >
                              {t('org.match.prefillBtn')}
                            </button>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </article>
          ))
        )}
      </div>
    </section>
  );
}
