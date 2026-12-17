import { useLocale } from '../i18n/locale';

export function LanguageSwitch() {
  const { locale, setLocale, t } = useLocale();

  return (
    <div className="lang-switch" role="group" aria-label={t('lang.switchLabel')}>
      <button
        type="button"
        className={`lang-btn ${locale === 'en' ? 'active' : ''}`}
        aria-pressed={locale === 'en'}
        onClick={() => setLocale('en')}
      >
        {t('lang.en')}
      </button>
      <button
        type="button"
        className={`lang-btn ${locale === 'hi' ? 'active' : ''}`}
        aria-pressed={locale === 'hi'}
        onClick={() => setLocale('hi')}
      >
        {t('lang.hi')}
      </button>
    </div>
  );
}
