import { useEffect, useRef, useState } from 'react';

export type KeyboardFlowView = 'chat' | 'library' | 'replication' | 'paper' | 'projects';

export interface UseGlobalKeyboardFlowOptions {
  enabled?: boolean;
  onToggleSidebar: () => void;
  onNavigateView: (view: KeyboardFlowView) => void;
}

const CHORD_TIMEOUT_MS = 800;

const CHORD_MAP: Record<string, KeyboardFlowView> = {
  c: 'chat',
  l: 'library',
  r: 'replication',
  p: 'paper',
  e: 'projects',
};

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName.toLowerCase();
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return true;
  if (target.isContentEditable) return true;
  if (target.closest('[contenteditable="true"], [contenteditable=""]')) return true;
  return false;
}

function hasOpenDialog(): boolean {
  if (typeof document === 'undefined') return false;
  return Boolean(document.querySelector('[role="dialog"], [aria-modal="true"]'));
}

export function useGlobalKeyboardFlow({
  enabled = true,
  onToggleSidebar,
  onNavigateView,
}: UseGlobalKeyboardFlowOptions): { chordPending: boolean } {
  const [chordPending, setChordPending] = useState(false);
  const timerRef = useRef<number | null>(null);
  const pendingRef = useRef(false);

  const onToggleRef = useRef(onToggleSidebar);
  const onNavRef = useRef(onNavigateView);

  useEffect(() => {
    onToggleRef.current = onToggleSidebar;
    onNavRef.current = onNavigateView;
  }, [onToggleSidebar, onNavigateView]);

  useEffect(() => {
    if (!enabled) return;

    const clearChord = () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      pendingRef.current = false;
      setChordPending(false);
    };

    const onKeyDown = (e: KeyboardEvent) => {
      // IME composition guard (Chinese / Japanese / Korean input methods)
      if (e.isComposing || e.keyCode === 229) return;
      if (isEditableElement(e.target)) {
        if (pendingRef.current) clearChord();
        return;
      }
      if (hasOpenDialog()) {
        if (pendingRef.current) clearChord();
        return;
      }

      // Ctrl+\ or Meta+\ toggles sidebar
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key === '\\') {
        e.preventDefault();
        clearChord();
        onToggleRef.current();
        return;
      }

      // G-prefix chord ignores modifier keys
      if (e.ctrlKey || e.metaKey || e.altKey) {
        if (pendingRef.current) clearChord();
        return;
      }

      const key = e.key.toLowerCase();

      if (pendingRef.current) {
        const dest = CHORD_MAP[key];
        clearChord();
        if (dest) {
          e.preventDefault();
          onNavRef.current(dest);
        }
        return;
      }

      if (key === 'g' && !e.shiftKey) {
        pendingRef.current = true;
        setChordPending(true);
        timerRef.current = window.setTimeout(() => {
          clearChord();
        }, CHORD_TIMEOUT_MS);
      }
    };

    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      clearChord();
    };
  }, [enabled]);

  return { chordPending };
}
