import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { MESSAGES, type MessageKey } from './messages';
import {
  DEFAULT_LOCALE,
  getLocaleMeta,
  isSupportedLocale,
  type Locale,
  type TextDirection,
} from './registry';

export type { Locale, TextDirection };

const LOCALE_STORAGE_KEY = 'niyojan.locale';

function readInitialLocale(): Locale {
  try {
    const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (isSupportedLocale(stored)) {
      return stored;
    }
  } catch {
    // Ignore storage errors in restricted contexts
  }
  return DEFAULT_LOCALE;
}

export function formatMessage(
  template: string,
  vars?: Record<string, string | number>,
): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (_, key: string) =>
    key in vars ? String(vars[key]) : `{${key}}`,
  );
}

interface LocaleContextValue {
  locale: Locale;
  dir: TextDirection;
  setLocale: (next: Locale) => void;
  t: (key: MessageKey, vars?: Record<string, string | number>) => string;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => readInitialLocale());
  const meta = getLocaleMeta(locale);

  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = meta.dir;
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, locale);
    } catch {
      // Ignore storage errors
    }
  }, [locale, meta.dir]);

  const setLocale = (next: Locale) => {
    setLocaleState(next);
  };

  const t = (key: MessageKey, vars?: Record<string, string | number>): string => {
    const table = MESSAGES[locale];
    const template = table[key] ?? MESSAGES.en[key];
    return formatMessage(template, vars);
  };

  return (
    <LocaleContext.Provider value={{ locale, dir: meta.dir, setLocale, t }}>
      {children}
    </LocaleContext.Provider>
  );
}

export function useLocale(): LocaleContextValue {
  const ctx = useContext(LocaleContext);
  if (!ctx) {
    throw new Error('useLocale must be used within a LocaleProvider');
  }
  return ctx;
}
