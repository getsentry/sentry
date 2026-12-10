import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';
import type {Location} from 'history';
import moment from 'moment-timezone';

import {Count} from 'sentry/components/count';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {URL_PARAM} from 'sentry/components/pageFilters/constants';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import * as SidebarSection from 'sentry/components/sidebarSection';
import {t, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {CrashFreeTimeBreakdown} from 'sentry/types/release';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {displayCrashFreePercent} from 'sentry/views/explore/releases/utils';

type Props = {
  location: Location;
  organization: Organization;
  projectSlug: string;
  version: string;
};

type ReleaseStatsType = {usersBreakdown: CrashFreeTimeBreakdown} | null;

export function TotalCrashFreeUsers({
  location,
  organization,
  projectSlug,
  version,
}: Props) {
  const {
    data: releaseStats,
    isPending,
    isError,
  } = useQuery(
    apiOptions.as<ReleaseStatsType>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/releases/$version/stats/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: projectSlug,
          version,
        },
        query: {
          ...normalizeDateTimeParams({
            [URL_PARAM.PROJECT]: location.query[URL_PARAM.PROJECT],
            [URL_PARAM.ENVIRONMENT]: location.query[URL_PARAM.ENVIRONMENT],
          }),
          type: 'sessions',
        },
        staleTime: 0,
      }
    )
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError />;
  }

  const crashFreeTimeBreakdown = releaseStats?.usersBreakdown;

  if (!crashFreeTimeBreakdown?.length) {
    return null;
  }

  const timeline = crashFreeTimeBreakdown
    .map(({date, crashFreeUsers, totalUsers}, index, data) => {
      // count number of crash free users from knowing percent and total
      const crashFreeUserCount = Math.round(((crashFreeUsers ?? 0) * totalUsers) / 100);
      // first item of timeline is release creation date, then we want to have relative date label
      const dateLabel =
        index === 0
          ? t('Release created')
          : `${moment(data[0]!.date).from(date, true)} ${t('later')}`;

      return {date: moment(date), dateLabel, crashFreeUsers, crashFreeUserCount};
    })
    // remove those timeframes that are in the future
    .filter(item => item.date.isBefore())
    // we want timeline to go from bottom to up
    .reverse();

  if (!timeline.length) {
    return null;
  }

  return (
    <SidebarSection.Wrap>
      <SidebarSection.Title>{t('Total Crash Free Users')}</SidebarSection.Title>
      <SidebarSection.Content>
        <Timeline>
          {timeline.map(row => (
            <Row key={row.date.toISOString()}>
              <InnerRow>
                <Text bold>{row.date.format('MMMM D')}</Text>
                <Text bold right>
                  <Count value={row.crashFreeUserCount} />{' '}
                  {tn('user', 'users', row.crashFreeUserCount)}
                </Text>
              </InnerRow>
              <InnerRow>
                <Text>{row.dateLabel}</Text>
                <Percent right>
                  {defined(row.crashFreeUsers)
                    ? displayCrashFreePercent(row.crashFreeUsers)
                    : '-'}
                </Percent>
              </InnerRow>
            </Row>
          ))}
        </Timeline>
      </SidebarSection.Content>
    </SidebarSection.Wrap>
  );
}

const Timeline = styled('div')`
  font-size: ${p => p.theme.font.size.md};
  line-height: ${p => p.theme.font.lineHeight.default};
`;

const DOT_SIZE = 10;
const Row = styled('div')`
  border-left: 1px solid ${p => p.theme.tokens.border.primary};
  padding-left: ${p => p.theme.space.xl};
  padding-bottom: ${p => p.theme.space.md};
  margin-left: ${p => p.theme.space.md};
  position: relative;

  &:before {
    content: '';
    width: ${DOT_SIZE}px;
    height: ${DOT_SIZE}px;
    border-radius: 100%;
    background-color: ${p => p.theme.tokens.graphics.accent.vibrant};
    position: absolute;
    top: 0;
    left: -${Math.floor(DOT_SIZE / 2)}px;
  }

  &:last-child {
    border-left: 0;
  }
`;
const InnerRow = styled('div')`
  display: grid;
  grid-column-gap: ${p => p.theme.space.xl};
  grid-auto-flow: column;
  grid-auto-columns: 1fr;

  padding-bottom: ${p => p.theme.space.xs};
`;

const Text = styled('div')<{bold?: boolean; right?: boolean}>`
  text-align: ${p => (p.right ? 'right' : 'left')};
  color: ${p =>
    p.bold ? p.theme.tokens.content.primary : p.theme.tokens.content.secondary};
  padding-bottom: ${p => p.theme.space['2xs']};
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const Percent = styled(Text)`
  font-variant-numeric: tabular-nums;
`;
