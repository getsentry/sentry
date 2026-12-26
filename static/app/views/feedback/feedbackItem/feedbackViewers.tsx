import {Fragment} from 'react';
import styled from '@emotion/styled';

import {AvatarList} from '@sentry/scraps/avatar';
import {DateTime} from '@sentry/scraps/dateTime';

import type {AvatarUser} from 'sentry/types/user';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {userDisplayName} from 'sentry/utils/formatters';

interface Props {
  feedbackItem: FeedbackIssue;
}
export function FeedbackViewers({feedbackItem}: Props) {
  const displayUsers = feedbackItem.seenBy;

  return (
    <StyledAvatarList
      users={displayUsers}
      avatarSize={28}
      maxVisibleAvatars={5}
      tooltipOptions={{position: 'top'}}
      renderTooltip={user => {
        const lastSeen = (user as AvatarUser).lastSeen;
        return (
          <Fragment>
            {userDisplayName(user)}
            <br />
            {lastSeen && <DateTime date={lastSeen} />}
          </Fragment>
        );
      }}
    />
  );
}

const StyledAvatarList = styled(AvatarList)`
  justify-content: flex-end;
  margin-inline-start: ${p => p.theme.space.sm};
`;
