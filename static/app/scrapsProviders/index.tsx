import * as Sentry from '@sentry/react';

import {DiagnosticsContextProvider} from '@sentry/scraps/diagnostics';
import {ToastProvider} from '@sentry/scraps/toast';
import {TranslationContextProvider} from '@sentry/scraps/translation';

import {t, tct} from 'sentry/locale';

import {SentryFormErrorProvider} from './formError';
import {SentryLinkBehaviorProvider} from './link';
import {SentryOverlayProvider} from './overlay';
import {SentryPaginationProvider} from './pagination';

const sentryTranslation = {t, tct};

// Passing the whole SDK namespace would keep every export alive in the entry chunk.
const diagnostics = {captureException: Sentry.captureException, logger: Sentry.logger};

export function ScrapsProviders({children}: {children: React.ReactNode}) {
  return (
    <DiagnosticsContextProvider value={diagnostics}>
      <SentryFormErrorProvider>
        <TranslationContextProvider value={sentryTranslation}>
          <SentryPaginationProvider>
            <SentryLinkBehaviorProvider>
              <SentryOverlayProvider>
                <ToastProvider>{children}</ToastProvider>
              </SentryOverlayProvider>
            </SentryLinkBehaviorProvider>
          </SentryPaginationProvider>
        </TranslationContextProvider>
      </SentryFormErrorProvider>
    </DiagnosticsContextProvider>
  );
}
