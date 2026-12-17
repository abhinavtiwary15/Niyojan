import { useEffect, useId, useRef } from 'react';
import { useLocale } from '../../i18n/locale';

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
  title,
  body,
  confirmLabel,
  confirmingLabel,
  isPending,
  isDisabled = false,
  errorText,
  onBack,
  onConfirm,
}: DispatchConfirmDialogProps) {
  const { t } = useLocale();
  const titleId = useId();
  const descId = useId();
  const backBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    backBtnRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isPending) {
        e.preventDefault();
        onBack();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isPending, onBack]);

  return (
    <div
      className="v1-backdrop v1-backdrop--center"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isPending) {
          onBack();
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
          {title}
        </h2>
        <p id={descId} className="v1-decision-body">
          {body}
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
            onClick={onBack}
            disabled={isPending}
          >
            {t('v2.btn.back')}
          </button>
          <button
            type="button"
            className="v1-btn-primary-lg"
            onClick={onConfirm}
            disabled={isPending || isDisabled}
          >
            {isPending ? confirmingLabel : confirmLabel}
          </button>
        </div>
      </section>
    </div>
  );
}
