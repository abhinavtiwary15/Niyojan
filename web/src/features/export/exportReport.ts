import type {
  Actor,
  EventItem,
  EventKind,
  EventsResponse,
  Load,
  LoadOwner,
  LoadStatus,
  Policy,
  SiteState,
  Snapshot,
  Stock,
} from '../../api/types.ts';

export const MAX_EXPORT_EVENTS = 1000;
export const MAX_VERSION_BOUND = 2147483647;

export const DEFAULT_POLICY: Policy = {
  capacity: null,
  weights: {
    1: 3,
    2: 2,
    3: 1,
  },
};

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const VALID_ACTORS = new Set<Actor>(['coordinator', 'v1', 'v2']);
const VALID_OWNERS = new Set<LoadOwner>(['none', 'v1', 'v2']);
const VALID_LOAD_STATUSES = new Set<LoadStatus>([
  'OPEN',
  'CLAIMED',
  'OUT',
  'RETURN_DUE',
  'CLOSED',
  'CANCELLED',
]);
const VALID_EVENT_KINDS = new Set<EventKind>([
  'CREATE',
  'EDIT',
  'APPROVE',
  'CLAIM',
  'PICKUP',
  'DELIVER',
  'RETURN',
  'ACK_INSTRUCTION',
]);
const FORMULA_PREFIX_CHARS = new Set(['=', '+', '-', '@']);

export type ExportErrorCode =
  | 'INVALID_SNAPSHOT'
  | 'NOT_COORDINATOR'
  | 'ROUND_MISMATCH'
  | 'TOO_MANY_EVENTS'
  | 'INVALID_LEDGER_PAGE'
  | 'LEDGER_SEQUENCE_ERROR'
  | 'STOCK_MISMATCH';

export class ExportValidationError extends Error {
  readonly code: ExportErrorCode;

  constructor(code: ExportErrorCode, message: string) {
    super(message);
    this.name = 'ExportValidationError';
    this.code = code;
  }
}

export interface ExportSummaryReport {
  reportSchemaVersion: 1;
  roundId: string;
  asOfVersion: number;
  exportedAt: string;
  expiresAt: string;
  simulated: true;
  resourceType?: 'blankets' | 'hygiene_kits';
  packSize?: number;
  policy: {
    capacity: number | null;
    weights: {
      '1': number;
      '2': number;
      '3': number;
    };
  };
  stock: Stock;
  sites: SiteState[];
  loads: Load[];
  ledger: EventItem[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNonEmptyString(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0;
}

function isNonNegInt(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

function isPosInt(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 1;
}

export function isValidUuid(value: unknown): value is string {
  return typeof value === 'string' && UUID_RE.test(value);
}

function compareAscii(a: string, b: string): number {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function parseStock(value: unknown, code: ExportErrorCode, context: string): Stock {
  if (!isRecord(value)) {
    throw new ExportValidationError(code, `${context}: stock must be an object.`);
  }
  const { received, available, reserved, inTransit, delivered } = value;
  if (
    !isNonNegInt(received) ||
    !isNonNegInt(available) ||
    !isNonNegInt(reserved) ||
    !isNonNegInt(inTransit) ||
    !isNonNegInt(delivered)
  ) {
    throw new ExportValidationError(code, `${context}: stock fields must be non-negative integers.`);
  }
  if (received !== available + reserved + inTransit + delivered) {
    throw new ExportValidationError(
      code,
      `${context}: stock conservation violated (${received} != ${available + reserved + inTransit + delivered}).`,
    );
  }
  return { received, available, reserved, inTransit, delivered };
}

function parsePolicy(value: unknown): Policy {
  if (value === undefined || value === null) {
    return {
      capacity: DEFAULT_POLICY.capacity,
      weights: { ...DEFAULT_POLICY.weights },
    };
  }
  if (!isRecord(value)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot policy must be an object.');
  }
  const cap = value.capacity;
  if (cap !== null && cap !== undefined && !isPosInt(cap)) {
    throw new ExportValidationError(
      'INVALID_SNAPSHOT',
      'Snapshot policy.capacity must be null or a positive integer.',
    );
  }
  const rawWeights = value.weights;
  if (rawWeights === undefined || rawWeights === null) {
    return {
      capacity: cap ?? null,
      weights: { ...DEFAULT_POLICY.weights },
    };
  }
  if (!isRecord(rawWeights)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot policy.weights must be an object.');
  }
  const w1 = rawWeights['1'];
  const w2 = rawWeights['2'];
  const w3 = rawWeights['3'];
  if (!isPosInt(w1) || !isPosInt(w2) || !isPosInt(w3)) {
    throw new ExportValidationError(
      'INVALID_SNAPSHOT',
      'Snapshot policy.weights values must be positive integers.',
    );
  }
  return {
    capacity: cap ?? null,
    weights: { 1: w1, 2: w2, 3: w3 },
  };
}

function parseSite(value: unknown, idx: number): SiteState {
  if (!isRecord(value)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', `Site[${idx}] must be an object.`);
  }
  const { site, need, minimum, priority, confirmedAt, delivered } = value;
  if (
    !isNonEmptyString(site) ||
    !isNonNegInt(need) ||
    !isPosInt(minimum) ||
    (priority !== 1 && priority !== 2 && priority !== 3) ||
    !isNonEmptyString(confirmedAt) ||
    !isNonNegInt(delivered)
  ) {
    throw new ExportValidationError('INVALID_SNAPSHOT', `Site[${idx}] has invalid fields.`);
  }
  return { site, need, minimum, priority, confirmedAt, delivered };
}

function parseLoad(value: unknown, idx: number): Load {
  if (!isRecord(value)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', `Load[${idx}] must be an object.`);
  }
  const { loadId, site, status, owner, revision, units, toDeliver, toReturn } = value;
  if (
    !isValidUuid(loadId) ||
    !isNonEmptyString(site) ||
    typeof status !== 'string' ||
    !VALID_LOAD_STATUSES.has(status as LoadStatus) ||
    typeof owner !== 'string' ||
    !VALID_OWNERS.has(owner as LoadOwner) ||
    !isPosInt(revision) ||
    !isNonNegInt(units) ||
    !isNonNegInt(toDeliver) ||
    !isNonNegInt(toReturn)
  ) {
    throw new ExportValidationError('INVALID_SNAPSHOT', `Load[${idx}] has invalid fields.`);
  }
  return {
    loadId,
    site,
    status: status as LoadStatus,
    owner: owner as LoadOwner,
    revision,
    units,
    toDeliver,
    toReturn,
  };
}

export function validateSnapshotForExport(
  raw: unknown,
  expectedRoundId?: string,
): Snapshot {
  if (!isRecord(raw)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot must be an object.');
  }
  const { roundId, actor, version, expiresAt, simulated, stock, sites, loads, policy } = raw;
  const rawResourceType = raw.resourceType;
  const rawPackSize = raw.packSize;

  if (
    rawResourceType !== undefined &&
    rawResourceType !== 'blankets' &&
    rawResourceType !== 'hygiene_kits'
  ) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot resourceType is invalid.');
  }
  if (rawPackSize !== undefined && !isPosInt(rawPackSize)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot packSize must be a positive integer.');
  }

  if (!isValidUuid(roundId)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot roundId must be a valid UUID.');
  }
  if (expectedRoundId !== undefined && roundId !== expectedRoundId) {
    throw new ExportValidationError(
      'ROUND_MISMATCH',
      `Snapshot roundId (${roundId}) does not match active round (${expectedRoundId}).`,
    );
  }
  if (typeof actor !== 'string' || !VALID_ACTORS.has(actor as Actor)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot actor is invalid.');
  }
  if (actor !== 'coordinator') {
    throw new ExportValidationError('NOT_COORDINATOR', 'Export is restricted to the coordinator.');
  }
  if (!isPosInt(version) || version > MAX_VERSION_BOUND) {
    throw new ExportValidationError(
      'INVALID_SNAPSHOT',
      `Snapshot version must be between 1 and ${MAX_VERSION_BOUND}.`,
    );
  }
  if (version > MAX_EXPORT_EVENTS) {
    throw new ExportValidationError(
      'TOO_MANY_EVENTS',
      `Round has ${version} events, exceeding the ${MAX_EXPORT_EVENTS}-event export limit.`,
    );
  }
  if (!isNonEmptyString(expiresAt)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot expiresAt must be a UTC timestamp.');
  }
  if (simulated !== true) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot simulated flag must be true.');
  }
  if (!Array.isArray(sites)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot sites must be an array.');
  }
  if (!Array.isArray(loads)) {
    throw new ExportValidationError('INVALID_SNAPSHOT', 'Snapshot loads must be an array.');
  }

  return {
    roundId,
    actor: actor as Actor,
    version,
    expiresAt,
    simulated: true,
    stock: parseStock(stock, 'INVALID_SNAPSHOT', 'Snapshot'),
    sites: sites.map((s, idx) => parseSite(s, idx)),
    loads: loads.map((l, idx) => parseLoad(l, idx)),
    policy: parsePolicy(policy),
    ...(rawResourceType !== undefined ? { resourceType: rawResourceType } : {}),
    ...(rawPackSize !== undefined ? { packSize: rawPackSize } : {}),
  } as Snapshot;
}

function parseEventItem(raw: unknown, idx: number): EventItem {
  if (!isRecord(raw)) {
    throw new ExportValidationError('INVALID_LEDGER_PAGE', `Event[${idx}] must be an object.`);
  }
  const { eventId, version, at, actor, kind, subject, details, stock } = raw;
  if (
    !isValidUuid(eventId) ||
    !isPosInt(version) ||
    version > MAX_VERSION_BOUND ||
    !isNonEmptyString(at) ||
    typeof actor !== 'string' ||
    !VALID_ACTORS.has(actor as Actor) ||
    typeof kind !== 'string' ||
    !VALID_EVENT_KINDS.has(kind as EventKind) ||
    typeof subject !== 'string' ||
    typeof details !== 'string'
  ) {
    throw new ExportValidationError('INVALID_LEDGER_PAGE', `Event[${idx}] has invalid fields.`);
  }

  return {
    eventId,
    version,
    at,
    actor: actor as Actor,
    kind: kind as EventKind,
    subject,
    details,
    stock: parseStock(stock, 'INVALID_LEDGER_PAGE', `Event v${version}`),
  };
}

export function validateLedgerPage(raw: unknown): EventsResponse {
  if (!isRecord(raw)) {
    throw new ExportValidationError('INVALID_LEDGER_PAGE', 'Ledger response must be an object.');
  }
  if (!Array.isArray(raw.events)) {
    throw new ExportValidationError('INVALID_LEDGER_PAGE', 'Ledger response events must be an array.');
  }
  const next = raw.nextBeforeVersion;
  if (next !== undefined && (!isNonNegInt(next) || next > MAX_VERSION_BOUND)) {
    throw new ExportValidationError(
      'INVALID_LEDGER_PAGE',
      'Ledger nextBeforeVersion must be a non-negative integer.',
    );
  }
  return {
    events: raw.events.map((evt, idx) => parseEventItem(evt, idx)),
    ...(next !== undefined ? { nextBeforeVersion: next } : {}),
  };
}

export function stocksEqual(a: Stock, b: Stock): boolean {
  return (
    a.received === b.received &&
    a.available === b.available &&
    a.reserved === b.reserved &&
    a.inTransit === b.inTransit &&
    a.delivered === b.delivered
  );
}

export function validateLedgerPages(
  snapshot: Snapshot,
  pages: readonly EventsResponse[],
): EventItem[] {
  const descending: EventItem[] = [];
  const seenIds = new Set<string>();
  let expectedVersion = snapshot.version;

  for (let p = 0; p < pages.length; p += 1) {
    const page = pages[p]!;
    for (const evt of page.events) {
      if (evt.version !== expectedVersion) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          `Expected event version ${expectedVersion}, got ${evt.version}.`,
        );
      }
      if (seenIds.has(evt.eventId)) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          `Duplicate eventId ${evt.eventId} at version ${evt.version}.`,
        );
      }
      seenIds.add(evt.eventId);
      descending.push(evt);
      expectedVersion -= 1;
    }

    if (page.nextBeforeVersion !== undefined) {
      const lastEvt = page.events[page.events.length - 1];
      if (!lastEvt) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          'Ledger page returned nextBeforeVersion with no events.',
        );
      }
      if (page.nextBeforeVersion !== lastEvt.version) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          `Ledger cursor ${page.nextBeforeVersion} does not match last event version ${lastEvt.version}.`,
        );
      }
      if (lastEvt.version <= 1) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          'Last ledger page covering version 1 must not include nextBeforeVersion.',
        );
      }
      if (p === pages.length - 1) {
        throw new ExportValidationError(
          'LEDGER_SEQUENCE_ERROR',
          'Ledger ended with a cursor before reaching version 1.',
        );
      }
    } else if (expectedVersion !== 0) {
      throw new ExportValidationError(
        'LEDGER_SEQUENCE_ERROR',
        `Ledger ended at version ${expectedVersion + 1} without covering version 1.`,
      );
    }
  }

  if (expectedVersion !== 0 || descending.length !== snapshot.version) {
    throw new ExportValidationError(
      'LEDGER_SEQUENCE_ERROR',
      `Ledger has ${descending.length} events; expected ${snapshot.version}.`,
    );
  }

  const latestEvent = descending[0];
  if (!latestEvent || !stocksEqual(latestEvent.stock, snapshot.stock)) {
    throw new ExportValidationError(
      'STOCK_MISMATCH',
      `Latest event v${snapshot.version} stock does not match snapshot totals.`,
    );
  }

  return descending.slice().reverse();
}

export function getExportFilename(
  roundId: string,
  version: number,
  format: 'json' | 'csv',
): string {
  const suffix = format === 'json' ? 'summary.json' : 'ledger.csv';
  return `niyojan-round-${roundId}-v${version}-${suffix}`;
}

export function buildSummaryReport(
  snapshot: Snapshot,
  ascendingLedger: readonly EventItem[],
  exportedAt: string,
): ExportSummaryReport {
  const sortedSites: SiteState[] = snapshot.sites
    .map((s) => ({
      site: s.site,
      need: s.need,
      minimum: s.minimum,
      priority: s.priority,
      confirmedAt: s.confirmedAt,
      delivered: s.delivered,
    }))
    .sort((a, b) => compareAscii(a.site, b.site));

  const sortedLoads: Load[] = snapshot.loads
    .map((l) => ({
      loadId: l.loadId,
      site: l.site,
      status: l.status,
      owner: l.owner,
      revision: l.revision,
      units: l.units,
      toDeliver: l.toDeliver,
      toReturn: l.toReturn,
    }))
    .sort((a, b) => compareAscii(a.site, b.site) || compareAscii(a.loadId, b.loadId));

  const sanitizedLedger: EventItem[] = ascendingLedger.map((evt) => ({
    eventId: evt.eventId,
    version: evt.version,
    at: evt.at,
    actor: evt.actor,
    kind: evt.kind,
    subject: evt.subject,
    details: evt.details,
    stock: {
      received: evt.stock.received,
      available: evt.stock.available,
      reserved: evt.stock.reserved,
      inTransit: evt.stock.inTransit,
      delivered: evt.stock.delivered,
    },
  }));

  const effectivePolicy = snapshot.policy ?? DEFAULT_POLICY;
  const snapRecord = snapshot as unknown as Record<string, unknown>;
  const resourceType =
    snapRecord.resourceType === 'hygiene_kits' || snapRecord.resourceType === 'blankets'
      ? snapRecord.resourceType
      : undefined;
  const packSize =
    typeof snapRecord.packSize === 'number' && Number.isSafeInteger(snapRecord.packSize)
      ? snapRecord.packSize
      : undefined;
  const includeResourceMeta = resourceType === 'hygiene_kits' || (packSize !== undefined && packSize > 1);

  return {
    reportSchemaVersion: 1,
    roundId: snapshot.roundId,
    asOfVersion: snapshot.version,
    exportedAt,
    expiresAt: snapshot.expiresAt,
    simulated: true,
    ...(includeResourceMeta
      ? {
          ...(resourceType ? { resourceType } : {}),
          ...(packSize !== undefined ? { packSize } : {}),
        }
      : {}),
    policy: {
      capacity: effectivePolicy.capacity,
      weights: {
        '1': effectivePolicy.weights[1],
        '2': effectivePolicy.weights[2],
        '3': effectivePolicy.weights[3],
      },
    },
    stock: {
      received: snapshot.stock.received,
      available: snapshot.stock.available,
      reserved: snapshot.stock.reserved,
      inTransit: snapshot.stock.inTransit,
      delivered: snapshot.stock.delivered,
    },
    sites: sortedSites,
    loads: sortedLoads,
    ledger: sanitizedLedger,
  };
}

export function serializeSummaryJson(
  snapshot: Snapshot,
  ascendingLedger: readonly EventItem[],
  exportedAt = new Date().toISOString(),
): string {
  const report = buildSummaryReport(snapshot, ascendingLedger, exportedAt);
  return `${JSON.stringify(report, null, 2)}\n`;
}

function stripLeadingWhitespaceAndControl(value: string): string {
  let idx = 0;
  while (idx < value.length) {
    const code = value.charCodeAt(idx);
    if (code <= 0x20 || /\s/.test(value[idx]!)) {
      idx += 1;
    } else {
      break;
    }
  }
  return value.slice(idx);
}

export function neutralizeFormulaCell(value: string): string {
  if (value.length === 0) return value;
  const firstChar = value[0]!;
  if (firstChar === '\t' || firstChar === '\r') {
    return `'${value}`;
  }
  const stripped = stripLeadingWhitespaceAndControl(value);
  if (stripped.length > 0 && FORMULA_PREFIX_CHARS.has(stripped[0]!)) {
    return `'${value}`;
  }
  return value;
}

export function escapeCsvCell(value: string): string {
  if (/[",\r\n]/.test(value)) {
    return `"${value.replace(/"/g, '""')}"`;
  }
  return value;
}

function formatCsvTextCell(value: string): string {
  return escapeCsvCell(neutralizeFormulaCell(value));
}

const CSV_HEADER =
  'roundId,asOfVersion,simulated,version,at,actor,kind,subject,details,received,available,reserved,inTransit,delivered';

export function serializeLedgerCsv(
  snapshot: Snapshot,
  ascendingLedger: readonly EventItem[],
): string {
  const rows: string[] = [CSV_HEADER];

  for (const evt of ascendingLedger) {
    rows.push(
      [
        formatCsvTextCell(snapshot.roundId),
        String(snapshot.version),
        'true',
        String(evt.version),
        formatCsvTextCell(evt.at),
        formatCsvTextCell(evt.actor),
        formatCsvTextCell(evt.kind),
        formatCsvTextCell(evt.subject),
        formatCsvTextCell(evt.details),
        String(evt.stock.received),
        String(evt.stock.available),
        String(evt.stock.reserved),
        String(evt.stock.inTransit),
        String(evt.stock.delivered),
      ].join(','),
    );
  }

  return `${rows.join('\r\n')}\r\n`;
}
