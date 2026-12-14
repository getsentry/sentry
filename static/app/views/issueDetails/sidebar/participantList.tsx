import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {AvatarList, TeamAvatar, UserAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {Container, Flex} from '@sentry/scraps/layout';
import {Overlay, PositionWrapper} from '@sentry/scraps/overlay';
import {Text} from '@sentry/scraps/text';
import {useOverlay} from '@sentry/scraps/useOverlay';

import {t, tn} from 'sentry/locale';
import type {Actor} from 'sentry/types/core';
import type {Team} from 'sentry/types/organization';
import type {AvatarUser} from 'sentry/types/user';
import {userDisplayName} from 'sentry/utils/formatters';

interface DropdownListProps {
  users: Array<AvatarUser | Actor>;
  hideTimestamp?: boolean;
  label?: string;
  teams?: Team[];
  totalUsers?: number;
}

export function ParticipantList({
  users,
  teams,
  hideTimestamp,
  label,
  totalUsers,
}: DropdownListProps) {
  const {overlayProps, isOpen, triggerProps} = useOverlay({
    position: 'bottom-start',
    shouldCloseOnBlur: true,
    isKeyboardDismissDisabled: false,
  });

  const theme = useTheme();
  const showHeaders = users.length > 0 && teams && teams.length > 0;

  return (
    <Flex align="center" gap="xs">
      <Button aria-label={label} variant="transparent" size="zero" {...triggerProps}>
        <StyledAvatarList
          teams={teams}
          users={users}
          totalUsers={totalUsers}
          avatarSize={24}
          maxVisibleAvatars={3}
          renderTooltip={user => {
            const lastSeen = 'lastSeen' in user ? user.lastSeen : undefined;
            return (
              <Fragment>
                {userDisplayName(user)}
                {!hideTimestamp && lastSeen && (
                  <Fragment>
                    <br />
                    <LastSeen date={lastSeen} />
                  </Fragment>
                )}
              </Fragment>
            );
          }}
        />
      </Button>
      {label}
      {isOpen && (
        <PositionWrapper zIndex={theme.zIndex.dropdown} {...overlayProps}>
          <StyledOverlay>
            <ParticipantListWrapper>
              {showHeaders && teams && teams.length > 0 && (
                <ListTitle>{t('Teams (%s)', teams.length)}</ListTitle>
              )}
              {teams?.map(team => (
                <UserRow key={team.id}>
                  <TeamAvatar team={team} size={20} />
                  <div>
                    {`#${team.slug}`}
                    <SmallText>
                      {tn('%s member', '%s members', team.memberCount)}
                    </SmallText>
                  </div>
                </UserRow>
              ))}
              {showHeaders && (
                <ListTitle>{t('Individuals (%s)', users.length)}</ListTitle>
              )}
              {users.map(user => {
                const lastSeen = 'lastSeen' in user ? user.lastSeen : undefined;
                return (
                  <UserRow key={user.id}>
                    <UserAvatar user={user} size={20} />
                    <NameWrapper>
                      <div>{user.name}</div>
                      {user.email && user.email !== user.name && (
                        <SmallText>{user.email}</SmallText>
                      )}
                      {!hideTimestamp && lastSeen && <LastSeen date={lastSeen} />}
                    </NameWrapper>
                  </UserRow>
                );
              })}
              {totalUsers !== undefined && totalUsers > users.length && (
                <Container padding="md lg">
                  <Text size="sm" variant="muted">
                    {t('Showing %s of %s', users.length, totalUsers)}
                  </Text>
                </Container>
              )}
            </ParticipantListWrapper>
          </StyledOverlay>
        </PositionWrapper>
      )}
    </Flex>
  );
}

const StyledOverlay = styled(Overlay)`
  display: flex;
  flex-direction: column;
`;

const ParticipantListWrapper = styled('div')`
  max-height: 325px;
  overflow-y: auto;
  border-radius: ${p => p.theme.radius.md};
  color: ${p => p.theme.tokens.content.primary};

  & > div:not(:last-child) {
    border-bottom: 1px solid ${p => p.theme.tokens.border.primary};
  }
`;

const ListTitle = styled('div')`
  display: flex;
  align-items: center;
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
  background-color: ${p => p.theme.tokens.background.secondary};
  color: ${p => p.theme.tokens.content.secondary};
  text-transform: uppercase;
  font-weight: ${p => p.theme.font.weight.sans.medium};
  font-size: ${p => p.theme.font.size.sm};
`;

const UserRow = styled('div')`
  display: flex;
  align-items: center;
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
  gap: ${p => p.theme.space.md};
  line-height: ${p => p.theme.font.lineHeight.default};
  font-size: ${p => p.theme.font.size.sm};
  min-height: 45px;
`;

const NameWrapper = styled('div')`
  & > div:only-child {
    margin-top: ${p => p.theme.space['2xs']};
  }
`;

const SmallText = styled('div')`
  font-size: ${p => p.theme.font.size.xs};
`;

const StyledAvatarList = styled(AvatarList)`
  justify-content: flex-end;
  padding-left: ${p => p.theme.space.sm};
`;

const LastSeen = styled(DateTime)`
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.xs};
`;
