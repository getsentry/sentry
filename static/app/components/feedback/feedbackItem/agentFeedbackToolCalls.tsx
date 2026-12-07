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
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Mode} from 'sentry/views/explore/queryParams/mode';
import {getExploreUrl} from 'sentry/views/explore/utils';

import {AgentFeedbackCallDetails} from './agentFeedbackCallDetails';
import {
  getAgentToolCallSearch,
  getAgentToolCallsOptions,
  getCallToolName,
  getReportedTool,
  isFailedCall,
  TOOL_CALL_EXPLORE_FIELDS,
  TOOL_CALL_LOOKBACK_MINUTES,
  type AgentToolCall,
  type AgentToolCallSearch,
} from './agentFeedbackQueries';
import {FeedbackItemSection} from './feedbackItemSection';

const COLUMNS = [
  {key: 'tool', width: 'minmax(140px, 1fr)'},
  {key: 'duration', width: 'max-content'},
  {key: 'time', width: 'max-content'},
];

interface Props {
  event: Event;
  message: string;
  project: Project;
}

export function AgentFeedbackToolCalls({event, message, project}: Props) {
  const search = getAgentToolCallSearch(event);

  return (
    <FeedbackItemSection
      actions={search && <ExploreButton project={project} search={search} />}
      collapsible
      icon={<IconCode size="xs" />}
      sectionKey="tool-calls"
      title={t('Tool Calls')}
    >
      <ErrorBoundary mini>
        <ToolCallTable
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
    // Explore writes the case setting into the URL when a link leaves it out.
    caseInsensitive: false,
    mode: Mode.SAMPLES,
    query: search.exploreQuery,
    sort: '-timestamp',
    field: TOOL_CALL_EXPLORE_FIELDS,
    selection: {
      datetime: {start: search.start, end: search.end, period: null, utc: null},
      projects: [Number(project.id)],
      environments: [],
    },
    referrer: 'feedback-tool-calls',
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

function ToolCallTable({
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
  const reportedCalls = reportedTool
    ? calls.filter(call => getCallToolName(call) === reportedTool)
    : [];
  // Agents report the call that went wrong, not a later retry that worked.
  const reportedCallId = (
    reportedCalls.find(call => isFailedCall(call['span.status'])) ?? reportedCalls[0]
  )?.id;

  // Without a scope the query never runs, so there is nothing to load.
  if (!search?.scope.value || (!isLoading && !isError && !calls.length)) {
    const linkedByTrace = !search?.scope.value || search.scope.key === 'trace';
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
        {linkedByTrace && (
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
        )}
      </Stack>
    );
  }

  return (
    <Table
      aria-busy={isLoading || undefined}
      aria-label={t('Tool call timeline')}
      columns={COLUMNS}
      density="compressed"
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Tool')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Duration')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Time')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      <FeedbackSubmissionRow date={search.submittedAt} />
      {isLoading ? (
        <ToolCallSkeletonRows />
      ) : isError ? (
        <Table.Error message={t('Unable to load tool calls.')} onRetry={refetch} />
      ) : (
        calls.map(call => (
          <AgentToolCallRow
            key={call.id}
            call={call}
            project={project}
            reported={call.id === reportedCallId}
            routingHint={data?.meta?.routingHint}
            submittedAt={search.submittedAt}
          />
        ))
      )}
    </Table>
  );
}

function ToolCallSkeletonRows() {
  return ['160px', '112px', '136px'].map(width => (
    <Table.Row key={width} aria-hidden>
      <Table.RowCell>
        {/* Matches a collapsed tool call toggle, so loading doesn't shift the rows. */}
        <Flex align="center" gap="sm" minHeight="28px" paddingLeft="md">
          <IconChevron size="xs" direction="right" variant="muted" />
          <Placeholder width={width} height="12px" />
        </Flex>
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder width="28px" height="12px" />
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder width="28px" height="12px" />
      </Table.RowCell>
    </Table.Row>
  ));
}

function FeedbackSubmissionRow({date}: {date: string}) {
  return (
    <Table.Row>
      <Table.RowCell column="1 / -2">
        {/* Lines the icon up with the chevrons of the tool call toggles. */}
        <Flex align="center" gap="sm" minHeight="24px" paddingLeft="md">
          <IconChat aria-hidden size="xs" variant="accent" />
          <Text size="sm" variant="muted">
            {t('Feedback submitted')}
          </Text>
        </Flex>
      </Table.RowCell>
      <Table.RowCell>
        <SubmittedTime date={date} />
      </Table.RowCell>
    </Table.Row>
  );
}

function AgentToolCallRow({
  call,
  project,
  reported,
  routingHint,
  submittedAt,
}: {
  call: AgentToolCall;
  project: Project;
  reported: boolean;
  submittedAt: string;
  routingHint?: string;
}) {
  const organization = useOrganization();
  const [expanded, setExpanded] = useState(false);
  const name = getCallToolName(call) ?? t('Unknown tool');
  const duration = call['span.duration'];

  return (
    <Fragment>
      <Table.Row>
        <Table.RowCell gap="sm">
          <ToolToggle
            aria-expanded={expanded}
            icon={<IconChevron size="xs" direction={expanded ? 'down' : 'right'} />}
            onClick={() => {
              if (!expanded) {
                trackAnalytics('feedback.tool-call-expanded', {
                  organization,
                  failed: isFailedCall(call['span.status']),
                  reported,
                });
              }
              setExpanded(!expanded);
            }}
            size="xs"
            variant="transparent"
          >
            <Text monospace ellipsis>
              {name}
            </Text>
          </ToolToggle>
          {reported && <Tag variant="info">{t('Reported')}</Tag>}
          <CallStatus status={call['span.status']} />
        </Table.RowCell>
        <Table.RowCell>
          <Text size="sm" monospace variant="muted">
            {duration === null ? '—' : formatCallDuration(duration)}
          </Text>
        </Table.RowCell>
        <Table.RowCell>
          <TimeBeforeFeedback date={call.timestamp} submittedAt={submittedAt} />
        </Table.RowCell>
      </Table.Row>
      {expanded && (
        <Table.FullWidthRow>
          <AgentFeedbackCallDetails
            call={call}
            project={project}
            routingHint={routingHint}
          />
        </Table.FullWidthRow>
      )}
    </Fragment>
  );
}

function SubmittedTime({date}: {date: string}) {
  const formatDateTime = useDateTimeFormatter();

  return (
    <InfoText
      as="time"
      dateTime={date}
      maxWidth={RELATIVE_TIME_MAX_WIDTH}
      monospace
      size="sm"
      title={<RelativeTime date={date} label={t('Submitted')} showSeconds />}
      variant="muted"
      wrap="nowrap"
    >
      {formatDateTime(date, {mode: 'time', precision: 'second'})}
    </InfoText>
  );
}

function TimeBeforeFeedback({date, submittedAt}: {date: string; submittedAt: string}) {
  const seconds = Math.max(
    0,
    Math.round((new Date(submittedAt).getTime() - new Date(date).getTime()) / 1000)
  );
  const minutes = Math.floor(seconds / 60);
  const offset = minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;

  return (
    <InfoText
      as="time"
      dateTime={date}
      monospace
      size="sm"
      maxWidth={RELATIVE_TIME_MAX_WIDTH}
      title={<RelativeTime date={date} label={t('Tool call')} showSeconds />}
      variant="muted"
      wrap="nowrap"
    >
      {`\u2212${offset}`}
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
  if (!status || !isFailedCall(status)) {
    return null;
  }
  // Span statuses are snake_case, such as `internal_error`.
  const label = status.replaceAll('_', ' ');
  return <Tag variant="danger">{label.charAt(0).toUpperCase() + label.slice(1)}</Tag>;
}

const ToolToggle = styled(Button)`
  min-width: 0;
`;
