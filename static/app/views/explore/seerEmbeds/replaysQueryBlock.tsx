import {IconPlay} from '@sentry/icons/play';
import {useQuery} from '@tanstack/react-query';

import {Text} from '@sentry/scraps/text';

import {Duration} from 'sentry/components/duration/duration';
import {ReplayActivityScore} from 'sentry/components/replays/replayActivityScore';
import {ReplayBadge} from 'sentry/components/replays/replayBadge';
import {ReplayErrorCount} from 'sentry/components/replays/replayErrorCount';
import {ReplayPlatformIcons} from 'sentry/components/replays/replayPlatformIcon';
import {QueryEmbedCard} from 'sentry/components/seer/markdown/embeds/components/queryEmbed/queryEmbedCard';
import {QUERY_EMBED_ROW_LIMIT} from 'sentry/components/seer/markdown/embeds/components/queryEmbed/queryEmbedConstants';
import {t} from 'sentry/locale';
import type {ReplayListRecord} from 'sentry/types/replay';
import {mapResponseToReplayRecord} from 'sentry/utils/replays/replayDataUtils';
import {replayListApiOptions} from 'sentry/utils/replays/replayListApiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  QueryEmbedTable,
  type QueryEmbedColumn,
} from 'sentry/views/dashboards/seerEmbeds/queryEmbed/queryEmbedTable';

import {getReplaysQueryTitle} from './replaysQueryLink';
import {getReplaysQueryHref, type ReplaysQueryData} from './replaysQueryUtils';

/**
 * An archived replay keeps its id but loses everything measured about it, so
 * every column but the badge has nothing to show.
 */
function archivedFallback() {
  return (
    <Text ellipsis variant="muted">
      —
    </Text>
  );
}

const COLUMNS: Array<QueryEmbedColumn<ReplayListRecord>> = [
  {
    // The only flexible track: every other column sizes to its content, so
    // this one absorbs whatever width is left over.
    key: 'replay',
    label: t('Replay'),
    width: 'minmax(0, 1fr)',
    render: replay => <ReplayBadge replay={replay} />,
  },
  {
    key: 'platform',
    label: t('Platform'),
    width: 'max-content',
    render: replay =>
      replay.is_archived ? (
        archivedFallback()
      ) : (
        <ReplayPlatformIcons browser={replay.browser} os={replay.os} />
      ),
  },
  {
    key: 'duration',
    label: t('Duration'),
    width: 'max-content',
    render: replay =>
      replay.is_archived || !replay.duration ? (
        archivedFallback()
      ) : (
        <Duration duration={[replay.duration.asMilliseconds(), 'ms']} precision="sec" />
      ),
  },
  {
    key: 'count_errors',
    label: t('Errors'),
    width: 'max-content',
    render: replay =>
      replay.is_archived ? (
        archivedFallback()
      ) : (
        <ReplayErrorCount count={replay.count_errors} />
      ),
  },
  {
    key: 'activity',
    label: t('Activity'),
    width: 'max-content',
    render: replay =>
      replay.is_archived ? (
        archivedFallback()
      ) : (
        <ReplayActivityScore score={replay.activity} />
      ),
  },
];

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function ReplaysQueryBlock({data}: {data: ReplaysQueryData}) {
  const organization = useOrganization();

  const replaysQuery = useQuery({
    ...replayListApiOptions({
      organization,
      // `replayList` is the referrer for a plain search; the issue and
      // transaction referrers force an all-projects override we don't want.
      queryReferrer: 'replayList',
      options: {
        query: {
          query: data.query,
          sort: data.sort,
          project: data.projects?.map(String),
          environment: data.environments,
          statsPeriod: data.statsPeriod,
          start: data.start,
          end: data.end,
          per_page: QUERY_EMBED_ROW_LIMIT,
        },
      },
    }),
    retry: false,
  });

  // The list endpoint returns durations and timestamps raw; every row
  // component below expects them hydrated.
  const rows = (replaysQuery.data?.data ?? []).map(mapResponseToReplayRecord);

  return (
    <QueryEmbedCard
      href={getReplaysQueryHref(data, organization)}
      icon={IconPlay}
      linkLabel={t('View Replays')}
      query={data.query}
      table={
        <QueryEmbedTable
          columns={COLUMNS}
          emptyMessage={t('No matching replays')}
          errorMessage={t('Unable to load replays')}
          isError={replaysQuery.isError}
          isPending={replaysQuery.isPending}
          rowKey={replay => replay.id}
          rows={rows}
        />
      }
      testId="seer-replays-query-embed"
      title={getReplaysQueryTitle(data)}
    />
  );
}
