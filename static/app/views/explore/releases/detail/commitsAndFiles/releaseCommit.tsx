import {Fragment, useCallback} from 'react';
import styled from '@emotion/styled';
import {IconInfo} from '@sentry/icons/info';
import * as Sentry from '@sentry/react';

import {UserAvatar} from '@sentry/scraps/avatar';
import {LinkButton} from '@sentry/scraps/button';
import {Link} from '@sentry/scraps/link';
import {Tooltip} from '@sentry/scraps/tooltip';

import {openInviteMembersModal} from 'sentry/actionCreators/modal';
import {CommitLink} from 'sentry/components/commitLink';
import {InviteCtaViewTracker} from 'sentry/components/modals/inviteMembersModal/inviteCtaViewTracker';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {TextOverflow} from 'sentry/components/textOverflow';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {Commit} from 'sentry/types/integrations';
import {useUser} from 'sentry/utils/useUser';

function formatCommitMessage(message: string | null) {
  if (!message) {
    return t('No message provided');
  }

  return message.split(/\n/)[0];
}

interface ReleaseCommitProps {
  commit: Commit;
}

export function ReleaseCommit({commit}: ReleaseCommitProps) {
  const user = useUser();

  const handleInviteClick = useCallback(
    (event: React.MouseEvent<HTMLAnchorElement>) => {
      // Prevent link behavior
      event?.preventDefault();

      if (!commit.author?.email) {
        Sentry.captureException(
          new Error('Commit author has no email or id, invite flow is broken.')
        );
        return;
      }

      openInviteMembersModal({
        initialData: [{emails: new Set([commit.author.email])}],
        source: 'suspect_commit',
      });
    },
    [commit.author]
  );

  const isUser = user?.id === commit.author?.id;

  return (
    <StyledPanelItem key={commit.id} data-test-id="commit-row">
      <CommitContent>
        <Message>{formatCommitMessage(commit.message)}</Message>
        <MetaWrapper>
          {commit.author ? <UserAvatar size={16} user={commit.author} /> : null}
          <Meta>
            <Tooltip
              aria-label={t('Commit author')}
              title={
                <Fragment>
                  {tct(
                    'The email [actorEmail] is not a member of your organization. [inviteUser:Invite] them or link additional emails in [accountSettings:account settings].',
                    {
                      actorEmail: <BoldEmail>{commit.author?.email}</BoldEmail>,
                      accountSettings: <StyledLink to="/settings/account/emails/" />,
                      inviteUser: (
                        <StyledLink
                          to=""
                          onClick={handleInviteClick}
                          aria-label={t('Invite user')}
                        />
                      ),
                    }
                  )}
                  <InviteCtaViewTracker source="suspect_commit" />
                </Fragment>
              }
              disabled={!commit.author || commit.author.id !== undefined}
              maxWidth={350}
              skipWrapper
            >
              <AuthorWrapper>
                {isUser ? t('You') : (commit.author?.name ?? t('Unknown author'))}
                {commit.author && commit.author.id === undefined && (
                  <IconInfo size="xs" />
                )}
              </AuthorWrapper>
            </Tooltip>
            {tct(' committed [commitLink] ', {
              commitLink: (
                <CommitLink
                  inline
                  showIcon={false}
                  commitId={commit.id}
                  repository={commit.repository}
                />
              ),
            })}
            <TimeSince date={commit.dateCreated} variant="muted" />
          </Meta>
        </MetaWrapper>
      </CommitContent>

      {commit.pullRequest?.externalUrl && (
        <LinkButton external href={commit.pullRequest.externalUrl}>
          {t('View Pull Request')}
        </LinkButton>
      )}
    </StyledPanelItem>
  );
}

const StyledPanelItem = styled(PanelItem)`
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: ${p => p.theme.space.xl};
`;

const BoldEmail = styled('strong')`
  font-weight: bold;
  word-break: break-all;
`;

const StyledLink = styled(Link)`
  color: ${p => p.theme.tokens.content.primary};
  border-bottom: 1px dotted currentColor;

  &:hover {
    color: ${p => p.theme.tokens.content.primary};
  }
`;

const Message = styled(TextOverflow)`
  font-size: ${p => p.theme.font.size.lg};
  line-height: ${p => p.theme.font.lineHeight.default};
`;

const Meta = styled(TextOverflow)`
  line-height: 1.5;
  margin: 0;
  color: ${p => p.theme.tokens.content.secondary};

  a {
    color: ${p => p.theme.tokens.content.secondary};
    text-decoration: underline;
    text-decoration-style: dotted;
  }

  a:hover {
    color: ${p => p.theme.tokens.content.primary};
  }
`;

const CommitContent = styled('div')`
  flex-direction: column;
  gap: ${p => p.theme.space['2xs']};
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const MetaWrapper = styled('div')`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.xs};
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.md};
  line-height: ${p => p.theme.font.lineHeight.default};
`;

const AuthorWrapper = styled('span')`
  display: inline-flex;
  align-items: center;
  gap: ${p => p.theme.space['2xs']};
  color: ${p => p.theme.tokens.content.secondary};

  & svg {
    transition: 120ms opacity;
    opacity: 0.6;
  }

  &:has(svg):hover {
    color: ${p => p.theme.tokens.content.primary};
    & svg {
      opacity: 1;
    }
  }
`;
