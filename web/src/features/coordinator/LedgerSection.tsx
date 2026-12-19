import { Alert } from '@/components/ui/alert';
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from '@/components/ui/table';
import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import type { TabSession } from '../../api/auth';
import type { EventItem, EventMovement, Snapshot } from '../../api/types';
import { ApiError } from '../../api/client';
import { roundQueryKeys, useLedgerQuery } from '../../api/queries';
import { formatApiErrorBanner, getApiErrorMessage } from '../../i18n/errors';
import { useLocale } from '../../i18n/locale';
import { formatIstDateTime, formatUnitsAndPacks, type ResourceKind } from '../../ui/format';
import {
  ExportCancelledError,
  loadAndBuildExport,
  triggerBrowserDownload,
  type ExportFormat,
  type ExportProgress,
} from '../export/exportLoader';
import { ExportValidationError } from '../export/exportReport';

interface LedgerSectionProps {
  session: TabSession;
  snapshot: Snapshot;
  newestGroupRef?: React.RefObject<HTMLDivElement>;
}

type ExportUiState =
  | { status: 'idle' }
  | { status: 'running'; format: ExportFormat; progress: ExportProgress | null }
  | { status: 'done'; version: number; eventCount: number }
  | { status: 'cancelled' }
  | { status: 'error'; message: string };

export function LedgerSection({ session, snapshot, newestGroupRef }: LedgerSectionProps) {
  const { locale, t } = useLocale();
  const queryClient = useQueryClient();
  const ledgerQuery = useLedgerQuery(session, true);
  const events = ledgerQuery.data?.pages.flatMap((page) => page.events) ?? [];
  const snapMeta = snapshot as Snapshot & { resourceType?: ResourceKind; packSize?: number };
  const resourceType: ResourceKind = snapMeta.resourceType === 'hygiene_kits' ? 'hygiene_kits' : 'blankets';
  const packSize = typeof snapMeta.packSize === 'number' && snapMeta.packSize > 1 ? snapMeta.packSize : 1;

  const [exportState, setExportState] = useState<ExportUiState>({ status: 'idle' });
  const activeSessionRef = useRef({ roundId: session.roundId, role: session.role });
  const abortControllerRef = useRef<AbortController | null>(null);
  const inFlightRef = useRef(false);

  activeSessionRef.current = { roundId: session.roundId, role: session.role };

  useEffect(() => {
    setExportState({ status: 'idle' });
    return () => {
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
      inFlightRef.current = false;
    };
  }, [session.roundId, session.role]);

  const handleCancelExport = () => {
    abortControllerRef.current?.abort();
  };

  const handleStartExport = async (format: ExportFormat) => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;

    const controller = new AbortController();
    abortControllerRef.current = controller;
    const startedRoundId = session.roundId;
    const startedRole = session.role;

    setExportState({ status: 'running', format, progress: null });

    try {
      const result = await loadAndBuildExport({
        session,
        format,
        signal: controller.signal,
        isCurrent: () =>
          activeSessionRef.current.roundId === startedRoundId &&
          activeSessionRef.current.role === startedRole,
        onProgress: (progress) => {
          setExportState({ status: 'running', format, progress });
        },
      });

      if (
        controller.signal.aborted ||
        activeSessionRef.current.roundId !== startedRoundId ||
        activeSessionRef.current.role !== startedRole
      ) {
        return;
      }

      triggerBrowserDownload(result.filename, result.content, result.mimeType);
      setExportState({
        status: 'done',
        version: result.version,
        eventCount: result.eventCount,
      });
    } catch (err) {
      if (err instanceof ExportCancelledError) {
        if (err.reason === 'deadline') {
          setExportState({ status: 'error', message: t('export.deadline') });
        } else if (err.reason === 'cancelled') {
          setExportState({ status: 'cancelled' });
        }
        return;
      }

      if (err instanceof ExportValidationError) {
        const message =
          err.code === 'TOO_MANY_EVENTS'
            ? t('export.tooManyEvents')
            : t('export.validationFailed', { code: err.code });
        setExportState({ status: 'error', message });
        return;
      }

      if (err instanceof ApiError && err.isTerminalAuthOrRound) {
        void queryClient.invalidateQueries({
          queryKey: roundQueryKeys.snapshot(session.roundId, session.role),
        });
      }

      setExportState({
        status: 'error',
        message: formatApiErrorBanner(err, t, 'export.failed'),
      });
    } finally {
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      inFlightRef.current = false;
    }
  };

  const isExporting = exportState.status === 'running';
  const balanceSummary = t('v1.ledger.currentBalance', {
    reserved: snapshot.stock.reserved,
    available: snapshot.stock.available,
    inTransit: snapshot.stock.inTransit,
    delivered: snapshot.stock.delivered,
    received: snapshot.stock.received,
  });

  return (
    <section id="ledger" tabIndex={-1} className="v1-section" aria-labelledby="ledger-heading">
      <div className="v1-section-head">
        <div className="v1-section-title-group">
          <h2 id="ledger-heading" className="v1-section-heading">
            {t('v1.ledger.heading')}
          </h2>
          <span className="v1-total-label tabular-nums">
            {t('v1.ledger.accountedFor', {
              accounted:
                snapshot.stock.available +
                snapshot.stock.reserved +
                snapshot.stock.inTransit +
                snapshot.stock.delivered,
              total: snapshot.stock.received,
            })}
          </span>
        </div>
        <button
          type="button"
          className="v1-btn-secondary"
          onClick={() => ledgerQuery.refetch()}
          disabled={ledgerQuery.isFetching}
        >
          {ledgerQuery.isFetching ? t('ledger.refreshingBtn') : t('ledger.refreshBtn')}
        </button>
      </div>

      <div className="v1-balance-strip tabular-nums">
        <strong>{t('v1.ledger.balanceLabel')}</strong>
        <span>{balanceSummary}</span>
      </div>

      <div className="export-panel" aria-label={t('export.heading')}>
        <div className="export-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleStartExport('json')}
            disabled={isExporting}
          >
            {t('export.jsonBtn')}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void handleStartExport('csv')}
            disabled={isExporting}
          >
            {t('export.csvBtn')}
          </button>
          {isExporting && (
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={handleCancelExport}
            >
              {t('export.cancelBtn')}
            </button>
          )}
        </div>

        <div className="export-status" role="status" aria-live="polite">
          {exportState.status === 'running' && (
            <span className="muted">
              {exportState.progress
                ? t('export.progress', {
                    loaded: exportState.progress.loadedEvents,
                    total: exportState.progress.totalEvents,
                  })
                : t('export.starting')}
            </span>
          )}
          {exportState.status === 'done' && (
            <span className="export-success">
              {t('export.done', {
                version: exportState.version,
                count: exportState.eventCount,
              })}
            </span>
          )}
          {exportState.status === 'cancelled' && (
            <span className="muted">{t('export.cancelled')}</span>
          )}
          {exportState.status === 'error' && (
            <Alert className="alert alert-error" role="alert">{exportState.message}</Alert>
          )}
        </div>
      </div>

      {ledgerQuery.isError && (
        <div className="alert alert-error" role="alert" style={{ marginTop: 12 }}>
          <span>{getApiErrorMessage(ledgerQuery.error, t)}</span>{' '}
          <button
            type="button"
            className="v1-btn-secondary"
            style={{ marginLeft: 8 }}
            onClick={() => void ledgerQuery.refetch()}
          >
            {t('v1.ledger.retryBtn')}
          </button>
        </div>
      )}

      {(() => {
        const approveEvents = events.filter((e) => e.kind === 'APPROVE');

        if (events.length === 0 && !ledgerQuery.isLoading) {
          return (
            <div style={{ marginTop: 12 }}>
              <p className="muted">{t('v1.ledger.emptyMovements')}</p>
            </div>
          );
        }

        const displayGroups: EventItem[] = events;

        return (
          <div style={{ marginTop: 12 }}>
            {approveEvents.length === 0 && !ledgerQuery.isLoading && (
              <p className="muted" style={{ marginBottom: 8 }}>
                {t('v1.ledger.emptyMovements')}
              </p>
            )}

            {displayGroups.map((evt, idx) => {
              const movements: EventMovement[] | null = Array.isArray(evt.movements)
                ? evt.movements
                : null;
              return (
                <div
                  key={evt.eventId}
                  ref={idx === 0 ? newestGroupRef : undefined}
                  tabIndex={idx === 0 ? -1 : undefined}
                  className="v1-ledger-group"
                  data-event={evt.kind}
                >
                  <div className="v1-ledger-group-head">
                    <span>
                      <strong className="ledger-event-name">{t(`event.${evt.kind}`)}</strong>
                      <span className="ledger-event-meta">#{evt.version} · {evt.actor === 'coordinator'
                        ? t('role.coordinator')
                        : t('role.volunteer', { actor: evt.actor === 'v2' ? 'B' : 'A' })}</span>
                    </span>
                    <span className="tabular-nums">{formatIstDateTime(evt.at, locale)}</span>
                  </div>
                  {movements && movements.length > 0 ? (
                    <Table className="v1-ledger-table">
                      <TableHeader>
                        <TableRow>
                          <TableHead scope="col">{t('v1.ledger.colMovement')}</TableHead>
                          <TableHead scope="col">{t('coord.colSite')}</TableHead>
                          <TableHead scope="col" className="num">
                            {resourceType === 'hygiene_kits'
                              ? t('v1.ledger.colKits')
                              : t('v1.ledger.colBlankets')}
                          </TableHead>
                          <TableHead scope="col" className="num">
                            {t('v1.ledger.colAvailableAfter')}
                          </TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {movements.map((m, mIdx) => (
                          <TableRow key={`${evt.eventId}-${mIdx}`}>
                            <TableCell>
                              {m.action === 'RELEASE'
                                ? t('v1.ledger.released')
                                : t('v1.ledger.reserved')}
                            </TableCell>
                            <TableCell>{t('coord.siteLabel', { site: m.site })}</TableCell>
                            <TableCell className="num">
                              {packSize > 1
                                ? formatUnitsAndPacks(m.units, resourceType, packSize, t)
                                : m.units}
                            </TableCell>
                            <TableCell className="num">{m.availableAfter}</TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  ) : (
                    <div style={{ padding: '10px 12px' }}>
                      {evt.kind !== 'CREATE' && <p className="ledger-details">{evt.details}</p>}
                      {evt.kind === 'RETURN' && <p className="muted ledger-return-note">{t('stock.returnNote')}</p>}
                      <div className="ledger-stock" style={{ marginTop: 4 }}>
                        <span>{t('ledger.availShort', { count: evt.stock.available })}</span>
                        <span>{t('ledger.resShort', { count: evt.stock.reserved })}</span>
                        <span>{t('ledger.transitShort', { count: evt.stock.inTransit })}</span>
                        <span>{t('ledger.delivShort', { count: evt.stock.delivered })}</span>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}

          </div>
        );
      })()}

      {ledgerQuery.hasNextPage && (
        <div className="ledger-more">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => ledgerQuery.fetchNextPage()}
            disabled={ledgerQuery.isFetchingNextPage}
          >
            {ledgerQuery.isFetchingNextPage ? t('ledger.loadingOlder') : t('ledger.loadOlder')}
          </button>
        </div>
      )}
    </section>
  );
}
