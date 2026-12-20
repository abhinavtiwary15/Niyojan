import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { SiteState } from '../../api/types';
import { useLocale } from '../../i18n/locale';
import { Alert } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet';
import type { ResourceKind } from '../../ui/format';

interface EditNeedSheetProps {
  visible: boolean;
  site: SiteState;
  reservedNow: number;
  resource?: ResourceKind;
  isSaving: boolean;
  serverError: string | null;
  onDirtyChange?: (dirty: boolean) => void;
  onClose: () => void;
  onRestoreFocus: () => void;
  onSave: (siteCode: string, need: number) => Promise<void>;
}

const WHOLE_NUMBER_RE = /^\d+$/;

export function EditNeedSheet({
  visible,
  site,
  reservedNow,
  resource = 'blankets',
  isSaving,
  serverError,
  onDirtyChange,
  onClose,
  onRestoreFocus,
  onSave,
}: EditNeedSheetProps) {
  const { t } = useLocale();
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
    <Sheet open={visible} onOpenChange={(open) => {
      if (!open) handleRequestClose();
    }}>
      <SheetContent
        className="v1-sheet"
        showCloseButton={false}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          inputRef.current?.focus();
          inputRef.current?.select();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onRestoreFocus();
        }}
      >
        <div>
          <SheetTitle className="v1-overlay-title">{t('v1.edit.title')}</SheetTitle>
          <SheetDescription className="v1-decision-body">
            {t('coord.siteLabel', { site: site.site })}
          </SheetDescription>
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
            <Alert variant="destructive" className="alert alert-error">{serverError}</Alert>
          )}

          {confirmDiscard && (
            <Alert className="alert alert-warn">
              <span>{t('v1.edit.unsavedPrompt')}</span>
              <div className="btn-row" style={{ marginTop: 8 }}>
                <Button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={onClose}
                >
                  {t('v1.edit.discardBtn')}
                </Button>
                <Button
                  type="button"
                  className="v1-btn-secondary"
                  onClick={() => setConfirmDiscard(false)}
                >
                  {t('v1.edit.keepEditingBtn')}
                </Button>
              </div>
            </Alert>
          )}

          <div className="v1-overlay-footer">
            <Button
              type="button"
              className="v1-btn-secondary"
              onClick={handleRequestClose}
              disabled={isSaving}
            >
              {t('coord.cancelBtn')}
            </Button>
            <Button
              type="submit"
              className="v1-btn-primary-lg"
              disabled={isSaving}
            >
              {isSaving ? t('v1.edit.savingBtn') : t('v1.edit.saveBtn')}
            </Button>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
