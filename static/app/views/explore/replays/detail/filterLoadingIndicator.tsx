import type {ReactNode} from 'react';

import {Stack} from '@sentry/scraps/layout';
import {Spinner as LoadingIndicator} from '@sentry/scraps/spinner';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';

interface Props {
  children: ReactNode;
  isLoading: boolean;
}

export function FilterLoadingIndicator({children, isLoading}: Props) {
  return (
    <Stack justify="between" flexGrow={1} gap="md">
      {children}
      {isLoading ? (
        <Tooltip title={t('Data is still loading')}>
          <LoadingIndicator mini />
        </Tooltip>
      ) : null}
    </Stack>
  );
}
