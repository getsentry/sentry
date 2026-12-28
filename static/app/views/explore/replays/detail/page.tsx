import {Stack} from '@sentry/scraps/layout';

import {NotFound} from 'sentry/components/errors/notFound';
import {ArchivedReplayAlert} from 'sentry/components/replays/alerts/archivedReplayAlert';
import {ReplayLoadingState} from 'sentry/components/replays/player/replayLoadingState';
import {ReplayProcessingError} from 'sentry/components/replays/replayProcessingError';
import {t} from 'sentry/locale';
import type {useLoadReplayReader} from 'sentry/utils/replays/hooks/useLoadReplayReader';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ReplayLayout} from './layout/replayLayout';
import {ReplayDetailsError} from './replayDetailsError';

type Props = {readerResult: ReturnType<typeof useLoadReplayReader>};

export function ReplayDetailsPage({readerResult}: Props) {
  const organization = useOrganization();

  return (
    <ReplayLoadingState
      readerResult={readerResult}
      renderArchived={() => (
        <Stack flex={1} padding="2xl 3xl">
          <ArchivedReplayAlert />
        </Stack>
      )}
      renderError={({fetchError, onRetry}) => (
        <Stack flex={1} padding="2xl 3xl">
          <ReplayDetailsError fetchError={fetchError} onRetry={onRetry} />
        </Stack>
      )}
      renderThrottled={({fetchError, onRetry}) => (
        <Stack flex={1} padding="2xl 3xl">
          <ReplayDetailsError fetchError={fetchError} onRetry={onRetry} />
        </Stack>
      )}
      renderLoading={({replayRecord}) => (
        <ReplayLayout isVideoReplay={false} replayRecord={replayRecord} isLoading />
      )}
      renderMissing={() => (
        <Stack flex={1} padding="2xl 3xl">
          <NotFound
            returnTo={{
              label: t('Return to replays'),
              to: makeReplaysPathname({path: '/', organization}),
            }}
          />
        </Stack>
      )}
      renderProcessingError={({replay}) =>
        replay?.hasTimelineData() ? (
          // The player shows the error in its place, and the activity,
          // network, and console tabs still work.
          <ReplayLayout
            isVideoReplay={replay.isVideoReplay()}
            replayRecord={replay.getReplay()}
            isLoading={false}
          />
        ) : (
          <Stack flex={1} padding="2xl 3xl">
            <Stack>
              <ReplayProcessingError replay={replay} />
            </Stack>
          </Stack>
        )
      }
    >
      {({replay}) => (
        <ReplayLayout
          isVideoReplay={replay.isVideoReplay()}
          replayRecord={replay.getReplay()}
          isLoading={false}
        />
      )}
    </ReplayLoadingState>
  );
}
