import {createPortal} from 'react-dom';

import {ToastProvider} from '@sentry/scraps/toast';
import {
  TranslationContextProvider,
  type TranslationContextValue,
} from '@sentry/scraps/translation';

import {SentryFormErrorProvider} from 'sentry/scrapsProviders/formError';
import {SentryLinkBehaviorProvider} from 'sentry/scrapsProviders/link';
import {SentryPaginationProvider} from 'sentry/scrapsProviders/pagination';

const testTranslation: TranslationContextValue = {
  t: (string, ...args) => {
    let index = 0;
    return string.replace(/%s/g, () => {
      const arg = args[index++];
      return typeof arg === 'string' || typeof arg === 'number' ? String(arg) : '';
    });
  },
  tct: template => template,
};

export function ScrapsTestingProviders({children}: {children: React.ReactNode}) {
  return (
    <SentryFormErrorProvider>
      <TranslationContextProvider value={testTranslation}>
        <SentryPaginationProvider>
          <SentryLinkBehaviorProvider>
            {children}
            {createPortal(<ToastProvider />, document.body)}
          </SentryLinkBehaviorProvider>
        </SentryPaginationProvider>
      </TranslationContextProvider>
    </SentryFormErrorProvider>
  );
}
