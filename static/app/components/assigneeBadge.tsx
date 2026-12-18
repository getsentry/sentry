import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';

import {ActorAvatar, UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {Container} from '@sentry/scraps/layout';
import {Spinner as LoadingIndicator} from '@sentry/scraps/spinner';
import {Text} from '@sentry/scraps/text';

import type {Actor} from 'sentry/types/core';
import type {User} from 'sentry/types/user';

import {getActorLabel} from './assigneeTooltip';

type AssigneeBadgeProps = {
  assignedTo?: Actor | undefined;
  assignedUser?: User | undefined;
  chevronDirection?: 'up' | 'down';
  loading?: boolean;
  showLabel?: boolean;
};

const AVATAR_SIZE = 16;

export function AssigneeBadge({
  assignedTo,
  assignedUser,
  showLabel = false,
  chevronDirection = 'down',
  loading = false,
}: AssigneeBadgeProps) {
  if (loading) {
    return (
      <StyledTag
        icon={<LoadingIcon showLabel={showLabel} chevronDirection={chevronDirection} />}
        variant="muted"
      />
    );
  }

  if (assignedTo) {
    return (
      <StyledTag
        icon={
          <AssignedIcon
            assignedTo={assignedTo}
            assignedUser={assignedUser}
            chevronDirection={chevronDirection}
            showLabel={showLabel}
          />
        }
        variant="muted"
      />
    );
  }

  return (
    <UnassignedTag
      icon={<UnassignedIcon showLabel={showLabel} chevronDirection={chevronDirection} />}
      variant="muted"
    />
  );
}

function LoadingIcon({
  showLabel,
  chevronDirection,
}: {
  chevronDirection: NonNullable<AssigneeBadgeProps['chevronDirection']>;
  showLabel: boolean;
}) {
  return (
    <Fragment>
      <StyledLoadingIndicator mini relative size={AVATAR_SIZE} />
      {showLabel && 'Loading...'}
      <IconChevron variant="muted" direction={chevronDirection} size="xs" />
    </Fragment>
  );
}

function AssignedIcon({
  assignedTo,
  assignedUser,
  chevronDirection,
  showLabel,
}: {
  assignedTo: Actor;
  chevronDirection: NonNullable<AssigneeBadgeProps['chevronDirection']>;
  showLabel: boolean;
  assignedUser?: User;
}) {
  const theme = useTheme();

  const avatar =
    assignedTo.type === 'user' ? (
      <UserAvatar
        user={assignedUser ?? assignedTo}
        className="avatar"
        size={AVATAR_SIZE}
        hasTooltip={false}
        data-test-id="assigned-avatar"
      />
    ) : (
      <ActorAvatar
        actor={assignedTo}
        className="avatar"
        size={AVATAR_SIZE}
        hasTooltip={false}
        data-test-id="assigned-avatar"
        style={{marginLeft: theme.space.xs}}
      />
    );

  return (
    <Fragment>
      {avatar}
      {showLabel && <AssigneeLabel ellipsis>{getActorLabel(assignedTo)}</AssigneeLabel>}
      <IconChevron variant="muted" direction={chevronDirection} size="xs" />
    </Fragment>
  );
}

function UnassignedIcon({
  showLabel,
  chevronDirection,
}: {
  chevronDirection: NonNullable<AssigneeBadgeProps['chevronDirection']>;
  showLabel: boolean;
}) {
  return (
    <Fragment>
      <Container
        background="tertiary"
        radius="full"
        flexShrink={0}
        width={`${AVATAR_SIZE}px`}
        height={`${AVATAR_SIZE}px`}
      />
      {showLabel && <Fragment>Unassigned</Fragment>}
      <IconChevron variant="muted" direction={chevronDirection} size="xs" />
    </Fragment>
  );
}

const StyledLoadingIndicator = styled(LoadingIndicator)`
  display: inline-flex;
  align-items: center;
`;

const AssigneeLabel = styled(Text)`
  max-width: 114px;
`;

const StyledTag = styled(Tag)`
  gap: ${p => p.theme.space.xs};
  height: 24px;
  padding: ${p => p.theme.space.xs};
  padding-right: ${p => p.theme.space['2xs']};
  color: ${p => p.theme.tokens.content.secondary};
`;

const UnassignedTag = styled(StyledTag)`
  border: 1px dashed ${p => p.theme.tokens.border.primary};
  background-color: transparent;
`;
