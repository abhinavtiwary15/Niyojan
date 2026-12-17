import type { SyncStatus } from '../api/queries';
import { useLocale } from '../i18n/locale';
import { formatIstDateTime, formatIstTime } from './format';
import { LanguageSwitch } from './LanguageSwitch';

interface TopBarProps {
  roleLabel: string;
  version?: number;
  expiresAt?: string | null;
  syncStatus: SyncStatus;
  onResetClick?: () => void;
}

export function TopBar({
  roleLabel,
  version,
  expiresAt,
  syncStatus,
  onResetClick,
}: TopBarProps) {
  const { locale, t } = useLocale();

  return (
    <header className="top-bar">
      <div className="top-bar-main">
        <div className="brand-group">
          <span className="brand-title">{t('brand.title')}</span>
          <span className="badge badge-sim" aria-label={t('badge.simulated')}>
            {t('badge.simulated')}
          </span>
          <span className="badge badge-role">{roleLabel}</span>
          {version !== undefined && (
            <span className="badge badge-version">v{version}</span>
          )}
        </div>
        <div className="top-bar-actions">
          <LanguageSwitch />
          {onResetClick && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onResetClick}
            >
              {t('topbar.resetBtn')}
            </button>
          )}
        </div>
      </div>

      <div className="top-bar-meta">
        <span>
          <strong>{t('topbar.sessionLabel')}</strong> {t('topbar.sessionNote')}
        </span>
        {expiresAt && (
          <span>
            <strong>{t('topbar.expiresLabel')}</strong> {formatIstDateTime(expiresAt, locale)}
          </span>
        )}
        <span>
          <strong>{t('topbar.lastRefreshLabel')}</strong>{' '}
          {syncStatus.lastRefreshMs ? formatIstTime(syncStatus.lastRefreshMs, locale) : '—'}
          {syncStatus.ageSeconds !== null
            ? t('topbar.agoSuffix', { seconds: syncStatus.ageSeconds })
            : ''}
        </span>
        <span
          className={`sync-pill ${
            !syncStatus.isOnline
              ? 'sync-offline'
              : syncStatus.isStale
                ? 'sync-stale'
                : 'sync-fresh'
          }`}
        >
          {!syncStatus.isOnline
            ? t('sync.offline')
            : syncStatus.isStale
              ? t('sync.stale')
              : t('sync.fresh')}
        </span>
      </div>
    </header>
  );
}
