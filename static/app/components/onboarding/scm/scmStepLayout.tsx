import type {ReactNode} from 'react';

import {Stack} from '@sentry/scraps/layout';

import {SCM_STEP_CONTENT_WIDTH} from 'sentry/components/onboarding/consts';

interface ScmStepLayoutProps {
  children: ReactNode;
}

/**
 * The column every SCM step's content sits in: capped, centered on the page,
 * and left-aligned inside.
 */
export function ScmStepLayout({children}: ScmStepLayoutProps) {
  return (
    <Stack align="center" width="100%">
      <Stack width="100%" maxWidth={SCM_STEP_CONTENT_WIDTH}>
        <Stack gap="3xl" width="100%" minWidth={0}>
          {children}
        </Stack>
      </Stack>
    </Stack>
  );
}
