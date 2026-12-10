import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';

import {AvatarList, type AvatarVariant} from '@sentry/scraps/avatar';
import {ROW_HEIGHT} from '@sentry/scraps/entityHeader/constants';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';
import {tn} from '@sentry/scraps/translation';

import {Placeholder} from 'sentry/components/placeholder';
import type {AvatarUser} from 'sentry/types/user';
import {userDisplayName} from 'sentry/utils/formatters';

type UserStatus =
  | {description?: string; variant?: 'default'}
  | {description: string; variant: 'muted'};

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
   * How each person stands right now, such as viewing now or viewed earlier.
   * A screen reader hears `description` after their name: "Alice Chen
   * (viewing now)", and the default tooltip shows it under their name.
   * `variant: 'muted'` fades their avatar, and needs a description, so the
   * difference is never shown only as a fade.
   *
   * @default every person is 'default', with no description
   */
  getUserStatus?: (user: AvatarUser) => UserStatus | undefined;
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
   * Composes each avatar's whole tooltip, replacing the default: the `label`
   * header, then the person's name and their `getUserStatus` description.
   * Return any tooltip content, such as a `Tooltip.Header` with trailing
   * items and a `Tooltip.Grid`, the same as `AvatarList`'s `renderTooltip`.
   * Wrap each row's content in an element such as `<Text size="sm">`: a row
   * is `display: contents`, so bare text in two rows merges into one cell.
   *
   * The avatars can't be focused, so a tooltip is a visual extra. Anything a
   * user needs belongs in `getUserStatus`'s description, which screen readers
   * hear; the tooltip should echo it, not replace it.
   */
  renderTooltip?: (user: AvatarUser) => React.ReactNode;
  /**
   * Passed straight through to each avatar's tooltip: its position, delay,
   * `maxWidth` and so on. A richer `renderTooltip` may need a wider
   * `maxWidth`, for example.
   *
   * @default {position: 'top'}
   */
  tooltipOptions?: React.ComponentProps<typeof AvatarList>['tooltipOptions'];
  /**
   * How many people there are in all, when `users` is only the first page.
   * The overflow chip counts the rest, and screen readers hear "and N others".
   *
   * @default users.length
   */
  total?: number;
}

export function EntityHeaderPeople({
  getUserStatus,
  isLoading,
  label,
  maxVisibleAvatars = 5,
  renderTooltip,
  tooltipOptions,
  total,
  users,
}: EntityHeaderPeopleProps) {
  if (!isLoading && users.length === 0) {
    return null;
  }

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
    const description = getUserStatus?.(user)?.description;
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
              totalUsers={total}
              tooltipOptions={tooltipOptions}
              getAvatarVariant={
                getUserStatus
                  ? (user): AvatarVariant => getUserStatus(user)?.variant ?? 'default'
                  : undefined
              }
              renderTooltip={
                renderTooltip ??
                (user => {
                  const description = getUserStatus?.(user)?.description;
                  return (
                    <Fragment>
                      <Tooltip.Header>{label}</Tooltip.Header>
                      <Tooltip.Grid>
                        <Tooltip.Row>
                          <Text size="sm">{userDisplayName(user)}</Text>
                        </Tooltip.Row>
                        {description && (
                          <Tooltip.Row>
                            <Text size="sm">{description}</Text>
                          </Tooltip.Row>
                        )}
                      </Tooltip.Grid>
                    </Fragment>
                  );
                })
              }
            />
          </Flex>
        </Fragment>
      )}
    </Flex>
  );
}
