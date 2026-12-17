import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { TabSession } from '../../api/auth.ts';
import { ApiError } from '../../api/client.ts';
import type { EventItem, EventsResponse, Snapshot } from '../../api/types.ts';
import {
  ExportCancelledError,
  getInitialBeforeVersion,
  loadAndBuildExport,
  type ExportClient,
} from './exportLoader.ts';
import { ExportValidationError, MAX_VERSION_BOUND } from './exportReport.ts';

const ROUND_ID = '11111111-1111-4111-8111-111111111111';
const OTHER_ROUND_ID = '99999999-9999-4999-8999-999999999999';

function makeSession(overrides: Partial<TabSession> = {}): TabSession {
  return {
    roundId: ROUND_ID,
    token: 'coord-secret-token',
    role: 'coordinator',
    expiresAt: '2026-12-17T12:00:00Z',
    ...overrides,
  };
}

function makeSnapshot(version: number, roundId = ROUND_ID): Snapshot {
  return {
    roundId,
    actor: 'coordinator',
    version,
    expiresAt: '2026-12-17T12:00:00Z',
    simulated: true,
    policy: { capacity: null, weights: { 1: 3, 2: 2, 3: 1 } },
    stock: {
      received: 30,
      available: 30,
      reserved: 0,
      inTransit: 0,
      delivered: 0,
    },
    sites: [
      {
        site: 'A',
        need: 10,
        minimum: 5,
        priority: 1,
        confirmedAt: '2026-12-17T00:00:00Z',
        delivered: 0,
      },
    ],
    loads: [],
  };
}

function makeEvent(version: number, overrides: Partial<EventItem> = {}): EventItem {
  const hex = version.toString(16).padStart(12, '0');
  return {
    eventId: `33333333-3333-4333-8333-${hex}`,
    version,
    at: '2026-12-17T00:00:00Z',
    actor: 'coordinator',
    kind: version === 1 ? 'CREATE' : 'EDIT',
    subject: 'A',
    details: `Event ${version}`,
    stock: { received: 30, available: 30, reserved: 0, inTransit: 0, delivered: 0 },
    ...overrides,
  };
}

function makePagedClient(
  totalEvents: number,
  options: {
    pageSize?: number;
    snapshotVersion?: number;
    roundId?: string;
    onGetLedger?: (beforeVersion: number | undefined, callIdx: number) => void;
  } = {},
): ExportClient {
  const pageSize = options.pageSize ?? 25;
  const snapshotVersion = options.snapshotVersion ?? totalEvents;
  const roundId = options.roundId ?? ROUND_ID;
  let callIdx = 0;

  return {
    async getSnapshot() {
      return makeSnapshot(snapshotVersion, roundId);
    },
    async getLedger(_rId, _tok, beforeVersion) {
      options.onGetLedger?.(beforeVersion, callIdx);
      callIdx += 1;
      const start = beforeVersion !== undefined ? beforeVersion - 1 : totalEvents;
      const events: EventItem[] = [];
      for (let v = start; v >= 1 && events.length < pageSize; v -= 1) {
        events.push(makeEvent(v));
      }
      const last = events[events.length - 1];
      const hasMore = last !== undefined && last.version > 1;
      return {
        events,
        ...(hasMore ? { nextBeforeVersion: last.version } : {}),
      };
    },
  };
}

describe('exportLoader', () => {
  it('loads single-page export and orders events oldest-to-newest', async () => {
    const seenCursors: Array<number | undefined> = [];
    const client = makePagedClient(3, {
      onGetLedger: (bv) => seenCursors.push(bv),
    });

    const controller = new AbortController();
    const res = await loadAndBuildExport({
      session: makeSession(),
      format: 'json',
      signal: controller.signal,
      client,
      exportedAt: '2026-12-17T01:00:00Z',
    });

    assert.deepEqual(seenCursors, [4]);
    assert.equal(res.filename, `niyojan-round-${ROUND_ID}-v3-summary.json`);
    assert.equal(res.version, 3);
    assert.equal(res.eventCount, 3);
    const parsed = JSON.parse(res.content) as { ledger: EventItem[] };
    assert.deepEqual(
      parsed.ledger.map((e) => e.version),
      [1, 2, 3],
    );
  });

  it('loads multi-page (>25 events) and excludes mutations after snapshot via beforeVersion=N+1', async () => {
    const seenCursors: Array<number | undefined> = [];
    const progressUpdates: number[] = [];
    // Backend actually has 32 events (mutated after snapshot v30), but snapshot is v30
    const client: ExportClient = {
      async getSnapshot() {
        return makeSnapshot(30);
      },
      async getLedger(_rId, _tok, beforeVersion) {
        seenCursors.push(beforeVersion);
        const start = beforeVersion !== undefined ? Math.min(32, beforeVersion - 1) : 32;
        const events: EventItem[] = [];
        for (let v = start; v >= 1 && events.length < 25; v -= 1) {
          events.push(makeEvent(v));
        }
        const last = events[events.length - 1];
        return {
          events,
          ...(last && last.version > 1 ? { nextBeforeVersion: last.version } : {}),
        };
      },
    };

    const res = await loadAndBuildExport({
      session: makeSession(),
      format: 'csv',
      signal: new AbortController().signal,
      client,
      onProgress: (p) => progressUpdates.push(p.loadedEvents),
    });

    assert.deepEqual(seenCursors, [31, 6]);
    assert.deepEqual(progressUpdates, [0, 25, 30]);
    assert.equal(res.version, 30);
    assert.equal(res.eventCount, 30);
  });

  it('omits beforeVersion on first request when version === 2147483647', () => {
    assert.equal(getInitialBeforeVersion(MAX_VERSION_BOUND), undefined);
    assert.equal(getInitialBeforeVersion(MAX_VERSION_BOUND - 1), MAX_VERSION_BOUND);
  });

  it('fails before paging when N > 1000', async () => {
    let ledgerCalls = 0;
    const client: ExportClient = {
      async getSnapshot() {
        return makeSnapshot(1001);
      },
      async getLedger() {
        ledgerCalls += 1;
        return { events: [] };
      },
    };

    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client,
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'TOO_MANY_EVENTS',
    );
    assert.equal(ledgerCalls, 0);
  });

  it('rejects gaps, duplicates, repeated cursor, wrong round, and mismatched final stock', async () => {
    // Gap
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: {
            async getSnapshot() {
              return makeSnapshot(2);
            },
            async getLedger(): Promise<EventsResponse> {
              return { events: [makeEvent(2), makeEvent(2)] };
            },
          },
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Duplicate eventId
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: {
            async getSnapshot() {
              return makeSnapshot(2);
            },
            async getLedger(): Promise<EventsResponse> {
              return {
                events: [
                  makeEvent(2, { eventId: '33333333-3333-4333-8333-000000000001' }),
                  makeEvent(1, { eventId: '33333333-3333-4333-8333-000000000001' }),
                ],
              };
            },
          },
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Repeated cursor
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: {
            async getSnapshot() {
              return makeSnapshot(3);
            },
            async getLedger(): Promise<EventsResponse> {
              return { events: [makeEvent(3)], nextBeforeVersion: 3 };
            },
          },
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Wrong round
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: makePagedClient(2, { roundId: OTHER_ROUND_ID }),
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'ROUND_MISMATCH',
    );

    // Mismatched final stock
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: {
            async getSnapshot() {
              return makeSnapshot(1);
            },
            async getLedger(): Promise<EventsResponse> {
              return {
                events: [
                  makeEvent(1, {
                    stock: { received: 30, available: 20, reserved: 10, inTransit: 0, delivered: 0 },
                  }),
                ],
              };
            },
          },
        }),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'STOCK_MISMATCH',
    );
  });

  it('supports cancellation, deadline timeout, and stale in-flight guard after reset', async () => {
    // Cancellation mid-pagination
    const cancelController = new AbortController();
    const cancelClient: ExportClient = {
      async getSnapshot() {
        return makeSnapshot(30);
      },
      async getLedger(_rId, _tok, beforeVersion) {
        if (beforeVersion === 6) {
          cancelController.abort();
        }
        return makePagedClient(30).getLedger(_rId, _tok, beforeVersion);
      },
    };
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: cancelController.signal,
          client: cancelClient,
        }),
      (err: unknown) => err instanceof ExportCancelledError && err.reason === 'cancelled',
    );

    // Deadline timeout
    const slowClient: ExportClient = {
      async getSnapshot(_rId, _tok, sig) {
        return await new Promise<Snapshot>((_resolve, reject) => {
          sig?.addEventListener('abort', () => reject(new Error('aborted')));
        });
      },
      async getLedger() {
        return { events: [] };
      },
    };
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: slowClient,
          deadlineMs: 25,
        }),
      (err: unknown) => err instanceof ExportCancelledError && err.reason === 'deadline',
    );

    // Stale in-flight guard after reset
    let currentRound = ROUND_ID;
    const staleClient: ExportClient = {
      async getSnapshot() {
        const snap = makeSnapshot(2);
        currentRound = OTHER_ROUND_ID;
        return snap;
      },
      async getLedger() {
        return { events: [makeEvent(2), makeEvent(1)] };
      },
    };
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: staleClient,
          isCurrent: () => currentRound === ROUND_ID,
        }),
      (err: unknown) => err instanceof ExportCancelledError && err.reason === 'stale',
    );
  });

  it('propagates expired session (410), later-page error, and allows clean retry', async () => {
    // Expired session
    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'json',
          signal: new AbortController().signal,
          client: {
            async getSnapshot() {
              throw new ApiError({ status: 410, code: 'EXPIRED', message: 'Expired' });
            },
            async getLedger() {
              return { events: [] };
            },
          },
        }),
      (err: unknown) => err instanceof ApiError && err.status === 410 && err.isTerminalAuthOrRound,
    );

    // Later-page error followed by clean retry
    let failSecondPage = true;
    const retryClient: ExportClient = {
      async getSnapshot() {
        return makeSnapshot(28);
      },
      async getLedger(_rId, _tok, beforeVersion) {
        if (beforeVersion === 4 && failSecondPage) {
          failSecondPage = false;
          throw new ApiError({ status: 503, code: 'BUSY', message: 'Temporary error' });
        }
        return makePagedClient(28).getLedger(_rId, _tok, beforeVersion);
      },
    };

    await assert.rejects(
      () =>
        loadAndBuildExport({
          session: makeSession(),
          format: 'csv',
          signal: new AbortController().signal,
          client: retryClient,
        }),
      (err: unknown) => err instanceof ApiError && err.status === 503,
    );

    const retryResult = await loadAndBuildExport({
      session: makeSession(),
      format: 'csv',
      signal: new AbortController().signal,
      client: retryClient,
    });
    assert.equal(retryResult.version, 28);
    assert.equal(retryResult.eventCount, 28);
  });
});
