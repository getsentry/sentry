import {css} from '@emotion/react';

import {AvatarList} from '@sentry/scraps/avatar';
import {Container, Flex} from '@sentry/scraps/layout';

import {Hovercard} from 'sentry/components/hovercard';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {User} from 'sentry/types/user';
import {useUser} from 'sentry/utils/useUser';

import {PeopleList, type PeopleListProps} from './peopleList';

export function useIssuePeople({
  participants,
  seenBy,
}: Pick<Group, 'participants' | 'seenBy'>): PeopleListProps | null {
  const currentUser = useUser();
  const unseenParticipants = new Map(participants.map(user => [user.id, user]));
  const seenParticipants: User[] = [];
  const viewers: User[] = [];
  // seenBy is ordered most recent first.
  for (const user of seenBy) {
    if (unseenParticipants.delete(user.id)) {
      seenParticipants.push(user);
    } else if (user.id !== currentUser.id) {
      viewers.push(user);
    }
  }

  if (!participants.length && !viewers.length) {
    return null;
  }

  return {participating: [...seenParticipants, ...unseenParticipants.values()], viewers};
}

export function IssuePeopleHovercard({
  participating,
  viewers,
  align = 'end',
}: PeopleListProps & {align?: 'start' | 'end'}) {
  return (
    <Flex justify={align}>
      <Hovercard
        skipWrapper
        delay={0}
        position={`bottom-${align}`}
        css={css`
          width: min(280px, calc(100vw - 32px));
        `}
        body={<PeopleList participating={participating} viewers={viewers} />}
      >
        <Container
          role="group"
          aria-label={t('Participants and viewers')}
          tabIndex={0}
          cursor="default"
        >
          <Container pointerEvents="none" aria-hidden>
            <AvatarList
              users={[...participating, ...viewers]}
              avatarSize={24}
              maxVisibleAvatars={3}
            />
          </Container>
        </Container>
      </Hovercard>
    </Flex>
  );
}
