import { useLocale } from '../i18n/locale';

export function BrandHome({ onHome }: { onHome?: () => void }) {
  const { t } = useLocale();
  const mark = (
    <>
      <svg width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <rect width="36" height="36" rx="9" fill="currentColor" className="brand-mark-ground" />
        <path d="M10 13.5 18 9l8 4.5v9L18 27l-8-4.5v-9Z" stroke="var(--brand-line, #fff6e3)" strokeWidth="1.6" strokeLinejoin="round" />
        <path d="M10 13.5 18 18l8-4.5M18 18v9m-4-15.75 8 4.5" stroke="var(--brand-line, #fff6e3)" strokeWidth="1.6" strokeLinejoin="round" />
        <path d="m22 19.6 2-1.13" stroke="#e9ad64" strokeWidth="1.6" strokeLinecap="round" />
      </svg>
      <span translate="no">Niyojan</span>
    </>
  );
  return onHome ? (
    <a className="niyojan-brand" href="?screen=landing" title={t('site.home')} onClick={(event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      onHome();
    }}>{mark}</a>
  ) : <span className="niyojan-brand">{mark}</span>;
}
