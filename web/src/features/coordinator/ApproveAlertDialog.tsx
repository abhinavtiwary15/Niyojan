import { useLocale } from '../../i18n/locale';
import { ConfirmActionDialog } from '../../ui/ConfirmActionDialog';

interface ApproveAlertDialogProps {
  bodyText: string;
  isApproving: boolean;
  errorText: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ApproveAlertDialog({
  bodyText, isApproving, errorText, onCancel, onConfirm,
}: ApproveAlertDialogProps) {
  const { t } = useLocale();
  return (
    <ConfirmActionDialog
      title={t('v1.approveDialog.title')}
      body={bodyText}
      backLabel={t('v1.approveDialog.backBtn')}
      confirmLabel={t(isApproving ? 'coord.approvingBtn' : 'v1.approveDialog.confirmBtn')}
      busy={isApproving}
      errorText={errorText}
      onBack={onCancel}
      onConfirm={onConfirm}
    />
  );
}
