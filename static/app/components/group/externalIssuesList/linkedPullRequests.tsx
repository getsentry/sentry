import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconBot} from '@sentry/icons/bot';
import {IconSeer} from '@sentry/icons/seer';
import {useQuery} from '@tanstack/react-query';

import {Avatar, UserAvatar} from '@sentry/scraps/avatar';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Placeholder} from 'sentry/components/placeholder';
import {RepoProviderIcon} from 'sentry/components/repositories/repoProviderIcon';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import {
  GroupActivityType,
  type Group,
  type GroupActivityPullRequestClosed,
  type GroupActivitySetByResolvedInPullRequest,
} from 'sentry/types/group';
import type {
  LinkedPullRequest,
  LinkedPullRequestsResponse,
  PullRequestAuthor,
  PullRequestAttribution,
  PullRequestAttributionAgent,
} from 'sentry/types/integrations';
import type {User} from 'sentry/types/user';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getAnalyticsDataForGroup} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  getPullRequestStatusLabel,
  PullRequestChecksBadge,
  PullRequestReviewBadge,
  PullRequestStatusBadge,
} from './pullRequestStatusBadge';

const PULL_REQUEST_ACTIVITY_TYPES = new Set([
  GroupActivityType.SET_RESOLVED_IN_PULL_REQUEST,
  GroupActivityType.PULL_REQUEST_CLOSED,
]);

const CODING_AGENT_NAMES: Record<PullRequestAttributionAgent, string> = {
  cursor: 'Cursor Cloud Agent',
  github_copilot: 'GitHub Copilot',
  claude_code: 'Claude Code',
  unknown: 'a coding agent',
};

export function getLinkedPullRequestActivityIds(group: Group) {
  return new Set(
    group.activity
      .filter(
        (
          activity
        ): activity is
          | GroupActivityPullRequestClosed
          | GroupActivitySetByResolvedInPullRequest =>
          PULL_REQUEST_ACTIVITY_TYPES.has(activity.type)
      )
      .map(activity => {
        return activity.data.pullRequest?.id;
      })
      .filter(id => id !== undefined)
  );
}

interface LinkedPullRequestsProps {
  group: Group;
  collapseBeforeLatestRegression?: boolean;
  showChecksAndReview?: boolean;
  showEmptyState?: boolean;
  variant?: 'compact' | 'default';
}

export function partitionLinkedPullRequests(
  pullRequests: LinkedPullRequest[],
  latestRegressionAt: string | null | undefined
) {
  const latestRegressionTimestamp = latestRegressionAt
    ? Date.parse(latestRegressionAt)
    : Number.NaN;

  if (Number.isNaN(latestRegressionTimestamp)) {
    return {currentPullRequests: pullRequests, historicalPullRequests: []};
  }

  const currentPullRequests: LinkedPullRequest[] = [];
  const historicalPullRequests: LinkedPullRequest[] = [];

  for (const pullRequest of pullRequests) {
    const dateLinkedTimestamp = Date.parse(pullRequest.dateLinked);
    const isTerminal = pullRequest.status === 'closed' || pullRequest.status === 'merged';
    if (
      isTerminal &&
      !Number.isNaN(dateLinkedTimestamp) &&
      dateLinkedTimestamp < latestRegressionTimestamp
    ) {
      historicalPullRequests.push(pullRequest);
    } else {
      currentPullRequests.push(pullRequest);
    }
  }

  return {currentPullRequests, historicalPullRequests};
}

function LinkedPullRequestRow({
  group,
  pullRequest,
  variant,
}: {
  group: Group;
  pullRequest: LinkedPullRequest;
  variant: 'compact' | 'default';
}) {
  const organization = useOrganization();
  const title = pullRequest.title ?? t('Pull request #%s', pullRequest.id);
  const statusLabel = getPullRequestStatusLabel(pullRequest.status);
  const pullRequestLabel = t('#%s', pullRequest.id);
  const author = getPullRequestAuthor(pullRequest);
  const githubAuthorLogin = getGithubPullRequestAuthorLogin(pullRequest);

  return (
    <Tooltip
      disabled={variant !== 'compact'}
      aria-label={t('Linked pull request')}
      title={
        <Text as="span" align="left" wordBreak="break-word">
          {title}
        </Text>
      }
      maxWidth={275}
      skipWrapper
    >
      <PullRequestRow
        aria-label={t(
          'Pull request #%s in %s, %s, %s',
          pullRequest.id,
          pullRequest.repository.name,
          statusLabel,
          title
        )}
        href={pullRequest.externalUrl}
        onClick={() =>
          trackAnalytics('issue_details.external_issue_pull_request_clicked', {
            organization,
            attribution_agent: pullRequest.attribution?.agent,
            attribution_type: pullRequest.attribution?.type,
            checks_status: pullRequest.checksStatus,
            review_status: pullRequest.reviewStatus,
            pull_request_id: pullRequest.id,
            pull_request_status: pullRequest.status,
            repository_id: pullRequest.repository.id,
            repository_provider: pullRequest.repository.provider.id,
            ...getAnalyticsDataForGroup(group),
          })
        }
      >
        <Grid
          columns="max-content minmax(0, 1fr)"
          gap="sm"
          padding={variant === 'compact' ? 'sm' : 'md'}
        >
          <Flex as="span" aria-hidden align="start">
            <RepoProviderIcon
              provider={pullRequest.repository.provider.id}
              size="sm"
              variant="muted"
            />
          </Flex>
          <Stack gap={variant === 'default' ? 'sm' : 'xs'} minWidth={0}>
            <Stack gap="xs">
              {variant === 'default' && (
                <Text as="span" bold ellipsis>
                  {title}
                </Text>
              )}
              <Flex
                as="span"
                align="center"
                gap="xs"
                width="100%"
                minWidth="0"
                overflow="hidden"
              >
                {variant === 'default' ? (
                  <Fragment>
                    <Text as="span" ellipsis variant="muted">
                      {pullRequest.repository.name}
                      {pullRequestLabel}
                    </Text>
                  </Fragment>
                ) : (
                  <Fragment>
                    <Text as="span" bold textWrap="nowrap">
                      {pullRequestLabel}
                    </Text>
                    <Text as="span" ellipsis>
                      {pullRequest.repository.name}
                    </Text>
                  </Fragment>
                )}
              </Flex>
            </Stack>
            <Flex align="center" gap="md" wrap="wrap">
              <PullRequestStatusBadge status={pullRequest.status} />
              <Flex align="center" gap="xs">
                {pullRequest.attribution ? (
                  <PullRequestAttributionAvatar
                    attribution={pullRequest.attribution}
                    githubAuthorLogin={githubAuthorLogin}
                  />
                ) : author ? (
                  <PullRequestAuthorAvatar author={author} />
                ) : null}
                <Text as="span" size="sm" variant="muted">
                  <TimeSince
                    date={pullRequest.dateLinked}
                    suffix={t('ago')}
                    tooltipPrefix={t('Linked')}
                    unitStyle="short"
                  />
                </Text>
              </Flex>
              {pullRequest.checksStatus && (
                <PullRequestChecksBadge status={pullRequest.checksStatus} />
              )}
              {pullRequest.reviewStatus && (
                <PullRequestReviewBadge status={pullRequest.reviewStatus} />
              )}
            </Flex>
          </Stack>
        </Grid>
      </PullRequestRow>
    </Tooltip>
  );
}

function PullRequestAttributionAvatar({
  attribution,
  githubAuthorLogin,
}: {
  attribution: PullRequestAttribution;
  githubAuthorLogin: string | null;
}) {
  switch (attribution.type) {
    case 'seer': {
      if (!attribution.agent) {
        return <SeerAttributionAvatar />;
      }

      const label = t(
        'Pull request created by %s via Seer',
        CODING_AGENT_NAMES[attribution.agent] ?? CODING_AGENT_NAMES.unknown
      );
      return (
        <Tooltip title={label} skipWrapper>
          {githubAuthorLogin ? (
            <Flex as="span" aria-label={label} role="img">
              <Avatar
                identifier={githubAuthorLogin}
                name={githubAuthorLogin}
                round
                size={18}
                type="upload"
                uploadUrl={`https://github.com/${githubAuthorLogin}.png`}
              />
            </Flex>
          ) : (
            <IconBot aria-label={label} size="xs" />
          )}
        </Tooltip>
      );
    }
  }
}

function getGithubPullRequestAuthorLogin(pullRequest: LinkedPullRequest): string | null {
  if (pullRequest.repository.provider.id !== 'integrations:github') {
    return null;
  }

  return pullRequest.author?.name?.replace(/\[bot\]$/, '') ?? null;
}

function getPullRequestAuthor(pullRequest: LinkedPullRequest): PullRequestAuthor | null {
  const {author} = pullRequest;
  if (!author || author.email?.endsWith('@localhost')) {
    return null;
  }

  return author;
}

function isSentryUserAuthor(author: PullRequestAuthor): author is User {
  return 'id' in author;
}

function PullRequestAuthorAvatar({author}: {author: PullRequestAuthor}) {
  const name = author.name || author.email;
  if (!name) {
    return null;
  }

  const label = t('Pull request author: %s', name);

  return (
    <Flex as="span" aria-label={label} display="inline-flex" role="img" title={label}>
      {isSentryUserAuthor(author) ? (
        <UserAvatar hasTooltip size={18} tooltip={label} user={author} />
      ) : (
        <Avatar
          hasTooltip
          identifier={author.email || author.name || name}
          name={name}
          round
          size={18}
          tooltip={label}
          type="letter_avatar"
        />
      )}
    </Flex>
  );
}

function SeerAttributionAvatar() {
  const label = t('Pull request created by Seer');

  return (
    <Tooltip title={label} skipWrapper>
      <Flex
        as="span"
        align="center"
        aria-label={label}
        borderColor="primary"
        display="inline-flex"
        height="18px"
        justify="center"
        radius="full"
        role="img"
        width="18px"
      >
        <IconSeer aria-hidden size="xs" />
      </Flex>
    </Tooltip>
  );
}

export function useLinkedPullRequests({
  group,
  includeChecksAndReview = true,
}: {
  group: Group;
  includeChecksAndReview?: boolean;
}) {
  const organization = useOrganization();

  return useQuery(
    linkedPullRequestsApiOptions({
      groupId: group.id,
      organizationSlug: organization.slug,
      includeChecksAndReview,
    })
  );
}

export function linkedPullRequestsApiOptions({
  groupId,
  organizationSlug,
  includeChecksAndReview = true,
}: {
  groupId: string;
  organizationSlug: string;
  includeChecksAndReview?: boolean;
}) {
  return apiOptions.as<LinkedPullRequestsResponse>()(
    '/organizations/$organizationIdOrSlug/issues/$issueId/pull-requests/',
    {
      path: {organizationIdOrSlug: organizationSlug, issueId: groupId},
      query: includeChecksAndReview ? {expand: 'checksAndReview'} : undefined,
      staleTime: 30_000,
    }
  );
}

export function LinkedPullRequests({
  collapseBeforeLatestRegression = false,
  group,
  showChecksAndReview = true,
  showEmptyState,
  variant = 'default',
}: LinkedPullRequestsProps) {
  const {data, isError, isPending} = useLinkedPullRequests({
    group,
    includeChecksAndReview: showChecksAndReview,
  });
  const activityPullRequestIds = getLinkedPullRequestActivityIds(group);

  if (isError) {
    return null;
  }

  if (isPending && activityPullRequestIds.size > 0) {
    return <Placeholder height={variant === 'compact' ? '52px' : '78px'} />;
  }

  if (data?.pullRequests.length === 0) {
    return showEmptyState ? (
      <EmptyLinksText variant="muted">
        {t('No linked issues or pull requests')}
      </EmptyLinksText>
    ) : null;
  }

  if (!data?.pullRequests.length) {
    return null;
  }

  const {currentPullRequests, historicalPullRequests} = collapseBeforeLatestRegression
    ? partitionLinkedPullRequests(data.pullRequests, data.latestRegressionAt)
    : {currentPullRequests: data.pullRequests, historicalPullRequests: []};
  const shouldCollapseHistoricalPullRequests = currentPullRequests.some(
    pullRequest => pullRequest.status === 'open' || pullRequest.status === 'draft'
  );
  const visiblePullRequests = shouldCollapseHistoricalPullRequests
    ? currentPullRequests
    : data.pullRequests;
  const collapsedPullRequests = shouldCollapseHistoricalPullRequests
    ? historicalPullRequests
    : [];

  return (
    <Stack gap="sm" width="100%">
      {visiblePullRequests.length > 0 && (
        <PullRequestList
          ariaLabel={t('Linked pull requests')}
          group={group}
          pullRequests={visiblePullRequests}
          variant={variant}
        />
      )}
      {collapsedPullRequests.length > 0 && (
        <HistoricalPullRequests
          key={group.id}
          group={group}
          pullRequests={collapsedPullRequests}
          variant={variant}
        />
      )}
    </Stack>
  );
}

export function PullRequestList({
  ariaLabel,
  group,
  pullRequests,
  variant,
}: {
  ariaLabel: string;
  group: Group;
  pullRequests: LinkedPullRequest[];
  variant: 'compact' | 'default';
}) {
  return (
    <Stack
      as="ul"
      aria-label={ariaLabel}
      background="primary"
      borderColor="primary"
      radius="md"
      overflow="hidden"
      margin="0"
      padding="0"
    >
      {pullRequests.map((pullRequest, index) => (
        <Container
          as="li"
          key={`${pullRequest.repository.id}:${pullRequest.id}`}
          borderTopColor={index === 0 ? undefined : 'primary'}
          style={{listStyle: 'none'}}
        >
          <LinkedPullRequestRow
            group={group}
            pullRequest={pullRequest}
            variant={variant}
          />
        </Container>
      ))}
    </Stack>
  );
}

function HistoricalPullRequests({
  group,
  pullRequests,
  variant,
}: {
  group: Group;
  pullRequests: LinkedPullRequest[];
  variant: 'compact' | 'default';
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <Disclosure size="sm" expanded={expanded} onExpandedChange={setExpanded}>
      <Disclosure.Title>{t('PRs before last regression')}</Disclosure.Title>
      <Disclosure.Content>
        <PullRequestList
          ariaLabel={t('Other linked pull requests')}
          group={group}
          pullRequests={pullRequests}
          variant={variant}
        />
      </Disclosure.Content>
    </Disclosure>
  );
}

const PullRequestRow = styled(ExternalLink)`
  display: block;
  color: ${p => p.theme.tokens.content.primary};

  &:hover {
    color: ${p => p.theme.tokens.content.primary};
    background: ${p => p.theme.tokens.background.secondary};
  }
`;

const EmptyLinksText = styled(Text)`
  margin: 0;
`;
