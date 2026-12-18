import { WorkspaceBack } from '../../ui/WorkspaceBack';
import { Alert } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { useState } from 'react';
import type { TabSession } from '../../api/auth';
import type { SyncStatus } from '../../api/queries';
import type { Snapshot } from '../../api/types';
import { getSyncBlockMessage } from '../../i18n/errors';
import { useLocale } from '../../i18n/locale';
import { LanguageSwitch } from '../../ui/LanguageSwitch';
import { formatIstTime } from '../../ui/format';
import { DispatchView } from '../dispatch/DispatchView';
import type { OfflineHandoff } from './useOfflineHandoff';

interface VolunteerViewProps {
  onHome: () => void;
  onBack: () => void;
  visible: boolean;
  session: TabSession;
  snapshot: Snapshot;
  syncStatus: SyncStatus;
  offlineHandoff: OfflineHandoff;
}

export function VolunteerView({ session, snapshot, syncStatus, offlineHandoff, onBack, onHome, visible }: VolunteerViewProps) {
  const { locale, t } = useLocale();
  const [announcement, setAnnouncement] = useState<string | null>(null);
  const syncBlockMsg = getSyncBlockMessage(syncStatus, t);

  return (
    <div className="v1-shell operational-shell">
      <a className="skip-link" href="#dispatch-heading">
        {t('v1.skipToContent')}
      </a>



      <div className="v1-main-column">
        <header className="v1-header">
          <div className="v1-header-left">
            <WorkspaceBack onBack={onBack} onHome={onHome} />
            <h1 className="v1-page-title">{t('v2.header.title')}</h1>
          </div>

          <div className="v1-header-right">
            <Badge className="v1-badge-sim">{t('badge.simulated')}</Badge>
            <Badge className="v1-badge-role">
              {t('role.volunteer', { actor: snapshot.actor === 'v2' ? 'B' : 'A' })}
            </Badge>
            <span className="v1-header-meta tabular-nums">
              {t('topbar.lastRefreshLabel')}{' '}
              {syncStatus.lastRefreshMs ? formatIstTime(syncStatus.lastRefreshMs, locale) : '—'}
            </span>
            <LanguageSwitch />
          </div>
        </header>

        <main className="v1-workspace">
          <div className="sr-live" role="status" aria-live="polite">
            {announcement ?? ''}
          </div>

          {syncBlockMsg && (
            <Alert className="alert alert-warn" role="status">{syncBlockMsg}</Alert>
          )}

          <DispatchView
            visible={visible}
            session={session}
            snapshot={snapshot}
            syncStatus={syncStatus}
            onAnnouncement={setAnnouncement}
            offlineHandoff={offlineHandoff}
          />
        </main>
      </div>
    </div>
  );
}
