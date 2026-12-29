import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, X } from 'lucide-react';

export interface ConfirmOptions {
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
}

export interface PromptOptions extends ConfirmOptions {
  defaultValue?: string;
  placeholder?: string;
  multiline?: boolean;
}

interface DialogRequest {
  kind: 'confirm' | 'prompt';
  options: PromptOptions;
  resolve: (value: any) => void;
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

export const ConfirmDialog: React.FC<{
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
  onConfirm: (value?: string) => void;
  onCancel: () => void;
}> = ({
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
  onConfirm,
  onCancel,
}) => {
  const [value, setValue] = useState(defaultValue);
  const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null);
  const confirmBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setValue(defaultValue);
    const id = window.requestAnimationFrame(() => {
      if (kind === 'prompt' && inputRef.current) {
        inputRef.current.focus();
        inputRef.current.select?.();
      } else {
        confirmBtnRef.current?.focus();
      }
    });
    return () => window.cancelAnimationFrame(id);
  }, [open, kind, defaultValue]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onCancel();
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, onCancel]);

  if (!open) return null;

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    onConfirm(kind === 'prompt' ? value : undefined);
  };

  const node = (
    <div
      className="fixed inset-0 z-[120] flex items-center justify-center bg-black/40 p-4 dl-overlay-in"
      onClick={onCancel}
    >
      <form
        onSubmit={submit}
        onClick={(e) => e.stopPropagation()}
        role={danger ? 'alertdialog' : 'dialog'}
        aria-modal="true"
        aria-labelledby="dl-confirm-dialog-title"
        className="dl-popover dl-sheet-in w-full max-w-[420px] rounded-2xl overflow-hidden"
      >
        <div className="px-5 pt-5 pb-4 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5 min-w-0">
              {danger && (
                <span
                  className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border dl-status-err"
                >
                  <AlertTriangle className="h-4 w-4" />
                </span>
              )}
              <div className="min-w-0">
                <h2
                  id="dl-confirm-dialog-title"
                  className="text-[15px] font-semibold leading-snug"
                  style={{ color: 'var(--dl-text)' }}
                >
                  {title}
                </h2>
                {description && (
                  <p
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
              className="rounded-lg p-1 hover:bg-[var(--dl-hover)] shrink-0"
              style={{ color: 'var(--dl-text-muted)' }}
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {kind === 'prompt' &&
            (multiline ? (
              <textarea
                ref={(el) => {
                  inputRef.current = el;
                }}
                rows={3}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder={placeholder}
                className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none resize-y"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border-strong)',
                  color: 'var(--dl-text)',
                }}
              />
            ) : (
              <input
                ref={(el) => {
                  inputRef.current = el;
                }}
                type="text"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder={placeholder}
                className="w-full rounded-lg border px-3 py-2 text-[13.5px] outline-none"
                style={{
                  backgroundColor: 'var(--dl-subtle)',
                  borderColor: 'var(--dl-border-strong)',
                  color: 'var(--dl-text)',
                }}
              />
            ))}
        </div>

        <div
          className="px-5 py-3 border-t flex items-center justify-end gap-2"
          style={{ borderColor: 'var(--dl-border)', backgroundColor: 'var(--dl-sidebar)' }}
        >
          <button
            type="button"
            onClick={onCancel}
            className="dl-interactive rounded-lg border px-3.5 py-1.5 text-[13px] font-medium hover:bg-[var(--dl-hover)]"
            style={{ borderColor: 'var(--dl-border-strong)', color: 'var(--dl-text)' }}
          >
            {cancelLabel}
          </button>
          <button
            ref={confirmBtnRef}
            type="submit"
            className={`dl-interactive rounded-lg px-3.5 py-1.5 text-[13px] font-medium ${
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
      setQueue((prev) => [...prev, { kind: 'confirm', options, resolve }]);
    });
  }, []);

  const prompt = useCallback((options: PromptOptions): Promise<string | null> => {
    return new Promise<string | null>((resolve) => {
      setQueue((prev) => [...prev, { kind: 'prompt', options, resolve }]);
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
          onConfirm={(val) => closeCurrent(current.kind === 'prompt' ? (val ?? '') : true)}
          onCancel={() => closeCurrent(current.kind === 'prompt' ? null : false)}
        />
      )}
    </DialogContext.Provider>
  );
};
