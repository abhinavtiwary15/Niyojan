export type Locale = 'en' | 'hi' | 'bn' | 'mr' | 'ta';
export type TextDirection = 'ltr' | 'rtl';
export type LocaleReviewStatus = 'approved' | 'awaiting_fluent_review';

export interface LocaleDescriptor {
  code: Locale;
  englishName: string;
  /** Endonym written in the language’s own script. */
  nativeName: string;
  /** BCP 47 tag passed to Intl.NumberFormat / Intl.DateTimeFormat / Intl.PluralRules. */
  intlLocale: string;
  dir: TextDirection;
  reviewStatus: LocaleReviewStatus;
}

export const DEFAULT_LOCALE: Locale = 'en';

export const LOCALE_REGISTRY: readonly LocaleDescriptor[] = [
  {
    code: 'en',
    englishName: 'English',
    nativeName: 'English',
    intlLocale: 'en-IN',
    dir: 'ltr',
    reviewStatus: 'approved',
  },
  {
    code: 'hi',
    englishName: 'Hindi',
    nativeName: 'हिन्दी',
    intlLocale: 'hi-IN',
    dir: 'ltr',
    reviewStatus: 'approved',
  },
  {
    code: 'bn',
    englishName: 'Bengali',
    nativeName: 'বাংলা',
    intlLocale: 'bn-IN',
    dir: 'ltr',
    reviewStatus: 'awaiting_fluent_review',
  },
  {
    code: 'mr',
    englishName: 'Marathi',
    nativeName: 'मराठी',
    intlLocale: 'mr-IN',
    dir: 'ltr',
    reviewStatus: 'awaiting_fluent_review',
  },
  {
    code: 'ta',
    englishName: 'Tamil',
    nativeName: 'தமிழ்',
    intlLocale: 'ta-IN',
    dir: 'ltr',
    reviewStatus: 'awaiting_fluent_review',
  },
] as const;

const LOCALE_BY_CODE = new Map<string, LocaleDescriptor>(
  LOCALE_REGISTRY.map((entry) => [entry.code, entry]),
);

export function isSupportedLocale(value: unknown): value is Locale {
  return typeof value === 'string' && LOCALE_BY_CODE.has(value);
}

export function getLocaleMeta(locale: Locale): LocaleDescriptor {
  return LOCALE_BY_CODE.get(locale) ?? LOCALE_REGISTRY[0]!;
}
