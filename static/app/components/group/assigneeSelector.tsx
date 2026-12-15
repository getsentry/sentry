import styled from '@emotion/styled';
import {useQuery} from '@tanstack/react-query';

import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {
  AssignedTooltip,
  AssigneeBadge,
  UnassignedTooltip,
  type AssignmentDetails,
} from 'sentry/components/assigneeBadge';
import {
  AssigneeSelectorDropdown,
  type AssignableEntity,
  type AssigneeGroup,
  type SuggestedAssignee,
} from 'sentry/components/assigneeSelectorDropdown';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {User} from 'sentry/types/user';
import {useProjectMembersQueryOptions} from 'sentry/utils/members/projectMembers';
import {selectUsersFromMembers} from 'sentry/utils/members/shared';
import {useNewIssuePriorityAndAssigneeUI} from 'sentry/utils/useNewIssuePriorityAndAssigneeUI';
import {useAssignIssueMutation} from 'sentry/views/issueDetails/useAssignIssueMutation';

interface AssigneeSelectorProps {
  assigneeLoading: boolean;
  group: AssigneeGroup;
  handleAssigneeChange: (assignedActor: AssignableEntity | null) => void;
  additionalMenuFooterItems?: React.ReactNode;
  assignmentDetails?: AssignmentDetails;
  memberList?: User[];
  owners?: Array<Omit<SuggestedAssignee, 'assignee'>>;
  showLabel?: boolean;
  useOwnerAssignmentDetails?: boolean;
}

export function useHandleAssigneeChange({
  organization,
  group,
  onSuccess,
}: {
  group: AssigneeGroup;
  organization: Organization;
  onSuccess?: (assignedTo: Group['assignedTo']) => void;
}) {
  const {mutate: assignMutate, isPending: assigneeLoading} = useAssignIssueMutation();

  const handleAssigneeChange = (newAssignee: AssignableEntity | null) => {
    assignMutate(
      {
        groupId: group.id,
        orgSlug: organization.slug,
        actor: newAssignee ? {id: newAssignee.id, type: newAssignee.type} : null,
        assignedBy: 'assignee_selector',
      },
      {
        onSuccess: updatedGroup => {
          onSuccess?.(updatedGroup.assignedTo);
        },
      }
    );
  };

  return {handleAssigneeChange, assigneeLoading};
}

function getOwnerAssignmentDetails(group: AssigneeGroup): AssignmentDetails | undefined {
  const assignedTo = group.assignedTo;

  if (!assignedTo) {
    return undefined;
  }

  const assignmentOwner = group.owners?.find(owner => {
    const [ownerType, ownerId] = owner.owner.split(':');
    return ownerType === assignedTo.type && ownerId === String(assignedTo.id);
  });

  return assignmentOwner ? {source: assignmentOwner.type} : undefined;
}

/**
 * Assignee selector used on issue details + issue stream. Uses `AssigneeSelectorDropdown` which controls most of the logic while this is primarily responsible for the design.
 */
export function AssigneeSelector({
  group,
  memberList,
  assigneeLoading,
  handleAssigneeChange,
  owners,
  additionalMenuFooterItems,
  assignmentDetails,
  showLabel = false,
  useOwnerAssignmentDetails = true,
}: AssigneeSelectorProps) {
  const shouldUseNewUI = useNewIssuePriorityAndAssigneeUI();
  const {data: defaultMemberList = [], isPending: defaultMemberListLoading} = useQuery({
    ...useProjectMembersQueryOptions([group.project.id]),
    select: resp => selectUsersFromMembers(resp.json),
    enabled: memberList === undefined,
  });
  const currentMemberList = memberList ?? defaultMemberList;
  const assignedUser =
    group.assignedTo?.type === 'user'
      ? currentMemberList.find(user => user.id === group.assignedTo?.id)
      : undefined;
  const currentAssignmentDetails =
    assignmentDetails ??
    (useOwnerAssignmentDetails ? getOwnerAssignmentDetails(group) : undefined);

  return (
    <AssigneeSelectorDropdown
      assignmentDetails={currentAssignmentDetails}
      group={group}
      loading={assigneeLoading || (memberList === undefined && defaultMemberListLoading)}
      memberList={currentMemberList}
      owners={owners}
      showLabel={showLabel}
      onAssign={(assignedActor: AssignableEntity | null) =>
        handleAssigneeChange(assignedActor)
      }
      onClear={() => handleAssigneeChange(null)}
      trigger={
        shouldUseNewUI
          ? undefined
          : (props, isOpen) => (
              <StyledTrigger
                {...props}
                showChevron={false}
                aria-label={t('Modify issue assignee')}
                size="zero"
                tooltipProps={{
                  title: assigneeLoading ? undefined : group.assignedTo ? (
                    <AssignedTooltip
                      assignedTo={group.assignedTo}
                      assignmentDetails={currentAssignmentDetails}
                    />
                  ) : (
                    <UnassignedTooltip />
                  ),
                  maxWidth: group.assignedTo ? ASSIGNED_TOOLTIP_MAX_WIDTH : undefined,
                }}
              >
                <AssigneeBadge
                  assignedTo={group.assignedTo ?? undefined}
                  assignedUser={assignedUser}
                  loading={assigneeLoading}
                  showLabel={showLabel}
                  chevronDirection={isOpen ? 'up' : 'down'}
                />
              </StyledTrigger>
            )
      }
      additionalMenuFooterItems={additionalMenuFooterItems}
    />
  );
}

const ASSIGNED_TOOLTIP_MAX_WIDTH = 300;

const StyledTrigger = styled(OverlayTrigger.Button)`
  font-weight: ${p => p.theme.font.weight.sans.regular};
  border: none;
  padding: 0;
  height: unset;
  border-radius: 20px;
  box-shadow: none;

  > span > div {
    border-radius: 20px;
  }
`;
