import { WorkspaceBack } from '../../ui/WorkspaceBack';
import { Alert } from '@/components/ui/alert';
import { Sidebar, SidebarProvider } from '@/components/ui/sidebar';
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
  visible: boolean;
  session: TabSession;
  snapshot: Snapshot;
  syncStatus: SyncStatus;
  offlineHandoff: OfflineHandoff;
}

export function VolunteerView({ session, snapshot, syncStatus, offlineHandoff, onHome, visible }: VolunteerViewProps) {
  const { locale, t } = useLocale();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [announcement, setAnnouncement] = useState<string | null>(null);
  const syncBlockMsg = getSyncBlockMessage(syncStatus, t);

  return (
    <SidebarProvider className="v1-shell">
      <a className="skip-link" href="#dispatch-heading">
        {t('v1.skipToContent')}
      </a>

      <Sidebar collapsible="none" role="complementary" className={`v1-rail ${mobileMenuOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="v1-rail-brand">
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
            <rect x="2" y="2" width="7" height="7" rx="1.5" fill="#DDEEFF" />
            <rect x="11" y="5" width="7" height="7" rx="1.5" fill="#185ABD" />
            <rect x="2" y="11" width="7" height="7" rx="1.5" fill="#DDEEFF" fillOpacity="0.6" />
          </svg>
          <span>{t('v1.brand')}</span>
        </div>

        <nav className="v1-rail-nav">
          <a
            href="#dispatch-heading"
            className="v1-rail-link active"
            aria-current="page"
            onClick={(e) => {
              e.preventDefault();
              setMobileMenuOpen(false);
            }}
          >
            <span className="v1-rail-dot" aria-hidden="true" />
            <span>{t('v1.nav.dispatch')}</span>
          </a>
        </nav>
      </Sidebar>

      <div className="v1-main-column">
        <header className="v1-header">
          <div className="v1-header-left">
            <WorkspaceBack onBack={onHome} />
            <button
              type="button"
              className="v1-mobile-menu-btn"
              aria-expanded={mobileMenuOpen}
              onClick={() => setMobileMenuOpen((v) => !v)}
            >
              {t('v1.nav.menuBtn')}
            </button>
            <h1 className="v1-page-title">{t('v2.header.title')}</h1>
          </div>

          <div className="v1-header-right">
            <Badge className="v1-badge-sim">{t('start.sandbox')}</Badge>
            <Badge className="v1-badge-role">
              {t('role.volunteer', { actor: snapshot.actor.toUpperCase() })}
            </Badge>
            <span className="v1-header-meta tabular-nums">
              v{snapshot.version} ·{' '}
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
    </SidebarProvider>
  );
}
