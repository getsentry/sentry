import {useEffect, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Container, Grid, Stack} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Heading, Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {t, tct} from 'sentry/locale';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {scrollIntoViewBelowTopBar} from 'sentry/utils/scrollIntoViewBelowTopBar';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  AnchoredActionRequests,
  groupActionRequestsByPlacement,
} from 'sentry/views/investigations/actionRequests/anchoredActionRequests';
import {NextStepCard} from 'sentry/views/investigations/actionRequests/nextStepCard';
import {InvestigationActivity} from 'sentry/views/investigations/activity/investigationActivity';
import {useAnomalyVariant} from 'sentry/views/investigations/anomaly/variant';
import {
  getInvestigationDetailQueryOptions,
  investigationCommentCountsQueryOptions,
  isFollowUpPending,
  useLaunchInvestigationMutation,
} from 'sentry/views/investigations/api';
import {useBlockCommentsDrawer} from 'sentry/views/investigations/comments/useBlockCommentsDrawer';
import {useInvestigationComments} from 'sentry/views/investigations/comments/useInvestigationComments';
import {WorkflowInvestigationReport} from 'sentry/views/investigations/hypotheses/workflowInvestigationReport';
import {
  getHypothesisLLMContext,
  getInvestigationLLMContext,
  getInvestigationReference,
  useInvestigationAskSeer,
} from 'sentry/views/investigations/investigationLLMContext';
import {InvestigationSummaryCard} from 'sentry/views/investigations/investigationSummaryCard';
import {
  getInvestigationSource,
  parseMetricOpenPeriodSource,
} from 'sentry/views/investigations/source';
import {getWorkflowStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import type {
  InvestigationActionRequest,
  InvestigationBlock,
  InvestigationDetail,
  InvestigationHypothesis,
} from 'sentry/views/investigations/types';
import {SeerEmbedBlockHeaderBackgroundContext} from 'sentry/views/seer/markdown/embeds/components/seerEmbedBlock';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';

import {InvestigationAnomaly} from './anomalySection';
import {
  InvestigationNotebookBlock,
  isBlockWorking,
  shouldDisplayInvestigationBlock,
} from './block';
import {InvestigationBlockPlaceholder} from './blockPlaceholder';
import {InvestigationEntityHeader} from './investigationEntityHeader';
import {InvestigationHighlight} from './investigationHighlight';
import {
  ACTIVITY_ELEMENT_ID,
  getInvestigationOutline,
  InvestigationOutline,
  OFFSET_BELOW_TOP_BAR,
  SUMMARY_ELEMENT_ID,
} from './outline';

const RECHECK_RUN_WAIT_MS = 60_000;

type RecheckRunWait = {pending: string[]; waiting: string[]};

/**
 * Seer can acknowledge a re-check before the investigation shows its run. Wait only on
 * re-checks this page saw pending, since an old acknowledged one stays on the request.
 */
function useRecheckRunWait(actionRequests: InvestigationActionRequest[] = []) {
  const [wait, setWait] = useState<RecheckRunWait>({pending: [], waiting: []});
  const acknowledged = new Set(
    actionRequests
      .filter(
        request =>
          request.state !== 'withdrawn' && request.followUp?.status === 'acknowledged'
      )
      .map(request => request.id)
  );
  const next: RecheckRunWait = {
    pending: actionRequests.filter(isFollowUpPending).map(request => request.id),
    waiting: [...new Set([...wait.waiting, ...wait.pending])].filter(id =>
      acknowledged.has(id)
    ),
  };
  if (
    next.pending.join() !== wait.pending.join() ||
    next.waiting.join() !== wait.waiting.join()
  ) {
    setWait(next);
  }
  const waitingKey = next.waiting.join();
  useEffect(() => {
    if (!waitingKey) {
      return;
    }
    const timer = setTimeout(
      () => setWait(current => ({...current, waiting: []})),
      RECHECK_RUN_WAIT_MS
    );
    return () => clearTimeout(timer);
  }, [waitingKey]);
  return next.waiting.length > 0;
}

const NOTEBOOK_MAX_WIDTH = '768px';

/**
 * The investigation notebook: its header, report, and activity. It reports to
 * the "investigation" node of the LLM context tree, which whoever renders it
 * registers around it.
 */
export function InvestigationPageContent({
  investigation,
  titleTo,
}: {
  investigation: InvestigationDetail;
  /** Links the title, e.g. to the investigation's own page from the Inbox preview. */
  titleTo?: LinkProps['to'];
}) {
  const [anomalyVariant] = useAnomalyVariant();
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const composerRef = useRef<HTMLDivElement>(null);
  const activityRef = useRef<HTMLElement>(null);
  const {data: comments, isPending: commentsPending} = useInvestigationComments(
    investigation.id,
    {shouldPoll: investigation.status !== 'archived'}
  );
  const commentCount = comments?.json.length ?? 0;
  const hasMoreComments =
    parseLinkHeader(comments?.headers.Link ?? null).next?.results === true;
  const isArchived = investigation.status === 'archived';
  const {data: commentCounts} = useQuery({
    ...investigationCommentCountsQueryOptions(organization.slug, investigation.id),
    refetchInterval: 10_000,
  });
  const {openBlockComments} = useBlockCommentsDrawer(investigation.id);
  const waitingOnRecheckRun = useRecheckRunWait(investigation.actionRequests);
  const workflow = investigation.workflowReport;
  const workflowStatus =
    workflow &&
    getWorkflowStatusBlock(
      workflow,
      queryClient.getQueryState(
        getInvestigationDetailQueryOptions(organization.slug, investigation.id).queryKey
      )?.dataUpdatedAt
    );

  const visibleBlocks = (investigation.blocks ?? []).filter(
    block =>
      shouldDisplayInvestigationBlock(block) &&
      !(
        block.version === 1 &&
        block.producerKey &&
        investigation.workflowReport?.hypothesisBlockKeys.includes(block.producerKey)
      )
  );
  const awaitingReportBlock = isAwaitingReportBlock(investigation);
  const runProcessing = Boolean(workflow?.active) || waitingOnRecheckRun;
  const hypothesisStatements = new Map(
    workflow?.hypotheses.map(({id, statement}) => [id, statement])
  );
  const placedActionRequests = groupActionRequestsByPlacement(
    investigation.actionRequests ?? [],
    anchor => {
      if (anchor?.type === 'hypothesis') {
        return hypothesisStatements.has(anchor.id) ? 'hypotheses' : 'unplaced';
      }
      if (
        anchor?.type === 'block' &&
        visibleBlocks.some(({id}) => id === anchor.blockId)
      ) {
        return `block:${anchor.blockId}`;
      }
      return 'unplaced';
    }
  );
  const source = getInvestigationSource(investigation);
  const launchSource =
    investigation.workflowLaunch && parseMetricOpenPeriodSource(investigation.source);
  const retryLaunch = useLaunchInvestigationMutation(
    organization.slug,
    {
      onSuccess: async () => {
        await queryClient.invalidateQueries({
          queryKey: getInvestigationDetailQueryOptions(
            organization.slug,
            investigation.id
          ).queryKey,
        });
      },
    },
    2
  );
  const hasDetails = Boolean(workflow) || visibleBlocks.length > 0 || awaitingReportBlock;
  const hasSummary = Boolean(investigation.summary && investigation.summaryDescription);
  // The "Investigation details" heading only appears below a summary.
  const showDetailsHeading = hasDetails && hasSummary;
  // The activity feed waits for a workflow run to stop, so it doesn't compete with
  // the run for attention while Seer is still working.
  const showActivity = !workflow?.active;
  // Push the investigation into the LLM context tree for Seer Explorer. Its
  // hypotheses and blocks register their own nodes beneath it.
  useLLMContext(getInvestigationLLMContext(investigation));
  const askSeer = useInvestigationAskSeer();
  const askSeerAboutHypothesis = askSeer
    ? (hypothesis: InvestigationHypothesis) =>
        askSeer({
          prompt: t('What would you like to know about this hypothesis?'),
          context: {
            investigation: getInvestigationReference(investigation),
            hypothesis: getHypothesisLLMContext(
              hypothesis,
              hypothesis.id === workflow?.primaryHypothesisId
            ),
          },
        })
    : undefined;
  const askSeerAboutHypotheses = askSeer
    ? (hypotheses: InvestigationHypothesis[]) =>
        askSeer({
          prompt: t('What would you like to know about these hypotheses?'),
          context: {
            investigation: getInvestigationReference(investigation),
            hypotheses: hypotheses.map(hypothesis =>
              getHypothesisLLMContext(
                hypothesis,
                hypothesis.id === workflow?.primaryHypothesisId
              )
            ),
          },
        })
    : undefined;
  const outline = getInvestigationOutline({
    blocks: visibleBlocks,
    hasActivity: showActivity,
    hasHypotheses: Boolean(workflow?.hypotheses.length),
    hasSummary,
  });

  // Embeds sit on a secondary background in both the full page and the Inbox preview.
  return (
    <SeerEmbedBlockHeaderBackgroundContext value="primary">
      <Stack flex={1}>
        <InvestigationEntityHeader
          investigation={investigation}
          comments={
            showActivity && !(isArchived && commentCount === 0)
              ? {
                  count: comments ? commentCount : null,
                  hasMore: hasMoreComments,
                  isLoading: commentsPending,
                  onClick: () => {
                    if (isArchived) {
                      if (activityRef.current) {
                        scrollIntoViewBelowTopBar(
                          activityRef.current,
                          OFFSET_BELOW_TOP_BAR
                        );
                      }
                      return;
                    }
                    composerRef.current?.scrollIntoView?.({
                      block: 'center',
                      behavior: 'smooth',
                    });
                    composerRef.current?.focus({preventScroll: true});
                  },
                }
              : null
          }
          titleTo={titleTo}
        />
        <Layout.Body padding={{xl: '0 lg lg', '3xl': '0 xl lg'}}>
          <Layout.Main width="full">
            {/*
             * The report keeps to the middle column, as wide as the header above
             * it, which leaves the left one free for the outline.
             */}
            <Grid
              columns={`minmax(0, 1fr) min(${NOTEBOOK_MAX_WIDTH}, 100%) minmax(0, 1fr)`}
              paddingTop="3xl"
            >
              {outline.length > 0 ? (
                <Container
                  column="1"
                  display={{zero: 'none', '4xl': 'block'}}
                  justifySelf="end"
                  paddingRight="2xl"
                >
                  <InvestigationOutline entries={outline} />
                </Container>
              ) : null}
              <Stack column="2" minWidth={0} gap="3xl">
                {investigation.workflowLaunch && investigation.status === 'active' && (
                  <Stack gap="sm" align="start">
                    <Text role="status">
                      {investigation.workflowLaunch.status === 'starting'
                        ? t('Starting investigation…')
                        : investigation.workflowLaunch.status === 'failed'
                          ? tct('Investigation could not start. [reason]', {
                              reason: investigation.workflowLaunch.detail,
                            })
                          : t('Waiting for confirmation that the investigation started.')}
                    </Text>
                    {investigation.workflowLaunch.status !== 'starting' &&
                      launchSource && (
                        <Button
                          size="sm"
                          disabled={retryLaunch.isPending}
                          onClick={() =>
                            retryLaunch.mutate({
                              type: launchSource.type,
                              ref: launchSource.ref,
                            })
                          }
                        >
                          {t('Retry start')}
                        </Button>
                      )}
                    {retryLaunch.isError && (
                      <Text role="alert">{t('Unable to retry the investigation.')}</Text>
                    )}
                  </Stack>
                )}
                {anomalyVariant === 'notebook' &&
                  investigation.sourceType === 'detector' &&
                  investigation.source?.snapshot?.type === 'anomaly' && (
                    <InvestigationAnomaly investigation={investigation} />
                  )}
                {investigation.source?.highlightQuery && (
                  <ErrorBoundary customComponent={null}>
                    <InvestigationHighlight
                      query={investigation.source.highlightQuery}
                      groupId={source.groupId}
                    />
                  </ErrorBoundary>
                )}
                <InvestigationSummaryCard
                  id={SUMMARY_ELEMENT_ID}
                  summary={investigation.summary}
                  summaryDescription={investigation.summaryDescription}
                />
                <NextStepCard
                  actionRequests={investigation.actionRequests}
                  investigationId={investigation.id}
                  source={investigation.source}
                  waitingOnRun={runProcessing}
                  workflowNextStepStatus={workflow?.nextStepStatus}
                />
                <AnchoredActionRequests
                  actionRequests={placedActionRequests.get('unplaced')}
                  showRecommendationHeading={
                    Boolean(workflow) &&
                    !investigation.actionRequests?.some(action => action.primary)
                  }
                  investigationId={investigation.id}
                  runProcessing={runProcessing}
                  source={investigation.source}
                />

                {showDetailsHeading ? <Separator orientation="horizontal" /> : null}

                {hasDetails ? (
                  <Stack gap="lg">
                    {showDetailsHeading ? (
                      <Heading as="h2" size="lg">
                        {t('Investigation details')}
                      </Heading>
                    ) : null}
                    <DetailsBody gap="3xl">
                      {workflow && workflowStatus && (
                        <WorkflowInvestigationReport
                          notebookId={investigation.id}
                          report={workflow}
                          statusBlock={workflowStatus}
                          onAskSeerAboutHypotheses={askSeerAboutHypotheses}
                          getActions={hypothesis => {
                            const block =
                              hypothesis.notebookBlockKey &&
                              investigation.blocks?.find(
                                item => item.producerKey === hypothesis.notebookBlockKey
                              );
                            return [
                              ...(askSeerAboutHypothesis
                                ? [
                                    {
                                      key: 'ask-seer',
                                      label: t('Ask Seer'),
                                      onAction: () => askSeerAboutHypothesis(hypothesis),
                                    },
                                  ]
                                : []),
                              ...(block && (!isArchived || commentCounts?.[block.id])
                                ? [
                                    {
                                      key: 'comments',
                                      label: t('Comments'),
                                      onAction: () => openBlockComments(block.id),
                                    },
                                  ]
                                : []),
                            ];
                          }}
                        />
                      )}
                      <AnchoredActionRequests
                        actionRequests={placedActionRequests.get('hypotheses')}
                        investigationId={investigation.id}
                        runProcessing={runProcessing}
                        source={investigation.source}
                        getLabel={anchor => {
                          const statement = anchor
                            ? hypothesisStatements.get(anchor.id)
                            : undefined;
                          return statement
                            ? tct('About the possible cause: [statement]', {statement})
                            : null;
                        }}
                      />
                      {visibleBlocks.length > 0 || awaitingReportBlock ? (
                        <Stack>
                          {visibleBlocks.map((block, index) => (
                            <Container
                              key={block.id}
                              paddingTop={getBlockSpacing(block, index)}
                            >
                              <InvestigationNotebookBlock
                                block={block}
                                canRun={investigation.status === 'active'}
                                investigation={investigation}
                                commentCount={commentCounts?.[block.id]}
                                onComment={
                                  isArchived && commentCounts && !commentCounts[block.id]
                                    ? undefined
                                    : openBlockComments
                                }
                              />
                              <AnchoredActionRequests
                                actionRequests={placedActionRequests.get(
                                  `block:${block.id}`
                                )}
                                investigationId={investigation.id}
                                runProcessing={runProcessing}
                                source={investigation.source}
                              />
                            </Container>
                          ))}
                          {awaitingReportBlock ? (
                            <Container
                              paddingTop={visibleBlocks.length > 0 ? '3xl' : '0'}
                            >
                              <InvestigationBlockPlaceholder />
                            </Container>
                          ) : null}
                        </Stack>
                      ) : null}
                    </DetailsBody>
                  </Stack>
                ) : null}
                {showActivity ? (
                  <InvestigationActivity
                    id={ACTIVITY_ELEMENT_ID}
                    investigation={investigation}
                    composerRef={composerRef}
                    ref={activityRef}
                  />
                ) : null}
                <Container height="128px" flexShrink={0} aria-hidden />
              </Stack>
            </Grid>
          </Layout.Main>
        </Layout.Body>
      </Stack>
    </SeerEmbedBlockHeaderBackgroundContext>
  );
}

/**
 * Text blocks start a new section with a large gap. Query blocks sit close to the
 * text block above them.
 */
function getBlockSpacing(block: InvestigationBlock, index: number) {
  if (index === 0) {
    return '0';
  }
  return block.kind === 'query' ? 'lg' : '3xl';
}

// Seer reaches the reporting phase once it is done with the hypotheses, but the
// report arrives as blocks on a later poll. Until then the notebook stands in a
// placeholder block, unless a block is already running — that one shows its own.
function isAwaitingReportBlock(investigation: InvestigationDetail) {
  const {workflowReport} = investigation;
  if (workflowReport?.status !== 'running' || workflowReport.phase !== 'reporting') {
    return false;
  }
  // Only a block Seer is working on rules this out, because that block is already
  // showing a placeholder of its own. A block that finished, failed or was
  // cancelled is done, and more are still coming.
  return !(investigation.blocks ?? []).some(isBlockWorking);
}

/**
 * Hidden when empty (e.g. no hypotheses and no blocks), so it doesn't add a gap
 * below the heading.
 */
const DetailsBody = styled(Stack)`
  &:empty {
    display: none;
  }
`;
