import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import type { EventItem, EventsResponse, Snapshot } from '../../api/types.ts';
import {
  ExportValidationError,
  getExportFilename,
  neutralizeFormulaCell,
  serializeLedgerCsv,
  serializeSummaryJson,
  validateLedgerPage,
  validateLedgerPages,
  validateSnapshotForExport,
} from './exportReport.ts';

const ROUND_ID = '11111111-1111-4111-8111-111111111111';

function makeSnapshot(overrides: Partial<Snapshot> = {}): Snapshot {
  return {
    roundId: ROUND_ID,
    actor: 'coordinator',
    version: 2,
    expiresAt: '2026-12-17T12:00:00Z',
    simulated: true,
    policy: {
      capacity: 12,
      weights: { 1: 5, 2: 3, 3: 1 },
    },
    stock: {
      received: 30,
      available: 18,
      reserved: 12,
      inTransit: 0,
      delivered: 0,
    },
    sites: [
      {
        site: 'B',
        need: 10,
        minimum: 4,
        priority: 2,
        confirmedAt: '2026-12-17T00:00:00Z',
        delivered: 0,
      },
      {
        site: 'A',
        need: 15,
        minimum: 5,
        priority: 1,
        confirmedAt: '2026-12-17T00:00:00Z',
        delivered: 0,
      },
    ],
    loads: [
      {
        loadId: '22222222-2222-4222-8222-222222222222',
        site: 'A',
        status: 'OPEN',
        owner: 'none',
        revision: 1,
        units: 12,
        toDeliver: 12,
        toReturn: 0,
      },
    ],
    ...overrides,
  };
}

function makeEvent(version: number, overrides: Partial<EventItem> = {}): EventItem {
  return {
    eventId: `33333333-3333-4333-8333-33333333333${version}`,
    version,
    at: version === 1 ? '2026-12-17T00:00:00Z' : '2026-12-17T00:05:00Z',
    actor: 'coordinator',
    kind: version === 1 ? 'CREATE' : 'APPROVE',
    subject: version === 1 ? 'round' : 'A',
    details: version === 1 ? 'Created round with 30 blankets' : 'Allocated 12 units to Site A',
    stock:
      version === 1
        ? { received: 30, available: 30, reserved: 0, inTransit: 0, delivered: 0 }
        : { received: 30, available: 18, reserved: 12, inTransit: 0, delivered: 0 },
    ...overrides,
  };
}

describe('exportReport', () => {
  it('builds canonical filenames', () => {
    assert.equal(
      getExportFilename(ROUND_ID, 42, 'json'),
      `niyojan-round-${ROUND_ID}-v42-summary.json`,
    );
    assert.equal(
      getExportFilename(ROUND_ID, 42, 'csv'),
      `niyojan-round-${ROUND_ID}-v42-ledger.csv`,
    );
  });

  it('matches golden JSON summary output and strips any secret/extra properties', () => {
    const rawSnapshot = {
      ...makeSnapshot(),
      secretToken: 'should-not-appear',
    };
    const snapshot = validateSnapshotForExport(rawSnapshot, ROUND_ID);
    const page = validateLedgerPage({
      events: [
        { ...makeEvent(2), internalSecret: 'nope' },
        makeEvent(1),
      ],
    });
    const ascending = validateLedgerPages(snapshot, [page]);
    const actualJson = serializeSummaryJson(snapshot, ascending, '2026-12-17T01:00:00.000Z');
    const goldenUrl = new URL('./exportReport.golden.json', import.meta.url);
    const goldenJson = readFileSync(goldenUrl, 'utf8').replace(/\r\n/g, '\n');

    assert.equal(actualJson, goldenJson);
    assert.equal(actualJson.includes('should-not-appear'), false);
    assert.equal(actualJson.includes('nope'), false);
  });

  it('applies V1 legacy policy defaults when policy is omitted', () => {
    const raw = makeSnapshot();
    const { policy: _omitted, ...withoutPolicy } = raw;
    void _omitted;
    const validated = validateSnapshotForExport(withoutPolicy, ROUND_ID);
    assert.deepEqual(validated.policy, {
      capacity: null,
      weights: { 1: 3, 2: 2, 3: 1 },
    });
  });

  it('rejects non-coordinator, invalid version bounds, and event cap > 1000', () => {
    assert.throws(
      () => validateSnapshotForExport(makeSnapshot({ actor: 'v1' }), ROUND_ID),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'NOT_COORDINATOR',
    );
    assert.throws(
      () => validateSnapshotForExport(makeSnapshot({ version: 1001 }), ROUND_ID),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'TOO_MANY_EVENTS',
    );
    assert.throws(
      () => validateSnapshotForExport(makeSnapshot({ version: 2147483648 }), ROUND_ID),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'INVALID_SNAPSHOT',
    );
  });

  it('validates descending ledger pages, cursor invariants, and stock conservation', () => {
    const snapshot = makeSnapshot({ version: 3 });
    const p1: EventsResponse = {
      events: [makeEvent(3, { stock: { received: 30, available: 18, reserved: 12, inTransit: 0, delivered: 0 } }), makeEvent(2)],
      nextBeforeVersion: 2,
    };
    const p2: EventsResponse = {
      events: [makeEvent(1)],
    };
    const ascending = validateLedgerPages(snapshot, [p1, p2]);
    assert.deepEqual(
      ascending.map((e) => e.version),
      [1, 2, 3],
    );

    // Gap
    assert.throws(
      () =>
        validateLedgerPages(snapshot, [
          { events: [makeEvent(3), makeEvent(1)] },
        ]),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Duplicate eventId
    assert.throws(
      () =>
        validateLedgerPages(makeSnapshot({ version: 2 }), [
          {
            events: [
              makeEvent(2, { eventId: '33333333-3333-4333-8333-333333333331' }),
              makeEvent(1, { eventId: '33333333-3333-4333-8333-333333333331' }),
            ],
          },
        ]),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Bad cursor
    assert.throws(
      () =>
        validateLedgerPages(makeSnapshot({ version: 2 }), [
          { events: [makeEvent(2)], nextBeforeVersion: 3 },
          { events: [makeEvent(1)] },
        ]),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'LEDGER_SEQUENCE_ERROR',
    );

    // Stock mismatch at version N
    assert.throws(
      () =>
        validateLedgerPages(makeSnapshot({ version: 2 }), [
          {
            events: [
              makeEvent(2, { stock: { received: 30, available: 30, reserved: 0, inTransit: 0, delivered: 0 } }),
              makeEvent(1),
            ],
          },
        ]),
      (err: unknown) => err instanceof ExportValidationError && err.code === 'STOCK_MISMATCH',
    );
  });

  it('neutralizes formula cells including leading whitespace/control chars', () => {
    assert.equal(neutralizeFormulaCell('=SUM(A1:A2)'), "'=SUM(A1:A2)");
    assert.equal(neutralizeFormulaCell('+1+1'), "'+1+1");
    assert.equal(neutralizeFormulaCell('-cmd'), "'-cmd");
    assert.equal(neutralizeFormulaCell('@SUM(1,2)'), "'@SUM(1,2)");
    assert.equal(neutralizeFormulaCell('\t=1+1'), "'\t=1+1");
    assert.equal(neutralizeFormulaCell('\r=1+1'), "'\r=1+1");
    assert.equal(neutralizeFormulaCell('  \u0001 =HYPERLINK("x")'), "'  \u0001 =HYPERLINK(\"x\")");
    assert.equal(neutralizeFormulaCell('Normal text - dash inside'), 'Normal text - dash inside');
  });

  it('serializes CRLF CSV with escaping and formula neutralization', () => {
    const snapshot = makeSnapshot();
    const events: EventItem[] = [
      makeEvent(1, {
        subject: 'Site "A", Hub',
        details: 'Line 1\nLine 2',
      }),
      makeEvent(2, {
        subject: ' =CMD()',
        details: 'Allocated 12, "safe"',
      }),
    ];

    const csv = serializeLedgerCsv(snapshot, events);
    const lines = csv.split('\r\n');
    assert.equal(lines[lines.length - 1], '');
    assert.equal(
      lines[0],
      'roundId,asOfVersion,simulated,version,at,actor,kind,subject,details,received,available,reserved,inTransit,delivered',
    );
    assert.equal(
      lines[1],
      `${ROUND_ID},2,true,1,2026-12-17T00:00:00Z,coordinator,CREATE,"Site ""A"", Hub","Line 1\nLine 2",30,30,0,0,0`,
    );
    assert.equal(
      lines[2],
      `${ROUND_ID},2,true,2,2026-12-17T00:05:00Z,coordinator,APPROVE,' =CMD(),"Allocated 12, ""safe""",30,18,12,0,0`,
    );
  });

  it('includes resourceType and packSize in hygiene_kits JSON summary while keeping CSV header compatible', () => {
    const rawKitSnap = {
      ...makeSnapshot({
        stock: { received: 40, available: 20, reserved: 20, inTransit: 0, delivered: 0 },
      }),
      resourceType: 'hygiene_kits' as const,
      packSize: 5,
    };
    const validated = validateSnapshotForExport(rawKitSnap, ROUND_ID);
    const events: EventItem[] = [
      makeEvent(1, { stock: { received: 40, available: 40, reserved: 0, inTransit: 0, delivered: 0 } }),
      makeEvent(2, { stock: { received: 40, available: 20, reserved: 20, inTransit: 0, delivered: 0 } }),
    ];
    const json = JSON.parse(
      serializeSummaryJson(validated, events, '2026-12-17T01:00:00.000Z'),
    ) as { reportSchemaVersion: number; resourceType?: string; packSize?: number };
    assert.equal(json.reportSchemaVersion, 1);
    assert.equal(json.resourceType, 'hygiene_kits');
    assert.equal(json.packSize, 5);

    const csv = serializeLedgerCsv(validated, events);
    assert.equal(
      csv.split('\r\n')[0],
      'roundId,asOfVersion,simulated,version,at,actor,kind,subject,details,received,available,reserved,inTransit,delivered',
    );
  });

  it('validates and serializes ACK_INSTRUCTION ledger events in JSON and CSV exports', () => {
    const snapshot = makeSnapshot({
      version: 3,
      stock: { received: 30, available: 18, reserved: 12, inTransit: 0, delivered: 0 },
    });
    const events: EventItem[] = [
      makeEvent(3, {
        kind: 'ACK_INSTRUCTION',
        actor: 'v1',
        subject: 'load:22222222-2222-4222-8222-222222222222',
        details: 'Volunteer v1 acknowledged instruction rev 2',
        stock: { received: 30, available: 18, reserved: 12, inTransit: 0, delivered: 0 },
      }),
      makeEvent(2),
      makeEvent(1),
    ];
    const ascending = validateLedgerPages(snapshot, [{ events }]);
    assert.deepEqual(
      ascending.map((e) => e.kind),
      ['CREATE', 'APPROVE', 'ACK_INSTRUCTION'],
    );
    const json = JSON.parse(serializeSummaryJson(snapshot, ascending)) as {
      reportSchemaVersion: number;
      ledger: EventItem[];
    };
    assert.equal(json.reportSchemaVersion, 1);
    assert.equal(json.ledger[2]?.kind, 'ACK_INSTRUCTION');

    const csv = serializeLedgerCsv(snapshot, ascending);
    assert.ok(csv.includes(',v1,ACK_INSTRUCTION,load:22222222-2222-4222-8222-222222222222,'));
  });
});
