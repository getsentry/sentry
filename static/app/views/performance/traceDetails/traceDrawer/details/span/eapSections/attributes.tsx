import {useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import type {Theme} from '@emotion/react';
import styled from '@emotion/styled';
import type {Location, LocationDescriptorObject} from 'history';

import {getDuration} from '@sentry/scraps/duration';
import {Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SearchBar as BaseSearchBar} from 'sentry/components/searchBar';
import {StructuredData} from 'sentry/components/structuredEventData';
import {UnixTimestamp} from 'sentry/components/unixTimestamp';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {RenderFunctionBaggage} from 'sentry/utils/discover/fieldRenderers';
import {FieldKey, prettifyTagKey} from 'sentry/utils/fields';
import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';
import {formatDollars} from 'sentry/utils/formatters';
import {generateProfileFlamechartRoute} from 'sentry/utils/profiling/routes';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {ellipsize} from 'sentry/utils/string/ellipsize';
import {looksLikeAJSONArray} from 'sentry/utils/string/looksLikeAJSONArray';
import {looksLikeAJSONObject} from 'sentry/utils/string/looksLikeAJSONObject';
import {AssertionFailureTree} from 'sentry/views/detectors/components/uptime/assertions/assertionFailure/assertionFailureTree';
import type {AttributesFieldRendererProps} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import {AttributesTree} from 'sentry/views/explore/components/traceItemAttributes/attributesTree';
import {getConversationDetailUrl} from 'sentry/views/explore/conversations/utils/urlParams';
import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {SpanFields} from 'sentry/views/insights/types';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {TraceDrawerSection} from 'sentry/views/performance/traceDetails/traceDrawer/details/traceDrawerSection';
import {
  getTraceAttributesTreeActions,
  sortAttributes,
  tryParseJsonRecursive,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/utils';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import type {UptimeCheckNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/uptimeCheckNode';
import {usePinnedAttribute} from 'sentry/views/performance/traceDetails/tracePinnedAttribute';
import {useTraceState} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';
import {getTraceDetailsUrl} from 'sentry/views/performance/traceDetails/traceUrl';

type CustomRenderersProps = AttributesFieldRendererProps<RenderFunctionBaggage>;

const HIDDEN_ATTRIBUTES = ['is_segment', 'project_id', 'received'];
const TRUNCATED_TEXT_ATTRIBUTES = ['gen_ai.response.text', 'gen_ai.embeddings.input'];
const REQUEST_TIMING_ATTRIBUTES = new Set(
  [
    'connect_start',
    'connection_end',
    'domain_lookup_end',
    'domain_lookup_start',
    'fetch_start',
    'redirect_end',
    'redirect_start',
    'request_start',
    'response_end',
    'response_start',
    'secure_connection_start',
    'worker_start',
  ].map(name => `http.request.${name}`)
);

const jsonRenderer = (props: CustomRenderersProps) => {
  const value = tryParseJsonRecursive(props.item.value);
  return <StructuredData value={value} withAnnotatedText maxDefaultDepth={0} />;
};

const truncatedTextRenderer = (props: CustomRenderersProps) => {
  if (typeof props.item.value !== 'string') {
    return props.item.value;
  }
  return ellipsize(props.item.value, 100);
};

const preciseTimestampRenderer = (props: CustomRenderersProps) => (
  <UnixTimestamp value={props.item.value} fallback={props.basicRendered} />
);

function RequestTimingTimestamp({
  item,
  basicRendered,
  spanStartTimestamp,
}: CustomRenderersProps & {spanStartTimestamp: number}) {
  const seconds = Number(item.value);
  if (!seconds) {
    return basicRendered;
  }

  const offset = seconds - spanStartTimestamp;
  return (
    <UnixTimestamp value={seconds} label={String(item.value)} fallback={basicRendered}>
      {`${offset < 0 ? '-' : '+'}${getDuration(Math.abs(offset), {precision: 2, style: 'short'})}`}
    </UnixTimestamp>
  );
}

interface AttributesProps {
  attributes: TraceItemResponseAttribute[];
  location: Location;
  node: EapSpanNode | UptimeCheckNode;
  organization: Organization;
  project: Project | undefined;
  theme: Theme;
}

export function AttributesSection(props: AttributesProps) {
  return (
    <TraceDrawerSection
      sectionKey="span-attributes"
      title={
        <TraceDrawerComponents.SectionTitleWithQuestionTooltip
          title={t('Attributes')}
          tooltipText={t(
            'These attributes are indexed and can be queried in the Trace Explorer.'
          )}
        />
      }
    >
      <AttributesContent {...props} />
    </TraceDrawerSection>
  );
}

export function AttributesContent({
  node,
  attributes,
  theme,
  location,
  organization,
  project,
}: AttributesProps) {
  const pin = usePinnedAttribute();
  const [searchQuery, setSearchQuery] = useState('');
  const {selection} = usePageFilters();
  const navigate = useNavigate();
  const traceState = useTraceState();
  const columnCount =
    traceState.preferences.layout === 'drawer left' ||
    traceState.preferences.layout === 'drawer right'
      ? 1
      : undefined;

  const useRawAttributeNames = organization.features.includes(
    'trace-item-details-raw-attribute-names'
  );
  const sortedAndFilteredAttributes = useMemo(() => {
    const sortedAttributes = sortAttributes(attributes, useRawAttributeNames);

    const onlyVisibleAttributes = sortedAttributes.filter(
      attribute => !HIDDEN_ATTRIBUTES.includes(attribute.name)
    );

    if (!searchQuery.trim()) {
      return onlyVisibleAttributes;
    }

    const normalizedSearchQuery = searchQuery.toLowerCase().trim();

    const onlyMatchingAttributes = onlyVisibleAttributes.filter(
      attribute =>
        attribute.name.toLowerCase().trim().includes(normalizedSearchQuery) ||
        (useRawAttributeNames &&
          attribute.rawName?.toLowerCase().trim().includes(normalizedSearchQuery))
    );

    return onlyMatchingAttributes;
  }, [attributes, searchQuery, useRawAttributeNames]);

  const customRenderers: Record<
    string,
    (props: CustomRenderersProps) => React.ReactNode
  > = {
    [FieldKey.PROFILE_ID]: (props: CustomRenderersProps) => {
      const target = generateProfileFlamechartRoute({
        organization,
        projectSlug: project?.slug ?? '',
        profileId: String(props.item.value),
      });

      return (
        <StyledLink
          data-test-id="view-profile"
          to={{pathname: target, query: {spanId: node.value.event_id}}}
          onClick={() =>
            trackAnalytics('profiling_views.go_to_flamegraph', {
              organization,
              source: 'performance.trace_view.details',
            })
          }
        >
          {props.item.value}
        </StyledLink>
      );
    },
    [FieldKey.TRACE]: (props: CustomRenderersProps) => {
      const traceSlug = String(props.item.value);
      const range = normalizeDateTimeParams(location.query, {
        allowAbsolutePageDatetime: true,
        allowEmptyPeriod: true,
      });
      const target = getTraceDetailsUrl({
        organization,
        traceSlug,
        spanId: node.value.event_id,
        timestamp: node.value.start_timestamp,
        dateSelection:
          range.statsPeriod || (range.start && range.end)
            ? range
            : normalizeDateTimeParams(selection.datetime),
        location: {
          ...location,
          query: {
            project: location.query.project ?? selection.projects.map(String),
            environment: location.query.environment ?? selection.environments,
          },
        },
      });
      return <StyledLink to={target}>{props.item.value}</StyledLink>;
    },
    [FieldKey.REPLAY_ID]: (props: CustomRenderersProps) => {
      const target: LocationDescriptorObject = {
        pathname: makeReplaysPathname({path: `/${props.item.value}/`, organization}),
        query: {
          event_t: node.value.start_timestamp,
          referrer: 'performance.trace_view.details',
        },
      };
      return <StyledLink to={target}>{props.item.value}</StyledLink>;
    },
    [SpanFields.GEN_AI_CONVERSATION_ID]: (props: CustomRenderersProps) => {
      const target = getConversationDetailUrl(organization.slug, {
        conversationId: String(props.item.value),
        spanId: node.value.event_id,
        referrer: 'trace-view',
      });
      return <StyledLink to={target}>{props.item.value}</StyledLink>;
    },
    [SpanFields.GEN_AI_COST_INPUT_TOKENS]: (props: CustomRenderersProps) => {
      return formatDollars(+Number(props.item.value).toFixed(10));
    },
    [SpanFields.GEN_AI_COST_OUTPUT_TOKENS]: (props: CustomRenderersProps) => {
      return formatDollars(+Number(props.item.value).toFixed(10));
    },
    [SpanFields.GEN_AI_COST_TOTAL_TOKENS]: (props: CustomRenderersProps) => {
      return formatDollars(+Number(props.item.value).toFixed(10));
    },
    [SpanFields.PRECISE_START_TS]: preciseTimestampRenderer,
    [SpanFields.PRECISE_FINISH_TS]: preciseTimestampRenderer,
    assertion_failure_data: (props: CustomRenderersProps) => {
      if (props.item.value === null) {
        return <Text variant="muted">null</Text>;
      }

      return <AssertionFailureTree assertion={props.item.value.toString()} />;
    },
  };

  const requestTimingRenderer = (props: CustomRenderersProps) => (
    <RequestTimingTimestamp {...props} spanStartTimestamp={node.value.start_timestamp} />
  );
  for (const attribute of sortedAndFilteredAttributes) {
    if (REQUEST_TIMING_ATTRIBUTES.has(prettifyTagKey(attribute.name))) {
      customRenderers[attribute.name] = requestTimingRenderer;
    }
  }

  // Some attributes (semantic or otherwise) look like they contain JSON-encoded
  // arrays. Use a JSON renderer for any value that looks suspiciously like it's
  // a JSON-encoded array. NOTE: This happens a lot because EAP doesn't support
  // array values, so SDKs often store array values as JSON-encoded strings.
  sortedAndFilteredAttributes.forEach(attribute => {
    if (Object.hasOwn(customRenderers, attribute.name)) {
      return;
    }
    if (attribute.type !== 'str') {
      return;
    }
    if (!looksLikeAJSONArray(attribute.value) && !looksLikeAJSONObject(attribute.value)) {
      return;
    }

    customRenderers[attribute.name] = jsonRenderer;
  });

  for (const attribute of TRUNCATED_TEXT_ATTRIBUTES) {
    customRenderers[attribute] = truncatedTextRenderer;
  }

  return (
    <Stack gap="lg" maxWidth="100%">
      <BaseSearchBar
        placeholder={t('Search')}
        onChange={query => setSearchQuery(query)}
        query={searchQuery}
        size="sm"
      />
      {sortedAndFilteredAttributes.length > 0 ? (
        <div>
          <AttributesTree
            columnCount={columnCount}
            attributes={sortedAndFilteredAttributes}
            config={{attributeDetailsType: isEAPSpanNode(node) ? 'span' : 'uptime'}}
            pinnedAttribute={pin?.enabled && isEAPSpanNode(node) ? pin.attribute : null}
            renderers={customRenderers}
            rendererExtra={{
              theme,
              location,
              navigate,
              organization,
              projectSlug: project?.slug,
            }}
            getCustomActions={content => {
              const actions = getTraceAttributesTreeActions({
                location,
                organization,
                projectIds: getAttributeValue(attributes, 'project_id')?.toString(),
              })(content);
              const name = content.original?.original_attribute_key;
              if (pin?.enabled && isEAPSpanNode(node) && name) {
                const pinned = pin.attribute === name;
                actions.push({
                  key: 'pin-to-waterfall',
                  label: pinned ? t('Unpin from waterfall') : t('Pin to waterfall'),
                  onAction: () => pin.setAttribute(pinned ? null : name),
                });
              }
              return actions;
            }}
          />
        </div>
      ) : (
        <NoAttributesMessage>
          <p>{t('No matching attributes found')}</p>
        </NoAttributesMessage>
      )}
    </Stack>
  );
}

const StyledLink = styled(Link)`
  & div {
    display: inline;
  }
`;

const NoAttributesMessage = styled('div')`
  display: flex;
  justify-content: center;
  align-items: center;
  margin-top: ${p => p.theme.space['3xl']};
  color: ${p => p.theme.tokens.content.secondary};
`;
