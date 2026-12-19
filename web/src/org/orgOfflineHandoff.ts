import type { OrgTripStatus, OrgVariant } from './orgTypes';

const ORG_HANDOFF_PREFIX = 'niyojan.org.handoff.';

export interface OrgDraftReportLine {
  variant: OrgVariant;
  delivered: number;
  returned: number;
  damaged: number;
}

export interface OrgOfflineHandoffRecord {
  uid: string;
  orgId: string;
  tripId: string;
  revision: number;
  instructionRevision: number | null;
  claimedBy: string | null;
  status: OrgTripStatus;
  syncedAt: string;
  reportRequestId: string;
  draftLines: OrgDraftReportLine[];
}

function buildKey(uid: string, orgId: string, tripId: string): string {
  return `${ORG_HANDOFF_PREFIX}${uid}.${orgId}.${tripId}`;
}

export function loadOrgOfflineHandoff(
  uid: string,
  orgId: string,
  tripId: string,
): OrgOfflineHandoffRecord | null {
  try {
    const raw = window.localStorage.getItem(buildKey(uid, orgId, tripId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as OrgOfflineHandoffRecord;
    if (
      parsed &&
      parsed.uid === uid &&
      parsed.orgId === orgId &&
      parsed.tripId === tripId &&
      typeof parsed.reportRequestId === 'string' &&
      Array.isArray(parsed.draftLines)
    ) {
      return parsed;
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

export function saveOrgOfflineHandoff(record: OrgOfflineHandoffRecord): void {
  try {
    window.localStorage.setItem(
      buildKey(record.uid, record.orgId, record.tripId),
      JSON.stringify(record),
    );
  } catch {
    // Ignore storage errors
  }
}

export function clearOrgOfflineHandoff(uid: string, orgId: string, tripId: string): void {
  try {
    window.localStorage.removeItem(buildKey(uid, orgId, tripId));
  } catch {
    // Ignore storage errors
  }
}

export function clearAllOrgOfflineHandoffs(): void {
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i);
      if (key && key.startsWith(ORG_HANDOFF_PREFIX)) {
        toRemove.push(key);
      }
    }
    for (const key of toRemove) {
      window.localStorage.removeItem(key);
    }
  } catch {
    // Ignore storage errors
  }
}
