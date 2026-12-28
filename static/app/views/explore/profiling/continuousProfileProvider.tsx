import {useMemo, useState} from 'react';
import {Outlet} from 'react-router';
import {parseAsString, useQueryStates} from 'nuqs';

import {Stack} from '@sentry/scraps/layout';

import {ProfileHeader} from 'sentry/components/profiling/profileHeader';
import type {RequestState} from 'sentry/types/core';
import {
  startEndToPageFilters,
  useTransactionAsSpans,
} from 'sentry/utils/profiling/hooks/useTransactionAsSpans';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {useSpans} from 'sentry/views/insights/common/queries/useDiscover';
import {SpanFields} from 'sentry/views/insights/types';

import {ContinuousProfileProvider, ProfileTransactionContext} from './profilesProvider';

const continuousProfileParsers = {
  start: parseAsString,
  end: parseAsString,
  profilerId: parseAsString,
  eventId: parseAsString,
  transactionId: parseAsString,
  traceId: parseAsString,
};

function isValidDate(date: string): boolean {
  return !isNaN(Date.parse(date));
}

export default function ProfileAndTransactionProvider(): React.ReactElement {
  const organization = useOrganization();
  const params = useParams();
  const [queryParams] = useQueryStates(continuousProfileParsers);

  const projectSlug = params.projectId!;
  const {projects} = useProjects({slugs: [projectSlug]});
  const projectIds = useMemo(() => projects.map(p => Number(p.id)), [projects]);

  const profileMeta = useMemo(() => {
    const start = queryParams.start;
    const end = queryParams.end;
    const profilerId = queryParams.profilerId;

    if (!start || !end || !profilerId) {
      return null;
    }

    if (!isValidDate(start) || !isValidDate(end)) {
      return null;
    }

    return {start, end, profiler_id: profilerId};
  }, [queryParams.start, queryParams.end, queryParams.profilerId]);

  // Legacy event ID for spans extracted from transactions (`transaction.event_id`)
  const eventId = queryParams.eventId || undefined;
  // New transaction ID for streaming spans (`transaction.span_id`)
  const transactionId = queryParams.transactionId || undefined;

  const [profile, setProfile] = useState<RequestState<Profiling.ProfileInput>>({
    type: eventId || transactionId ? 'initial' : 'empty',
  });

  const start = profileMeta ? Date.parse(profileMeta.start) / 1000 : undefined;
  const end = profileMeta ? Date.parse(profileMeta.end) / 1000 : undefined;

  const transactionLookup = useSpans(
    {
      search:
        profileMeta && start !== undefined && end !== undefined
          ? MutableSearch.fromQueryObject({
              [SpanFields.PROFILER_ID]: profileMeta.profiler_id,
              [SpanFields.TRACE]: queryParams.traceId || undefined,
              [SpanFields.PRECISE_START_TS]: `<=${end}`,
              [SpanFields.PRECISE_FINISH_TS]: `>=${start}`,
            })
          : undefined,
      fields: [SpanFields.TRANSACTION_SPAN_ID, SpanFields.TRACE, 'count()'],
      limit: 2,
      pageFilters: startEndToPageFilters({start, end, projectIds}),
      queryWithoutPageFilters: true,
      samplingMode: 'HIGHEST_ACCURACY',
      enabled: !!profileMeta && !eventId && !transactionId && projectIds.length > 0,
    },
    'api.profiles.continuous-profile-transaction'
  );
  // A profiler records every concurrent transaction, so only trust a window that holds one.
  const inferredTransaction =
    transactionLookup.data.length === 1 ? transactionLookup.data[0] : undefined;

  const traceId = queryParams.traceId || inferredTransaction?.[SpanFields.TRACE];
  const transactionResult = useTransactionAsSpans({
    transactionEventId: eventId,
    transactionSpanId:
      transactionId || inferredTransaction?.[SpanFields.TRANSACTION_SPAN_ID] || undefined,
    traceId: traceId || undefined,
    start,
    end,
    projectIds,
    enabled: profile.type === 'resolved',
  });
  // The flamegraph waits for an enabled transaction query, so keep it waiting for the lookup too.
  const profileTransaction =
    transactionLookup.isEnabled && transactionLookup.isPending
      ? {...transactionResult, isEnabled: true}
      : transactionResult;

  return (
    <ContinuousProfileProvider
      orgSlug={organization.slug}
      profileMeta={profileMeta}
      projectSlug={projectSlug}
      profile={profile}
      setProfile={setProfile}
    >
      <ProfileTransactionContext value={profileTransaction}>
        <Stack flex={1}>
          {profileMeta && (
            <ProfileHeader
              profileId={profileMeta.profiler_id}
              projectId={projectSlug}
              transactionName={
                transactionResult.data.transactionSpan?.[SpanFields.SPAN_DESCRIPTION] ??
                ''
              }
              transactionSpan={transactionResult.data.transactionSpan}
              variant="continuous"
            />
          )}
          <Outlet />
        </Stack>
      </ProfileTransactionContext>
    </ContinuousProfileProvider>
  );
}
