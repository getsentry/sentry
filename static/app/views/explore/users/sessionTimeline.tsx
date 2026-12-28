import {useState} from 'react';
import styled from '@emotion/styled';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Text} from '@sentry/scraps/text';
import type {TagVariant} from '@sentry/scraps/theme';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tn} from 'sentry/locale';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {getConversationHref} from 'sentry/utils/url/conversationPathnames';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  isFlaggingVerdict,
  VerdictDetail,
  verdictFromSummary,
} from 'sentry/views/explore/sessions/classifierVerdicts';
import type {SessionRow, SessionVerdict} from 'sentry/views/explore/sessions/types';
import {
  getIssuePathname,
  getSessionTelemetryPathname,
} from 'sentry/views/explore/sessions/urls';

import {useSessionTelemetry} from './api';
import type {SessionTelemetry, TelemetryItem, TelemetryKind} from './types';

const KIND_FILTERS = [
  'all',
  'span',
  'log',
  'metric',
  'error',
  'classifier',
  'session',
] as const;
type KindFilter = (typeof KIND_FILTERS)[number];

const KIND_LABELS: Record<TelemetryKind, string> = {
  session: t('Session'),
  span: t('Span'),
  log: t('Log'),
  metric: t('Metric'),
  error: t('Error'),
  classifier: t('Classifier'),
  enrichment: t('Classifier result'),
  other: t('Other'),
};

/**
 * A long session is cut to this many rows until "Show all" is pressed.
 */
const COMPACT_ROW_LIMIT = 25;

function getString(summary: Record<string, unknown>, key: string): string | null {
  const value = summary[key];
  if (typeof value === 'string' && value) {
    return value;
  }
  if (typeof value === 'number') {
    return String(value);
  }
  return null;
}

function getNumber(summary: Record<string, unknown>, key: string): number | null {
  const value = summary[key];
  if (typeof value === 'number') {
    return value;
  }
  if (typeof value === 'string' && value !== '' && !Number.isNaN(Number(value))) {
    return Number(value);
  }
  return null;
}

/**
 * The span id of a span item: its 16-hex id padded into the 32-hex item id.
 */
export function getSpanId(item: TelemetryItem) {
  return item.itemId.slice(-16);
}

/**
 * Whether an item is a problem: a failed span, an error log, an error, or a
 * session update into an unhealthy status.
 */
export function isProblem(item: TelemetryItem) {
  switch (item.kind) {
    case 'error':
      return true;
    case 'log': {
      const severity = getString(item.summary, 'severity_text')?.toLowerCase();
      return severity === 'error' || severity === 'fatal';
    }
    case 'span': {
      const status = getString(item.summary, 'status');
      return !!status && !['ok', 'cancelled', 'unknown'].includes(status);
    }
    case 'session': {
      const status = getString(item.summary, 'session.status');
      return !!status && ['errored', 'crashed', 'abnormal', 'unhandled'].includes(status);
    }
    case 'classifier': {
      const verdict = verdictFromSummary(item.summary, item.traceId, item.timestamp);
      return !!verdict && isFlaggingVerdict(verdict);
    }
    default:
      return false;
  }
}

/**
 * One line describing the item, by kind.
 */
export function describeItem(item: TelemetryItem): string {
  const {summary} = item;
  switch (item.kind) {
    case 'session': {
      const status = getString(summary, 'session.status') ?? t('unknown');
      const reason = getString(summary, 'session.end_reason');
      const errors = getNumber(summary, 'session.errors') ?? 0;
      const parts = [t('Session %s', status)];
      if (errors > 0) {
        parts.push(tn('%s error', '%s errors', errors));
      }
      if (reason) {
        parts.push(t('ended by %s', reason));
      }
      return parts.join(' · ');
    }
    case 'span': {
      const tool = getString(summary, 'gen_ai.tool.name');
      const genAiOp = getString(summary, 'gen_ai.operation.type');
      const op = getString(summary, 'op');
      const description =
        getString(summary, 'description') ??
        getString(summary, 'raw_description') ??
        getString(summary, 'transaction');
      if (tool) {
        return t('Tool call %s', tool);
      }
      return [genAiOp ?? op, description].filter(Boolean).join(' · ') || t('Span');
    }
    case 'log':
      return getString(summary, 'body') ?? t('Log');
    case 'metric': {
      const name = getString(summary, 'metric_name') ?? t('Metric');
      const value = getString(summary, 'value');
      return value === null ? name : `${name} = ${value}`;
    }
    case 'error':
      return getString(summary, 'title') ?? t('Error');
    case 'classifier': {
      const label = getString(summary, 'classifier.label') ?? t('Classifier');
      return getString(summary, 'classifier.matched') === 'true'
        ? t('%s: matched', label)
        : t('%s: not matched', label);
    }
    case 'enrichment':
      return t('Classifier result');
    default:
      return KIND_LABELS[item.kind];
  }
}

function getKindVariant(item: TelemetryItem): TagVariant {
  if (isProblem(item)) {
    return item.kind === 'error' ? 'danger' : 'warning';
  }
  switch (item.kind) {
    case 'session':
      return 'success';
    case 'classifier':
    case 'enrichment':
      return 'promotion';
    case 'span':
      return getString(item.summary, 'gen_ai.conversation.id') ? 'info' : 'muted';
    default:
      return 'muted';
  }
}

function toSeconds(timestamp: string) {
  return new Date(timestamp).getTime() / 1000;
}

export function getTraceUrl({
  organizationSlug,
  traceId,
  timestamp,
  spanId,
}: {
  organizationSlug: string;
  timestamp: string;
  traceId: string;
  spanId?: string;
}) {
  const query = {
    timestamp: toSeconds(timestamp),
    ...(spanId ? {node: `span-${spanId}`} : {}),
  };
  return normalizeUrl(
    `/organizations/${organizationSlug}/explore/traces/trace/${traceId}/?${qs.stringify(query)}`
  );
}

function formatOffset(milliseconds: number) {
  const totalSeconds = Math.max(0, Math.round(milliseconds / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  const hours = Math.floor(minutes / 60);
  const pad = (value: number) => String(value).padStart(2, '0');
  return hours > 0
    ? `+${hours}:${pad(minutes % 60)}:${pad(seconds)}`
    : `+${pad(minutes)}:${pad(seconds)}`;
}

interface SessionTimelineProps {
  sessionId: string;
  /**
   * Inside a user's list of sessions: no header links (the row has them) and
   * a cut-off list.
   */
  compact?: boolean;
  session?: SessionRow | null;
}

/**
 * Everything that carries the session's id, oldest first: its own updates,
 * spans (with conversation turns), logs, metrics, errors and classifier
 * results, each linking out to its trace, issue or conversation.
 */
export function SessionTimeline({sessionId, session, compact}: SessionTimelineProps) {
  const {data, isPending, error} = useSessionTelemetry(sessionId);

  if (isPending) {
    return <LoadingIndicator size={compact ? 24 : undefined} />;
  }
  if (error || !data) {
    return (
      <Text variant="muted">
        {t('No telemetry carries this session id in the selected range.')}
      </Text>
    );
  }
  return <TimelineContent telemetry={data} session={session} compact={compact} />;
}

function TimelineContent({
  telemetry,
  session,
  compact,
}: {
  telemetry: SessionTelemetry;
  compact?: boolean;
  session?: SessionRow | null;
}) {
  const organization = useOrganization();
  const [kind, setKind] = useState<KindFilter>('all');
  const [problemsOnly, setProblemsOnly] = useState(false);
  const showAll = !compact;

  // A verdict about a span is shown under it; the rest stay rows of their own. The
  // raw classifier results (enrichment rows) say the same as the verdicts, so they
  // are left out when verdicts are there.
  const {verdictsBySpan, anchored} = groupVerdicts(telemetry.items);
  const hasVerdicts = telemetry.items.some(item => item.kind === 'classifier');
  const filtered = telemetry.items.filter(item => {
    if (item.kind === 'enrichment' && hasVerdicts) {
      return false;
    }
    if (
      item.kind === 'classifier' &&
      kind !== 'classifier' &&
      anchored.has(item.itemId)
    ) {
      return false;
    }
    const verdicts =
      item.kind === 'span' ? (verdictsBySpan.get(getSpanId(item)) ?? []) : [];
    const matchesKind = kind === 'all' || item.kind === kind;
    const problem = isProblem(item) || verdicts.some(isFlaggingVerdict);
    return matchesKind && (!problemsOnly || problem);
  });
  const visible = showAll ? filtered : filtered.slice(0, COMPACT_ROW_LIMIT);
  const firstTimestamp = telemetry.items[0]
    ? new Date(telemetry.items[0].timestamp).getTime()
    : 0;
  const problemCount = telemetry.items.filter(
    item => isProblem(item) && (item.kind !== 'enrichment' || !hasVerdicts)
  ).length;

  return (
    <Stack gap="md" data-test-id="session-timeline" padding={compact ? 'md 0' : '0'}>
      <Flex gap="sm" wrap="wrap" align="center">
        <SessionLinks telemetry={telemetry} session={session} compact={compact} />
      </Flex>
      <Flex gap="md" wrap="wrap" align="center">
        <SegmentedControl<KindFilter>
          size="xs"
          aria-label={t('Item kind')}
          value={kind}
          onChange={setKind}
        >
          {KIND_FILTERS.map(filter => (
            <SegmentedControl.Item key={filter}>
              {filter === 'all'
                ? t('All (%s)', telemetry.items.length)
                : `${KIND_LABELS[filter]} (${telemetry.counts[filter] ?? 0})`}
            </SegmentedControl.Item>
          ))}
        </SegmentedControl>
        <SegmentedControl<'all' | 'problems'>
          size="xs"
          aria-label={t('Problems')}
          value={problemsOnly ? 'problems' : 'all'}
          onChange={value => setProblemsOnly(value === 'problems')}
        >
          <SegmentedControl.Item key="all">{t('Everything')}</SegmentedControl.Item>
          <SegmentedControl.Item key="problems">
            {t('Problems (%s)', problemCount)}
          </SegmentedControl.Item>
        </SegmentedControl>
      </Flex>
      {telemetry.truncated && (
        <Text size="sm" variant="warning">
          {t('This session has more telemetry than is shown.')}
        </Text>
      )}
      {visible.length === 0 ? (
        <Text variant="muted">{t('Nothing of this kind in the session.')}</Text>
      ) : (
        <Stack as="ol" gap="0" aria-label={t('Session timeline')}>
          {visible.map(item => (
            <TimelineRow
              key={`${item.kind}-${item.itemId}`}
              item={item}
              offset={new Date(item.timestamp).getTime() - firstTimestamp}
              organizationSlug={organization.slug}
              verdicts={
                item.kind === 'span' ? (verdictsBySpan.get(getSpanId(item)) ?? []) : []
              }
            />
          ))}
        </Stack>
      )}
      {!showAll && filtered.length > COMPACT_ROW_LIMIT && (
        <Flex gap="md" align="center">
          <Text variant="muted">
            {t('%s more items', filtered.length - COMPACT_ROW_LIMIT)}
          </Text>
          <Link to={getSessionTelemetryPathname(organization.slug, telemetry.sessionId)}>
            {t('Open the full timeline')}
          </Link>
        </Flex>
      )}
    </Stack>
  );
}

function SessionLinks({
  telemetry,
  session,
  compact,
}: {
  telemetry: SessionTelemetry;
  compact?: boolean;
  session?: SessionRow | null;
}) {
  const organization = useOrganization();
  const replayIds = Array.from(
    new Set([...(session?.replayId ? [session.replayId] : []), ...telemetry.replayIds])
  );
  const conversationIds = Array.from(
    new Set([...(session?.conversationIds ?? []), ...telemetry.conversationIds])
  );
  const firstTraceItem = telemetry.items.find(
    item =>
      item.kind !== 'session' &&
      item.kind !== 'classifier' &&
      item.kind !== 'enrichment' &&
      item.traceId
  );
  const size = compact ? 'xs' : 'sm';

  return (
    <Flex gap="sm" wrap="wrap" align="center">
      {compact && (
        <LinkButton
          size={size}
          to={getSessionTelemetryPathname(organization.slug, telemetry.sessionId)}
        >
          {t('Open Session')}
        </LinkButton>
      )}
      {firstTraceItem && (
        <LinkButton
          size={size}
          to={getTraceUrl({
            organizationSlug: organization.slug,
            traceId: firstTraceItem.traceId,
            timestamp: firstTraceItem.timestamp,
            spanId:
              firstTraceItem.kind === 'span' ? getSpanId(firstTraceItem) : undefined,
          })}
        >
          {telemetry.traceIds.length > 1
            ? t('Open Trace (1 of %s)', telemetry.traceIds.length)
            : t('Open Trace')}
        </LinkButton>
      )}
      {replayIds.map(replayId => (
        <LinkButton
          key={replayId}
          size={size}
          to={makeReplaysPathname({organization, path: `/${replayId}/`})}
        >
          {t('Open Replay')}
        </LinkButton>
      ))}
      {conversationIds.map(conversationId => (
        <LinkButton
          key={conversationId}
          size={size}
          to={getConversationHref(
            {id: conversationId},
            organization.slug,
            'session-telemetry'
          )}
        >
          {conversationIds.length > 1
            ? t('Open Conversation %s', conversationId.slice(0, 8))
            : t('Open Conversation')}
        </LinkButton>
      ))}
      {telemetry.issueIds.slice(0, 3).map(issueId => (
        <LinkButton
          key={issueId}
          size={size}
          to={getIssuePathname(organization.slug, issueId)}
        >
          {t('Issue %s', issueId)}
        </LinkButton>
      ))}
    </Flex>
  );
}

/**
 * Each span's verdicts (the classifier rows whose `classifier.span_id` is a span
 * of the session), and the ids of the classifier rows placed so.
 */
export function groupVerdicts(items: TelemetryItem[]) {
  const spanIds = new Set(
    items.filter(item => item.kind === 'span').map(item => getSpanId(item))
  );
  const verdictsBySpan = new Map<string, SessionVerdict[]>();
  const anchored = new Set<string>();
  for (const item of items) {
    if (item.kind !== 'classifier') {
      continue;
    }
    const spanId = getString(item.summary, 'classifier.span_id');
    const verdict = verdictFromSummary(item.summary, item.traceId, item.timestamp);
    if (!spanId || !verdict || !spanIds.has(spanId)) {
      continue;
    }
    anchored.add(item.itemId);
    verdictsBySpan.set(spanId, [...(verdictsBySpan.get(spanId) ?? []), verdict]);
  }
  for (const verdicts of verdictsBySpan.values()) {
    verdicts.sort((a, b) => Number(isFlaggingVerdict(b)) - Number(isFlaggingVerdict(a)));
  }
  return {verdictsBySpan, anchored};
}

function TimelineRow({
  item,
  offset,
  organizationSlug,
  verdicts,
}: {
  item: TelemetryItem;
  offset: number;
  organizationSlug: string;
  verdicts: SessionVerdict[];
}) {
  const conversationId = getString(item.summary, 'gen_ai.conversation.id');
  const groupId = getNumber(item.summary, 'group_id');
  const durationMs = getNumber(item.summary, 'duration_ms');
  const link =
    item.kind === 'error' && groupId !== null
      ? getIssuePathname(organizationSlug, groupId)
      : (item.kind === 'span' || item.kind === 'log' || item.kind === 'metric') &&
          item.traceId
        ? getTraceUrl({
            organizationSlug,
            traceId: item.traceId,
            timestamp: item.timestamp,
            spanId: item.kind === 'span' ? getSpanId(item) : undefined,
          })
        : null;
  const description = describeItem(item);
  const ownVerdict =
    item.kind === 'classifier'
      ? verdictFromSummary(item.summary, item.traceId, item.timestamp)
      : null;
  const shownVerdicts = ownVerdict ? [ownVerdict] : verdicts;
  const problem = isProblem(item) || verdicts.some(isFlaggingVerdict);

  return (
    <TimelineItem as="li" data-test-id="session-timeline-item" problem={problem}>
      <Flex gap="md" align="center" minWidth="0">
        <Container flexShrink={0} width="72px">
          <Text size="sm" monospace variant="muted" title={item.timestamp}>
            {formatOffset(offset)}
          </Text>
        </Container>
        <Container flexShrink={0} width="88px">
          <Tag variant={getKindVariant(item)}>{KIND_LABELS[item.kind]}</Tag>
        </Container>
        <Flex flex={1} minWidth="0" gap="sm" align="center">
          {link ? (
            <Link to={link}>
              <Text ellipsis>{description}</Text>
            </Link>
          ) : (
            <Text ellipsis>{description}</Text>
          )}
          {durationMs !== null && (
            <Text size="sm" variant="muted" tabular>
              {`${Math.round(durationMs)}ms`}
            </Text>
          )}
        </Flex>
        {conversationId && !ownVerdict && (
          <Link
            to={getConversationHref(
              {id: conversationId},
              organizationSlug,
              'session-telemetry'
            )}
          >
            <Text size="sm">{t('Conversation')}</Text>
          </Link>
        )}
      </Flex>
      {shownVerdicts.length > 0 && (
        <Flex gap="md" paddingTop="xs">
          {/* Under the description, past the offset and kind columns. */}
          <Container flexShrink={0} width="72px" />
          <Container flexShrink={0} width="88px" />
          <Stack gap="xs" flex={1} minWidth="0" aria-label={t('Classifier verdicts')}>
            {shownVerdicts.map(verdict => (
              <VerdictDetail
                key={`${verdict.attribute}-${verdict.conversationId}`}
                verdict={verdict}
                showLabel={!ownVerdict}
              />
            ))}
          </Stack>
        </Flex>
      )}
    </TimelineItem>
  );
}

const TimelineItem = styled('li')<{problem: boolean}>`
  list-style: none;
  padding: ${p => p.theme.space.xs} ${p => p.theme.space.sm};
  border-left: 2px solid
    ${p =>
      p.problem ? p.theme.tokens.border.danger.vibrant : p.theme.tokens.border.secondary};
`;
