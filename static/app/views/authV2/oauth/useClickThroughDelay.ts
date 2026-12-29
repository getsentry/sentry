import {useEffect, useState} from 'react';

const DELAY_MS = 1000;

/**
 * Delays approval after the first interaction to prevent click-through consent.
 * `remainingSeconds` is set only while the countdown runs.
 */
export function useClickThroughDelay() {
  const [deadline, setDeadline] = useState<number | null>(null);
  const [remainingMs, setRemainingMs] = useState(DELAY_MS);
  const canInteract = remainingMs === 0;

  useEffect(() => {
    if (deadline === null || canInteract) {
      return;
    }

    const interval = window.setInterval(() => {
      setRemainingMs(Math.max(0, deadline - performance.now()));
    }, 100);

    return () => window.clearInterval(interval);
  }, [deadline, canInteract]);

  useEffect(() => {
    const events = ['pointermove', 'pointerdown', 'keydown'] as const;
    const removeListeners = () => {
      events.forEach(event => document.removeEventListener(event, onFirstInteraction));
    };
    const onFirstInteraction = () => {
      removeListeners();
      setDeadline(performance.now() + DELAY_MS);
    };

    events.forEach(event => document.addEventListener(event, onFirstInteraction));

    return removeListeners;
  }, []);

  return {
    canInteract,
    remainingSeconds:
      deadline !== null && !canInteract
        ? (Math.ceil(remainingMs / 100) / 10).toFixed(1)
        : undefined,
  };
}
