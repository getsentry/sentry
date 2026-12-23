import type {ReactNode} from 'react';

import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';

export function OAuthLayout({
  children,
  title = t('Authorize Application'),
}: {
  children: ReactNode;
  title?: string;
}) {
  return (
    <Stack width="100%" maxWidth="400px" gap="xl">
      <SentryDocumentTitle title={title} />
      <Heading as="h1" size="3xl" align="center">
        {title}
      </Heading>
      {children}
    </Stack>
  );
}
