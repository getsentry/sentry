import {ActorAvatar} from '@sentry/scraps/avatar';
import {Container} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {
  ASSIGNEE_TOOLTIP_MAX_WIDTH,
  AssigneeTooltip,
} from 'sentry/components/assigneeTooltip';
import {t} from 'sentry/locale';
import type {Actor} from 'sentry/types/core';

const AVATAR_SIZE = 24;

/**
 * Read-only counterpart to `<AssigneeSelector>`: shows who an issue is assigned
 * to and offers no way to change it. For issue rows that are a summary rather
 * than a work surface, such as Seer's issue embeds.
 */
export function AssigneeAvatar({assignedTo}: {assignedTo: Actor | null}) {
  return (
    <Tooltip
      aria-label={t('Issue assignment')}
      title={<AssigneeTooltip assignedTo={assignedTo} />}
      maxWidth={ASSIGNEE_TOOLTIP_MAX_WIDTH}
      skipWrapper
    >
      {assignedTo ? (
        <ActorAvatar
          actor={assignedTo}
          size={AVATAR_SIZE}
          hasTooltip={false}
          data-test-id="assigned-avatar"
        />
      ) : (
        <Container
          background="tertiary"
          radius="full"
          flexShrink={0}
          width={`${AVATAR_SIZE}px`}
          height={`${AVATAR_SIZE}px`}
        />
      )}
    </Tooltip>
  );
}
