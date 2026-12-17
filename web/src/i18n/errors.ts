import { ApiError } from '../api/client';
import type { SyncStatus } from '../api/queries';
import type { MessageKey } from './messages';

type TranslateFn = (key: MessageKey, vars?: Record<string, string | number>) => string;

const ERROR_CODE_KEYS: Record<string, MessageKey> = {
  TIMEOUT: 'err.TIMEOUT',
  NETWORK_ERROR: 'err.NETWORK_ERROR',
  UNAUTHENTICATED: 'err.UNAUTHENTICATED',
  FORBIDDEN: 'err.FORBIDDEN',
  NOT_FOUND: 'err.NOT_FOUND',
  EXPIRED: 'err.EXPIRED',
  ROUND_EXISTS: 'err.ROUND_EXISTS',
  KEY_REUSED: 'err.KEY_REUSED',
  STALE_ROUND: 'err.STALE_ROUND',
  STALE_PROPOSAL: 'err.STALE_PROPOSAL',
  ALREADY_APPROVED: 'err.ALREADY_APPROVED',
  ALREADY_CLAIMED: 'err.ALREADY_CLAIMED',
  ALREADY_ACKNOWLEDGED: 'err.ALREADY_ACKNOWLEDGED',
  STALE_INSTRUCTION: 'err.STALE_INSTRUCTION',
  REVIEW_REQUIRED: 'err.REVIEW_REQUIRED',
  INVALID_STATE: 'err.INVALID_STATE',
  NO_CHANGES: 'err.NO_CHANGES',
  INVALID_INPUT: 'err.INVALID_INPUT',
  BELOW_DELIVERED: 'err.BELOW_DELIVERED',
  UNCHANGED_NEED: 'err.UNCHANGED_NEED',
  ROUND_LIMIT: 'err.ROUND_LIMIT',
  THROTTLED: 'err.THROTTLED',
  BUSY: 'err.BUSY',
  CREATION_PAUSED: 'err.CREATION_PAUSED',
  BAD_REQUEST: 'err.BAD_REQUEST',
  MISSING_KEY: 'err.MISSING_KEY',
  TOO_LARGE: 'err.TOO_LARGE',
  JSON_REQUIRED: 'err.JSON_REQUIRED',
  INTERNAL: 'err.INTERNAL',
  ROUND_MISMATCH: 'err.ROUND_MISMATCH',
};

export function getApiErrorMessage(err: ApiError, t: TranslateFn): string {
  const key = ERROR_CODE_KEYS[err.code];
  const base = key ? t(key) : err.message;
  if (err.retryAfterSeconds !== null && err.retryAfterSeconds > 0) {
    return `${base} ${t('err.retryAfter', { seconds: err.retryAfterSeconds })}`;
  }
  return base;
}

export function formatApiErrorBanner(
  err: unknown,
  t: TranslateFn,
  fallbackKey: MessageKey,
): string {
  if (err instanceof ApiError) {
    const localized = getApiErrorMessage(err, t);
    const suffix = err.requestId ? ` (${err.requestId})` : '';
    return `${err.code}: ${localized}${suffix}`;
  }
  return t(fallbackKey);
}

export function getSyncBlockMessage(
  syncStatus: SyncStatus,
  t: TranslateFn,
): string | null {
  switch (syncStatus.blockReasonCode) {
    case 'offline':
      return t('sync.block.offline');
    case 'terminal':
      return syncStatus.terminalError
        ? getApiErrorMessage(syncStatus.terminalError, t)
        : syncStatus.blockReason;
    case 'waiting':
      return t('sync.block.waiting');
    case 'stale':
      return t('sync.block.stale');
    case 'mutating':
      return t('sync.block.mutating');
    default:
      return null;
  }
}
