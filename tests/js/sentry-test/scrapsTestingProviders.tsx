import {createPortal} from 'react-dom';

import {FormErrorContextProvider} from '@sentry/scraps/form/formErrorContext';
import {LinkBehaviorContextProvider} from '@sentry/scraps/link';
import {PaginationBehaviorContextProvider} from '@sentry/scraps/pagination';
import {ToastProvider} from '@sentry/scraps/toast';
import {
  TranslationContextProvider,
  type TranslationContextValue,
} from '@sentry/scraps/translation';

import {sentryFormErrorMapper} from 'sentry/scrapsProviders/formError';
import {useSentryLinkBehavior} from 'sentry/scrapsProviders/link';
import {useSentryCursorHandler} from 'sentry/scrapsProviders/pagination';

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
  const link = useSentryLinkBehavior();
  const onCursor = useSentryCursorHandler();

  return (
    <FormErrorContextProvider value={sentryFormErrorMapper}>
      <TranslationContextProvider value={testTranslation}>
        <PaginationBehaviorContextProvider value={onCursor}>
          <LinkBehaviorContextProvider value={link}>
            {children}
            {createPortal(<ToastProvider />, document.body)}
          </LinkBehaviorContextProvider>
        </PaginationBehaviorContextProvider>
      </TranslationContextProvider>
    </FormErrorContextProvider>
  );
}
