import { WorkspaceBack } from '../../ui/WorkspaceBack';
import { useLocale } from '../../i18n/locale';
import { LanguageSwitch } from '../../ui/LanguageSwitch';
import { formatIstDateTime, formatLoadStatus, formatUnitsAndPacks } from '../../ui/format';
import type { SavedHandoff } from './useOfflineHandoff';

interface OfflineHandoffCardProps {
  onHome: () => void;
  onBack: () => void;
  card: SavedHandoff;
  online: boolean;
  onForget: () => void;
}

export function OfflineHandoffCard({ card, online, onForget, onBack, onHome }: OfflineHandoffCardProps) {
  const { locale, t } = useLocale();
  const quantity = (count: number) => formatUnitsAndPacks(count, card.resource, card.packSize, t);

  return (
    <main className="page-shell">
      <section className="card offline-handoff-card" aria-labelledby="offline-handoff-heading">
        <header className="offline-handoff-heading">
          <WorkspaceBack onBack={onBack} onHome={onHome} />
          <h1 id="offline-handoff-heading">{t('handoff.title')}</h1>
          <LanguageSwitch />
        </header>
        <p className="alert alert-warn" role="status">
          {t(online ? 'handoff.reconnecting' : 'handoff.offline')}
        </p>
        <p className="muted">
          {t('v2.offline.lastConfirmed', {
            version: card.version,
            time: formatIstDateTime(new Date(card.syncedAt).toISOString(), locale),
          })}
        </p>
        <h2>{t('coord.siteLabel', { site: card.site })}</h2>
        <p>{formatLoadStatus(card.status, t)}</p>
        <dl className="offline-handoff-quantities">
          {card.status === 'CLAIMED' && (
            <div><dt>{t('handoff.pickup')}</dt><dd>{quantity(card.units)}</dd></div>
          )}
          {card.status === 'OUT' && (
            <div><dt>{t('handoff.deliver')}</dt><dd>{quantity(card.toDeliver)}</dd></div>
          )}
          {card.status !== 'CLAIMED' && (
            <div><dt>{t('handoff.return')}</dt><dd>{quantity(card.toReturn)}</dd></div>
          )}
        </dl>
        <button type="button" className="v1-btn-secondary" onClick={onForget}>
          {t('handoff.forget')}
        </button>
      </section>
    </main>
  );
}
