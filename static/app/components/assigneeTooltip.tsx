import styled from '@emotion/styled';

import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {Actor} from 'sentry/types/core';

type AssignmentSource =
  | 'codeowners'
  | 'ownershipRule'
  | 'projectOwnership'
  | 'seerSuggested'
  | 'suspectCommit'
  | 'suspectCommitter';

export type AssignmentDetails = {
  actorLabel?: string;
  isSelfAssigned?: boolean;
  source?: AssignmentSource;
};

export const ASSIGNEE_TOOLTIP_MAX_WIDTH = 300;

export function getActorLabel(actor: Actor) {
  return `${actor.type === 'team' ? '#' : ''}${actor.name}`;
}

/**
 * Tooltip content describing who an issue is assigned to, or how to get it
 * auto-assigned when nobody is. Render it with `ASSIGNEE_TOOLTIP_MAX_WIDTH`.
 */
export function AssigneeTooltip({
  assignedTo,
  assignmentDetails,
}: {
  assignedTo: Actor | null | undefined;
  assignmentDetails?: AssignmentDetails;
}) {
  return assignedTo ? (
    <AssignedTooltip assignedTo={assignedTo} assignmentDetails={assignmentDetails} />
  ) : (
    <UnassignedTooltip />
  );
}

function getAssignmentSourceLabel(source: AssignmentDetails['source']) {
  switch (source) {
    case 'codeowners':
      return t('Matching Codeowners Rule');
    case 'ownershipRule':
    case 'projectOwnership':
      return t('Matching Issue Owners Rule');
    case 'suspectCommit':
    case 'suspectCommitter':
      return t('Based on commit data');
    case 'seerSuggested':
      return t('Seer Suggestion');
    default:
      return null;
  }
}

function AssignedTooltip({
  assignedTo,
  assignmentDetails,
}: {
  assignedTo: Actor;
  assignmentDetails?: AssignmentDetails;
}) {
  const assignedToLabel = getActorLabel(assignedTo);
  const sourceLabel = getAssignmentSourceLabel(assignmentDetails?.source);

  if (assignmentDetails?.actorLabel || sourceLabel) {
    return (
      <Stack gap="xs">
        <Text as="div" align="left" wrap="nowrap">
          {tct('Assigned to [name]', {name: assignedToLabel})}
        </Text>
        {assignmentDetails?.actorLabel && (
          <Text as="div" align="left" variant="muted" wrap="nowrap">
            {assignmentDetails.isSelfAssigned
              ? t('Self-assigned')
              : tct('By [actor]', {actor: assignmentDetails.actorLabel})}
          </Text>
        )}
        {sourceLabel && (
          <Text as="div" align="left" variant="muted">
            {sourceLabel}
          </Text>
        )}
      </Stack>
    );
  }

  return (
    <Text as="div" align="center" wrap="nowrap">
      {tct('Assigned to [name]', {name: assignedToLabel})}
    </Text>
  );
}

function UnassignedTooltip() {
  return (
    <Stack gap="xs">
      <Text as="div" align="left">
        {t('Unassigned')}
      </Text>
      <Text as="div" align="left" variant="muted">
        {tct('You can auto-assign issues by adding [issueOwners:Issue Owner rules].', {
          issueOwners: (
            <TooltipSubExternalLink href="https://docs.sentry.io/product/error-monitoring/issue-owners/" />
          ),
        })}
      </Text>
    </Stack>
  );
}

export const TooltipSubExternalLink = styled(ExternalLink)`
  color: ${p => p.theme.tokens.content.secondary};
  text-decoration: underline;

  :hover {
    color: ${p => p.theme.tokens.content.secondary};
  }
`;
