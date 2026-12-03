import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';

import {AvatarList, type AvatarVariant} from '@sentry/scraps/avatar';
import {ROW_HEIGHT} from '@sentry/scraps/entityHeader/constants';
import {Flex} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';
import {tn} from '@sentry/scraps/translation';

import {Placeholder} from 'sentry/components/placeholder';
import type {AvatarUser} from 'sentry/types/user';
import {userDisplayName} from 'sentry/utils/formatters';

export interface EntityHeaderPeopleProps {
  /**
   * How these people relate to the entity, e.g. "Viewed by" or "Participants".
   * Required because a stack of faces says nothing on its own — it heads the
   * text a screen reader reads in place of the stack.
   */
  label: string;
  /**
   * The people themselves. Pass an empty array for "nobody yet" — the slot then
   * renders nothing.
   */
  users: AvatarUser[];
  /**
   * Text a screen reader hears after a person's name, e.g. "viewing now". This
   * is what gives `getUserVariant` meaning to anyone who can't see the fade.
   */
  getUserDescription?: (user: AvatarUser) => string | undefined;
  /**
   * Fades people who matter less right now, such as earlier viewers beside
   * the ones viewing now. Pair it with `getUserDescription`, so the
   * difference is read out rather than shown only.
   *
   * @default every person is 'default'
   */
  getUserVariant?: (user: AvatarUser) => AvatarVariant;
  /**
   * Independent of the header's `isLoading`: these usually load on their own
   * schedule, separate from the entity.
   */
  isLoading?: boolean;
  /**
   * How many avatars to draw before the rest collapse into an overflow chip.
   * Everyone is still named to a screen reader, whatever the limit.
   *
   * @default 5
   */
  maxVisibleAvatars?: number;
  /**
   * Replaces the default row (the person's name and email) under the label
   * header in each avatar's tooltip, so every tooltip still says what the
   * people are. The output goes inside `Tooltip.Grid`, so return
   * `Tooltip.Row` elements.
   */
  renderTooltip?: (user: AvatarUser) => React.ReactNode;
  /**
   * How many people there are in all, when `users` is only the first page.
   * The overflow chip counts the rest, and screen readers hear "and N others".
   *
   * @default users.length
   */
  total?: number;
}

export function EntityHeaderPeople({
  getUserDescription,
  getUserVariant,
  isLoading,
  label,
  maxVisibleAvatars = 5,
  renderTooltip,
  total,
  users,
}: EntityHeaderPeopleProps) {
  if (!isLoading && users.length === 0) {
    return null;
  }

  // AvatarList calls back with `Actor | AvatarUser`; look each one up again so
  // the callbacks receive the `AvatarUser` they were given.
  const usersById = new Map(users.map(user => [user.id, user]));

  // The stack is read as text, not as a group of images.
  //
  // An uploaded avatar reaches the accessibility tree as an `img` with the
  // person's name; a letter avatar reaches it as a `span` with a `title` and an
  // svg of initials, which is not a reliable name. Most people have no uploaded
  // avatar, so the stack announced as a run of single letters. The avatars are
  // not focusable either, so their tooltips were mouse-only and the overflow
  // chip was unreachable by anyone.
  //
  // Naming everyone here fixes all three at once, and does not depend on a
  // screen reader announcing a `group` role.
  const names = users.map(user => {
    const name = userDisplayName(user, false);
    const description = getUserDescription?.(user);
    return description ? `${name} (${description})` : name;
  });
  if (total !== undefined && total > users.length) {
    names.push(tn('and %s other', 'and %s others', total - users.length));
  }

  return (
    <Flex align="center" height={ROW_HEIGHT} flexShrink={0}>
      {isLoading ? (
        <Placeholder width="40px" height="24px" />
      ) : (
        <Fragment>
          <VisuallyHidden>{`${label}: ${names.join(', ')}`}</VisuallyHidden>
          {/*
            Decorative once the names are spoken above — otherwise a screen
            reader reads the list and then the initials behind it.
          */}
          <Flex aria-hidden>
            <AvatarList
              users={users}
              avatarSize={24}
              maxVisibleAvatars={maxVisibleAvatars}
              total={total}
              getAvatarVariant={
                getUserVariant
                  ? user => {
                      const avatarUser = usersById.get(user.id);
                      return avatarUser ? getUserVariant(avatarUser) : 'default';
                    }
                  : undefined
              }
              renderTooltip={user => {
                const avatarUser = usersById.get(user.id);
                return (
                  <Fragment>
                    <Tooltip.Header>{label}</Tooltip.Header>
                    <Tooltip.Grid>
                      {renderTooltip && avatarUser ? (
                        renderTooltip(avatarUser)
                      ) : (
                        <Tooltip.Row>{userDisplayName(user)}</Tooltip.Row>
                      )}
                    </Tooltip.Grid>
                  </Fragment>
                );
              }}
            />
          </Flex>
        </Fragment>
      )}
    </Flex>
  );
}
