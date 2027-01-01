import * as Sentry from '@sentry/react';

import {ScrapsProvider} from '@sentry/scraps/provider';

import {t, tct} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';

import {sentryFormErrorMapper} from './formError';
import {useSentryLinkBehavior} from './link';
import {useSentryOverlay} from './overlay';
import {useSentryCursorHandler} from './pagination';

const sentryTranslation = {t, tct};

// ThemeAndStyleProvider owns the theme until every organization has theme
// variants. GlobalModal and GlobalDrawer mount below the organization
// providers that modal and drawer content reads.
const APP_OVERLAY_HOSTS = {drawer: false, modal: false};

export function ScrapsProviders({children}: {children: React.ReactNode}) {
  const link = useSentryLinkBehavior();
  const location = useLocation();
  const onCursor = useSentryCursorHandler();
  const overlay = useSentryOverlay();

  return (
    <ScrapsProvider
      theme={false}
      hosts={APP_OVERLAY_HOSTS}
      diagnostics={Sentry}
      formError={sentryFormErrorMapper}
      translation={sentryTranslation}
      link={link}
      location={location}
      onCursor={onCursor}
      overlay={overlay}
    >
      {children}
    </ScrapsProvider>
  );
}
