import {Stack} from '@sentry/scraps/layout';

import ReplayClipPreview from 'sentry/components/events/eventReplay/replayClipPreview';
import {ReplayAccess} from 'sentry/components/replays/replayAccess';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';

const REPLAY_CLIP_OFFSETS = {durationAfterMs: 5_000, durationBeforeMs: 5_000};

function ReplaySection({
  replayId,
  eventTimestampMs,
  organization,
}: {
  eventTimestampMs: number;
  organization: Organization;
  replayId: string;
}) {
  return (
    <Stack>
      <ReplayClipPreview
        analyticsContext="trace-view"
        replaySlug={replayId}
        orgSlug={organization.slug}
        eventTimestampMs={eventTimestampMs}
        clipOffsets={REPLAY_CLIP_OFFSETS}
        fullReplayButtonProps={{
          analyticsEventKey: 'trace-view.drawer-open-replay-details-clicked',
          analyticsEventName: 'Trace View: Open Replay Details Clicked',
        }}
      />
    </Stack>
  );
}

export function ReplayPreview({
  replayId,
  eventTimestampMs,
  organization,
}: {
  eventTimestampMs: number;
  organization: Organization;
  replayId: string | undefined;
}) {
  if (!replayId) {
    return null;
  }

  return (
    <ReplayAccess>
      <TraceDrawerSection sectionKey="trace_session_replay" title={t('Session Replay')}>
        <ReplaySection
          replayId={replayId}
          eventTimestampMs={eventTimestampMs}
          organization={organization}
        />
      </TraceDrawerSection>
    </ReplayAccess>
  );
}
