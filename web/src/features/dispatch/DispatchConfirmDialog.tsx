import { useLocale } from '../../i18n/locale';
import { ConfirmActionDialog } from '../../ui/ConfirmActionDialog';

interface DispatchConfirmDialogProps {
  title: string;
  body: string;
  confirmLabel: string;
  confirmingLabel: string;
  isPending: boolean;
  isDisabled?: boolean;
  errorText: string | null;
  onBack: () => void;
  onConfirm: () => void;
}

export function DispatchConfirmDialog({
  title, body, confirmLabel, confirmingLabel, isPending, isDisabled, errorText, onBack, onConfirm,
}: DispatchConfirmDialogProps) {
  const { t } = useLocale();
  return (
    <ConfirmActionDialog
      title={title}
      body={body}
      backLabel={t('v2.btn.back')}
      confirmLabel={isPending ? confirmingLabel : confirmLabel}
      busy={isPending}
      disabled={isDisabled}
      restoreFocus
      errorText={errorText}
      onBack={onBack}
      onConfirm={onConfirm}
    />
  );
}
