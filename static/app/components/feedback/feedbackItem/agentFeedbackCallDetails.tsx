import {Fragment, type ReactNode} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {
  SEARCH_GEN_AI__TOOL__CALL__ARGUMENTS,
  SEARCH_GEN_AI__TOOL__CALL__RESULT,
  SEARCH_MCP__TOOL__RESULT__CONTENT,
} from '@sentry/conventions/attributes/search';
import {useQuery, type UseQueryResult} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Markdown} from '@sentry/scraps/markdown';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {getTimeStampFromTableDateField} from 'sentry/utils/dates';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  traceItemDetailsApiOptions,
  type TraceItemDetailsResponse,
  type TraceItemResponseAttribute,
} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {TraceItemDataset} from 'sentry/views/explore/types';
import {TraceViewSources} from 'sentry/views/performance/traceDetails/traceHeader/traceViewSources';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

import {isFailedCall, type AgentToolCall} from './agentFeedbackQueries';

const ARGUMENT_PREFIXES = [
  `${SEARCH_GEN_AI__TOOL__CALL__ARGUMENTS}.`,
  'mcp.request.argument.',
];

export function AgentFeedbackCallDetails({
  call,
  project,
  routingHint,
}: {
  call: AgentToolCall;
  project: Project;
  routingHint?: string;
}) {
  const organization = useOrganization();
  const location = useLocation();
  const timestamp = getTimeStampFromTableDateField(call.timestamp);
  const details = useQuery(
    traceItemDetailsApiOptions({
      organizationSlug: organization.slug,
      projectSlug: project.slug,
      traceItemId: call.id,
      traceItemType: TraceItemDataset.SPANS,
      referrer: 'api.explore.span-item-details',
      traceId: call.trace,
      timestamp,
      routingHint,
    })
  );
  const traceUrl = getTraceDetailsUrl({
    organization,
    location: {...location, query: {}},
    dateSelection: {},
    traceSlug: call.trace,
    spanId: call.id,
    timestamp,
    source: TraceViewSources.FEEDBACK_DETAILS,
  });

  return (
    <Stack background="secondary" minWidth={0} padding="sm md md" width="100%">
      <Tabs
        size="sm"
        aria-label={t('Tool call details')}
        defaultValue={isFailedCall(call['span.status']) ? 'output' : 'input'}
      >
        {({TabList, TabPanels}) => (
          <Fragment>
            <Flex align="center" justify="between" gap="sm">
              <TabList>
                <TabList.Item key="input">{t('Input')}</TabList.Item>
                <TabList.Item key="output">{t('Output')}</TabList.Item>
              </TabList>
              <LinkButton to={traceUrl} size="xs">
                {t('View Trace')}
              </LinkButton>
            </Flex>
            <TabPanels>
              <TabPanels.Item key="input">
                <CallPayload details={details} kind="input" />
              </TabPanels.Item>
              <TabPanels.Item key="output">
                <CallPayload details={details} kind="output" />
              </TabPanels.Item>
            </TabPanels>
          </Fragment>
        )}
      </Tabs>
    </Stack>
  );
}

function CallPayload({
  details,
  kind,
}: {
  details: UseQueryResult<TraceItemDetailsResponse>;
  kind: 'input' | 'output';
}) {
  if (details.isLoading) {
    return (
      <Container paddingTop="sm">
        <VisuallyHidden role="status">{t('Loading tool details…')}</VisuallyHidden>
        <Stack aria-hidden background="primary" gap="sm" padding="md" radius="md">
          <Placeholder width="35%" height="10px" />
          <Placeholder width="58%" height="10px" />
          <Placeholder width="24%" height="10px" />
        </Stack>
      </Container>
    );
  }
  if (details.isError) {
    return (
      <LoadingError
        message={t('Unable to load tool details.')}
        onRetry={details.refetch}
      />
    );
  }

  const attributes = details.data?.attributes ?? [];
  return kind === 'input' ? (
    <ToolPayload
      value={getToolInput(attributes)}
      emptyMessage={t('No input was captured.')}
    />
  ) : (
    <ToolPayload
      value={getToolOutput(attributes)}
      emptyMessage={t('No output was captured.')}
      markdown
    />
  );
}

function getAttribute(attributes: TraceItemResponseAttribute[], name: string) {
  return attributes.find(attribute => attribute.name === name)?.value;
}

function getToolInput(attributes: TraceItemResponseAttribute[]) {
  const input = getAttribute(attributes, SEARCH_GEN_AI__TOOL__CALL__ARGUMENTS);
  if (input !== undefined) {
    return input;
  }
  for (const prefix of ARGUMENT_PREFIXES) {
    const args = attributes.flatMap(attribute => {
      const name = attribute.rawName ?? attribute.name;
      const key = /^tags\[(.+),(?:number|boolean)\]$/.exec(name)?.[1] ?? name;
      return key.startsWith(prefix)
        ? [[key.slice(prefix.length), parseJsonOrText(attribute.value)] as const]
        : [];
    });
    if (args.length) {
      return Object.fromEntries(args);
    }
  }
  return;
}

function getToolOutput(attributes: TraceItemResponseAttribute[]) {
  return (
    getAttribute(attributes, SEARCH_GEN_AI__TOOL__CALL__RESULT) ??
    getAttribute(attributes, SEARCH_MCP__TOOL__RESULT__CONTENT)
  );
}

function parseJsonOrText(value: unknown): unknown {
  if (typeof value === 'string') {
    try {
      return JSON.parse(value);
    } catch {
      // Instrumentation can record a value as plain text.
    }
  }
  return value;
}

function ToolPayload({
  value,
  emptyMessage,
  markdown,
}: {
  emptyMessage: string;
  value: unknown;
  markdown?: boolean;
}) {
  const payload = parseJsonOrText(value);

  let content: ReactNode;
  if (payload === undefined || payload === null || payload === '') {
    content = (
      <Text size="sm" variant="muted">
        {emptyMessage}
      </Text>
    );
  } else if (typeof payload !== 'string') {
    content = (
      <CodeBlock language="json" wrapMode="wrap">
        {JSON.stringify(payload, null, 2)}
      </CodeBlock>
    );
  } else if (markdown) {
    content = (
      <Container background="primary" padding="md" radius="md">
        <Markdown raw={payload} />
      </Container>
    );
  } else {
    content = <CodeBlock wrapMode="wrap">{payload}</CodeBlock>;
  }

  // Tool output can run to thousands of lines, so it scrolls inside the row.
  return (
    <Container maxHeight="400px" overflow="auto" paddingTop="sm" tabIndex={0}>
      {content}
    </Container>
  );
}
