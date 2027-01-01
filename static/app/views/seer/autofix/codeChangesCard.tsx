import {Fragment, useEffect, useMemo} from 'react';
import {IconCode} from '@sentry/icons/code';
import {IconRefresh} from '@sentry/icons/refresh';
import * as Sentry from '@sentry/react';
import {useQueryState} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Tag} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {getAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {hasCreatedPullRequests} from 'sentry/components/events/autofix/pullRequests';
import {
  collectPatches,
  getAutofixArtifactFromSection,
  getOutOfCreditsStep,
  getPrIterationWaitingAction,
  hasSingleRunOutOfCreditsRetry,
  isCodeChangesArtifact,
  isPrIterationBlock,
  isPrIterationPaused,
  isSingleRunAutofix,
  type AutofixSection,
  type useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {Placeholder} from 'sentry/components/placeholder';
import {
  getStoppedPRIterationMessage,
  getStoppedStepMessage,
} from 'sentry/components/seer/outOfCredits/messages';
import {useOutOfCreditsRetry} from 'sentry/components/seer/outOfCredits/useOutOfCreditsRetry';
import {t, tn} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {isValidUrl} from 'sentry/utils/string/isValidUrl';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {SeerMarkdown} from 'sentry/views/seer/markdown';
import {PullRequestFiles} from 'sentry/views/seer/markdown/embeds/components/pullRequestDiff/pullRequestDiffBlock';
import {parseRepositoryFilePatch} from 'sentry/views/seer/utils/filePatch';
import {
  getPullRequestFilesBaseUrl,
  toPullRequestFiles,
} from 'sentry/views/seer/utils/pullRequestFiles';
import {FileDiffViewer} from 'sentry/views/seerExplorer/components/fileDiffViewer';

import {ArtifactCard} from './artifactCard';
import {ArtifactDetails} from './artifactDetails';
import {ArtifactLoadingDetails, ArtifactPartialDetails} from './artifactLoadingDetails';
import {AutofixResetPrompt} from './autofixResetPrompt';
import {FeedbackList, usePrIterationFeedback} from './feedbackList';
import {OutOfCreditsStatus} from './outOfCreditsStatus';
import {
  PR_ITERATION_PAUSED_TOOLTIP,
  PrIterationFeedbackForm,
} from './prIterationFeedbackForm';
import {usePullRequestDiffs} from './usePullRequestDiffs';
import {useResetAutofixStep} from './useResetAutofixStep';
import {useRethinkInChat} from './useRethinkInChat';
import {useRerunSingleRun} from './useToggleSingleRunChat';
import {artifactToMarkdown} from './utils';

interface CodeChangesCardProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  groupId: string;
  section: AutofixSection;
}

const MAX_AUTO_EXPANDED_DIFF_LINES = 30;

function getFinalExplanation(section: AutofixSection): string | null {
  for (let i = section.blocks.length - 1; i >= 0; i--) {
    const block = section.blocks[i];
    if (!block) {
      continue;
    }
    const message = block.message;
    if (message.role === 'assistant' && message.content?.trim()) {
      return message.content.trim();
    }
  }
  return null;
}

function PullRequestRepoDiff({
  files,
  headSha,
  isPending,
  isLoadingError,
  errorStatus,
  pullRequest,
}: ReturnType<typeof usePullRequestDiffs>[string]) {
  const url = pullRequest.pr_url;
  const pullRequestFiles = useMemo(
    () => toPullRequestFiles(files, getPullRequestFilesBaseUrl(url, headSha)),
    [files, headSha, url]
  );

  const loadOutcome = isLoadingError ? 'error' : files.length ? 'success' : 'empty';
  const loadErrorStatus = isLoadingError ? errorStatus : undefined;
  useEffect(() => {
    if (isPending) {
      return;
    }
    Sentry.metrics.count('autofix.pull_request_diff.load', 1, {
      attributes: {outcome: loadOutcome, status: loadErrorStatus},
    });
  }, [isPending, loadOutcome, loadErrorStatus]);

  if (isPending) {
    return <Placeholder height="4rem" />;
  }
  if (!files.length) {
    return (
      <Alert variant="warning">
        <Stack gap="md" align="start">
          {t("We couldn't load the pull request's changes.")}
          {url && isValidUrl(url) && (
            <LinkButton external href={url} size="xs">
              {t('View Pull Request')}
            </LinkButton>
          )}
        </Stack>
      </Alert>
    );
  }
  return (
    <Fragment>
      {pullRequest.pr_creation_status === 'error' && (
        <Alert variant="warning">
          {t(
            "We couldn't push the latest changes. This is the pull request's diff without them."
          )}
        </Alert>
      )}
      <PullRequestFiles files={pullRequestFiles} />
    </Fragment>
  );
}

export function CodeChangesCard({autofix, groupId, section}: CodeChangesCardProps) {
  const [seerDrawerAction, setSeerDrawerAction] = useQueryState('seerDrawerAction');

  const isIterating =
    section.status === 'processing' && section.blocks.some(isPrIterationBlock);

  const currentStepStart = useMemo(
    () => section.blocks.findLastIndex(block => defined(block.message.metadata?.step)),
    [section.blocks]
  );

  // A PR iteration that ends without a diff is the agent's answer to the
  // feedback (e.g. a CI failure unrelated to the PR), not a fix that failed to
  // apply, so there is nothing to retry.
  const latestStepBlock = section.blocks[currentStepStart];
  const isLatestStepPrIteration =
    defined(latestStepBlock) && isPrIterationBlock(latestStepBlock);

  const {feedback, latestIterationIndex} = usePrIterationFeedback(section, autofix);

  const isSingleRun = isSingleRunAutofix(autofix.runState);
  const stoppedStep = getOutOfCreditsStep(section);
  const isOutOfCredits = defined(stoppedStep);
  const hasOutOfCreditsRetry = isSingleRun
    ? hasSingleRunOutOfCreditsRetry(section, autofix.runState)
    : isOutOfCredits;
  const outOfCreditsRetry = useOutOfCreditsRetry(
    // A single run is retried with a new one, which starts at the root cause.
    isSingleRun ? 'root_cause' : (stoppedStep ?? 'code_changes'),
    {
      billingFeature: isSingleRun ? undefined : autofix.runState?.billing_feature,
      enabled: hasOutOfCreditsRetry,
    }
  );

  // The blocks of the step that is running, or that stopped for credits.
  const currentStepBlocks = useMemo(() => {
    if (section.status !== 'processing' && !isOutOfCredits) {
      return [];
    }
    if (currentStepStart === -1) {
      return section.blocks;
    }
    return section.blocks.slice(currentStepStart);
  }, [section.status, section.blocks, currentStepStart, isOutOfCredits]);

  const artifact = useMemo(() => {
    const sectionArtifact = getAutofixArtifactFromSection(section);
    return isCodeChangesArtifact(sectionArtifact) ? sectionArtifact : null;
  }, [section]);

  const partialArtifact = useMemo(
    () =>
      isOutOfCredits ? (section.artifacts.findLast(isCodeChangesArtifact) ?? null) : null,
    [isOutOfCredits, section.artifacts]
  );

  const {copy} = useCopyToClipboard();
  const singleRunRerun = useRerunSingleRun(autofix, {
    enabled:
      isSingleRun &&
      section.status === 'error' &&
      (!isOutOfCredits || hasOutOfCreditsRetry),
  });

  const hasPRs = Object.keys(autofix.runState?.repo_pr_states ?? {}).length > 0;
  const hasFailedOnlyPRs =
    hasPRs && !hasCreatedPullRequests(autofix.runState?.repo_pr_states);
  const noCodingAgents =
    Object.values(autofix.runState?.coding_agents ?? {}).length === 0;

  const isPaused = isPrIterationPaused(autofix.runState);

  const outOfCredits = autofix.runState?.pr_iteration_out_of_credits;
  const outOfCreditsMessage = outOfCredits
    ? getStoppedPRIterationMessage(
        getPrIterationWaitingAction(autofix.runState),
        autofix.runState?.queued_feedback?.length ?? 0,
        outOfCredits.denial_reason
      )
    : null;

  // Once a PR exists, reset opens the PR iteration form, so it stays available
  // while an iteration is processing.
  const isResetAvailable =
    !isPaused &&
    !hasFailedOnlyPRs &&
    noCodingAgents &&
    (hasPRs || autofix.runState?.status !== 'processing');
  // A step that stopped for credits fails the same way until the organization
  // can afford it again.
  const isResetEligible = isResetAvailable && !outOfCreditsRetry.disabled;

  const {canReset, shouldShowReset, setShouldShowReset, handleReset} =
    useResetAutofixStep({
      autofix,
      canReset: isResetEligible,
      initialShouldShowReset:
        isResetEligible && seerDrawerAction === 'retry_code_changes',
      section,
      step: 'code_changes',
    });

  useEffect(() => {
    if (!shouldShowReset || seerDrawerAction !== 'retry_code_changes') {
      return;
    }
    setSeerDrawerAction(null);
  }, [seerDrawerAction, setSeerDrawerAction, shouldShowReset]);

  const pullRequestDiffs = usePullRequestDiffs(
    autofix.runState,
    section.status === 'completed' || isOutOfCredits
  );
  const isMissingDiff = Object.values(pullRequestDiffs).some(({files}) => !files.length);

  const patchesByRepo = useMemo(() => {
    const patches = collectPatches(artifact ?? partialArtifact ?? []);
    for (const [repo_name, {files}] of Object.entries(pullRequestDiffs)) {
      patches.set(
        repo_name,
        files.map(file => ({
          repo_name,
          diff: [
            `--- ${file.status === 'added' ? '/dev/null' : `a/${file.previousPath ?? file.path}`}`,
            `+++ ${file.status === 'removed' ? '/dev/null' : `b/${file.path}`}`,
            file.patch ?? '',
          ].join('\n'),
          patch: parseRepositoryFilePatch(file),
        }))
      );
    }
    return patches;
  }, [artifact, partialArtifact, pullRequestDiffs]);

  const markdown = useMemo(() => {
    const patches = Object.keys(pullRequestDiffs).length
      ? Array.from(patchesByRepo.values()).flat()
      : artifact;
    return patches && !isMissingDiff ? artifactToMarkdown(patches) : null;
  }, [artifact, isMissingDiff, patchesByRepo, pullRequestDiffs]);

  const shouldExpandDiffs = useMemo(() => {
    let lineCount = 0;

    for (const [repo, patches] of patchesByRepo) {
      for (const patch of pullRequestDiffs[repo] ? [] : patches) {
        for (const hunk of patch.patch.hunks) {
          lineCount += hunk.lines.length;
        }
      }
    }

    return lineCount <= MAX_AUTO_EXPANDED_DIFF_LINES;
  }, [patchesByRepo, pullRequestDiffs]);

  const explanation = useMemo(() => getFinalExplanation(section), [section]);
  const latestStepHasEdits = section.blocks
    .slice(currentStepStart)
    .some(block => block.merged_file_patches?.length);

  const summary = useMemo(() => {
    const reposChanged = patchesByRepo.size;

    const filesChanged = new Set<string>();

    for (const [repo, patchesForRepo] of patchesByRepo.entries()) {
      for (const patch of patchesForRepo) {
        filesChanged.add(`${repo}:${patch.patch.path}`);
      }
    }

    if (reposChanged === 1) {
      return tn(
        '%s file changed in 1 repo',
        '%s files changed in 1 repo',
        filesChanged.size
      );
    }

    return t('%s files changed in %s repos', filesChanged.size, reposChanged);
  }, [patchesByRepo]);

  const showPrIterationForm = hasPRs;

  const rethinkInChat = useRethinkInChat({
    prompt: t('How can this code change be improved?'),
    step: 'code_changes',
  });
  // Feedback on an open PR goes through the PR iteration form, not the chat.
  const resetInChat = showPrIterationForm ? undefined : rethinkInChat;
  const prIterationForm = (
    <PrIterationFeedbackForm
      autofix={autofix}
      groupId={groupId}
      runId={getAutofixRunId(autofix.runState)}
      referrer="code_changes_card_reset"
      resumesStoppedIteration={stoppedStep === 'pr_iteration'}
      onClose={() => setShouldShowReset(false)}
    />
  );

  // The reset affordance shown inside a content branch when the user has opened
  // it: the PR-iteration feedback form when PRs exist, otherwise a free-text
  // reset prompt whose copy the branch supplies.
  function resetPrompt(prompt: string, placeholder: string): React.ReactNode {
    if (!shouldShowReset) {
      return null;
    }
    if (showPrIterationForm) {
      return prIterationForm;
    }
    return (
      <AutofixResetPrompt
        onClosePrompt={() => setShouldShowReset(false)}
        onReset={handleReset}
        placeholder={placeholder}
        prompt={prompt}
      />
    );
  }

  let title: React.ReactNode = t('Code Changes');
  if (latestIterationIndex !== null) {
    title = (
      <Flex gap="md" align="center">
        {t('Code Changes')}
        {/* `iteration_index` is zero-based; display a one-based version number. */}
        <Tag variant="muted">{t('v%s - Latest', latestIterationIndex + 1)}</Tag>
      </Flex>
    );
  }

  const diffDetails = (
    <Fragment>
      {!isMissingDiff && (
        <ArtifactDetails>
          <Text>{summary}</Text>
        </ArtifactDetails>
      )}
      {Array.from(patchesByRepo.entries(), ([repo, patches]) => (
        <ArtifactDetails key={repo}>
          <Flex gap="lg">
            <Text bold>{t('Repository:')}</Text>
            <Text>{repo}</Text>
          </Flex>
          {pullRequestDiffs[repo] ? (
            <PullRequestRepoDiff {...pullRequestDiffs[repo]} />
          ) : (
            patches.map((patch, index) => (
              <FileDiffViewer
                key={index}
                patch={patch.patch}
                fileUrl={patch.code_url}
                showBorder
                collapsible
                defaultExpanded={shouldExpandDiffs}
              />
            ))
          )}
        </ArtifactDetails>
      ))}
    </Fragment>
  );

  let content: React.ReactNode;
  if (section.status === 'processing') {
    content = (
      <Fragment>
        {/* PR iteration feedback is queued while a run is in progress, so keep
            the form available even mid-run. */}
        {shouldShowReset && showPrIterationForm && prIterationForm}
        <ArtifactLoadingDetails
          blocks={currentStepBlocks}
          loadingMessage={
            isIterating ? t('Iterating on PR…') : t('Implementing changes…')
          }
        />
      </Fragment>
    );
  } else if (section.status === 'completed' && patchesByRepo.size) {
    content = (
      <Fragment>
        {resetPrompt(
          t('How can this code change be improved?'),
          t('Give Seer additional context to improve this code change.')
        )}
        {explanation && isLatestStepPrIteration && !latestStepHasEdits && (
          <ArtifactDetails>
            <SeerMarkdown raw={explanation} />
          </ArtifactDetails>
        )}
        {diffDetails}
      </Fragment>
    );
  } else if (isOutOfCredits) {
    let retry: React.ReactNode = null;
    if (shouldShowReset) {
      retry = resetPrompt(
        t('What additional context should Seer use?'),
        t('Add context that could unblock the change, e.g. the repo or files to edit.')
      );
    } else if (isSingleRun) {
      // Single runs reject step restarts, so this starts a new one.
      retry = hasOutOfCreditsRetry ? (
        <Flex>
          <Button
            variant="primary"
            icon={<IconRefresh />}
            disabled={singleRunRerun.disabled}
            tooltipProps={{title: outOfCreditsRetry.tooltip}}
            onClick={() => singleRunRerun.rerun()}
          >
            {t('Re-run')}
          </Button>
        </Flex>
      ) : null;
    } else if (isResetAvailable) {
      // A stopped iteration is continued through the PR iteration form.
      // TODO(CW-3102): Continue the stopped iteration once the organization has
      // credits, without the form.
      retry = (
        <Flex>
          <Button
            variant="primary"
            icon={stoppedStep === 'pr_iteration' ? undefined : <IconRefresh />}
            disabled={!canReset}
            tooltipProps={{title: outOfCreditsRetry.tooltip}}
            onClick={() =>
              stoppedStep === 'pr_iteration' ? setShouldShowReset(true) : handleReset()
            }
          >
            {stoppedStep === 'pr_iteration' ? t('Continue') : t('Re-run')}
          </Button>
        </Flex>
      );
    }
    content = (
      <Fragment>
        <ArtifactPartialDetails blocks={currentStepBlocks} />
        {patchesByRepo.size > 0 && diffDetails}
        <OutOfCreditsStatus
          message={getStoppedStepMessage(stoppedStep, section.creditDenialReason)}
        >
          {retry}
        </OutOfCreditsStatus>
      </Fragment>
    );
  } else if (explanation && isLatestStepPrIteration) {
    content = (
      <Fragment>
        {resetPrompt(
          t('How can this code change be improved?'),
          t('Give Seer additional context to improve this code change.')
        )}
        <ArtifactDetails>
          <SeerMarkdown raw={explanation} />
        </ArtifactDetails>
      </Fragment>
    );
  } else if (explanation) {
    content = (
      <ArtifactDetails gap="lg">
        <Stack gap="md">
          <Text bold>{t("Seer proposed a fix but couldn't apply it automatically")}</Text>
          <SeerMarkdown raw={explanation} />
        </Stack>
        {shouldShowReset ? (
          resetPrompt(
            t('What additional context should Seer use?'),
            t(
              'Add context that could unblock the change, e.g. the repo or files to edit.'
            )
          )
        ) : (
          <Flex>
            <Button
              variant="primary"
              icon={<IconRefresh />}
              disabled={!canReset}
              onClick={() => setShouldShowReset(true)}
            >
              {t('Add context & retry')}
            </Button>
          </Flex>
        )}
      </ArtifactDetails>
    );
  } else {
    content = (
      <ArtifactDetails gap="lg">
        <Text>
          {t(
            'Seer failed to generate a code change. This one is on us. Try running it again.'
          )}
        </Text>
        {shouldShowReset ? (
          resetPrompt(
            t('What additional context should Seer use?'),
            t(
              'Add context that could unblock the change, e.g. the repo or files to edit.'
            )
          )
        ) : (
          <Flex>
            <Button
              variant="primary"
              icon={<IconRefresh />}
              disabled={isSingleRun ? singleRunRerun.disabled : !canReset}
              onClick={isSingleRun ? () => singleRunRerun.rerun() : () => handleReset()}
            >
              {t('Re-run')}
            </Button>
          </Flex>
        )}
      </ArtifactDetails>
    );
  }

  return (
    <ArtifactCard
      icon={<IconCode />}
      title={title}
      onCopy={
        markdown
          ? () => copy(markdown, {successMessage: t('Copied to clipboard.')})
          : undefined
      }
      // Single runs reject step restarts; people redo the fix by replying in the chat.
      allowReset={!isSingleRun}
      onReset={canReset ? (resetInChat ?? (() => setShouldShowReset(true))) : undefined}
      resetInChat={defined(resetInChat)}
      resetTooltip={isPaused ? PR_ITERATION_PAUSED_TOOLTIP : outOfCreditsRetry.tooltip}
    >
      <FeedbackList items={feedback} />
      {/* TODO(CW-3102): Add a Retry button, enabled once the organization has
          credits, so the work doesn't wait for the next iteration. */}
      {/* A step that stopped for credits has its own line, with its retry, in
          `content`. */}
      {outOfCreditsMessage && !isOutOfCredits && (
        <OutOfCreditsStatus message={outOfCreditsMessage} />
      )}
      {content}
    </ArtifactCard>
  );
}
