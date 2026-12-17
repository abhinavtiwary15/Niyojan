import { useEffect, useId, useRef } from 'react';
import { useLocale } from '../../i18n/locale';

interface ApproveAlertDialogProps {
  bodyText: string;
  isApproving: boolean;
  errorText: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ApproveAlertDialog({
  bodyText,
  isApproving,
  errorText,
  onCancel,
  onConfirm,
}: ApproveAlertDialogProps) {
  const { t } = useLocale();
  const titleId = useId();
  const descId = useId();
  const backBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    backBtnRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isApproving) {
        e.preventDefault();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isApproving, onCancel]);

  return (
    <div
      className="v1-backdrop v1-backdrop--center"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isApproving) {
          onCancel();
        }
      }}
    >
      <section
        className="v1-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
      >
        <h2 id={titleId} className="v1-overlay-title">
          {t('v1.approveDialog.title')}
        </h2>
        <p id={descId} className="v1-decision-body">
          {bodyText}
        </p>

        {errorText && (
          <div className="alert alert-error" role="alert">
            {errorText}
          </div>
        )}

        <div className="v1-overlay-footer">
          <button
            ref={backBtnRef}
            type="button"
            className="v1-btn-secondary"
            onClick={onCancel}
            disabled={isApproving}
          >
            {t('v1.approveDialog.backBtn')}
          </button>
          <button
            type="button"
            className="v1-btn-primary-lg"
            onClick={onConfirm}
            disabled={isApproving}
          >
            {isApproving ? t('coord.approvingBtn') : t('v1.approveDialog.confirmBtn')}
          </button>
        </div>
      </section>
    </div>
  );
}
