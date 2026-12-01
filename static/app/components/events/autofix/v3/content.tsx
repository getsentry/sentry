import {Fragment, useMemo, type ReactNode} from 'react';
import {css} from '@emotion/react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';
import {IconSeer} from '@sentry/icons/seer';

import {Alert} from '@sentry/scraps/alert';
import {Button, ButtonBar} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';

import {
  AutofixOutOfCreditsAlert,
  getAutofixContinueAction,
} from 'sentry/components/events/autofix/autofixCredits';
import {getAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {
  getAutofixArtifactFromSection,
  getOrderedAutofixSections,
  getSingleRunStop,
  isCodeChangesSection,
  isCodingAgentsSection,
  isLastStepPrIteration,
  isPullRequestsSection,
  isRootCauseSection,
  isSingleRunAutofix,
  isSolutionSection,
  useExplorerAutofix,
  type AutofixSection,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {defined} from 'sentry/utils/defined';
import type {useAiConfig} from 'sentry/views/issueDetails/hooks/useAiConfig';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {AutofixStartCard} from './autofixStartCard';
import {CodeChangesCard} from './codeChangesCard';
import {CodingAgentsCard} from './codingAgentsCard';
import {SeerDrawerNextStep, SingleRunHandoffDropdown} from './nextStep';
import {PullRequestsCard} from './pullRequestsCard';
import {RootCauseCard} from './rootCauseCard';
import {SeerEnableNotifications} from './seerEnableNotifications';
import {SingleRunStopNotice} from './singleRunStopNotice';
import {SolutionCard} from './solutionCard';
import {useIsSingleRunChatOpen, useOpenSingleRunChat} from './useToggleSingleRunChat';
import {getAutofixStepLLMContext} from './utils';

interface SeerDrawerContentProps {
  aiConfig: ReturnType<typeof useAiConfig>;
  autofix: ReturnType<typeof useExplorerAutofix>;
  group: Group;
  /**
   * Pin the next step to the bottom of the viewport while any autofix content is
   * on screen. The drawer scrolls its own body and always ends on the next step,
   * so only the tab, which scrolls with the page, asks for this.
   */
  stickyNextStep?: boolean;
}

/**
 * The Autofix analysis, on the autofix tab and in the Seer drawer. Its
 * `autofix` node, with one `autofix-step` node per step, is what Seer sees of
 * the analysis.
 */
export const SeerDrawerContent = registerLLMContext('autofix', SeerDrawerContentInner);

function SeerDrawerContentInner({
  aiConfig,
  autofix,
  group,
  stickyNextStep,
}: SeerDrawerContentProps) {
  const sections = useMemo(
    () => getOrderedAutofixSections(autofix.runState),
    [autofix.runState]
  );
  const singleRun = isSingleRunAutofix(autofix.runState) ? autofix.runState : null;
  const singleRunId = getAutofixRunId(singleRun);
  const openSingleRunChat = useOpenSingleRunChat();
  const isSingleRunChatOpen = useIsSingleRunChatOpen(singleRunId);
  const singleRunRootCause = singleRun ? sections.find(isRootCauseSection) : undefined;
  const singleRunHasRootCause =
    defined(singleRunRootCause) &&
    defined(getAutofixArtifactFromSection(singleRunRootCause));
  const handoffRunId = singleRunHasRootCause ? singleRunId : undefined;

  const isLoadingRun =
    autofix.isLoading || (autofix.isPolling && !autofix.runState?.blocks?.length);

  useLLMContext(
    {autofixStatus: autofix.runState?.status ?? 'not_started'},
    {isLoading: isLoadingRun}
  );

  if (isLoadingRun && !autofix.isWaitingForRun) {
    return (
      <Stack gap="xl">
        <Placeholder height="15rem" />
      </Stack>
    );
  }

  // One out-of-credits alert, at the top so it sits above any results. The
  // triggers below it stay on screen, disabled.
  if (!autofix.runState && aiConfig.hasAutofix) {
    return (
      <Stack gap="lg">
        <AutofixOutOfCreditsAlert action="root_cause" reason="autofix-start" />
        <AutofixStartCard autofix={autofix} group={group} />
      </Stack>
    );
  }

  const continueAction = getAutofixContinueAction({
    isPolling: autofix.isPolling,
    runState: autofix.runState,
    sections,
  });

  return (
    <Stack gap="lg">
      <AutofixOutOfCreditsAlert
        action={continueAction}
        // A single run is retried with a new run, which is priced as one. Its
        // PR feedback is billed to the run, like a multi-step run's.
        billingFeature={
          singleRun && continueAction === 'root_cause'
            ? undefined
            : autofix.runState?.billing_feature
        }
        reason="autofix-continue"
      />
      <SeerDrawerArtifacts autofix={autofix} sections={sections} groupId={group.id} />
      {!isSingleRunAutofix(autofix.runState) &&
        (autofix.runState?.status === 'completed' ||
          isLastStepPrIteration(autofix.runState)) && (
          <NextStepWrap isSticky={stickyNextStep}>
            <SeerDrawerNextStep group={group} autofix={autofix} sections={sections} />
          </NextStepWrap>
        )}
      {singleRun && (
        <NextStepWrap isSticky={stickyNextStep}>
          <Flex>
            {/* The chat already shows this run, so hand-off is the only action
                left. A disabled half beside a live chevron reads as broken. */}
            {isSingleRunChatOpen && handoffRunId !== undefined ? (
              <SingleRunHandoffDropdown
                autofix={autofix}
                group={group}
                runId={handoffRunId}
                label={t('Hand off')}
              />
            ) : (
              <ButtonBar>
                <Button
                  variant="primary"
                  icon={<IconSeer />}
                  onClick={() =>
                    singleRunId !== undefined && openSingleRunChat(singleRunId)
                  }
                  disabled={isSingleRunChatOpen}
                  tooltipProps={{
                    title: isSingleRunChatOpen ? t('Chat is open') : undefined,
                  }}
                >
                  {t('Open Autofix')}
                </Button>
                {handoffRunId !== undefined && (
                  <SingleRunHandoffDropdown
                    autofix={autofix}
                    group={group}
                    runId={handoffRunId}
                  />
                )}
              </ButtonBar>
            )}
          </Flex>
        </NextStepWrap>
      )}
      {autofix.codingAgentErrors.map(({id, message}) => (
        <Alert
          key={id}
          variant="danger"
          trailingItems={
            <Button
              size="zero"
              variant="transparent"
              icon={<IconClose size="sm" />}
              aria-label={t('Dismiss error')}
              onClick={() => autofix.dismissCodingAgentError(id)}
            />
          }
        >
          {message}
        </Alert>
      ))}

      <SeerEnableNotifications status={autofix.runState?.status} />
    </Stack>
  );
}

interface SeerDrawerArtifactsProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  groupId: string;
  sections: AutofixSection[];
}

function SeerDrawerArtifacts({autofix, groupId, sections}: SeerDrawerArtifactsProps) {
  return sections.map(section => (
    <AutofixStepNode
      key={`${section.step}-${section.blocks[0]?.id ?? null}`}
      section={section}
    >
      <SeerDrawerArtifact autofix={autofix} section={section} groupId={groupId} />
    </AutofixStepNode>
  ));
}

const AutofixStepNode = registerLLMContext(
  'autofix-step',
  function AutofixStepNode({
    children,
    section,
  }: {
    children: ReactNode;
    section: AutofixSection;
  }) {
    useLLMContext(getAutofixStepLLMContext(section));
    return children;
  }
);

function SeerDrawerArtifact({
  autofix,
  groupId,
  section,
}: Omit<SeerDrawerArtifactsProps, 'sections'> & {section: AutofixSection}) {
  if (isRootCauseSection(section)) {
    const stop = getSingleRunStop(section);
    const hasRootCause = !stop || defined(getAutofixArtifactFromSection(section));
    return (
      <Fragment>
        {hasRootCause && (
          <RootCauseCard autofix={autofix} section={section} groupId={groupId} />
        )}
        {stop && <SingleRunStopNotice stop={stop} />}
      </Fragment>
    );
  }

  if (isSolutionSection(section)) {
    return <SolutionCard autofix={autofix} section={section} />;
  }

  if (isCodeChangesSection(section)) {
    return <CodeChangesCard autofix={autofix} section={section} groupId={groupId} />;
  }

  if (isPullRequestsSection(section)) {
    return <PullRequestsCard autofix={autofix} section={section} />;
  }

  if (isCodingAgentsSection(section)) {
    return <CodingAgentsCard autofix={autofix} section={section} />;
  }

  // TODO: maybe send a log?
  return null;
}

/**
 * Sticky bottom rather than a fixed bar: the next step stays on screen while the
 * analysis above it is still in view, then scrolls away with the rest of the
 * autofix content once the reader moves past it into the event details below.
 */
const NextStepWrap = styled('div', {shouldForwardProp: prop => prop !== 'isSticky'})<{
  isSticky?: boolean;
}>`
  ${p =>
    p.isSticky &&
    css`
      position: sticky;
      bottom: 0;
      z-index: ${p.theme.zIndex.initial};
      background: ${p.theme.tokens.background.secondary};
      padding-block: ${p.theme.space.md};
    `}
`;
