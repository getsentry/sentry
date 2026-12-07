import {useState} from 'react';
import {createPortal} from 'react-dom';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {FocusScope} from '@react-aria/focus';

import {AvatarList} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {Container, Flex} from '@sentry/scraps/layout';
import {Overlay, PositionWrapper} from '@sentry/scraps/overlay';
import {useOverlay} from '@sentry/scraps/useOverlay';

import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {useTimeout} from 'sentry/utils/useTimeout';
import {useUser} from 'sentry/utils/useUser';

import {PeopleList, type PeopleListProps} from './peopleList';

export function useIssuePeople({
  participants,
  seenBy,
}: Pick<Group, 'participants' | 'seenBy'>): PeopleListProps | null {
  const currentUser = useUser();
  const teams = participants.filter(p => p.type === 'team');
  const users = participants.filter(p => p.type === 'user');
  const participantIds = new Set(users.map(user => user.id));
  const seenIds = new Set(seenBy.map(user => user.id));
  // seenBy is ordered most recent first and carries the issue-specific timestamp.
  const participating = [
    ...seenBy.filter(user => participantIds.has(user.id)),
    ...users.filter(user => !seenIds.has(user.id)),
  ];
  const viewers = seenBy.filter(
    user => !participantIds.has(user.id) && user.id !== currentUser.id
  );

  if (!participants.length && !viewers.length) {
    return null;
  }

  return {participating, teams, viewers};
}

export function ParticipantList({
  participating,
  teams,
  viewers,
  align = 'end',
}: PeopleListProps & {align?: 'start' | 'end'}) {
  const theme = useTheme();
  const [openedBy, setOpenedBy] = useState<'hover' | 'press' | null>(null);
  const {start: scheduleClose, cancel: cancelClose} = useTimeout({
    timeMs: 200,
    onTimeout: () => setOpenedBy(mode => (mode === 'hover' ? null : mode)),
  });
  const {isOpen, overlayProps, triggerProps} = useOverlay({
    isOpen: openedBy !== null,
    onClose: () => setOpenedBy(null),
    position: `bottom-${align}`,
    shouldCloseOnBlur: true,
  });
  useHotkeys([{hotkey: 'Escape', callback: () => setOpenedBy(null)}], {
    enabled: openedBy === 'hover',
    ignoreInputs: false,
  });

  return (
    <Flex justify={align}>
      <AvatarButton
        ref={triggerProps.ref}
        aria-expanded={isOpen}
        aria-controls={triggerProps['aria-controls']}
        aria-haspopup="dialog"
        aria-label={t('Participants and viewers')}
        onClick={() => setOpenedBy(mode => (mode === 'press' ? null : 'press'))}
        onPointerEnter={event => {
          if (event.pointerType !== 'touch') {
            cancelClose();
            setOpenedBy(mode => mode ?? 'hover');
          }
        }}
        onPointerLeave={() => scheduleClose()}
        variant="transparent"
        size="zero"
      >
        <Container as="span" pointerEvents="none" aria-hidden>
          <AvatarList
            teams={teams}
            users={[...participating, ...viewers]}
            avatarSize={24}
            maxVisibleAvatars={3}
          />
        </Container>
      </AvatarButton>
      {isOpen &&
        createPortal(
          <FocusScope
            key={openedBy}
            restoreFocus={openedBy === 'press'}
            autoFocus={openedBy === 'press'}
          >
            <PositionWrapper
              {...overlayProps}
              zIndex={theme.zIndex.dropdown}
              onPointerEnter={cancelClose}
              onPointerLeave={() => scheduleClose()}
            >
              <Overlay
                tabIndex={0}
                role="dialog"
                aria-label={t('Participants and viewers')}
              >
                <PeopleList
                  participating={participating}
                  teams={teams}
                  viewers={viewers}
                />
              </Overlay>
            </PositionWrapper>
          </FocusScope>,
          document.body
        )}
    </Flex>
  );
}

const AvatarButton = styled(Button)`
  @media (pointer: coarse) {
    min-height: 44px;
    min-width: 44px;
  }
`;
