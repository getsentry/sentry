import {Fragment, useState} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {
  SEARCH_GEN_AI__TOOL__CALL__ARGUMENTS,
  SEARCH_GEN_AI__TOOL__CALL__RESULT,
  SEARCH_MCP__TOOL__RESULT__CONTENT,
} from '@sentry/conventions/attributes/search';
import {useQuery, type UseQueryResult} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {ToolOutputContent} from 'sentry/components/ai/toolDetails/toolOutput';
import {
  parseToolOutput,
  type ToolOutputData,
} from 'sentry/components/ai/toolDetails/toolOutputData';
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
import {AIContentRenderer} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/eapSections/aiContentRenderer';
import {TraceViewSources} from 'sentry/views/performance/traceDetails/traceHeader/traceViewSources';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

import type {AgentToolCall} from './agentFeedbackQueries';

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
  const [tab, setTab] = useState<PayloadKind>('input');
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
  const attributes = details.data?.attributes ?? [];
  const payloads = {
    input: parseToolOutput(getToolInput(attributes)),
    output: parseToolOutput(getToolOutput(attributes)),
  };
  const selected = payloads[tab];

  return (
    <Stack background="secondary" minWidth={0} padding="sm md md 2xl" width="100%">
      <Tabs size="sm" aria-label={t('Tool call details')} value={tab} onChange={setTab}>
        {({TabList, TabPanels}) => (
          <Fragment>
            <Flex align="center" justify="between" gap="sm">
              <TabList>
                <TabList.Item key="input">{t('Input')}</TabList.Item>
                <TabList.Item key="output">{t('Output')}</TabList.Item>
              </TabList>
              <Flex align="center" gap="xs">
                {details.isSuccess && selected.kind !== 'missing' && (
                  <CopyToClipboardButton
                    text={getCopyText(selected)}
                    aria-label={tab === 'input' ? t('Copy input') : t('Copy output')}
                    size="xs"
                    variant="transparent"
                  />
                )}
                <LinkButton to={traceUrl} size="xs">
                  {t('View Trace')}
                </LinkButton>
              </Flex>
            </Flex>
            <TabPanels>
              <TabPanels.Item key="input">
                <CallPayload details={details} payload={payloads.input} kind="input" />
              </TabPanels.Item>
              <TabPanels.Item key="output">
                <CallPayload details={details} payload={payloads.output} kind="output" />
              </TabPanels.Item>
            </TabPanels>
          </Fragment>
        )}
      </Tabs>
    </Stack>
  );
}

type PayloadKind = 'input' | 'output';

function getCopyText(payload: ToolOutputData) {
  return typeof payload.value === 'string'
    ? payload.value
    : JSON.stringify(payload.value, null, 2);
}

function CallPayload({
  details,
  payload,
  kind,
}: {
  details: UseQueryResult<TraceItemDetailsResponse>;
  kind: PayloadKind;
  payload: ToolOutputData;
}) {
  if (details.isLoading) {
    return (
      <Container paddingTop="sm">
        <VisuallyHidden role="status">{t('Loading tool details…')}</VisuallyHidden>
        <Stack
          aria-hidden
          background="primary"
          borderColor="primary"
          gap="sm"
          padding="md"
          radius="md"
        >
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

  if (payload.kind === 'missing') {
    return (
      <Container paddingTop="sm">
        <Text size="sm" variant="muted">
          {kind === 'input' ? t('No input was captured.') : t('No output was captured.')}
        </Text>
      </Container>
    );
  }

  // Tool output can run to thousands of lines, so it scrolls inside the row.
  return (
    <Container paddingTop="sm">
      <Container
        background="primary"
        borderColor="primary"
        maxHeight="400px"
        minWidth="0"
        overflow="auto"
        padding="md"
        radius="md"
        tabIndex={0}
      >
        {payload.kind === 'text' && payload.value !== '' ? (
          <AIContentRenderer text={payload.value} inline />
        ) : (
          <ToolOutputContent output={payload} />
        )}
      </Container>
    </Container>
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
