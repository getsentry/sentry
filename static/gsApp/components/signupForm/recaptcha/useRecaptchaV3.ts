import {useEffect, useRef} from 'react';

import {loadRecaptcha} from './loadRecaptcha';

/**
 * Prepare an invisible v3 widget on mount and request a fresh signup token on demand.
 */
export function useRecaptchaV3(siteKey: string) {
  const container = useRef<HTMLDivElement>(null);
  const execute = useRef<Promise<(() => PromiseLike<string>) | null> | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element) {
      return;
    }

    const controller = new AbortController();
    execute.current = loadRecaptcha()
      .then(api => {
        if (controller.signal.aborted) {
          return null;
        }

        const widget = api.render(element, {sitekey: siteKey, size: 'invisible'});
        return () => api.execute(widget, {action: 'signup'});
      })
      .catch(() => null);

    return () => {
      controller.abort();
      execute.current = null;
      element.replaceChildren();
    };
  }, [siteKey]);

  return {
    container,
    async getToken() {
      const run = await execute.current;
      if (!run) {
        throw new Error('reCAPTCHA is unavailable');
      }

      const {promise, reject} = Promise.withResolvers<string>();
      const timeout = window.setTimeout(
        () => reject(new Error('reCAPTCHA timed out')),
        10_000
      );
      const token = await Promise.race([run(), promise]).finally(() =>
        window.clearTimeout(timeout)
      );
      if (!token) {
        throw new Error('reCAPTCHA did not return a token');
      }
      return token;
    },
  };
}
