import {Fragment} from 'react';

import {DetailedError} from 'sentry/components/errors/detailedError';
import {NotFound} from 'sentry/components/errors/notFound';
import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {t} from 'sentry/locale';
import type {useLoadReplayReader} from 'sentry/utils/replays/hooks/useLoadReplayReader';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';

type ReaderResult = ReturnType<typeof useLoadReplayReader>;

interface Props {
  fetchError: ReaderResult['fetchError'];
  onRetry: ReaderResult['onRetry'];
}

export function ReplayDetailsError({fetchError, onRetry}: Props) {
  const organization = useOrganization();
  const reasons = [
    t('The replay is still processing'),
    t('The replay has been deleted by a member in your organization'),
    t('There is an internal systems error'),
  ];
  return fetchError instanceof RequestError && fetchError.status === 404 ? (
    <NotFound
      returnTo={{
        label: t('Return to replays'),
        to: makeReplaysPathname({path: '/', organization}),
      }}
    />
  ) : (
    <DetailedError
      onRetry={onRetry}
      hideSupportLinks
      heading={t('There was an error while fetching this Replay')}
      message={
        <Fragment>
          <p>{t('This could be due to these reasons:')}</p>
          <List symbol="bullet">
            {reasons.map((reason, i) => (
              <ListItem key={i}>{reason}</ListItem>
            ))}
          </List>
        </Fragment>
      }
    />
  );
}
