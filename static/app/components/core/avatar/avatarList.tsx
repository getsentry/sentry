import {css, type Theme} from '@emotion/react';
import styled from '@emotion/styled';

import {Tag} from '@sentry/scraps/badge';
import {Tooltip} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation';

import type {Actor} from 'sentry/types/core';
import type {Team} from 'sentry/types/organization';
import type {AvatarUser} from 'sentry/types/user';

import {TeamAvatar} from './teamAvatar';
import {UserAvatar, type UserAvatarProps} from './userAvatar';

export type AvatarVariant = 'default' | 'muted';

type Props<U extends Actor | AvatarUser> = {
  avatarSize?: number;
  className?: string;
  /**
   * Fades users who matter less right now, such as earlier viewers beside the
   * ones viewing now. Muted avatars return to full opacity on hover. Teams
   * always use the default look.
   *
   * @default every user is 'default'
   */
  getAvatarVariant?: (user: U) => AvatarVariant;
  maxVisibleAvatars?: number;
  renderTooltip?: (user: U) => React.ReactNode;
  teams?: Team[];
  tooltipOptions?: UserAvatarProps['tooltipOptions'];
  /**
   * How many users there are in all, when `users` is only the first page.
   * Teams are counted on top, one avatar each. The overflow chip counts
   * everyone who isn't shown. A value below `users.length` is ignored.
   */
  totalUsers?: number;
  typeAvatars?: string;
  users?: U[];
};

export function CollapsedAvatars({
  ref,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement> & {
  children: React.ReactNode;
  ref?: React.Ref<HTMLDivElement>;
}) {
  return (
    <Tag {...props} ref={ref} data-test-id="avatarList-collapsedavatars" variant="muted">
      {children}
    </Tag>
  );
}

export function AvatarList<U extends Actor | AvatarUser = Actor | AvatarUser>({
  avatarSize = 28,
  maxVisibleAvatars = 5,
  typeAvatars = 'users',
  tooltipOptions = {},
  className,
  users = [],
  teams = [],
  totalUsers,
  renderTooltip,
  getAvatarVariant,
}: Props<U>) {
  const {t} = useTranslation();
  const numTeams = teams.length;
  const numVisibleTeams = maxVisibleAvatars - numTeams > 0 ? numTeams : maxVisibleAvatars;
  const maxVisibleUsers =
    maxVisibleAvatars - numVisibleTeams > 0 ? maxVisibleAvatars - numVisibleTeams : 0;

  // Reverse the order since css flex-reverse is used to display the avatars
  const visibleTeamAvatars = teams.slice(0, numVisibleTeams).reverse();
  const visibleUserAvatars = users.slice(0, maxVisibleUsers).reverse();
  const numVisible = visibleUserAvatars.length + visibleTeamAvatars.length;
  const numKnown = users.length + teams.length;
  let numCollapsedAvatars =
    Math.max(totalUsers ?? users.length, users.length) + teams.length - numVisible;

  // Only fold the last hidden person into the list when they're loaded
  if (numCollapsedAvatars === 1 && numKnown - numVisible === 1) {
    if (visibleTeamAvatars.length < teams.length) {
      // eslint-disable-next-line @typescript-eslint/no-non-null-assertion
      visibleTeamAvatars.unshift(teams[teams.length - 1]!);
    } else if (visibleUserAvatars.length < users.length) {
      // eslint-disable-next-line @typescript-eslint/no-non-null-assertion
      visibleUserAvatars.unshift(users[users.length - 1]!);
    }
    numCollapsedAvatars = 0;
  }

  const resolvedTooltipOptions = {position: 'top' as const, ...tooltipOptions};

  return (
    <AvatarListWrapper className={className}>
      {!!numCollapsedAvatars && (
        <Tooltip title={t('%s other %s', numCollapsedAvatars, typeAvatars)} skipWrapper>
          <CollapsedAvatars data-test-id="avatarList-collapsedavatars">
            {numCollapsedAvatars < 99 && '+'}
            {numCollapsedAvatars}
          </CollapsedAvatars>
        </Tooltip>
      )}

      {visibleUserAvatars.map(user => (
        <StyledUserAvatar
          key={user.id}
          user={user}
          size={avatarSize}
          tooltipOptions={resolvedTooltipOptions}
          renderTooltip={renderTooltip ? () => renderTooltip(user) : undefined}
          variant={getAvatarVariant?.(user) ?? 'default'}
          hasTooltip
        />
      ))}

      {visibleTeamAvatars.map(team => (
        <StyledTeamAvatar
          key={`${team.id}-${team.name}`}
          team={team}
          size={avatarSize}
          tooltipOptions={resolvedTooltipOptions}
          hasTooltip
        />
      ))}
    </AvatarListWrapper>
  );
}

// used in releases list page to do some alignment
const AvatarListWrapper = styled('div')`
  display: flex;
  align-items: center;
  flex-direction: row-reverse;
`;

const AvatarStyle = (p: {theme: Theme}) => css`
  border: 2px solid ${p.theme.tokens.border.primary};
  margin-left: -8px;
  cursor: default;

  &:last-child {
    margin-left: 0;
  }

  &:hover {
    z-index: 1;
  }

  ${AvatarListWrapper}:hover & {
    border-color: ${p.theme.tokens.border.transparent.neutral.muted};
    cursor: pointer;
  }
`;

const StyledUserAvatar = styled(UserAvatar, {
  shouldForwardProp: prop => prop !== 'variant',
})<{variant: AvatarVariant}>`
  overflow: hidden;
  border-radius: 50%;
  ${AvatarStyle};

  ${p =>
    p.variant === 'muted' &&
    css`
      /* Fade only the contents on a solid backing, so overlapping avatars never show through */
      background: ${p.theme.tokens.background.primary};

      > * {
        opacity: 0.5;
        transition: opacity 0.3s;
      }

      &:hover > * {
        opacity: 1;
      }
    `}
`;

const StyledTeamAvatar = styled(TeamAvatar)`
  overflow: hidden;
  ${AvatarStyle}
`;
