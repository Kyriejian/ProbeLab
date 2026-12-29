import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, AlertTriangle, X } from 'lucide-react';

export interface ConfirmOptions {
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  closeOnBackdrop?: boolean;
}

export interface PromptOptions extends ConfirmOptions {
  defaultValue?: string;
  placeholder?: string;
  multiline?: boolean;
  inputLabel?: string;
  required?: boolean;
  validationMessage?: string;
  validate?: (value: string) => string | null | undefined;
}

interface DialogRequest {
  kind: 'confirm' | 'prompt';
  options: PromptOptions;
  resolve: (value: boolean | string | null) => void;
}

interface DialogContextValue {
  confirm: (options: ConfirmOptions | string) => Promise<boolean>;
  prompt: (options: PromptOptions) => Promise<string | null>;
}

const DialogContext = createContext<DialogContextValue | null>(null);

export const useDialog = (): DialogContextValue => {
  const ctx = useContext(DialogContext);
  if (!ctx) {
    throw new Error('useDialog must be used inside <DialogProvider>');
  }
  return ctx;
};

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface ConfirmDialogProps {
  open: boolean;
  kind?: 'confirm' | 'prompt';
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  defaultValue?: string;
  placeholder?: string;
  multiline?: boolean;
  inputLabel?: string;
  required?: boolean;
  validationMessage?: string;
  validate?: (value: string) => string | null | undefined;
  closeOnBackdrop?: boolean;
  confirmDisabled?: boolean;
  onConfirm: (value?: string) => void;
  onCancel: () => void;
}

export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  open,
  kind = 'confirm',
  title,
  description,
  confirmLabel,
  cancelLabel = '取消',
  danger = false,
  defaultValue = '',
  placeholder = '',
  multiline = false,
  inputLabel,
  required = false,
  validationMessage,
  validate,
  closeOnBackdrop = true,
  confirmDisabled = false,
  onConfirm,
  onCancel,
}) => {
  const [value, setValue] = useState(defaultValue);
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);

  const formRef = useRef<HTMLFormElement | null>(null);
  const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const confirmBtnRef = useRef<HTMLButtonElement | null>(null);
  const prevFocusedRef = useRef<HTMLElement | null>(null);

  const titleId = useId();
  const descId = useId();
  const inputId = useId();
  const errorId = useId();

  const runValidation = useCallback(
    (next: string): string | null => {
      if (kind !== 'prompt') return null;
      if (validate) {
        const res = validate(next);
        if (res) return res;
      }
      if (required && !next.trim()) {
        return validationMessage || '此项为必填内容';
      }
      return null;
    },
    [kind, validate, required, validationMessage],
  );

  // Capture/restore focus and set initial dialog focus
  useEffect(() => {
    if (!open) return;
    prevFocusedRef.current = document.activeElement as HTMLElement | null;
    setValue(defaultValue);
    setError(null);
    setTouched(false);

    const frame = window.requestAnimationFrame(() => {
      if (kind === 'prompt' && inputRef.current) {
        inputRef.current.focus();
        inputRef.current.select?.();
      } else {
        confirmBtnRef.current?.focus();
      }
    });

    return () => {
      window.cancelAnimationFrame(frame);
      const prev = prevFocusedRef.current;
      if (prev && typeof prev.focus === 'function' && prev.isConnected) {
        window.requestAnimationFrame(() => {
          prev.focus();
        });
      }
      prevFocusedRef.current = null;
    };
  }, [open, kind, defaultValue]);

  // Escape dismissal & Tab focus trap
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onCancel();
        return;
      }
      if (e.key === 'Tab' && formRef.current) {
        const focusables = Array.from(
          formRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        ).filter((el) => el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement as HTMLElement | null;
        if (e.shiftKey) {
          if (!active || active === first || !formRef.current.contains(active)) {
            e.preventDefault();
            last.focus();
          }
        } else if (!active || active === last || !formRef.current.contains(active)) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [open, onCancel]);

  if (!open) return null;

  const handleValueChange = (next: string) => {
    setValue(next);
    if (touched || error) {
      setError(runValidation(next));
    }
  };

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (confirmDisabled) return;
    if (kind === 'prompt') {
      setTouched(true);
      const err = runValidation(value);
      if (err) {
        setError(err);
        inputRef.current?.focus();
        return;
      }
    }
    onConfirm(kind === 'prompt' ? value : undefined);
  };

  const handleTextareaKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      submit();
    }
  };

  const describedBy = [
    description ? descId : null,
    kind === 'prompt' && error ? errorId : null,
  ]
    .filter(Boolean)
    .join(' ');

  const node = (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-black/40 p-4 dl-overlay-in"
      onClick={closeOnBackdrop ? onCancel : undefined}
    >
      <form
        ref={formRef}
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        role={danger ? 'alertdialog' : 'dialog'}
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={describedBy || undefined}
        noValidate
        className="dl-popover dl-pop-in w-full max-w-[420px] rounded-xl overflow-hidden"
      >
        <div className="px-4 pt-4 pb-3.5 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5 min-w-0">
              {danger && (
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border dl-status-err">
                  <AlertTriangle className="h-4 w-4" />
                </span>
              )}
              <div className="min-w-0">
                <h2
                  id={titleId}
                  className="text-[14.5px] font-semibold leading-snug tracking-[-0.01em]"
                  style={{ color: 'var(--dl-text)' }}
                >
                  {title}
                </h2>
                {description && (
                  <p
                    id={descId}
                    className="mt-1 text-[13px] leading-relaxed"
                    style={{ color: 'var(--dl-text-secondary)' }}
                  >
                    {description}
                  </p>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={onCancel}
              aria-label="关闭对话框"
              className="dl-interactive rounded-md p-1 hover:bg-[var(--dl-hover)] shrink-0"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {kind === 'prompt' && (
            <div className="space-y-1.5">
              {inputLabel && (
                <label
                  htmlFor={inputId}
                  className="block text-[12px] font-medium"
                  style={{ color: 'var(--dl-text-secondary)' }}
                >
                  {inputLabel}
                  {required && (
                    <span className="ml-0.5" style={{ color: 'var(--dl-status-err)' }}>
                      *
                    </span>
                  )}
                </label>
              )}
              {multiline ? (
                <textarea
                  id={inputId}
                  ref={(el) => {
                    inputRef.current = el;
                  }}
                  rows={3}
                  value={value}
                  onChange={(e) => handleValueChange(e.target.value)}
                  onKeyDown={handleTextareaKeyDown}
                  placeholder={placeholder}
                  aria-invalid={Boolean(error)}
                  aria-describedby={error ? errorId : undefined}
                  className="w-full rounded-lg border px-3 py-2 text-[13px] leading-relaxed outline-none resize-y transition-colors"
                  style={{
                    backgroundColor: 'var(--dl-subtle)',
                    borderColor: error ? 'var(--dl-status-err)' : 'var(--dl-border-strong)',
                    color: 'var(--dl-text)',
                  }}
                />
              ) : (
                <input
                  id={inputId}
                  ref={(el) => {
                    inputRef.current = el;
                  }}
                  type="text"
                  value={value}
                  onChange={(e) => handleValueChange(e.target.value)}
                  placeholder={placeholder}
                  aria-invalid={Boolean(error)}
                  aria-describedby={error ? errorId : undefined}
                  className="w-full h-9 rounded-lg border px-3 text-[13px] outline-none transition-colors"
                  style={{
                    backgroundColor: 'var(--dl-subtle)',
                    borderColor: error ? 'var(--dl-status-err)' : 'var(--dl-border-strong)',
                    color: 'var(--dl-text)',
                  }}
                />
              )}
              {error && (
                <p
                  id={errorId}
                  role="alert"
                  className="flex items-center gap-1.5 text-[12px] leading-snug"
                  style={{ color: 'var(--dl-status-err)' }}
                >
                  <AlertCircle className="h-3.5 w-3.5 shrink-0" />
                  <span>{error}</span>
                </p>
              )}
              {multiline && !error && (
                <div
                  className="flex items-center justify-end gap-1.5 text-[11.5px]"
                  style={{ color: 'var(--dl-text-muted)' }}
                >
                  <span>快捷提交</span>
                  <kbd className="dl-kbd">Ctrl</kbd>
                  <kbd className="dl-kbd">Enter</kbd>
                </div>
              )}
            </div>
          )}
        </div>

        <div
          className="px-4 py-2.5 border-t flex items-center justify-end gap-2"
          style={{
            borderColor: 'var(--dl-border-soft)',
            backgroundColor: 'var(--dl-sidebar)',
          }}
        >
          <button
            type="button"
            onClick={onCancel}
            className="dl-interactive h-8 rounded-md border px-3 text-[12.5px] font-medium hover:bg-[var(--dl-hover)]"
            style={{
              borderColor: 'var(--dl-border-strong)',
              backgroundColor: 'var(--dl-card)',
              color: 'var(--dl-text)',
            }}
          >
            {cancelLabel}
          </button>
          <button
            ref={confirmBtnRef}
            type="submit"
            disabled={confirmDisabled}
            className={`dl-interactive h-8 rounded-md px-3.5 text-[12.5px] font-medium disabled:opacity-50 disabled:cursor-not-allowed ${
              danger ? 'dl-btn-danger' : 'dl-btn-primary'
            }`}
          >
            {confirmLabel || (danger ? '确认删除' : '确定')}
          </button>
        </div>
      </form>
    </div>
  );

  return typeof document !== 'undefined' ? createPortal(node, document.body) : node;
};

export const DialogProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [queue, setQueue] = useState<DialogRequest[]>([]);
  const current = queue[0] || null;

  const confirm = useCallback((input: ConfirmOptions | string): Promise<boolean> => {
    const options: PromptOptions = typeof input === 'string' ? { title: input } : input;
    return new Promise<boolean>((resolve) => {
      setQueue((prev) => [
        ...prev,
        {
          kind: 'confirm',
          options,
          resolve: (val) => resolve(Boolean(val)),
        },
      ]);
    });
  }, []);

  const prompt = useCallback((options: PromptOptions): Promise<string | null> => {
    return new Promise<string | null>((resolve) => {
      setQueue((prev) => [
        ...prev,
        {
          kind: 'prompt',
          options,
          resolve: (val) => resolve(typeof val === 'string' ? val : null),
        },
      ]);
    });
  }, []);

  const closeCurrent = useCallback((result: boolean | string | null) => {
    setQueue((prev) => {
      if (!prev.length) return prev;
      const [head, ...rest] = prev;
      head.resolve(result);
      return rest;
    });
  }, []);

  return (
    <DialogContext.Provider value={{ confirm, prompt }}>
      {children}
      {current && (
        <ConfirmDialog
          open={true}
          kind={current.kind}
          title={current.options.title}
          description={current.options.description}
          confirmLabel={current.options.confirmLabel}
          cancelLabel={current.options.cancelLabel}
          danger={current.options.danger}
          defaultValue={current.options.defaultValue}
          placeholder={current.options.placeholder}
          multiline={current.options.multiline}
          inputLabel={current.options.inputLabel}
          required={current.options.required}
          validationMessage={current.options.validationMessage}
          validate={current.options.validate}
          closeOnBackdrop={current.options.closeOnBackdrop}
          onConfirm={(val) => closeCurrent(current.kind === 'prompt' ? (val ?? '') : true)}
          onCancel={() => closeCurrent(current.kind === 'prompt' ? null : false)}
        />
      )}
    </DialogContext.Provider>
  );
};
