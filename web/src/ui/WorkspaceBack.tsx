import { ArrowLeft } from 'lucide-react';
import { useLocale } from '../i18n/locale';

export function WorkspaceBack({ onBack, assignments }: { onBack: () => void; assignments?: boolean }) {
  const { t } = useLocale();
  const label = t(assignments ? 'nav.assignments' : 'nav.home');
  return (
    <button type="button" className="workspace-back" onClick={onBack} aria-label={label} title={label}>
      <ArrowLeft size={20} aria-hidden="true" />
      <span>{label}</span>
    </button>
  );
}
