import { useLocale } from '../i18n/locale';
import { LOCALE_REGISTRY } from '../i18n/registry';

export function LanguageSwitch() {
  const { locale, setLocale, t } = useLocale();

  return (
    <div className="lang-switch" role="group" aria-label={t('lang.switchLabel')}>
      {LOCALE_REGISTRY.map((entry) => (
        <button
          key={entry.code}
          type="button"
          lang={entry.code}
          dir={entry.dir}
          className={`lang-btn ${locale === entry.code ? 'active' : ''}`}
          aria-pressed={locale === entry.code}
          onClick={() => setLocale(entry.code)}
        >
          {entry.nativeName}
        </button>
      ))}
    </div>
  );
}
