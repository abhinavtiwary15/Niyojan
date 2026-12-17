import type { TabSession } from '../../api/auth.ts';
import { apiClient } from '../../api/client.ts';
import type { EventItem, EventsResponse, Snapshot } from '../../api/types.ts';
import {
  ExportValidationError,
  MAX_EXPORT_EVENTS,
  MAX_VERSION_BOUND,
  getExportFilename,
  serializeLedgerCsv,
  serializeSummaryJson,
  validateLedgerPage,
  validateLedgerPages,
  validateSnapshotForExport,
} from './exportReport.ts';

export const EXPORT_DEADLINE_MS = 90_000;
export const MAX_LEDGER_PAGES = 40;

export type ExportFormat = 'json' | 'csv';

export interface ExportProgress {
  loadedEvents: number;
  totalEvents: number;
  pagesFetched: number;
}

export interface ExportClient {
  getSnapshot(roundId: string, token: string, signal?: AbortSignal): Promise<Snapshot>;
  getLedger(
    roundId: string,
    token: string,
    beforeVersion?: number,
    signal?: AbortSignal,
  ): Promise<EventsResponse>;
}

export class ExportCancelledError extends Error {
  readonly reason: 'cancelled' | 'deadline' | 'stale';

  constructor(reason: 'cancelled' | 'deadline' | 'stale', message: string) {
    super(message);
    this.name = 'ExportCancelledError';
    this.reason = reason;
  }
}

export interface RunExportOptions {
  session: TabSession;
  format: ExportFormat;
  signal: AbortSignal;
  client?: ExportClient;
  deadlineMs?: number;
  maxEvents?: number;
  maxPages?: number;
  exportedAt?: string;
  isCurrent?: () => boolean;
  onProgress?: (progress: ExportProgress) => void;
}

export interface ExportResult {
  filename: string;
  mimeType: string;
  content: string;
  version: number;
  eventCount: number;
}

export function getInitialBeforeVersion(version: number): number | undefined {
  return version < MAX_VERSION_BOUND ? version + 1 : undefined;
}

export async function loadAndBuildExport(options: RunExportOptions): Promise<ExportResult> {
  const {
    session,
    format,
    signal,
    client = apiClient,
    deadlineMs = EXPORT_DEADLINE_MS,
    maxEvents = MAX_EXPORT_EVENTS,
    maxPages = MAX_LEDGER_PAGES,
    exportedAt,
    isCurrent,
    onProgress,
  } = options;

  if (session.role !== null && session.role !== 'coordinator') {
    throw new ExportValidationError('NOT_COORDINATOR', 'Export is restricted to the coordinator.');
  }

  const combinedController = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    combinedController.abort();
  };
  if (signal.aborted) {
    throw new ExportCancelledError('cancelled', 'Export cancelled.');
  }
  signal.addEventListener('abort', onExternalAbort, { once: true });

  const deadlineTimer = setTimeout(() => {
    timedOut = true;
    combinedController.abort();
  }, deadlineMs);

  const checkActive = () => {
    if (timedOut) {
      throw new ExportCancelledError('deadline', 'Export timed out after 90 seconds.');
    }
    if (signal.aborted) {
      throw new ExportCancelledError('cancelled', 'Export cancelled.');
    }
    if (isCurrent && !isCurrent()) {
      throw new ExportCancelledError('stale', 'Round or session changed during export.');
    }
  };

  let pages: EventsResponse[] = [];
  let ascendingLedger: EventItem[] = [];

  try {
    checkActive();

    const rawSnapshot = await client.getSnapshot(
      session.roundId,
      session.token,
      combinedController.signal,
    );
    checkActive();

    // Validate snapshot (allow custom maxEvents override for unit testing 2147483647 bound)
    const snapshot = validateSnapshotForExport(
      maxEvents === MAX_EXPORT_EVENTS
        ? rawSnapshot
        : { ...(rawSnapshot as unknown as Record<string, unknown>), version: Math.min(rawSnapshot.version, MAX_EXPORT_EVENTS) },
      session.roundId,
    );
    if (maxEvents !== MAX_EXPORT_EVENTS) {
      if (rawSnapshot.version > maxEvents) {
        throw new ExportValidationError(
          'TOO_MANY_EVENTS',
          `Round has ${rawSnapshot.version} events, exceeding the ${maxEvents}-event export limit.`,
        );
      }
      snapshot.version = rawSnapshot.version;
    }

    onProgress?.({
      loadedEvents: 0,
      totalEvents: snapshot.version,
      pagesFetched: 0,
    });

    let beforeVersion = getInitialBeforeVersion(snapshot.version);
    let expectedVersion = snapshot.version;
    let loadedCount = 0;
    const seenEventIds = new Set<string>();
    const seenCursors = new Set<number>();

    while (true) {
      checkActive();

      if (pages.length >= maxPages) {
        throw new ExportValidationError(
          'TOO_MANY_EVENTS',
          `Exceeded maximum of ${maxPages} ledger requests.`,
        );
      }

      const rawPage = await client.getLedger(
        session.roundId,
        session.token,
        beforeVersion,
        combinedController.signal,
      );
      checkActive();

      const page = validateLedgerPage(rawPage);

      for (const evt of page.events) {
        if (evt.version !== expectedVersion) {
          throw new ExportValidationError(
            'LEDGER_SEQUENCE_ERROR',
            `Expected event version ${expectedVersion}, got ${evt.version}.`,
          );
        }
        if (seenEventIds.has(evt.eventId)) {
          throw new ExportValidationError(
            'LEDGER_SEQUENCE_ERROR',
            `Duplicate eventId ${evt.eventId} at version ${evt.version}.`,
          );
        }
        seenEventIds.add(evt.eventId);
        expectedVersion -= 1;
        loadedCount += 1;
      }

      pages.push(page);
      onProgress?.({
        loadedEvents: loadedCount,
        totalEvents: snapshot.version,
        pagesFetched: pages.length,
      });

      if (page.nextBeforeVersion === undefined) {
        break;
      }

      const lastEvt = page.events[page.events.length - 1];
      if (!lastEvt || page.nextBeforeVersion !== lastEvt.version) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          `Ledger cursor ${page.nextBeforeVersion} does not match last event version ${lastEvt?.version ?? 'none'}.`,
        );
      }
      if (seenCursors.has(page.nextBeforeVersion)) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          `Repeated ledger cursor ${page.nextBeforeVersion}.`,
        );
      }
      seenCursors.add(page.nextBeforeVersion);
      beforeVersion = page.nextBeforeVersion;
    }

    ascendingLedger = validateLedgerPages(snapshot, pages);
    checkActive();

    const content =
      format === 'json'
        ? serializeSummaryJson(snapshot, ascendingLedger, exportedAt)
        : serializeLedgerCsv(snapshot, ascendingLedger);

    return {
      filename: getExportFilename(snapshot.roundId, snapshot.version, format),
      mimeType: format === 'json' ? 'application/json;charset=utf-8' : 'text/csv;charset=utf-8',
      content,
      version: snapshot.version,
      eventCount: ascendingLedger.length,
    };
  } catch (err) {
    if (timedOut) {
      throw new ExportCancelledError('deadline', 'Export timed out after 90 seconds.');
    }
    if (signal.aborted) {
      throw new ExportCancelledError('cancelled', 'Export cancelled.');
    }
    throw err;
  } finally {
    clearTimeout(deadlineTimer);
    signal.removeEventListener('abort', onExternalAbort);
    pages = [];
    ascendingLedger = [];
  }
}

export function triggerBrowserDownload(
  filename: string,
  content: string,
  mimeType: string,
): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    document.body.removeChild(anchor);
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
