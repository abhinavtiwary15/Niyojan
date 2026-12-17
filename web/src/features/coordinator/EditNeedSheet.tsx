import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { SiteState } from '../../api/types';
import { useLocale } from '../../i18n/locale';
import type { ResourceKind } from '../../ui/format';

interface EditNeedSheetProps {
  site: SiteState;
  reservedNow: number;
  resource?: ResourceKind;
  isSaving: boolean;
  serverError: string | null;
  onDirtyChange?: (dirty: boolean) => void;
  onClose: () => void;
  onSave: (siteCode: string, need: number) => Promise<void>;
}

const WHOLE_NUMBER_RE = /^\d+$/;

export function EditNeedSheet({
  site,
  reservedNow,
  resource = 'blankets',
  isSaving,
  serverError,
  onDirtyChange,
  onClose,
  onSave,
}: EditNeedSheetProps) {
  const { t } = useLocale();
  const titleId = useId();
  const inputId = useId();
  const helperId = useId();
  const errorId = useId();

  const [value, setValue] = useState<string>(String(site.need));
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  const inputRef = useRef<HTMLInputElement | null>(null);
  const isDirty = value.trim() !== String(site.need);

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isSaving) {
        e.preventDefault();
        if (isDirty && !confirmDiscard) {
          setConfirmDiscard(true);
        } else {
          onClose();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmDiscard, isDirty, isSaving, onClose]);

  const handleRequestClose = () => {
    if (isSaving) return;
    if (isDirty && !confirmDiscard) {
      setConfirmDiscard(true);
      return;
    }
    onClose();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (isSaving) return;
    const trimmed = value.trim();
    if (!WHOLE_NUMBER_RE.test(trimmed)) {
      setFieldError(t('v1.edit.invalidWholeNumber'));
      inputRef.current?.focus();
      return;
    }
    const parsed = Number(trimmed);
    if (!Number.isSafeInteger(parsed) || parsed < 0 || parsed > 9999) {
      setFieldError(t('v1.edit.invalidWholeNumber'));
      inputRef.current?.focus();
      return;
    }
    setFieldError(null);
    await onSave(site.site, parsed);
  };

  const describedBy = [helperId, fieldError ? errorId : null].filter(Boolean).join(' ');

  return (
    <div
      className="v1-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleRequestClose();
      }}
    >
      <section
        className="v1-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <div>
          <h2 id={titleId} className="v1-overlay-title">
            {t('v1.edit.title')}
          </h2>
          <p className="v1-decision-body">{t('coord.siteLabel', { site: site.site })}</p>
        </div>

        <div className="v1-sheet-meta">
          <div>
            <div className="muted">{t('v1.edit.reservedNow')}</div>
            <strong className="tabular-nums">{reservedNow}</strong>
          </div>
          <div>
            <div className="muted">{t('v1.edit.minimumTrip')}</div>
            <strong className="tabular-nums">{site.minimum}</strong>
          </div>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="v1-field">
          <label htmlFor={inputId}>
            {resource === 'hygiene_kits' ? t('v3.edit.fieldLabelKits') : t('v1.edit.fieldLabel')}
          </label>
          <input
            ref={inputRef}
            id={inputId}
            type="text"
            inputMode="numeric"
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              setFieldError(null);
              setConfirmDiscard(false);
            }}
            aria-describedby={describedBy}
            aria-invalid={fieldError !== null}
            disabled={isSaving}
          />
          <p id={helperId} className="v1-decision-helper">
            {t('v1.edit.helper')}
          </p>

          {fieldError && (
            <p id={errorId} className="v1-field-error" role="alert">
              {fieldError}
            </p>
          )}

          {serverError && (
            <div className="alert alert-error" role="alert">
              {serverError}
            </div>
          )}

          {confirmDiscard && (
            <div className="alert alert-warn" role="alert">
              <span>{t('v1.edit.unsavedPrompt')}</span>
              <div className="btn-row" style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={onClose}
                >
                  {t('v1.edit.discardBtn')}
                </button>
                <button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={() => setConfirmDiscard(false)}
                >
                  {t('v1.edit.keepEditingBtn')}
                </button>
              </div>
            </div>
          )}

          <div className="v1-overlay-footer" style={{ marginTop: 16 }}>
            <button
              type="button"
              className="v1-btn-secondary"
              onClick={handleRequestClose}
              disabled={isSaving}
            >
              {t('coord.cancelBtn')}
            </button>
            <button
              type="submit"
              className="v1-btn-primary-lg"
              disabled={isSaving}
            >
              {isSaving ? t('v1.edit.savingBtn') : t('v1.edit.saveBtn')}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
