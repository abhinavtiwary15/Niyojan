import { useRef } from 'react';
import { Alert } from '@/components/ui/alert';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogTitle,
} from '@/components/ui/alert-dialog';

interface ConfirmActionDialogProps {
  title: string;
  body: string;
  backLabel: string;
  confirmLabel: string;
  busy: boolean;
  disabled?: boolean;
  restoreFocus?: boolean;
  onRestoreFocus?: () => void;
  errorText: string | null;
  onBack: () => void;
  onConfirm: () => void;
}

export function ConfirmActionDialog({
  title, body, backLabel, confirmLabel, busy, disabled, restoreFocus, onRestoreFocus, errorText, onBack, onConfirm,
}: ConfirmActionDialogProps) {
  const previousFocus = useRef<HTMLElement | null>(null);

  return (
    <AlertDialog open onOpenChange={(open) => {
      if (!open && !busy) onBack();
    }}>
      <AlertDialogContent
        className="v1-dialog"
        onOpenAutoFocus={() => {
          previousFocus.current = document.activeElement instanceof HTMLElement
            ? document.activeElement : null;
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (onRestoreFocus) onRestoreFocus();
          else if (restoreFocus && previousFocus.current?.isConnected) previousFocus.current.focus();
        }}
        onEscapeKeyDown={(event) => {
          if (busy) event.preventDefault();
        }}
      >
        <AlertDialogTitle className="v1-overlay-title">{title}</AlertDialogTitle>
        <AlertDialogDescription className="v1-decision-body">{body}</AlertDialogDescription>
        {errorText && <Alert variant="destructive" className="alert alert-error">{errorText}</Alert>}
        <AlertDialogFooter className="v1-overlay-footer">
          <AlertDialogCancel className="v1-btn-secondary" disabled={busy}>
            {backLabel}
          </AlertDialogCancel>
          <AlertDialogAction
            className="v1-btn-primary-lg"
            disabled={busy || disabled}
            onClick={(event) => {
              event.preventDefault();
              onConfirm();
            }}
          >
            {confirmLabel}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
