import {useTheme} from '@emotion/react';
import {IconChevron} from '@sentry/icons/chevron';
import {IconOpen} from '@sentry/icons/open';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CompactSelect, type SelectOption} from '@sentry/scraps/compactSelect';
import {DateTime} from '@sentry/scraps/dateTime';
import {getDuration} from '@sentry/scraps/duration';
import {Flex} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tn} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {ConversationTraceSummary} from 'sentry/views/explore/conversations/hooks/useConversation';
import {getConversationTraceUrl} from 'sentry/views/explore/conversations/utils/conversationTraceUrl';

/**
 * Lists with more traces than this get a search field.
 */
const TRACE_SEARCH_THRESHOLD = 10;

export const TRACE_SECTION_HEADER_HEIGHT = 40;

interface TraceSectionHeaderProps {
  hasMoreTraces: boolean;
  /** Jumps to the first section of a trace. */
  onJumpToTrace: (traceId: string) => void;
  /** The first span of the section, for the trace link. */
  spanId: string;
  /** Distance from the top of the scroll container where the header pins. */
  stickyTop: number;
  traceId: string;
  /** Text of each trace's first message, by trace id, for the traces loaded so far. */
  traceTitles: Map<string, string>;
  traces: ConversationTraceSummary[];
  /** Start of the section's first span in seconds, for the trace link. */
  spanTimestamp?: number;
}

/**
 * Pinned to the top of its trace's section while the section scrolls by, so the
 * reader always knows which trace they are in. Lists every trace of the
 * conversation to jump to, numbered from the server's list so the numbers stay
 * put as more spans load.
 */
export function TraceSectionHeader({
  traceId,
  traces,
  hasMoreTraces,
  traceTitles,
  spanId,
  spanTimestamp,
  stickyTop,
  onJumpToTrace,
}: TraceSectionHeaderProps) {
  const theme = useTheme();
  const organization = useOrganization();
  const {selection} = usePageFilters();

  const index = traces.findIndex(trace => trace.traceId === traceId);
  const trace = traces[index];
  const previousTrace = traces[index - 1];
  const nextTrace = index === -1 ? undefined : traces[index + 1];
  const total = hasMoreTraces ? `${traces.length}+` : `${traces.length}`;
  const label =
    index === -1
      ? t('Trace %s', getShortEventId(traceId))
      : t('Trace %s of %s', index + 1, total);

  const traceUrl = getConversationTraceUrl(
    organization.slug,
    {traceId, spanId, timestamp: spanTimestamp},
    normalizeDateTimeParams(selection.datetime)
  );

  const options: Array<SelectOption<string>> = traces.map((summary, position) => {
    const title = traceTitles.get(summary.traceId);
    const shortId = getShortEventId(summary.traceId);
    return {
      value: summary.traceId,
      label: title ?? t('Trace %s', shortId),
      textValue: `${position + 1} ${title ?? ''} ${summary.traceId}`,
      leadingItems: (
        <Text size="sm" variant="muted" tabular>
          {position + 1}
        </Text>
      ),
      details: (
        <Flex as="span" gap="xs" align="center">
          <Text size="xs" variant="muted" monospace>
            {shortId}
          </Text>
          <Text size="xs" variant="muted">
            ·
          </Text>
          <Text size="xs" variant="muted">
            <DateTime date={summary.startTimestamp} />
          </Text>
          <Text size="xs" variant="muted">
            ·
          </Text>
          <Text size="xs" variant="muted" tabular>
            {formatTraceDuration(summary)}
          </Text>
        </Flex>
      ),
      trailingItems: summary.errors > 0 ? <FailedTag count={summary.errors} /> : null,
    };
  });

  return (
    <Flex
      data-test-id="trace-section-header"
      align="center"
      gap="sm"
      height={`${TRACE_SECTION_HEADER_HEIGHT}px`}
      padding="0 md"
      background="primary"
      borderBottomColor="primary"
      position="sticky"
      style={{top: stickyTop, zIndex: theme.zIndex.initial}}
    >
      <CompactSelect
        size="xs"
        menuTitle={t('Traces in this conversation')}
        options={options}
        value={traceId}
        search={traces.length > TRACE_SEARCH_THRESHOLD}
        onChange={option => onJumpToTrace(option.value)}
        trigger={triggerProps => (
          <OverlayTrigger.Button {...triggerProps} size="xs" variant="transparent">
            <Text size="sm" bold>
              {label}
            </Text>
          </OverlayTrigger.Button>
        )}
      />
      <Text size="sm" variant="muted" monospace>
        {getShortEventId(traceId)}
      </Text>
      {trace ? (
        <Text size="sm" variant="muted" tabular>
          {formatTraceDuration(trace)}
        </Text>
      ) : null}
      {trace && trace.errors > 0 ? <FailedTag count={trace.errors} /> : null}
      <Flex flex="1" justify="end" align="center" gap="xs">
        <Button
          size="xs"
          variant="transparent"
          icon={<IconChevron size="xs" />}
          aria-label={t('Previous trace')}
          disabled={!previousTrace}
          onClick={() => previousTrace && onJumpToTrace(previousTrace.traceId)}
        />
        <Button
          size="xs"
          variant="transparent"
          icon={<IconChevron size="xs" direction="down" />}
          aria-label={t('Next trace')}
          disabled={!nextTrace}
          onClick={() => nextTrace && onJumpToTrace(nextTrace.traceId)}
        />
        <Link
          to={traceUrl}
          aria-label={t('Open trace %s', traceId)}
          onClick={() =>
            trackAnalytics('conversations.detail.click-trace-link', {
              organization,
              source: 'transcript',
            })
          }
        >
          <Flex align="center" gap="xs">
            <Text size="sm" variant="accent">
              {t('Open trace')}
            </Text>
            <IconOpen size="xs" />
          </Flex>
        </Link>
      </Flex>
    </Flex>
  );
}

function FailedTag({count}: {count: number}) {
  return <Tag variant="danger">{tn('%s failed', '%s failed', count)}</Tag>;
}

function formatTraceDuration({startTimestamp, endTimestamp}: ConversationTraceSummary) {
  return getDuration(Math.max(endTimestamp - startTimestamp, 0) / 1000, {
    precision: 2,
    style: 'short',
  });
}
