import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ApiError } from '../api/client';
import { triggerBrowserDownload } from '../features/export/exportLoader';
import { formatApiErrorBanner } from '../i18n/errors';
import { useLocale } from '../i18n/locale';
import { getOrgBearerToken } from './firebaseAuth';
import { orgClient } from './orgClient';
import type { OrgExceptionItem } from './orgTypes';

export type OrgWorkspaceTab =
  | 'inventory'
  | 'requests'
  | 'trips'
  | 'dispatch'
  | 'handover'
  | 'members';

interface OrgHandoverPanelProps {
  uid: string;
  orgId: string;
  onJumpToTab: (tab: OrgWorkspaceTab) => void;
}

export function OrgHandoverPanel({ uid, orgId, onJumpToTab }: OrgHandoverPanelProps) {
  const { t } = useLocale();
  const [exporting, setExporting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const exceptionsQuery = useQuery({
    queryKey: ['org', uid, orgId, 'exceptions'],
    queryFn: async ({ signal }) => {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      return orgClient.getExceptions(token, orgId, signal);
    },
  });

  const handleDownloadHandover = async () => {
    setExporting(true);
    setErrorMsg(null);
    try {
      const token = await getOrgBearerToken();
      if (!token) throw new ApiError({ status: 401, code: 'UNAUTHENTICATED', message: 'Not signed in' });
      const data = await orgClient.getHandoverExport(token, orgId);
      const filename = `niyojan-org-${orgId}-shift-handover.json`;
      triggerBrowserDownload(
        filename,
        `${JSON.stringify(data, null, 2)}\n`,
        'application/json;charset=utf-8',
      );
      setStatusMsg(t('org.hand.msg.exported'));
    } catch (err) {
      setErrorMsg(formatApiErrorBanner(err, t, 'org.err.actionFailed'));
    } finally {
      setExporting(false);
    }
  };

  const ex = exceptionsQuery.data;
  const groups: Array<{
    key: keyof NonNullable<typeof ex>;
    label: string;
    items: OrgExceptionItem[];
    jumpTab: OrgWorkspaceTab;
  }> = ex
    ? [
        {
          key: 'urgentUnmetDemand',
          label: t('org.hand.ex.urgentUnmet'),
          items: ex.urgentUnmetDemand,
          jumpTab: 'requests',
        },
        {
          key: 'expiringClaims',
          label: t('org.hand.ex.expiringClaims'),
          items: ex.expiringClaims,
          jumpTab: 'dispatch',
        },
        {
          key: 'overdueTrips',
          label: t('org.hand.ex.overdueTrips'),
          items: ex.overdueTrips,
          jumpTab: 'dispatch',
        },
        {
          key: 'unacknowledgedChanges',
          label: t('org.hand.ex.unackChanges'),
          items: ex.unacknowledgedChanges,
          jumpTab: 'dispatch',
        },
        {
          key: 'disputedReceipts',
          label: t('org.hand.ex.disputedReceipts'),
          items: ex.disputedReceipts,
          jumpTab: 'dispatch',
        },
      ]
    : [];

  return (
    <section className="card" aria-labelledby="org-handover-heading">
      <div className="section-header">
        <h2 id="org-handover-heading">{t('org.hand.heading')}</h2>
        <div className="btn-row">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void exceptionsQuery.refetch()}
          >
            {t('v2.refreshTasksBtn')}
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={exporting}
            onClick={() => void handleDownloadHandover()}
          >
            {t('org.hand.exportBtn')}
          </button>
        </div>
      </div>

      <div className="sr-live" role="status" aria-live="polite">
        {statusMsg ?? ''}
      </div>

      {errorMsg && (
        <div className="alert alert-error" role="alert">
          {errorMsg}
        </div>
      )}

      {exceptionsQuery.isLoading ? (
        <p className="muted">{t('org.hand.loading')}</p>
      ) : (
        groups.map((g) => (
          <article key={g.key} className="v1-ledger-group">
            <div className="v1-ledger-group-head">
              <span>
                <strong>{g.label}</strong> ({g.items.length})
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => onJumpToTab(g.jumpTab)}
              >
                {t('org.hand.openTabBtn')}
              </button>
            </div>
            {g.items.length === 0 ? (
              <p className="muted" style={{ padding: '8px 12px', margin: 0 }}>
                {t('org.hand.none')}
              </p>
            ) : (
              <ul className="completed-list" style={{ padding: '8px 28px' }}>
                {g.items.map((item, idx) => (
                  <li key={`${g.key}-${item.targetId}-${idx}`}>
                    <strong>{item.targetId}</strong>: {item.reason} — <em>{item.nextAction}</em>
                  </li>
                ))}
              </ul>
            )}
          </article>
        ))
      )}
    </section>
  );
}
