import { useCallback, useEffect, useState } from 'react';

/**
 * Round 1 UI streamlining: "实验室 / 高级编排功能" toggle.
 * Off by default; persisted in localStorage; restores all advanced studios and
 * settings tabs losslessly when enabled.
 */
export const LABS_STORAGE_KEY = 'probelab_experimental_labs';
const LABS_EVENT = 'probelab:labs-change';

export function readLabsEnabled(): boolean {
  try {
    return localStorage.getItem(LABS_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export function writeLabsEnabled(enabled: boolean): void {
  try {
    localStorage.setItem(LABS_STORAGE_KEY, enabled ? 'true' : 'false');
  } catch {
    // ignore storage failures (private mode etc.)
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(LABS_EVENT, { detail: enabled }));
  }
}

export function useLabsEnabled(): [boolean, (next: boolean) => void] {
  const [enabled, setEnabled] = useState<boolean>(() => readLabsEnabled());
  useEffect(() => {
    const sync = () => setEnabled(readLabsEnabled());
    const onStorage = (e: StorageEvent) => {
      if (e.key === LABS_STORAGE_KEY) sync();
    };
    window.addEventListener(LABS_EVENT, sync);
    window.addEventListener('storage', onStorage);
    return () => {
      window.removeEventListener(LABS_EVENT, sync);
      window.removeEventListener('storage', onStorage);
    };
  }, []);
  const set = useCallback((next: boolean) => {
    writeLabsEnabled(next);
    setEnabled(next);
  }, []);
  return [enabled, set];
}
