import { ArrowLeft, List } from 'lucide-react';
import { useSyncExternalStore } from 'react';
import { useLocale } from '../i18n/locale';
import { BrandHome } from './BrandHome';
import { hasWorkspaceBack, subscribeToWorkspaceHistory } from './workspaceHistory';

export function WorkspaceBack({ onBack, onHome, assignments }: {
  onBack: () => void;
  onHome?: () => void;
  assignments?: boolean;
}) {
  const { t } = useLocale();
  const canGoBack = useSyncExternalStore(subscribeToWorkspaceHistory, hasWorkspaceBack);
  const label = t(assignments ? 'nav.assignments' : 'v2.btn.back');
  const Icon = assignments ? List : ArrowLeft;
  return (
    <>
      <button type="button" className="workspace-back" onClick={onBack}
        aria-label={label} title={label} disabled={!assignments && !canGoBack}>
        <Icon size={20} aria-hidden="true" />
        <span>{label}</span>
      </button>
      {onHome && <BrandHome onHome={onHome} />}
    </>
  );
}
