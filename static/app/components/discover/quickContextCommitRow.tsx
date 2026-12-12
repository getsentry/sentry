import styled from '@emotion/styled';

import {UserAvatar} from '@sentry/scraps/avatar';
import {ExternalLink} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';

import {CommitLink} from 'sentry/components/commitLink';
import type {CommitRowProps} from 'sentry/components/commitRow';
import {formatCommitMessage} from 'sentry/components/commitRow';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {TextOverflow} from 'sentry/components/textOverflow';
import {t, tct} from 'sentry/locale';
import {useUser} from 'sentry/utils/useUser';

function QuickContextCommitRow({commit}: CommitRowProps) {
  const user = useUser();
  const isUser = user?.id === commit.author?.id;
  const hasPullRequestURL = commit.pullRequest?.externalUrl;
  const commitMessage = formatCommitMessage(commit.message);

  return (
    <StyledPanelItem key={commit.id} data-test-id="quick-context-commit-row">
      {commit.author ? <UserAvatar size={24} user={commit.author} /> : null}
      <CommitLinks>
        {hasPullRequestURL && commit.message && (
          <Tooltip containerDisplayMode="inline" showOnlyOnOverflow title={commitMessage}>
            <LinkToPullRequest data-test-id="quick-context-commit-row-pr-link">
              <ExternalLink href={commit.pullRequest?.externalUrl}>
                {commitMessage}
              </ExternalLink>
            </LinkToPullRequest>
          </Tooltip>
        )}
        <LinkToCommit
          hasPrTitle={hasPullRequestURL && commit.message}
          data-test-id="quick-context-commit-row-commit-link"
        >
          {tct('View commit [commitLink] by [author]', {
            author: isUser ? t('You') : (commit.author?.name ?? t('Unknown author')),
            commitLink: (
              <CommitLink
                inline
                showIcon={false}
                commitId={commit.id}
                repository={commit.repository}
              />
            ),
          })}
        </LinkToCommit>
      </CommitLinks>
    </StyledPanelItem>
  );
}

const StyledPanelItem = styled(PanelItem)`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
  padding: 0;
  border: none;

  & + & {
    margin-top: ${p => p.theme.space.md};
  }
`;

const CommitLinks = styled('div')`
  flex: 1;
  flex-direction: column;
  min-width: 0;
`;

const LinkToPullRequest = styled(TextOverflow)`
  font-size: ${p => p.theme.font.size.lg};
  line-height: ${p => p.theme.font.lineHeight.default};
`;

const LinkToCommit = styled(TextOverflow)<{hasPrTitle: string | null | undefined}>`
  font-size: ${p => (p.hasPrTitle ? p.theme.font.size.sm : p.theme.font.size.lg)};
  color: ${p =>
    p.hasPrTitle ? p.theme.tokens.content.secondary : p.theme.tokens.content.primary};
  line-height: 1.5;
  margin: 0;
`;

export {QuickContextCommitRow};
