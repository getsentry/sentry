type Recaptcha = Pick<ReCaptchaV2.ReCaptcha, 'ready' | 'render'> & {
  // Explicitly rendered v3 widgets use the numeric client ID from render().
  execute: (widgetId: number, action: ReCaptchaV2.Action) => PromiseLike<string>;
};

let scriptLoad: Promise<Recaptcha> | undefined;

/**
 * Load the shared reCAPTCHA script once and resolve when its widget API is ready.
 */
export function loadRecaptcha(): Promise<Recaptcha> {
  scriptLoad ??= new Promise<Recaptcha>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://www.google.com/recaptcha/api.js?render=explicit';
    script.async = true;

    function fail() {
      window.clearTimeout(timeout);
      script.remove();
      reject(new Error('Could not load reCAPTCHA'));
    }

    const timeout = window.setTimeout(fail, 10_000);
    script.onerror = fail;
    script.onload = () => {
      const api = window.grecaptcha as (typeof grecaptcha & Recaptcha) | undefined;

      if (!api) {
        fail();
        return;
      }

      api.ready(() => {
        window.clearTimeout(timeout);
        resolve(api);
      });
    };

    document.head.appendChild(script);
  }).catch(error => {
    scriptLoad = undefined;
    throw error;
  });

  return scriptLoad;
}
