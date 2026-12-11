import {Fragment, useMemo, useState} from 'react';
import styled from '@emotion/styled';
import {IconGraph} from '@sentry/icons/graph';
import type {Location} from 'history';
import omit from 'lodash/omit';

import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PAGE_URL_PARAM} from 'sentry/components/pageFilters/constants';
import {LinkHint} from 'sentry/components/structuredEventData/linkHint';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';
import {SQLishFormatter} from 'sentry/utils/sqlish';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import type {TraceItemResponseAttribute} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {ResourceSize} from 'sentry/views/insights/browser/resources/components/resourceSize';
import {
  DisabledImages,
  LOCAL_STORAGE_SHOW_LINKS,
  MissingImage,
} from 'sentry/views/insights/browser/resources/components/sampleImages';
import {useEventDetails} from 'sentry/views/insights/common/queries/useEventDetails';
import {resolveSpanModule} from 'sentry/views/insights/common/utils/resolveSpanModule';
import {
  MissingFrame,
  StackTraceMiniFrame,
} from 'sentry/views/insights/database/components/stackTraceMiniFrame';
import {SupportedDatabaseSystem} from 'sentry/views/insights/database/utils/constants';
import {
  isValidJson,
  prettyPrintJsonString,
} from 'sentry/views/insights/database/utils/jsonUtils';
import {ModuleName, SpanFields} from 'sentry/views/insights/types';
import {traceAnalytics} from 'sentry/views/performance/traceDetails/traceAnalytics';
import {getHighlightedSpanAttributes} from 'sentry/views/performance/traceDetails/traceDrawer/details/highlightedAttributes';
import {SpanSummaryLink} from 'sentry/views/performance/traceDetails/traceDrawer/details/span/components/spanSummaryLink';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {
  getSearchInExploreTarget,
  TraceDrawerActionKind,
} from 'sentry/views/performance/traceDetails/traceDrawer/details/utils';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {transactionSummaryRouteWithQuery} from 'sentry/views/performance/transactionSummary/utils';
import {usePerformanceGeneralProjectSettings} from 'sentry/views/performance/utils';

const formatter = new SQLishFormatter();

export function SpanDescription({
  node,
  organization,
  location,
  project,
  attributes,
  avgSpanDuration,
  hideNodeActions,
}: {
  attributes: TraceItemResponseAttribute[];
  avgSpanDuration: number | undefined;
  location: Location;
  node: EapSpanNode;
  organization: Organization;
  project: Project | undefined;
  hideNodeActions?: boolean;
}) {
  const {data: event} = useEventDetails({
    eventId: node.value.transaction_id,
    projectSlug: project?.slug,
  });
  const span = node.value;
  const hasExploreEnabled = organization.features.includes('visibility-explore-view');

  const category = getAttributeValue(attributes, 'span.category', 'string');
  const dbSystem = getAttributeValue(attributes, 'db.system', 'string');
  const dbQueryText = getAttributeValue(attributes, 'db.query.text', 'string');
  const group = getAttributeValue(attributes, 'span.group', 'string');

  const resolvedModule = resolveSpanModule(span.op, category);

  const formattedDescription = useMemo(() => {
    if (resolvedModule !== ModuleName.DB) {
      return span.description ?? '';
    }

    if (
      dbSystem === SupportedDatabaseSystem.MONGODB &&
      span.description &&
      isValidJson(span.description)
    ) {
      return prettyPrintJsonString(span.description).prettifiedQuery;
    }

    return formatter.toString(dbQueryText ?? span.description ?? '');
  }, [span.description, resolvedModule, dbSystem, dbQueryText]);

  const exploreUsingName = !span.description && span.name !== span.op;
  const exploreAttributeName = exploreUsingName
    ? SpanFields.NAME
    : SpanFields.SPAN_DESCRIPTION;
  const exploreAttributeValue = exploreUsingName ? span.name : span.description;

  const actions = exploreAttributeValue ? (
    <BodyContentWrapper padding={resolvedModule === ModuleName.DB ? '8px 16px' : '8px'}>
      {node.value.is_transaction ? (
        <StyledLink
          to={transactionSummaryRouteWithQuery({
            organization,
            transaction: node.value.transaction,
            // Omit the query from the target url, as we dont know where it may have came from
            // and if its syntax is supported on the target page. In this example, txn search does
            // not support is:filter type expressions (and possibly other expressions we dont know about)
            query: omit(location.query, Object.values(PAGE_URL_PARAM).concat('query')),
            projectID: String(node.value.project_id),
          })}
        >
          <IconGraph type="area" size="xs" />
          {t('View Summary')}
        </StyledLink>
      ) : null}
      <SpanSummaryLink
        op={span.op}
        category={category}
        group={group}
        organization={organization}
      />
      {hasExploreEnabled && (
        <StyledLink
          to={getSearchInExploreTarget(
            organization,
            location,
            node.projectId?.toString(),
            exploreAttributeName,
            exploreAttributeValue,
            TraceDrawerActionKind.INCLUDE
          )}
          onClick={() => {
            traceAnalytics.trackExploreSearch(
              organization,
              exploreAttributeName,
              exploreAttributeValue,
              TraceDrawerActionKind.INCLUDE,
              'drawer'
            );
          }}
        >
          <IconGraph type="scatter" size="xs" />
          {hasExploreEnabled ? t('More Samples') : t('View Similar Spans')}
        </StyledLink>
      )}
    </BodyContentWrapper>
  ) : null;

  const codeFilepath = getAttributeValue(attributes, 'code.filepath', 'string');
  const codeLineNumber = getAttributeValue(
    attributes,
    'code.lineno',
    'number'
  )?.toString();
  const codeFunction = getAttributeValue(attributes, 'code.function', 'string');

  const requestMethod = getAttributeValue(attributes, 'http.request.method', 'string');

  // `"url.full"` is semantic, but `"url"` is common
  const spanURL =
    getAttributeValue(attributes, 'url.full', 'string') ??
    getAttributeValue(attributes, 'url', 'string');

  const value =
    resolvedModule === ModuleName.DB ? (
      <Stack flex="1" minWidth={0}>
        <StyledCodeSnippet
          language={dbSystem === 'mongodb' ? 'json' : 'sql'}
          isRounded={false}
        >
          {formattedDescription}
        </StyledCodeSnippet>
        {codeFilepath ? (
          <StackTraceMiniFrame
            projectId={node.projectId?.toString()}
            event={event}
            frame={{
              filename: codeFilepath,
              lineNo: codeLineNumber ? Number(codeLineNumber) : null,
              function: codeFunction,
            }}
          />
        ) : (
          <MissingFrame source="span" />
        )}
      </Stack>
    ) : resolvedModule === ModuleName.HTTP && span.op === 'http.client' && spanURL ? (
      <Stack width="100%">
        <Flex align="start" justify="between" gap="xs" padding="md">
          <Flex align="start" paddingLeft="md" paddingTop="sm" paddingBottom="sm">
            <Flex gap="xs">
              {requestMethod && <Text>{requestMethod}</Text>}
              <Text wordBreak="break-word">{spanURL}</Text>
            </Flex>
            <LinkHint value={spanURL} />
          </Flex>
          <CopyToClipboardButton
            variant="transparent"
            size="zero"
            aria-label={t('Copy span URL to clipboard')}
            text={spanURL}
          />
        </Flex>
        {codeFilepath && (
          <StackTraceMiniFrame
            projectId={project?.id}
            event={event}
            frame={{
              filename: codeFilepath,
              lineNo: codeLineNumber ? Number(codeLineNumber) : null,
              function: codeFunction,
            }}
          />
        )}
      </Stack>
    ) : resolvedModule === ModuleName.RESOURCE && span.op === 'resource.img' ? (
      <ResourceImageDescription
        formattedDescription={formattedDescription}
        node={node}
        attributes={attributes}
      />
    ) : !span.description && span.name && span.name !== span.op ? (
      <DescriptionWrapper>
        <Flex align="center" minHeight="24px">
          {span.name}
        </Flex>
        <CopyToClipboardButton
          variant="transparent"
          size="zero"
          text={span.name}
          aria-label={t('Copy span name to clipboard')}
        />
      </DescriptionWrapper>
    ) : (
      <DescriptionWrapper>
        {formattedDescription ? (
          <Fragment>
            <Flex align="center" minHeight="24px">
              {formattedDescription}
              <LinkHint value={formattedDescription} />
            </Flex>
            <CopyToClipboardButton
              variant="transparent"
              size="zero"
              text={formattedDescription}
              aria-label={t('Copy formatted description to clipboard')}
            />
          </Fragment>
        ) : (
          t('This span has no description')
        )}
      </DescriptionWrapper>
    );

  return (
    <TraceDrawerComponents.Highlights
      node={node}
      project={project}
      avgDuration={avgSpanDuration ? avgSpanDuration / 1000 : undefined}
      headerContent={value}
      bodyContent={actions}
      hideNodeActions={hideNodeActions}
      footerContent={
        <Fragment>
          <TraceDrawerComponents.HighLightEAPOpsBreakdown node={node} />
          <TraceDrawerComponents.HighlightEAPUnaccountedTime
            node={node}
            project={project}
          />
        </Fragment>
      }
      comparisonDescription={t('Average duration for this span over the last 24 hours')}
      highlightedAttributes={getHighlightedSpanAttributes({
        attributes,
        spanId: span.event_id,
        op: span.op,
        projectId: span.project_id,
        description: span.description,
      })}
    />
  );
}

function getImageSrc(span: TraceTree.EAPSpan, attributes: TraceItemResponseAttribute[]) {
  let src = span.description ?? '';

  // Account for relative URLs
  if (src.startsWith('/')) {
    const urlScheme = getAttributeValue(attributes, 'url.scheme', 'string');
    const serverAddress = getAttributeValue(attributes, 'server.address', 'string');

    if (urlScheme && serverAddress) {
      src = `${urlScheme}://${serverAddress}${src}`;
    }
  }

  return src;
}

function ResourceImageDescription({
  formattedDescription,
  attributes,
  node,
}: {
  attributes: TraceItemResponseAttribute[];
  formattedDescription: string;
  node: EapSpanNode;
}) {
  const span = node.value;

  const {data: settings, isPending: isSettingsLoading} =
    usePerformanceGeneralProjectSettings(span.project_id);
  const isImagesEnabled = settings?.enable_images ?? false;

  const [showLinks, setShowLinks] = useLocalStorageState(LOCAL_STORAGE_SHOW_LINKS, false);

  const size = getAttributeValue(
    attributes,
    'http.decoded_response_content_length',
    'number'
  );

  return (
    <StyledDescriptionWrapper>
      {isSettingsLoading ? (
        <LoadingIndicator size={30} />
      ) : isImagesEnabled ? (
        <ResourceImage
          fileName={formattedDescription}
          showImage={!showLinks}
          size={size ? Number(size) : 0}
          src={getImageSrc(span, attributes)}
        />
      ) : (
        <DisabledImages
          onClickShowLinks={() => setShowLinks(true)}
          projectSlug={span.project_slug ?? node.projectSlug}
        />
      )}
    </StyledDescriptionWrapper>
  );
}

function ResourceImage(props: {
  fileName: string;
  showImage: boolean;
  size: number;
  src: string;
}) {
  const [hasError, setHasError] = useState(false);

  const {fileName, size, src, showImage} = props;

  return (
    <Stack align="center" gap="xs" width="100%">
      <Flex justify="between" align="baseline" gap="md" width="100%">
        <span>
          {fileName} (<ResourceSize bytes={size} />)
        </span>
        <CopyToClipboardButton
          variant="transparent"
          size="zero"
          text={fileName}
          aria-label={t('Copy file name to clipboard')}
          tooltipProps={{title: t('Copy file name')}}
        />
      </Flex>
      {showImage && !hasError ? (
        <ImageWrapper>
          <img
            data-test-id="sample-image"
            onError={() => setHasError(true)}
            src={src}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              objectPosition: 'center',
            }}
          />
        </ImageWrapper>
      ) : (
        <MissingImage />
      )}
    </Stack>
  );
}

const ImageWrapper = styled('div')`
  width: 200px;
  height: 180px;
  margin: auto;
`;

const StyledLink = styled(Link)`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.xs};
`;

const BodyContentWrapper = styled('div')<{padding: string}>`
  display: flex;
  gap: ${p => p.theme.space.md};
  padding: ${p => p.padding};
`;

const StyledCodeSnippet = styled(CodeBlock)`
  code {
    text-wrap: wrap;
  }
`;

const DescriptionWrapper = styled('div')`
  display: flex;
  align-items: flex-start;
  font-size: ${p => p.theme.font.size.md};
  width: 100%;
  justify-content: space-between;
  flex-direction: row;
  gap: ${p => p.theme.space.xs};
  word-break: break-word;
  padding: ${p => p.theme.space.md};
`;

const StyledDescriptionWrapper = styled(DescriptionWrapper)`
  padding: ${p => p.theme.space.md};
  justify-content: center;
`;
