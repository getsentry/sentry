import {LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import {formatTraceDuration} from 'sentry/utils/duration/formatTraceDuration';
import {useLocation} from 'sentry/utils/useLocation';
import type {TraceTreeNodeDetailsProps} from 'sentry/views/performance/traceDetails/traceDrawer/tabs/traceTreeNodeDetails';
import type {LinkedTraceNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/linkedTraceNode';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

import {TraceDrawerComponents} from './styles';

/** Drawer of the boundary row of a linked server trace. */
export function LinkedTraceNodeDetails(
  props: TraceTreeNodeDetailsProps<LinkedTraceNode>
) {
  const {node, organization} = props;
  const {value, linkSource} = node;
  const location = useLocation();

  const requestStart = linkSource.startTimestamp ?? value.start_timestamp;
  const requestEnd = linkSource.endTimestamp ?? value.end_timestamp;
  const loaded = value.status === 'loaded';

  const items = [
    {key: 'trace', subject: t('Server trace ID'), value: value.trace_id},
    {key: 'span', subject: t('Linked span ID'), value: value.span_id},
    {
      key: 'root',
      subject: t('Server root'),
      value: loaded ? `${value.root_op ?? ''} — ${value.root_name ?? ''}` : '—',
    },
    {key: 'spans', subject: t('Spans'), value: loaded ? String(value.span_count) : '—'},
    {
      key: 'sampled',
      subject: t('Sampled'),
      value: value.sampled ? t('yes (same decision as this trace)') : t('no'),
    },
    ...(loaded
      ? [
          {
            key: 'server',
            subject: t('Server time'),
            value: formatTraceDuration(node.space[1]),
          },
          {
            key: 'before',
            subject: t('Request sent → server start'),
            value: formatTraceDuration((value.start_timestamp - requestStart) * 1e3),
          },
          {
            key: 'after',
            subject: t('Server end → response received'),
            value: formatTraceDuration((requestEnd - value.end_timestamp) * 1e3),
          },
        ]
      : []),
    {key: 'link_type', subject: t('Link type'), value: 'server_trace'},
  ];

  return (
    <TraceDrawerComponents.DetailContainer>
      <TraceDrawerComponents.HeaderContainer>
        <TraceDrawerComponents.Title>
          <TraceDrawerComponents.LegacyTitleText>
            <TraceDrawerComponents.TitleText>
              {t('Server trace')}
            </TraceDrawerComponents.TitleText>
            <TraceDrawerComponents.SubtitleWithCopyButton
              subTitle={t('Trace ID: %s', value.trace_id)}
              clipboardText={value.trace_id}
            />
          </TraceDrawerComponents.LegacyTitleText>
        </TraceDrawerComponents.Title>
        <TraceDrawerComponents.NodeActions
          node={node}
          organization={organization}
          onTabScrollToNode={props.onTabScrollToNode}
        />
      </TraceDrawerComponents.HeaderContainer>
      <TraceDrawerComponents.BodyContainer>
        <Stack gap="lg" padding="lg 0 xl">
          <Text as="p">
            {tct(
              'The browser started this page load, so the pageload has its own trace. The server handled the document request in a separate trace, which the [op:browser.request] span links to. Its spans are shown here, on the timeline of this trace.',
              {op: <code />}
            )}
          </Text>
          {value.status === 'not_sampled' ? (
            <Text as="p" variant="muted">
              {t('The server did not sample this request, so its trace has no spans.')}
            </Text>
          ) : null}
          {value.status === 'not_found' ? (
            <Text as="p" variant="muted">
              {t(
                'No spans of the server trace were found. The server may not send spans to Sentry, or they may still be processing.'
              )}
            </Text>
          ) : null}
          <div>
            <LinkButton
              size="sm"
              to={getTraceDetailsUrl({
                organization,
                traceSlug: value.trace_id,
                dateSelection: {},
                timestamp: value.start_timestamp,
                location,
              })}
            >
              {t('Open server trace')}
            </LinkButton>
          </div>
        </Stack>
        <TraceDrawerComponents.SectionCard items={items} title={t('Linked trace')} />
      </TraceDrawerComponents.BodyContainer>
    </TraceDrawerComponents.DetailContainer>
  );
}
