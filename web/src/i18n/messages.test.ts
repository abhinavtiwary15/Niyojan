import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { MESSAGES, type MessageKey } from './messages.ts';
import { LOCALE_REGISTRY, getLocaleMeta, isSupportedLocale } from './registry.ts';

function extractPlaceholders(template: string): string[] {
  const matches = template.match(/\{(\w+)\}/g) ?? [];
  return [...new Set(matches)].sort();
}

const CRITICAL_VOLUNTEER_AND_ERROR_KEYS: readonly MessageKey[] = [
  'v2.header.title',
  'v2.tab.available',
  'v2.tab.myTasks',
  'v2.tab.completed',
  'v2.btn.claimTask',
  'v2.btn.confirmPickup',
  'v2.btn.confirmDelivery',
  'v2.dialog.pickupBody',
  'v2.dialog.deliveryBody',
  'v2.err.taskChanged',
  'vol.updatedOutWithReturn',
  'vol.updatedOut',
  'vol.updatedClaimed',
  'vol.confirmUpdatedBtn',
  'vol.announcedConfirmed',
  'vol.returnBtn',
  'err.TIMEOUT',
  'err.NETWORK_ERROR',
  'err.EXPIRED',
  'err.STALE_INSTRUCTION',
  'err.ALREADY_CLAIMED',
  'err.FORBIDDEN',
  'sync.block.offline',
  'handoff.title',
  'handoff.offline',
  'handoff.reconnecting',
  'handoff.pickup',
  'handoff.deliver',
  'handoff.return',
  'handoff.save',
  'handoff.forget',
  'handoff.saved',
  'handoff.unavailable',
  'handoff.unavailableHelp',
  'handoff.saveFailed',
  'v2.offline.lastConfirmed',
  'v3.unit.blanket.other',
  'v3.unit.kit.other',
  'export.jsonBtn',
  'export.csvBtn',
];

describe('i18n locale registry & message parity', () => {
  const enKeys = Object.keys(MESSAGES.en) as MessageKey[];

  it('registers five locales with native endonyms and valid directions', () => {
    const codes = LOCALE_REGISTRY.map((l) => l.code);
    assert.deepEqual(codes, ['en', 'hi', 'bn', 'mr', 'ta']);
    assert.equal(getLocaleMeta('en').nativeName, 'English');
    assert.equal(getLocaleMeta('hi').nativeName, 'हिन्दी');
    assert.equal(getLocaleMeta('bn').nativeName, 'বাংলা');
    assert.equal(getLocaleMeta('mr').nativeName, 'मराठी');
    assert.equal(getLocaleMeta('ta').nativeName, 'தமிழ்');
    assert.equal(getLocaleMeta('mr').reviewStatus, 'awaiting_fluent_review');
    assert.equal(getLocaleMeta('ta').reviewStatus, 'awaiting_fluent_review');
    assert.equal(isSupportedLocale('bn'), true);
    assert.equal(isSupportedLocale('fr'), false);
    for (const entry of LOCALE_REGISTRY) {
      assert.ok(entry.dir === 'ltr' || entry.dir === 'rtl');
      assert.ok(entry.code in MESSAGES);
    }
  });

  it('has zero missing or extra keys across all registered locales', () => {
    const enSet = new Set<string>(enKeys);
    for (const entry of LOCALE_REGISTRY) {
      const table = MESSAGES[entry.code];
      const keys = Object.keys(table);
      const missing = enKeys.filter((k) => !(k in table) || table[k].trim().length === 0);
      const extra = keys.filter((k) => !enSet.has(k));
      assert.deepEqual(missing, [], `Missing/empty keys in ${entry.code}`);
      assert.deepEqual(extra, [], `Extra keys in ${entry.code}`);
    }
  });

  it('preserves identical {placeholder} variables across all locales', () => {
    const optionalEnglishOnly = new Set(['{plural}']);
    for (const entry of LOCALE_REGISTRY) {
      if (entry.code === 'en') continue;
      const table = MESSAGES[entry.code];
      for (const key of enKeys) {
        const enVars = extractPlaceholders(MESSAGES.en[key]).filter(
          (v) => !optionalEnglishOnly.has(v),
        );
        const locVars = extractPlaceholders(table[key]).filter(
          (v) => !optionalEnglishOnly.has(v),
        );
        assert.deepEqual(
          locVars,
          enVars,
          `Placeholder mismatch for ${entry.code}.${key}: expected ${enVars.join(',')}, got ${locVars.join(',')}`,
        );
      }
    }
  });

  it('uses the expected script in critical volunteer, offline handoff, and error messages', () => {
    const scripts = {
      hi: /[\u0900-\u097F]/,
      bn: /[\u0980-\u09FF]/,
      mr: /[\u0900-\u097F]/,
      ta: /[\u0B80-\u0BFF]/,
    } as const;

    for (const locale of Object.keys(scripts) as Array<keyof typeof scripts>) {
      for (const key of CRITICAL_VOLUNTEER_AND_ERROR_KEYS) {
        const message = MESSAGES[locale][key];
        assert.notEqual(message, MESSAGES.en[key], `${locale}.${key} must not match en verbatim`);
        assert.ok(scripts[locale].test(message), `${locale}.${key} must use the expected script`);
      }
    }
  });
});
