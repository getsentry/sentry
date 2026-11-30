import type {ComponentProps} from 'react';
import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {useQueryStates} from 'nuqs';

import {Button, LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {Duration} from 'sentry/components/duration';
import {EmptyStateWarning} from 'sentry/components/emptyStateWarning';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {
  AssigneeSelector,
  useHandleAssigneeChange,
} from 'sentry/components/group/assigneeSelector';
import {GroupStatusTag} from 'sentry/components/group/inboxBadges/groupStatusTag';
import {GroupHeaderRow} from 'sentry/components/groupHeaderRow';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeAgoCell} from 'sentry/components/workflowEngine/gridCell/timeAgoCell';
import {DetailSection} from 'sentry/components/workflowEngine/ui/detailSection';
import {t, tn} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOpenPeriods} from 'sentry/views/detectors/hooks/useOpenPeriods';
import {getOpenPeriodDurationSeconds} from 'sentry/views/detectors/utils/getOpenPeriodDurationSeconds';
import {useGroup} from 'sentry/views/issueDetails/useGroup';

import {useZoomToOpenPeriodRange} from './useZoomToOpenPeriodRange';

const OPEN_PERIOD_COLUMNS: TableColumnConfig[] = [
  {key: 'issue', width: '1fr'},
  {key: 'status', width: 'min-content'},
  {key: 'lastSeen', width: 'auto'},
  {key: 'assignee', width: 'min-content'},
];

interface OpenPeriodsSubTableProps {
  groupId: string;
  onZoom: (start: Date, end?: Date) => void;
}

function OpenPeriodsSubTable({groupId, onZoom}: OpenPeriodsSubTableProps) {
  const [now] = useState(() => new Date());
  const [{start, end, statsPeriod}] = useQueryStates(pageFilterParsers);
  const dateParams = {
    start: start || undefined,
    end: end || undefined,
    statsPeriod: statsPeriod || undefined,
  };
  const {
    data: openPeriods,
    isPending: isOpenPeriodsPending,
    isError: isOpenPeriodsError,
  } = useOpenPeriods({groupId, ...dateParams});

  if (isOpenPeriodsPending) {
    return <OpenPeriodsSubTableSkeleton />;
  }

  if (isOpenPeriodsError) {
    return (
      <SubTable>
        <SmallEmptyState>{t('Failed to load open periods.')}</SmallEmptyState>
      </SubTable>
    );
  }

  if (!openPeriods?.length) {
    return (
      <SubTable>
        <SmallEmptyState>
          {t('No open periods within current date range.')}
        </SmallEmptyState>
      </SubTable>
    );
  }

  return (
    <SubTable>
      {openPeriods.map((period, idx) => {
        const openPeriodStart = new Date(period.start);
        const openPeriodEnd = period.end ? new Date(period.end) : undefined;
        const openPeriodDurationSeconds = getOpenPeriodDurationSeconds(period, now);
        return (
          <Table.Row key={`${period.start}-${idx}`}>
            <Table.RowCell>
              {/* TODO: Status Color */}
              <Text tabular>#{period.id}</Text>
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                {t('Started')} <DateTime date={openPeriodStart} />
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Text>
                {openPeriodEnd ? (
                  <Fragment>
                    {t('Ended')} {openPeriodEnd ? <DateTime date={openPeriodEnd} /> : '—'}
                  </Fragment>
                ) : (
                  t('Ongoing')
                )}
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Duration seconds={openPeriodDurationSeconds} abbreviation />
            </Table.RowCell>
            <Table.RowCell justify="end">
              <Button size="xs" onClick={() => onZoom(openPeriodStart, openPeriodEnd)}>
                {t('Zoom')}
              </Button>
            </Table.RowCell>
          </Table.Row>
        );
      })}
    </SubTable>
  );
}

function OpenPeriodsSubTableSkeleton() {
  return (
    <SubTable>
      {[0, 1, 2].map(i => (
        <Table.Row key={i}>
          <Table.RowCell>
            <Placeholder height="20px" width="24px" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" width="60%" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" width="40%" />
          </Table.RowCell>
          <Table.RowCell>
            <Placeholder height="20px" width="50%" />
          </Table.RowCell>
          <Table.RowCell justify="end">
            <Placeholder height="24px" width="48px" />
          </Table.RowCell>
        </Table.Row>
      ))}
    </SubTable>
  );
}

function LatestGroupWithOpenPeriods({
  groupId,
  intervalSeconds,
}: {
  groupId: string;
  intervalSeconds?: number;
}) {
  const {data: group, isPending, isError} = useGroup({groupId});
  const zoomToOpenPeriodRange = useZoomToOpenPeriodRange(intervalSeconds);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (!group || isError) {
    return (
      <Table>
        <Table.Empty>
          <EmptyStateWarning small>
            {t('Failed to load the latest issue')}
          </EmptyStateWarning>
        </Table.Empty>
      </Table>
    );
  }

  return (
    <Table
      columns={OPEN_PERIOD_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Issue')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Last Seen')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Assignee')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      <Table.Row>
        <EventOrGroupCell>
          <GroupHeaderRow data={group} />
        </EventOrGroupCell>
        <Table.RowCell>
          <GroupStatusTag fontSize="md">{group.substatus ?? group.status}</GroupStatusTag>
        </Table.RowCell>
        <Table.RowCell>
          <TimeAgoCell date={group.lastSeen} />
        </Table.RowCell>
        <Table.RowCell>
          <IssueAssigneeSelector group={group} />
        </Table.RowCell>
      </Table.Row>

      <Table.Row>
        <Table.RowCell align="stretch" column="1 / -1" direction="column" padding="0">
          <OpenPeriodsSubTable groupId={group.id} onZoom={zoomToOpenPeriodRange} />
        </Table.RowCell>
      </Table.Row>
    </Table>
  );
}

function IssueAssigneeSelector({group}: {group: Group}) {
  const organization = useOrganization();
  const {handleAssigneeChange, assigneeLoading} = useHandleAssigneeChange({
    organization,
    group,
  });

  return (
    <AssigneeSelector
      group={group}
      assigneeLoading={assigneeLoading}
      handleAssigneeChange={handleAssigneeChange}
      showLabel
    />
  );
}

interface OngoingIssueProps {
  detector: Detector;
  /**
   * Helps the zoom function add padding on left and right of the open period.
   * If intervalSeconds is 24 hours, we would want a lot more padding than if it's 1 minute.
   */
  intervalSeconds?: number;
}

/**
 * Use this to display the list of issues for detectors which have open periods.
 */
export function DetectorDetailsOpenPeriodIssues({
  detector,
  intervalSeconds,
}: OngoingIssueProps) {
  const organization = useOrganization();
  const location = useLocation();
  // TODO: We'll probably need to make a query to get all linked issues
  const latestGroupId = detector.latestGroup?.id;
  const numIssues = latestGroupId ? 1 : 0;

  const issueSearchQueryParams = {
    query: `is:unresolved detector:${detector.id}`,
    limit: 5,
    start: location.query.start,
    end: location.query.end,
    statsPeriod: location.query.statsPeriod,
  };

  return (
    <DetailSection
      title={tn('Ongoing Issue', 'Ongoing Issues', numIssues)}
      trailingItems={
        <LinkButton
          size="xs"
          to={{
            pathname: `/organizations/${organization.slug}/issues/`,
            query: issueSearchQueryParams,
          }}
        >
          {t('View All')}
        </LinkButton>
      }
    >
      <ErrorBoundary mini>
        {latestGroupId ? (
          <LatestGroupWithOpenPeriods
            groupId={latestGroupId}
            intervalSeconds={intervalSeconds}
          />
        ) : (
          <Table>
            <Table.Empty>
              <EmptyStateWarning small withIcon={false}>
                {t('No ongoing issue found for this monitor')}
              </EmptyStateWarning>
            </Table.Empty>
          </Table>
        )}
      </ErrorBoundary>
    </DetailSection>
  );
}

const EventOrGroupCell = styled(Table.RowCell)`
  & > div {
    overflow: hidden;
  }
`;

const OPEN_PERIOD_SUB_COLUMNS: TableColumnConfig[] = [
  {key: 'id', width: 'min-content'},
  {key: 'started', width: '1fr'},
  {key: 'ended', width: '1fr'},
  {key: 'duration', width: '0.5fr'},
  {key: 'zoom', width: 'min-content'},
];

const StyledSubTable = styled(Table)`
  background-color: ${p => p.theme.tokens.background.secondary};
  border: 0;
`;

function SubTable(props: ComponentProps<typeof StyledSubTable>) {
  return <StyledSubTable columns={OPEN_PERIOD_SUB_COLUMNS} {...props} />;
}

const SmallEmptyState = styled(Table.Empty)`
  min-height: unset;
`;
