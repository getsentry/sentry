import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconChat} from '@sentry/icons/chat';
import {IconChevron} from '@sentry/icons/chevron';
import {IconCode} from '@sentry/icons/code';
import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {useDateTimeFormatter} from '@sentry/scraps/dateTime';
import {getDuration} from '@sentry/scraps/duration';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {RelativeTime, RELATIVE_TIME_MAX_WIDTH} from '@sentry/scraps/relativeTime';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {Placeholder} from 'sentry/components/placeholder';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {getExploreUrl} from 'sentry/views/explore/utils';

import {AgentFeedbackCallDetails} from './agentFeedbackCallDetails';
import {
  getAgentToolCallSearch,
  getAgentToolCallsOptions,
  getCallToolName,
  getReportedTool,
  TOOL_CALL_FIELDS,
  TOOL_CALL_LOOKBACK_MINUTES,
  type AgentToolCall,
  type AgentToolCallSearch,
} from './agentFeedbackQueries';
import {FeedbackItemSection} from './feedbackItemSection';

const COLUMNS = [
  {key: 'tool', width: 'minmax(140px, 1fr)'},
  {key: 'status', width: 'max-content'},
  {key: 'duration', width: 'max-content'},
  {key: 'time', width: 'max-content'},
];

interface Props {
  event: Event;
  message: string;
  project: Project;
}

export function AgentFeedbackActivity({event, message, project}: Props) {
  const search = getAgentToolCallSearch(event);

  return (
    <FeedbackItemSection
      actions={search && <ExploreButton project={project} search={search} />}
      collapsible
      icon={<IconCode size="xs" />}
      sectionKey="agent-activity"
      title={t('Agent Activity')}
    >
      <ErrorBoundary mini>
        <AgentToolCalls
          project={project}
          reportedTool={getReportedTool(event, message)}
          search={search}
        />
      </ErrorBoundary>
    </FeedbackItemSection>
  );
}

function ExploreButton({
  project,
  search,
}: {
  project: Project;
  search: AgentToolCallSearch;
}) {
  const organization = useOrganization();
  if (!organization.features.includes('visibility-explore-view')) {
    return null;
  }

  const exploreUrl = getExploreUrl({
    organization,
    mode: Mode.SAMPLES,
    query: search.query,
    sort: '-timestamp',
    field: TOOL_CALL_FIELDS,
    selection: {
      datetime: {start: search.start, end: search.end, period: null, utc: null},
      projects: [Number(project.id)],
      environments: [],
    },
    referrer: 'feedback-agent-activity',
  });

  return (
    <LinkButton
      to={exploreUrl}
      size="xs"
      variant="transparent"
      tooltipProps={{
        title: t(
          'MCP tool calls from the %s minutes before this report.',
          TOOL_CALL_LOOKBACK_MINUTES
        ),
      }}
    >
      {t('Open in Explore')}
    </LinkButton>
  );
}

function AgentToolCalls({
  project,
  reportedTool,
  search,
}: {
  project: Project;
  search: AgentToolCallSearch | undefined;
  reportedTool?: string;
}) {
  const organization = useOrganization();
  const {data, isLoading, isError, refetch} = useQuery(
    getAgentToolCallsOptions({
      search,
      organizationSlug: organization.slug,
      projectId: project.id,
    })
  );
  const calls = data?.data ?? [];
  const reportedCallId = reportedTool
    ? calls.find(call => getCallToolName(call) === reportedTool)?.id
    : undefined;

  const linkedByTrace = !search?.scope.value || search.scope.key === 'trace';
  const userSetupHint = linkedByTrace && (
    <Text size="sm" variant="muted">
      {tct(
        'Call [code:Sentry.setUser()] on each MCP request to link its tool calls to feedback. [link:Learn more]',
        {
          code: <Text monospace>{null}</Text>,
          link: (
            <ExternalLink href="https://docs.sentry.io/platforms/javascript/guides/node/configuration/apis/#setUser" />
          ),
        }
      )}
    </Text>
  );

  if (!isLoading && !isError && !calls.length) {
    return (
      <Stack gap="xs">
        <Text size="sm" variant="muted">
          {linkedByTrace
            ? t('No tool calls are linked to this report.')
            : t(
                'No matching tool calls in the %s minutes before this report.',
                TOOL_CALL_LOOKBACK_MINUTES
              )}
        </Text>
        {userSetupHint}
      </Stack>
    );
  }

  return (
    <Stack gap="sm">
      <SimpleTable
        aria-busy={isLoading || undefined}
        aria-label={t('Tool call timeline')}
        columns={COLUMNS}
        density="compressed"
        header={
          <SimpleTable.HeaderRow>
            <SimpleTable.HeaderCell>{t('Activity')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Status')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Duration')}</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>{t('Time')}</SimpleTable.HeaderCell>
          </SimpleTable.HeaderRow>
        }
      >
        {search && <FeedbackSubmissionRow date={search.end} />}
        {isLoading ? (
          <ToolCallSkeletonRows />
        ) : isError ? (
          <SimpleTable.Error
            message={t('Unable to load tool calls.')}
            onRetry={refetch}
          />
        ) : (
          calls.map(call => (
            <AgentToolCallRow
              key={call.id}
              call={call}
              project={project}
              reported={call.id === reportedCallId}
              routingHint={data?.meta?.routingHint}
            />
          ))
        )}
      </SimpleTable>
      {userSetupHint}
    </Stack>
  );
}

function ToolCallSkeletonRows() {
  return ['56%', '42%', '68%'].map(width => (
    <SimpleTable.Row key={width} aria-hidden>
      <SimpleTable.RowCell>
        <Placeholder width={width} height="12px" />
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <Placeholder width="32px" height="16px" />
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <Placeholder width="40px" height="12px" />
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <Placeholder width="64px" height="12px" />
      </SimpleTable.RowCell>
    </SimpleTable.Row>
  ));
}

function FeedbackSubmissionRow({date}: {date: string}) {
  return (
    <SimpleTable.Row>
      <SimpleTable.RowCell column="1 / -2">
        {/* Lines the icon up with the chevrons of the tool call toggles. */}
        <Flex align="center" gap="sm" minHeight="24px" paddingLeft="md">
          <IconChat aria-hidden size="xs" variant="accent" />
          <Text size="sm" variant="muted">
            {t('Feedback submitted')}
          </Text>
        </Flex>
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <ActivityTimestamp date={date} label={t('Submitted')} muted />
      </SimpleTable.RowCell>
    </SimpleTable.Row>
  );
}

function AgentToolCallRow({
  call,
  project,
  reported,
  routingHint,
}: {
  call: AgentToolCall;
  project: Project;
  reported: boolean;
  routingHint?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const name = getCallToolName(call) ?? t('Unknown tool');
  const duration = call['span.duration'];

  return (
    <Fragment>
      <SimpleTable.Row>
        <SimpleTable.RowCell gap="sm">
          <ToolToggle
            aria-expanded={expanded}
            icon={<IconChevron size="xs" direction={expanded ? 'down' : 'right'} />}
            onClick={() => setExpanded(value => !value)}
            size="xs"
            variant="transparent"
          >
            <Text monospace ellipsis>
              {name}
            </Text>
          </ToolToggle>
          {reported && <Tag variant="muted">{t('Reported')}</Tag>}
        </SimpleTable.RowCell>
        <SimpleTable.RowCell>
          <CallStatus status={call['span.status']} />
        </SimpleTable.RowCell>
        <SimpleTable.RowCell>
          <Text size="sm" monospace variant="muted">
            {duration === null ? '—' : formatCallDuration(duration)}
          </Text>
        </SimpleTable.RowCell>
        <SimpleTable.RowCell>
          <ActivityTimestamp date={call.timestamp} label={t('Tool call')} muted />
        </SimpleTable.RowCell>
      </SimpleTable.Row>
      {expanded && (
        <SimpleTable.FullWidthRow>
          <AgentFeedbackCallDetails
            call={call}
            project={project}
            routingHint={routingHint}
          />
        </SimpleTable.FullWidthRow>
      )}
    </Fragment>
  );
}

function ActivityTimestamp({
  date,
  label,
  muted,
}: {
  date: string;
  label: string;
  muted?: boolean;
}) {
  const formatDateTime = useDateTimeFormatter();

  return (
    <InfoText
      as="time"
      dateTime={date}
      maxWidth={RELATIVE_TIME_MAX_WIDTH}
      monospace
      size="sm"
      title={<RelativeTime date={date} label={label} showSeconds />}
      variant={muted ? 'muted' : 'inherit'}
      wrap="nowrap"
    >
      {formatDateTime(date, {mode: 'time', precision: 'second'})}
    </InfoText>
  );
}

function formatCallDuration(milliseconds: number) {
  return getDuration(milliseconds / 1000, {
    style: 'short',
    precision: milliseconds < 1000 ? 0 : 1,
  });
}

function CallStatus({status}: {status: string | null}) {
  if (!status || status === 'unknown' || status === 'unset') {
    return <Text variant="muted">—</Text>;
  }
  if (status === 'ok') {
    return <Tag variant="success">{t('OK')}</Tag>;
  }
  // Span statuses are snake_case, such as `internal_error`.
  const label = status.replaceAll('_', ' ');
  return <Tag variant="danger">{label.charAt(0).toUpperCase() + label.slice(1)}</Tag>;
}

const ToolToggle = styled(Button)`
  min-width: 0;
`;
