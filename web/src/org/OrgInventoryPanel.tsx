import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { getOrgBearerToken } from './firebaseAuth';
import { orgClient } from './orgClient';
import type {
  IntakeCondition,
  LocationKind,
  OrgRole,
  OrgVariant,
} from './orgTypes';

export const ORG_VARIANTS: readonly OrgVariant[] = [
  'blanket',
  'jacket:S',
  'jacket:M',
  'jacket:L',
  'hygiene_kit:pack5',
];

const INTAKE_CONDITIONS: readonly IntakeCondition[] = ['new', 'good', 'damaged'];

interface OrgInventoryPanelProps {
  uid: string;
  orgId: string;
  role: OrgRole;
  locationIds?: string[];
}

export function OrgInventoryPanel({
  uid,
  orgId,
  role,
  locationIds,
}: OrgInventoryPanelProps) {
  const { t } = useLocale();
  const queryClient = useQueryClient();

  const canCreateLocation = role === 'organizer' || role === 'coordinator';
  const canRecordIntake = role === 'organizer' || role === 'coordinator' || role === 'intake';

  const [locName, setLocName] = useState('');
  const [locKind, setLocKind] = useState<LocationKind>('hub');
  const [locHours, setLocHours] = useState('');
  const [locLat, setLocLat] = useState('');
  const [locLon, setLocLon] = useState('');

  const [intakeLocationId, setIntakeLocationId] = useState('');
  const [intakeVariant, setIntakeVariant] = useState<OrgVariant>('blanket');
  const [intakeQty, setIntakeQty] = useState('10');
  const [intakeCondition, setIntakeCondition] = useState<IntakeCondition>('good');
  const [intakeNotes, setIntakeNotes] = useState('');

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const createLocKeyRef = useRef<{ sig: string; key: string } | null>(null);
  const intakeKeyRef = useRef<{ sig: string; key: string } | null>(null);

  const locationsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'locations'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listLocations(token, orgId, signal);
    },
  });

  const inventoryQuery = useQuery({
    queryKey: ['org', uid, orgId, 'inventory'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.listInventory(token, orgId, signal);
    },
  });

  const locations = locationsQuery.data?.locations ?? [];
  const balances = inventoryQuery.data?.balances ?? [];
  const locationMap = new Map(locations.map((l) => [l.locationId, l]));

  const scopedHubs = locations.filter(
    (l) => !locationIds || locationIds.length === 0 || locationIds.includes(l.locationId),
  );
  const effectiveIntakeLocationId =
    intakeLocationId && scopedHubs.some((l) => l.locationId === intakeLocationId)
      ? intakeLocationId
      : (scopedHubs[0]?.locationId ?? '');

  const createLocationMutation = useMutation({
    mutationFn: async () => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const parsedLat = locLat.trim() ? Number(locLat.trim()) : undefined;
      const parsedLon = locLon.trim() ? Number(locLon.trim()) : undefined;
      const body = {
        name: locName.trim(),
        type: locKind,
        openHours: locHours.trim() || '00:00-23:59',
        ...(parsedLat !== undefined && Number.isFinite(parsedLat) ? { lat: parsedLat } : {}),
        ...(parsedLon !== undefined && Number.isFinite(parsedLon) ? { lon: parsedLon } : {}),
      };
      const sig = JSON.stringify(body);
      const existing = createLocKeyRef.current;
      const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
      createLocKeyRef.current = { sig, key };
      return orgClient.createLocation(token, orgId, body, key);
    },
    onSuccess: async (res) => {
      createLocKeyRef.current = null;
      setLocName('');
      setLocHours('');
      setLocLat('');
      setLocLon('');
      setErrorMsg(null);
      setStatusMsg(t('org.inv.msg.locCreated', { name: res.location.name }));
      await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'locations'] });
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        createLocKeyRef.current = null;
      }
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    },
  });

  const intakeMutation = useMutation({
    mutationFn: async () => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const qty = Number(intakeQty);
      if (!Number.isInteger(qty) || qty < 1) {
        throw new Error(t('org.inv.err.invalidQty'));
      }
      if (!effectiveIntakeLocationId) {
        throw new Error(t('org.inv.err.selectLocation'));
      }
      const body = {
        variant: intakeVariant,
        quantity: qty,
        condition: intakeCondition,
        ...(intakeNotes.trim() ? { notes: intakeNotes.trim() } : {}),
      };
      const sig = `${effectiveIntakeLocationId}:${JSON.stringify(body)}`;
      const existing = intakeKeyRef.current;
      const key = existing && existing.sig === sig ? existing.key : crypto.randomUUID();
      intakeKeyRef.current = { sig, key };
      return orgClient.recordIntake(token, orgId, effectiveIntakeLocationId, body, key);
    },
    onSuccess: async () => {
      intakeKeyRef.current = null;
      setIntakeNotes('');
      setErrorMsg(null);
      setStatusMsg(t('org.inv.msg.intakeRecorded'));
      await queryClient.invalidateQueries({ queryKey: ['org', uid, orgId, 'inventory'] });
    },
    onError: (err) => {
      if (err instanceof ApiError && !err.isUncertainOutcome) {
        intakeKeyRef.current = null;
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

  return (
    <section className="card" aria-labelledby="org-inv-heading">
      <h2 id="org-inv-heading">{t('org.inv.heading')}</h2>

      <div className="sr-live" role="status" aria-live="polite">
        {statusMsg ?? ''}
      </div>

      {errorMsg && (
        <div className="alert alert-error" role="alert">
          {errorMsg}
        </div>
      )}

      <div className="links-grid">
        {canCreateLocation && (
          <form
            className="link-card"
            onSubmit={(e) => {
              e.preventDefault();
              if (locName.trim()) createLocationMutation.mutate();
            }}
          >
            <h3>{t('org.inv.addLocHeading')}</h3>
            <label htmlFor="org-loc-name">{t('org.inv.locNameLabel')}</label>
            <input
              id="org-loc-name"
              type="text"
              required
              value={locName}
              onChange={(e) => setLocName(e.target.value)}
            />
            <label htmlFor="org-loc-kind">{t('org.inv.locKindLabel')}</label>
            <select
              id="org-loc-kind"
              value={locKind}
              onChange={(e) => setLocKind(e.target.value as LocationKind)}
            >
              <option value="hub">{t('org.inv.kind.hub')}</option>
              <option value="shelter">{t('org.inv.kind.shelter')}</option>
            </select>
            <label htmlFor="org-loc-hours">{t('org.inv.openHoursLabel')}</label>
            <input
              id="org-loc-hours"
              type="text"
              value={locHours}
              onChange={(e) => setLocHours(e.target.value)}
              placeholder="18:00-06:00"
            />
            <div className="policy-grid">
              <label htmlFor="org-loc-lat">
                {t('org.inv.latLabel')}
                <input
                  id="org-loc-lat"
                  type="number"
                  step="any"
                  value={locLat}
                  onChange={(e) => setLocLat(e.target.value)}
                />
              </label>
              <label htmlFor="org-loc-lon">
                {t('org.inv.lonLabel')}
                <input
                  id="org-loc-lon"
                  type="number"
                  step="any"
                  value={locLon}
                  onChange={(e) => setLocLon(e.target.value)}
                />
              </label>
            </div>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={createLocationMutation.isPending}
            >
              {t('org.inv.addLocBtn')}
            </button>
          </form>
        )}

        {canRecordIntake && (
          <form
            className="link-card"
            onSubmit={(e) => {
              e.preventDefault();
              intakeMutation.mutate();
            }}
          >
            <h3>{t('org.inv.intakeHeading')}</h3>
            <label htmlFor="org-intake-loc">{t('org.inv.locationLabel')}</label>
            <select
              id="org-intake-loc"
              value={effectiveIntakeLocationId}
              onChange={(e) => setIntakeLocationId(e.target.value)}
            >
              {scopedHubs.map((l) => (
                <option key={l.locationId} value={l.locationId}>
                  {l.name} ({l.type})
                </option>
              ))}
            </select>
            <label htmlFor="org-intake-var">{t('org.variantLabel')}</label>
            <select
              id="org-intake-var"
              value={intakeVariant}
              onChange={(e) => setIntakeVariant(e.target.value as OrgVariant)}
            >
              {ORG_VARIANTS.map((v) => (
                <option key={v} value={v}>
                  {t(`org.variant.${v}`)}
                </option>
              ))}
            </select>
            <div className="policy-grid">
              <label htmlFor="org-intake-qty">
                {t('org.quantityLabel')}
                <input
                  id="org-intake-qty"
                  type="number"
                  min={1}
                  required
                  value={intakeQty}
                  onChange={(e) => setIntakeQty(e.target.value)}
                />
              </label>
              <label htmlFor="org-intake-cond">
                {t('org.inv.conditionLabel')}
                <select
                  id="org-intake-cond"
                  value={intakeCondition}
                  onChange={(e) => setIntakeCondition(e.target.value as IntakeCondition)}
                >
                  {INTAKE_CONDITIONS.map((c) => (
                    <option key={c} value={c}>
                      {t(`org.inv.cond.${c}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label htmlFor="org-intake-notes">{t('org.inv.notesLabel')}</label>
            <input
              id="org-intake-notes"
              type="text"
              value={intakeNotes}
              onChange={(e) => setIntakeNotes(e.target.value)}
            />
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={intakeMutation.isPending || scopedHubs.length === 0}
            >
              {t('org.inv.recordIntakeBtn')}
            </button>
          </form>
        )}
      </div>

      <h3 style={{ marginTop: 20 }}>{t('org.inv.balancesHeading')}</h3>
      <div className="v1-table-wrap">
        <table className="v1-site-table">
          <thead>
            <tr>
              <th scope="col">{t('org.inv.locationLabel')}</th>
              <th scope="col">{t('org.variantLabel')}</th>
              <th scope="col" className="num">{t('org.inv.colUsable')}</th>
              <th scope="col" className="num">{t('org.inv.colReserved')}</th>
              <th scope="col" className="num">{t('org.inv.colInTransit')}</th>
              <th scope="col" className="num">{t('org.inv.colQuarantined')}</th>
              <th scope="col" className="num">{t('org.inv.colWrittenOff')}</th>
            </tr>
          </thead>
          <tbody>
            {balances.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  {t('org.inv.emptyBalances')}
                </td>
              </tr>
            ) : (
              balances.map((b) => (
                <tr key={`${b.locationId}:${b.variant}`}>
                  <td>{locationMap.get(b.locationId)?.name ?? b.locationId}</td>
                  <td>{t(`org.variant.${b.variant}`)}</td>
                  <td className="num">{b.usable}</td>
                  <td className="num">{b.reserved}</td>
                  <td className="num">{b.inTransit}</td>
                  <td className="num">{b.quarantined}</td>
                  <td className="num">{b.writtenOff}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
