import {Fragment, useMemo} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClock} from '@sentry/icons/clock';
import {IconIssues} from '@sentry/icons/issues';
import {IconUser} from '@sentry/icons/user';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {ActorAvatar, TeamAvatar, UserAvatar} from '@sentry/scraps/avatar';
import {openConfirmModal} from '@sentry/scraps/confirm';

import {IconCellSignal} from 'sentry/components/badge/iconCellSignal';
import {CMDKAction} from 'sentry/components/commandPalette/ui/cmdk';
import {CommandPaletteSlot} from 'sentry/components/commandPalette/ui/commandPaletteSlot';
import {t, tn} from 'sentry/locale';
import {GroupStore} from 'sentry/stores/groupStore';
import type {PageFilters} from 'sentry/types/core';
import {GroupStatus, GroupSubstatus, PriorityLevel} from 'sentry/types/group';
import type {Member} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {useUserTeams} from 'sentry/utils/useUserTeams';

import {BULK_LIMIT, BULK_LIMIT_STR} from './actions/constants';
import {
  ConfirmAction,
  getBulkSkipMessage,
  invalidateIssueQueries,
  isResolveSupported,
  isStatusLocked,
  performBulkUpdate as performSharedBulkUpdate,
} from './actions/utils';
import {
  useIssueSelectionActions,
  useIssueSelectionSummary,
} from './issueSelectionContext';
import type {IssueUpdateData} from './types';
import type {IssueSortOptions} from './utils';

interface IssueListBulkCommandPaletteActionsProps {
  groupIds: string[];
  query: string;
  queryCount: number;
  selection: PageFilters;
  sort: IssueSortOptions;
  onActionTaken?: (itemIds: string[], data: IssueUpdateData) => void;
}

interface IssueListMarkAllCommandPaletteActionProps extends IssueListBulkCommandPaletteActionsProps {}

type BulkActionConfirmScope = 'allInQuery' | 'selection';

function useOrgMembers() {
  const organization = useOrganization();
  return useQuery({
    ...apiOptions.as<Member[]>()('/organizations/$organizationIdOrSlug/users/', {
      path: {organizationIdOrSlug: organization.slug},
      staleTime: 30_000,
    }),
    select: data =>
      data.json.filter(
        (m): m is Member & {user: NonNullable<Member['user']>} => m.user !== null
      ),
  });
}

function AssignActionItems({
  onConfirmBulkUpdate,
  onBulkUpdate,
}: {
  onBulkUpdate: (data: Record<string, unknown>) => void;
  onConfirmBulkUpdate?: (actionLabel: string, onConfirm: () => void) => void;
}) {
  const user = useUser();
  const {teams} = useUserTeams();
  const {data: members = []} = useOrgMembers();
  const isSuperuser = isActiveSuperuser();

  // `useUserTeams` returns every team to org admins; only list the teams the
  // user belongs to, unless they are a superuser.
  const sortedTeams = useMemo(
    () =>
      (isSuperuser ? teams : teams.filter(team => team.isMember)).toSorted((a, b) =>
        a.slug.localeCompare(b.slug)
      ),
    [teams, isSuperuser]
  );

  const assignableMembers = useMemo(
    () => members.filter(m => m.user.id !== user?.id),
    [members, user?.id]
  );

  return (
    <Fragment>
      {user && (
        <CMDKAction
          display={{
            label: t('Assign to me'),
            icon: <UserAvatar user={user} size={16} hasTooltip={false} />,
          }}
          keywords={['mine', 'my issues', 'me']}
          onAction={() =>
            onConfirmBulkUpdate
              ? onConfirmBulkUpdate(t('assign issues to me'), () =>
                  onBulkUpdate({assignedTo: `user:${user.id}`})
                )
              : onBulkUpdate({assignedTo: `user:${user.id}`})
          }
        />
      )}
      <CMDKAction
        display={{label: t('Unassign'), icon: <IconUser />}}
        keywords={['unassign', 'clear', 'remove assignee', 'nobody']}
        onAction={() =>
          onConfirmBulkUpdate
            ? onConfirmBulkUpdate(t('unassign issues'), () =>
                onBulkUpdate({assignedTo: ''})
              )
            : onBulkUpdate({assignedTo: ''})
        }
      />
      {sortedTeams.map(team => (
        <CMDKAction
          key={`team-${team.id}`}
          display={{
            label: `#${team.slug}`,
            icon: <TeamAvatar team={team} size={16} hasTooltip={false} />,
          }}
          onAction={() =>
            onConfirmBulkUpdate
              ? onConfirmBulkUpdate(t('assign issues to team #%s', team.slug), () =>
                  onBulkUpdate({assignedTo: `team:${team.id}`})
                )
              : onBulkUpdate({assignedTo: `team:${team.id}`})
          }
        />
      ))}
      {assignableMembers.map(m => (
        <CMDKAction
          key={`member-${m.user.id}`}
          display={{
            label: m.user.name || m.user.email,
            icon: (
              <ActorAvatar
                actor={{id: m.user.id, name: m.user.name || m.user.email, type: 'user'}}
                size={16}
                hasTooltip={false}
              />
            ),
          }}
          onAction={() =>
            onConfirmBulkUpdate
              ? onConfirmBulkUpdate(
                  t('assign issues to %s', m.user.name || m.user.email),
                  () => onBulkUpdate({assignedTo: `user:${m.user.id}`})
                )
              : onBulkUpdate({assignedTo: `user:${m.user.id}`})
          }
        />
      ))}
    </Fragment>
  );
}

function AssignActions({
  onConfirmBulkUpdate,
  onBulkUpdate,
}: {
  onBulkUpdate: (data: Record<string, unknown>) => void;
  onConfirmBulkUpdate?: (actionLabel: string, onConfirm: () => void) => void;
}) {
  return (
    <CMDKAction
      display={{label: t('Assign to'), icon: <IconUser />}}
      keywords={['assign', 'owner', 'assignee']}
      prompt={t('Search assignees...')}
    >
      <AssignActionItems
        onBulkUpdate={onBulkUpdate}
        onConfirmBulkUpdate={onConfirmBulkUpdate}
      />
    </CMDKAction>
  );
}

function PriorityActions({
  onConfirmUpdate,
}: {
  onConfirmUpdate: (actionLabel: string, data: IssueUpdateData) => void;
}) {
  return (
    <CMDKAction
      display={{label: t('Set Priority'), icon: <IconCellSignal bars={2} />}}
      keywords={['priority', 'urgency', 'critical', 'high', 'medium', 'low']}
    >
      <CMDKAction
        display={{label: t('High'), icon: <IconCellSignal />}}
        onAction={() =>
          onConfirmUpdate(t('set issue priority to high'), {priority: PriorityLevel.HIGH})
        }
      />
      <CMDKAction
        display={{label: t('Medium'), icon: <IconCellSignal bars={2} />}}
        onAction={() =>
          onConfirmUpdate(t('set issue priority to medium'), {
            priority: PriorityLevel.MEDIUM,
          })
        }
      />
      <CMDKAction
        display={{label: t('Low'), icon: <IconCellSignal bars={1} />}}
        onAction={() =>
          onConfirmUpdate(t('set issue priority to low'), {priority: PriorityLevel.LOW})
        }
      />
    </CMDKAction>
  );
}

function useIssueListBulkCommandPaletteActions({
  query,
  queryCount,
  selection,
  sort,
  groupIds,
  onActionTaken,
}: IssueListBulkCommandPaletteActionsProps) {
  const api = useApi();
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const {anySelected, selectedIdsSet, allInQuerySelected} = useIssueSelectionSummary();
  const {deselectAll} = useIssueSelectionActions();

  const numIssues = selectedIdsSet.size;

  const selectedIssues = useMemo(
    () =>
      Array.from(selectedIdsSet, issueId => GroupStore.get(issueId)).filter(
        issue => issue !== undefined
      ),
    [selectedIdsSet]
  );

  const canResolve =
    isResolveSupported(selectedIssues, allInQuerySelected) &&
    (allInQuerySelected ||
      selectedIssues.some(issue => issue.status !== GroupStatus.RESOLVED));
  const canArchive =
    !isStatusLocked(selectedIssues, allInQuerySelected) &&
    (allInQuerySelected ||
      selectedIssues.some(issue => issue.status !== GroupStatus.IGNORED));

  function getSelectedIds(): string[] | undefined {
    return allInQuerySelected
      ? undefined
      : groupIds.filter(itemId => selectedIdsSet.has(itemId));
  }

  function performBulkUpdate(
    data: IssueUpdateData | Record<string, unknown>,
    onSuccess?: (itemIds: string[] | undefined) => void,
    allInQuery?: boolean
  ) {
    const itemIds = allInQuery ? undefined : getSelectedIds();
    performSharedBulkUpdate({
      api,
      data,
      itemIds,
      organizationSlug: organization.slug,
      query,
      selection,
      sort,
      onSuccess: updatedItemIds => {
        onSuccess?.(updatedItemIds);
        invalidateIssueQueries({
          itemIds: updatedItemIds,
          organizationSlug: organization.slug,
          queryClient,
        });
      },
    });

    deselectAll();
  }

  function handleUpdate(data: IssueUpdateData, allInQuery?: boolean) {
    performBulkUpdate(
      data,
      itemIds => {
        onActionTaken?.(itemIds ?? [], data);
      },
      allInQuery
    );
  }

  function handleBulkUpdate(data: Record<string, unknown>, allInQuery?: boolean) {
    performBulkUpdate(data, undefined, allInQuery);
  }
  const selectedIssueIds = useMemo(() => {
    const ids = selectedIssues.map(issue => `#${issue.shortId}`);
    if (ids.length <= 3) {
      return ids.join(', ');
    }
    return `${ids.slice(0, 3).join(', ')}, …`;
  }, [selectedIssues]);

  const label = useMemo(() => {
    if (allInQuerySelected) {
      if (queryCount >= BULK_LIMIT) {
        return t('First %s Issues Matching Search', BULK_LIMIT_STR);
      }
      return t('All %s Issues Matching Search', queryCount);
    }
    return `${tn('%s Selected Issue', '%s Selected Issues', numIssues)} (${selectedIssueIds})`;
  }, [allInQuerySelected, queryCount, numIssues, selectedIssueIds]);

  function confirmBulkAction(
    actionLabel: string,
    onConfirm: () => void,
    scope: BulkActionConfirmScope = 'selection',
    allInQueryNote?: string
  ) {
    const isAllInQuery = scope === 'allInQuery' || allInQuerySelected;
    const message = isAllInQuery
      ? queryCount >= BULK_LIMIT
        ? t(
            'You are about to %s the first %s issues matching this search. Are you sure?',
            actionLabel,
            BULK_LIMIT_STR
          )
        : t(
            'You are about to %s all %s issues matching this search. Are you sure?',
            actionLabel,
            queryCount
          )
      : t(
          'You are about to %s %s selected issue%s. Are you sure?',
          actionLabel,
          numIssues,
          numIssues === 1 ? '' : 's'
        );

    openConfirmModal({
      message: isAllInQuery && allInQueryNote ? `${message} ${allInQueryNote}` : message,
      confirmText: t('Confirm'),
      onConfirm,
    });
  }

  return {
    anySelected,
    canArchive,
    canResolve,
    confirmBulkAction,
    handleBulkUpdate,
    handleUpdate,
    label,
  };
}

export function IssueListMarkAllCommandPaletteAction(
  props: IssueListMarkAllCommandPaletteActionProps
) {
  const {anySelected, confirmBulkAction, handleBulkUpdate, handleUpdate} =
    useIssueListBulkCommandPaletteActions(props);

  if (anySelected) {
    return null;
  }

  const visibleIssues = props.groupIds
    .map(id => GroupStore.get(id))
    .filter(issue => issue !== undefined);
  const canResolveAll = isResolveSupported(visibleIssues, true);
  const canArchiveAll = !isStatusLocked(visibleIssues, true);

  const handleUpdateAll = (data: IssueUpdateData) => handleUpdate(data, true);
  const handleBulkUpdateAll = (data: Record<string, unknown>) =>
    handleBulkUpdate(data, true);

  return (
    <CMDKAction
      display={{label: t('Mark all issues as'), icon: <IconIssues />}}
      keywords={['issues', 'all issues', 'bulk', 'resolve', 'archive', 'assign']}
    >
      <CMDKAction
        display={{label: t('Assigned to'), icon: <IconUser />}}
        keywords={['assign', 'owner', 'assignee']}
        prompt={t('Search assignees...')}
      >
        <AssignActionItems
          onBulkUpdate={handleBulkUpdateAll}
          onConfirmBulkUpdate={(actionLabel, onConfirm) =>
            confirmBulkAction(actionLabel, onConfirm, 'allInQuery')
          }
        />
      </CMDKAction>
      {canResolveAll && (
        <CMDKAction
          display={{label: t('Resolved'), icon: <IconCheckmark />}}
          keywords={['resolve', 'fix', 'done', 'close']}
          onAction={() =>
            confirmBulkAction(
              t('resolve'),
              () =>
                handleUpdateAll({
                  status: GroupStatus.RESOLVED,
                  statusDetails: {},
                  substatus: null,
                }),
              'allInQuery',
              getBulkSkipMessage(ConfirmAction.RESOLVE)
            )
          }
        />
      )}
      {canArchiveAll && (
        <CMDKAction
          display={{label: t('Archived'), icon: <IconClock />}}
          keywords={['archive', 'ignore', 'snooze', 'mute']}
          onAction={() =>
            confirmBulkAction(
              t('archive'),
              () =>
                handleUpdateAll({
                  status: GroupStatus.IGNORED,
                  statusDetails: {},
                  substatus: GroupSubstatus.ARCHIVED_UNTIL_ESCALATING,
                }),
              'allInQuery',
              getBulkSkipMessage(ConfirmAction.ARCHIVE)
            )
          }
        />
      )}
    </CMDKAction>
  );
}

export function IssueListBulkCommandPaletteActions(
  props: IssueListBulkCommandPaletteActionsProps
) {
  const {
    anySelected,
    canArchive,
    canResolve,
    confirmBulkAction,
    handleBulkUpdate,
    handleUpdate,
    label,
  } = useIssueListBulkCommandPaletteActions(props);

  if (!anySelected) {
    return null;
  }

  return (
    <CommandPaletteSlot name="task">
      <CMDKAction display={{label, icon: <IconIssues />}}>
        {canResolve && (
          <CMDKAction
            display={{label: t('Resolve'), icon: <IconCheckmark />}}
            keywords={['resolve', 'fix', 'done', 'close']}
            onAction={() =>
              confirmBulkAction(
                t('resolve'),
                () =>
                  handleUpdate({
                    status: GroupStatus.RESOLVED,
                    statusDetails: {},
                    substatus: null,
                  }),
                'selection',
                getBulkSkipMessage(ConfirmAction.RESOLVE)
              )
            }
          />
        )}
        {canArchive && (
          <CMDKAction
            display={{label: t('Archive'), icon: <IconClock />}}
            keywords={['archive', 'ignore', 'snooze', 'mute']}
            onAction={() =>
              confirmBulkAction(
                t('archive'),
                () =>
                  handleUpdate({
                    status: GroupStatus.IGNORED,
                    statusDetails: {},
                    substatus: GroupSubstatus.ARCHIVED_UNTIL_ESCALATING,
                  }),
                'selection',
                getBulkSkipMessage(ConfirmAction.ARCHIVE)
              )
            }
          />
        )}
        <PriorityActions
          onConfirmUpdate={(actionLabel, data) =>
            confirmBulkAction(
              actionLabel,
              () => handleUpdate(data),
              'selection',
              getBulkSkipMessage(ConfirmAction.SET_PRIORITY)
            )
          }
        />
        <AssignActions
          onBulkUpdate={handleBulkUpdate}
          onConfirmBulkUpdate={confirmBulkAction}
        />
      </CMDKAction>
    </CommandPaletteSlot>
  );
}
