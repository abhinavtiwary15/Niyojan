import type { LoadStatus, Policy, ProposalBlocker, ProposalChange, SiteState } from '../api/types';
import type { MessageKey } from '../i18n/messages';
import { getLocaleMeta, type Locale } from '../i18n/registry';

type TranslateFn = (key: MessageKey, vars?: Record<string, string | number>) => string;

const istDateTimeFormatters = new Map<string, Intl.DateTimeFormat>();
const istTimeOnlyFormatters = new Map<string, Intl.DateTimeFormat>();
const numberFormatters = new Map<string, Intl.NumberFormat>();
const pluralRulesMap = new Map<string, Intl.PluralRules>();

function getIstDateTimeFormatter(intlLocale: string): Intl.DateTimeFormat {
  let fmt = istDateTimeFormatters.get(intlLocale);
  if (!fmt) {
    fmt = new Intl.DateTimeFormat(intlLocale, {
      timeZone: 'Asia/Kolkata',
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
    istDateTimeFormatters.set(intlLocale, fmt);
  }
  return fmt;
}

function getIstTimeOnlyFormatter(intlLocale: string): Intl.DateTimeFormat {
  let fmt = istTimeOnlyFormatters.get(intlLocale);
  if (!fmt) {
    fmt = new Intl.DateTimeFormat(intlLocale, {
      timeZone: 'Asia/Kolkata',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    });
    istTimeOnlyFormatters.set(intlLocale, fmt);
  }
  return fmt;
}

export function formatLocaleNumber(value: number, locale: Locale = 'en'): string {
  const intlLocale = getLocaleMeta(locale).intlLocale;
  let fmt = numberFormatters.get(intlLocale);
  if (!fmt) {
    fmt = new Intl.NumberFormat(intlLocale);
    numberFormatters.set(intlLocale, fmt);
  }
  return fmt.format(value);
}

export function selectPluralCategory(count: number, locale: Locale = 'en'): Intl.LDMLPluralRule {
  const intlLocale = getLocaleMeta(locale).intlLocale;
  let rules = pluralRulesMap.get(intlLocale);
  if (!rules) {
    rules = new Intl.PluralRules(intlLocale);
    pluralRulesMap.set(intlLocale, rules);
  }
  return rules.select(count);
}

export function formatIstDateTime(isoUtc: string, locale: Locale = 'en'): string {
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) return isoUtc;
  const intlLocale = getLocaleMeta(locale).intlLocale;
  return `${getIstDateTimeFormatter(intlLocale).format(date)} IST`;
}

export function formatIstTime(epochMs: number, locale: Locale = 'en'): string {
  const date = new Date(epochMs);
  if (Number.isNaN(date.getTime())) return '—';
  const intlLocale = getLocaleMeta(locale).intlLocale;
  return `${getIstTimeOnlyFormatter(intlLocale).format(date)} IST`;
}

const LOAD_STATUS_KEYS: Record<LoadStatus, MessageKey> = {
  OPEN: 'status.OPEN',
  CLAIMED: 'status.CLAIMED',
  OUT: 'status.OUT',
  RETURN_DUE: 'status.RETURN_DUE',
  CLOSED: 'status.CLOSED',
  CANCELLED: 'status.CANCELLED',
};

export type ResourceKind = 'blankets' | 'hygiene_kits';

export function formatUnitWord(resource: ResourceKind, count: number, t: TranslateFn): string {
  const singular = count === 1;
  if (resource === 'hygiene_kits') {
    return t(singular ? 'v3.unit.kit.one' : 'v3.unit.kit.other');
  }
  return t(singular ? 'v3.unit.blanket.one' : 'v3.unit.blanket.other');
}

export function formatPackWord(count: number, t: TranslateFn): string {
  return t(count === 1 ? 'v3.unit.pack.one' : 'v3.unit.pack.other');
}

export function formatUnitsAndPacks(
  count: number,
  resource: ResourceKind,
  packSize: number,
  t: TranslateFn,
): string {
  const unit = formatUnitWord(resource, count, t);
  if (packSize <= 1) {
    return `${count} ${unit}`;
  }
  const packs = Math.floor(count / packSize);
  const packUnit = formatPackWord(packs, t);
  return t('v3.unitsWithPacks', { count, unit, packs, packUnit });
}

export function formatLoadStatus(status: LoadStatus, t: TranslateFn): string {
  return t(LOAD_STATUS_KEYS[status]);
}

function formatBlocker(
  blocker: ProposalBlocker,
  change: ProposalChange,
  siteState: SiteState | undefined,
  policy: Policy | undefined,
  t: TranslateFn,
): string {
  const cap = policy?.capacity ?? 0;
  const min = siteState?.minimum ?? 0;
  switch (blocker) {
    case 'CAPACITY_BELOW_MINIMUM':
      return t('blocker.capacityBelowMinimum', { capacity: cap, minimum: min });
    case 'CAPACITY':
      return t('blocker.capacity', { capacity: cap });
    case 'LOW_STOCK':
      return t('blocker.lowStock');
    case 'BELOW_MINIMUM':
      return t('blocker.belowMinimum', { remaining: change.remaining, minimum: min });
    case 'IN_TRANSIT':
      return t('blocker.inTransit');
    case 'PACK_SIZE_PREVENTS_ALLOCATION':
      return t('blocker.packSizePreventsAllocation', { minimum: min, packSize: 5 });
  }
}

export function formatProposalReason(
  change: ProposalChange,
  siteState: SiteState | undefined,
  t: TranslateFn,
  locale: Locale,
  policy?: Policy,
): string {
  const delta = change.after - change.before;
  const absDelta = Math.abs(delta);
  const plural = locale === 'en' && absDelta !== 1 ? 's' : '';
  const blockersText = (change.blockers ?? [])
    .map((b) => formatBlocker(b, change, siteState, policy, t))
    .join(' ');

  switch (change.reason) {
    case 'RELEASE':
      return t('reason.release', { count: absDelta, plural });
    case 'ALLOCATE':
      return t('reason.allocate', { count: delta, plural });
    case 'PARTIAL': {
      const base = t('reason.partial', {
        count: delta,
        plural,
        remaining: change.remaining,
      });
      return blockersText ? `${base} ${blockersText}` : base;
    }
    case 'HELD': {
      if (blockersText) {
        const shortSuffix =
          change.shortBy > 0 ? ` ${t('reason.shortBySuffix', { shortBy: change.shortBy })}` : '';
        return `${blockersText}${shortSuffix}`;
      }
      if (siteState && change.shortBy > 0) {
        const outstanding = Math.max(0, siteState.need - siteState.delivered);
        if (change.remaining > 0 && change.remaining < siteState.minimum) {
          return t('reason.heldBelowMin', {
            site: change.site,
            needed: change.remaining,
            minimum: siteState.minimum,
            shortBy: change.shortBy,
          });
        }
        const availableAtDecision = Math.max(0, siteState.minimum - change.shortBy);
        return t('reason.heldLowStock', {
          site: change.site,
          outstanding,
          available: availableAtDecision,
          shortBy: change.shortBy,
        });
      }
      return t('reason.heldGeneric', {
        site: change.site,
        remaining: change.remaining,
        shortBy: change.shortBy,
      });
    }
    case 'IN_TRANSIT':
      return t('reason.inTransit', { remaining: change.remaining });
    case 'UNCHANGED': {
      const base =
        change.remaining > 0
          ? t('reason.unchangedRemaining', {
              after: change.after,
              remaining: change.remaining,
            })
          : t('reason.unchanged', { after: change.after });
      return blockersText ? `${base} ${blockersText}` : base;
    }
  }
}
