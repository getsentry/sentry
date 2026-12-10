import {useMemo} from 'react';

import {Provider as ReplayContextProvider} from 'sentry/components/replays/replayContext';
import {useLoadReplayReader} from 'sentry/utils/replays/hooks/useLoadReplayReader';

import {ReplayClipPreviewPlayer} from './replayClipPreviewPlayer';

interface ReplayClipPreviewProps extends Omit<
  React.ComponentProps<typeof ReplayClipPreviewPlayer>,
  'replayReaderResult'
> {
  clipOffsets: {durationAfterMs: number; durationBeforeMs: number};
  eventTimestampMs: number;
  orgSlug: string;
  replaySlug: string;
  overlayContent?: React.ReactNode;
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function ReplayClipPreview({
  analyticsContext,
  clipOffsets,
  eventTimestampMs,
  fullReplayButtonProps,
  orgSlug,
  replaySlug,
  overlayContent,
}: ReplayClipPreviewProps) {
  const clipWindow = useMemo(
    () => ({
      startTimestampMs: eventTimestampMs - clipOffsets.durationBeforeMs,
      endTimestampMs: eventTimestampMs + clipOffsets.durationAfterMs,
    }),
    [clipOffsets.durationBeforeMs, clipOffsets.durationAfterMs, eventTimestampMs]
  );

  const readerResult = useLoadReplayReader({
    orgSlug,
    replaySlug,
    clipWindow,
    eventTimestampMs,
  });

  const {status, replay} = readerResult;

  return (
    <ReplayContextProvider
      analyticsContext={analyticsContext}
      isFetching={status === 'pending'}
      replay={replay}
    >
      <ReplayClipPreviewPlayer
        replayReaderResult={readerResult}
        analyticsContext={analyticsContext}
        overlayContent={overlayContent}
        fullReplayButtonProps={fullReplayButtonProps}
      />
    </ReplayContextProvider>
  );
}
