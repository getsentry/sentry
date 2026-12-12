import {Fragment, useMemo, type ReactNode} from 'react';
import styled from '@emotion/styled';
import {IconOpen} from '@sentry/icons/open';
import {IconPullRequest} from '@sentry/icons/pullRequest';
import {IconRefresh} from '@sentry/icons/refresh';

import {Button, LinkButton} from '@sentry/scraps/button';
import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {getAutofixRunId} from 'sentry/components/events/autofix/autofixRunId';
import {getRepoPullRequestLink} from 'sentry/components/events/autofix/pullRequests';
import {
  getAutofixArtifactFromSection,
  isPullRequestsArtifact,
  type AutofixSection,
  type useExplorerAutofix,
} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  getStoppedPRMessage,
  getStoppedPRsMessage,
} from 'sentry/components/seer/outOfCredits/messages';
import {useOutOfCreditsRetry} from 'sentry/components/seer/outOfCredits/useOutOfCreditsRetry';
import {t} from 'sentry/locale';
import {defined} from 'sentry/utils/defined';
import {isValidUrl} from 'sentry/utils/string/isValidUrl';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {isOutOfCreditsPRState} from 'sentry/views/seerExplorer/types';

import {ArtifactCard} from './artifactCard';
import {artifactToMarkdown} from './utils';

interface PullRequestsCardProps {
  autofix: ReturnType<typeof useExplorerAutofix>;
  section: AutofixSection;
}

export function PullRequestsCard({autofix, section}: PullRequestsCardProps) {
  const runId = getAutofixRunId(autofix.runState);
  const {createPR} = autofix;
  const artifact = useMemo(() => {
    const sectionArtifact = getAutofixArtifactFromSection(section);
    return isPullRequestsArtifact(sectionArtifact) ? sectionArtifact : null;
  }, [section]);
  const {copy} = useCopyToClipboard();
  const markdown = useMemo(
    () => (artifact ? artifactToMarkdown(artifact) : null),
    [artifact]
  );

  const outOfCreditsPullRequests = artifact?.filter(isOutOfCreditsPRState) ?? [];
  // Their "Retry PR" fails the same way until the organization can afford it.
  const outOfCreditsRetry = useOutOfCreditsRetry('create_pr', {
    billingFeature: autofix.runState?.billing_feature,
    enabled: defined(runId) && outOfCreditsPullRequests.length > 0,
  });

  if (!runId) {
    return null;
  }

  return (
    <ArtifactCard
      icon={<IconPullRequest />}
      title={t('Pull Requests')}
      onCopy={
        markdown
          ? () => copy(markdown, {successMessage: t('Copied to clipboard.')})
          : undefined
      }
    >
      <Stack gap="sm">
        {artifact?.map(pullRequest => {
          if (pullRequest.pr_creation_status === 'creating') {
            const isUpdating = defined(pullRequest.pr_number);
            return (
              <PullRequestRow
                key={pullRequest.repo_name}
                title={pullRequest.title || pullRequest.repo_name}
                details={
                  <Text size="sm" variant="muted">
                    {isUpdating
                      ? t('Updating PR in %s', pullRequest.repo_name)
                      : t('Creating PR in %s', pullRequest.repo_name)}
                  </Text>
                }
                actions={
                  isUpdating &&
                  pullRequest.pr_url && (
                    <CopyPullRequestUrlButton url={pullRequest.pr_url} />
                  )
                }
              />
            );
          }

          const link = getRepoPullRequestLink(pullRequest);
          if (link) {
            const repoLabel = `${link.repoName}#${link.prNumber}`;
            return (
              <PullRequestRow
                key={pullRequest.repo_name}
                href={link.url}
                title={pullRequest.title || repoLabel}
                details={
                  <Text size="sm" variant="muted" ellipsis>
                    {[pullRequest.title && repoLabel, pullRequest.branch_name]
                      .filter(Boolean)
                      .join(' · ')}
                  </Text>
                }
                actions={
                  <Fragment>
                    <OpenPullRequestButton url={link.url} />
                    <CopyPullRequestUrlButton url={link.url} />
                  </Fragment>
                }
              />
            );
          }

          const isOutOfCredits = isOutOfCreditsPRState(pullRequest);
          const prUrl =
            pullRequest.pr_creation_status === 'error' &&
            pullRequest.pr_url &&
            isValidUrl(pullRequest.pr_url)
              ? pullRequest.pr_url
              : undefined;
          return (
            <PullRequestRow
              key={pullRequest.repo_name}
              href={prUrl}
              title={(prUrl && pullRequest.title) || pullRequest.repo_name}
              details={
                !isOutOfCredits &&
                pullRequest.pr_creation_error && (
                  <Text size="sm" variant="danger" ellipsis>
                    {pullRequest.pr_creation_error}
                  </Text>
                )
              }
              actions={
                <Fragment>
                  {prUrl && (
                    <Fragment>
                      <OpenPullRequestButton url={prUrl} />
                      <CopyPullRequestUrlButton url={prUrl} />
                    </Fragment>
                  )}
                  <Button
                    size="xs"
                    variant="transparent"
                    icon={<IconRefresh size="xs" />}
                    aria-label={t('Retry PR in %s', pullRequest.repo_name)}
                    onClick={() => createPR(runId, pullRequest.repo_name)}
                    disabled={isOutOfCredits && outOfCreditsRetry.disabled}
                    tooltipProps={{
                      title: isOutOfCredits
                        ? (outOfCreditsRetry.tooltip ?? getStoppedPRMessage(pullRequest))
                        : pullRequest.pr_creation_error,
                    }}
                  >
                    {t('Retry')}
                  </Button>
                </Fragment>
              }
            />
          );
        })}
      </Stack>
      {outOfCreditsPullRequests.length > 0 && (
        <Text variant="muted">{getStoppedPRsMessage(outOfCreditsPullRequests)}</Text>
      )}
    </ArtifactCard>
  );
}

function PullRequestRow({
  title,
  details,
  actions,
  href,
}: {
  details: ReactNode;
  title: string;
  actions?: ReactNode;
  href?: string;
}) {
  const content = (
    <Stack gap="2xs" padding="sm md" flexGrow={1} minWidth="0">
      <Text bold ellipsis>
        {title}
      </Text>
      {details}
    </Stack>
  );

  return (
    <Flex align="center" gap="xs" borderColor="secondary" radius="md">
      {href ? <PullRequestLink href={href}>{content}</PullRequestLink> : content}
      {actions && (
        <Flex flexShrink={0} paddingRight="sm" marginLeft="auto">
          {actions}
        </Flex>
      )}
    </Flex>
  );
}

function OpenPullRequestButton({url}: {url: string}) {
  return (
    <LinkButton
      external
      href={url}
      size="xs"
      variant="transparent"
      icon={<IconOpen variant="muted" />}
      aria-label={t('Open PR')}
      tooltipProps={{title: t('Open PR')}}
    />
  );
}

function CopyPullRequestUrlButton({url}: {url: string}) {
  return (
    <CopyToClipboardButton
      size="xs"
      variant="transparent"
      text={url}
      aria-label={t('Copy PR URL')}
      tooltipProps={{title: t('Copy PR URL')}}
      successMessage={t('PR URL copied to clipboard.')}
    />
  );
}

const PullRequestLink = styled(ExternalLink)`
  flex: 1;
  min-width: 0;
  border-radius: inherit;
  color: ${p => p.theme.tokens.content.primary};

  &:hover,
  &:focus-visible {
    color: ${p => p.theme.tokens.content.primary};
    background: ${p => p.theme.tokens.background.secondary};
  }
`;
