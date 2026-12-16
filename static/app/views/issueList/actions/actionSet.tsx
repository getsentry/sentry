import {Fragment, useCallback} from 'react';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {useModal} from '@sentry/scraps/modal';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {ArchiveActions} from 'sentry/components/actions/archive';
import {MergeIssueModal} from 'sentry/components/actions/mergeIssueModal';
import {useAnalyticsArea} from 'sentry/components/analyticsArea';
import {makeGroupPriorityDropdownOptions} from 'sentry/components/badge/groupPriority';
import {t} from 'sentry/locale';
import {GroupStore} from 'sentry/stores/groupStore';
import type {BaseGroup} from 'sentry/types/group';
import {GroupStatus} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import {
  BULK_DELETE_CATEGORIES,
  getConfigForIssueType,
} from 'sentry/utils/issueTypeConfig';
import type {IssueTypeConfig} from 'sentry/utils/issueTypeConfig/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {IssueUpdateData} from 'sentry/views/issueList/types';

import {CopyActions} from './copyActions';
import {ResolveActionsContainer as ResolveActions} from './resolveActions';
import {ConfirmAction, getConfirm, getLabel} from './utils';

type Props = {
  allInQuerySelected: boolean;
  anySelected: boolean;
  issues: Set<string>;
  multiSelected: boolean;
  onDelete: () => void;
  onMerge: (pair?: [string, string]) => void;
  onShouldConfirm: (action: ConfirmAction) => boolean;
  onUpdate: (data: IssueUpdateData) => void;
  query: string;
  queryCount: number;
  selectedProjectSlug?: string;
};

export function ActionSet({
  queryCount,
  query,
  allInQuerySelected,
  anySelected,
  multiSelected,
  issues,
  onUpdate,
  onShouldConfirm,
  onDelete,
  onMerge,
  selectedProjectSlug,
}: Props) {
  const organization = useOrganization();
  const area = useAnalyticsArea();
  const {openModal} = useModal();

  const handleUpdate = useCallback(
    (data: IssueUpdateData) => {
      if ('status' in data && data.status === 'ignored') {
        const statusDetails =
          'ignoreCount' in data.statusDetails
            ? 'ignoreCount'
            : 'ignoreDuration' in data.statusDetails
              ? 'ignoreDuration'
              : 'ignoreUserCount' in data.statusDetails
                ? 'ignoreUserCount'
                : undefined;
        trackAnalytics('issues_stream.archived', {
          organization,
          action_status_details: statusDetails,
          action_substatus: data.substatus,
          area,
        });
      }
      if ('status' in data && data.status === 'resolved') {
        const statusDetails =
          'inRelease' in data.statusDetails
            ? 'inRelease'
            : 'inNextRelease' in data.statusDetails
              ? 'inNextRelease'
              : 'inCommit' in data.statusDetails
                ? 'inCommit'
                : 'inUpcomingRelease' in data.statusDetails
                  ? 'inUpcomingRelease'
                  : undefined;
        trackAnalytics('issues_stream.resolved', {
          organization,
          action_status_details: statusDetails,
          area,
        });
      }
      if ('priority' in data) {
        trackAnalytics('issues_stream.updated_priority', {
          organization,
          priority: data.priority,
          area,
        });
      }
      onUpdate(data);
    },
    [area, onUpdate, organization]
  );
  const numIssues = issues.size;
  const confirm = getConfirm({numIssues, allInQuerySelected, query, queryCount});

  const label = getLabel(numIssues, allInQuerySelected);

  const selectedIssues = Array.from(issues, issueId => GroupStore.get(issueId)).filter(
    issue => issue !== undefined
  );

  const mergeByIdEnabled = organization.features.includes('issue-merge-by-id');
  const mergeById = mergeByIdEnabled && !allInQuerySelected && numIssues === 1;
  const singleIssue = mergeById ? selectedIssues[0] : undefined;
  const multipleIssueProjectsSelected = multiSelected && !selectedProjectSlug;
  const {enabled: mergeSupported, disabledReason: mergeDisabledReason} =
    isActionSupported(selectedIssues, 'merge');

  // Members may or may not have access to delete events based on organization settings
  const hasDeleteAccess = organization.access.includes('event:admin');
  const deleteAction = allInQuerySelected
    ? {
        enabled: selectedIssues.some(issue =>
          BULK_DELETE_CATEGORIES.includes(issue.issueCategory)
        ),
      }
    : isActionSupported(selectedIssues, 'delete');

  const mergeDisabled =
    (!multiSelected && !singleIssue) || multipleIssueProjectsSelected || !mergeSupported;
  const ignoreDisabled = !anySelected;

  // determine which ... dropdown options to show based on issue(s) selected
  const canAddBookmark =
    allInQuerySelected || selectedIssues.some(issue => !issue.isBookmarked);
  const canRemoveBookmark =
    allInQuerySelected || selectedIssues.some(issue => issue.isBookmarked);
  const canSetUnresolved =
    allInQuerySelected ||
    selectedIssues.some(
      issue => issue.status === 'resolved' || issue.status === 'ignored'
    );

  const makeMergeTooltip = () => {
    if (mergeDisabledReason) {
      return mergeDisabledReason;
    }

    if (multipleIssueProjectsSelected) {
      return t('Cannot merge issues from different projects');
    }

    return '';
  };

  const handleMergeClick = () => {
    if (singleIssue) {
      openModal(props => (
        <MergeIssueModal
          {...props}
          issue={singleIssue}
          onMerge={otherId => onMerge([singleIssue.id, otherId])}
        />
      ));
      return;
    }

    openConfirmModal({
      bypass: !onShouldConfirm(ConfirmAction.MERGE),
      onConfirm: () => onMerge(),
      message: confirm({action: ConfirmAction.MERGE, canBeUndone: false}),
      confirmText: label('merge'),
    });
  };

  const menuItems: MenuItemProps[] = [
    {
      key: 'bookmark',
      label: t('Add to Bookmarks'),
      hidden: !canAddBookmark,
      onAction: () => {
        openConfirmModal({
          bypass: !onShouldConfirm(ConfirmAction.BOOKMARK),
          onConfirm: () => handleUpdate({isBookmarked: true}),
          message: confirm({action: ConfirmAction.BOOKMARK, canBeUndone: false}),
          confirmText: label('bookmark'),
        });
      },
    },
    {
      key: 'remove-bookmark',
      label: t('Remove from Bookmarks'),
      hidden: !canRemoveBookmark,
      onAction: () => {
        openConfirmModal({
          bypass: !onShouldConfirm(ConfirmAction.UNBOOKMARK),
          onConfirm: () => handleUpdate({isBookmarked: false}),
          message: confirm({
            action: ConfirmAction.UNBOOKMARK,
            canBeUndone: false,
            append: ' from your bookmarks',
          }),
          confirmText: label('remove', ' from your bookmarks'),
        });
      },
    },
    {
      key: 'unresolve',
      label: t('Set status to: Unresolved'),
      hidden: !canSetUnresolved,
      onAction: () => {
        openConfirmModal({
          bypass: !onShouldConfirm(ConfirmAction.UNRESOLVE),
          onConfirm: () =>
            handleUpdate({status: GroupStatus.UNRESOLVED, statusDetails: {}}),
          message: confirm({action: ConfirmAction.UNRESOLVE, canBeUndone: true}),
          confirmText: label('unresolve'),
        });
      },
    },
    {
      key: 'delete',
      label: t('Delete'),
      priority: 'danger',
      disabled: !hasDeleteAccess || !deleteAction.enabled,
      details: hasDeleteAccess
        ? deleteAction.disabledReason
        : t('You do not have permission to delete issues'),
      onAction: () => {
        openConfirmModal({
          bypass: !onShouldConfirm(ConfirmAction.DELETE),
          onConfirm: onDelete,
          priority: 'danger',
          message: confirm({action: ConfirmAction.DELETE, canBeUndone: false}),
          confirmText: label('delete'),
        });
      },
    },
  ];

  return (
    <Fragment>
      {query.includes('is:archived') ? (
        <Button
          size="xs"
          onClick={() => {
            openConfirmModal({
              bypass: !onShouldConfirm(ConfirmAction.UNRESOLVE),
              onConfirm: () =>
                handleUpdate({status: GroupStatus.UNRESOLVED, statusDetails: {}}),
              message: confirm({action: ConfirmAction.UNRESOLVE, canBeUndone: true}),
              confirmText: label('unarchive'),
            });
          }}
          disabled={!anySelected}
        >
          {t('Unarchive')}
        </Button>
      ) : null}
      <ResolveActions
        onShouldConfirm={onShouldConfirm}
        onUpdate={handleUpdate}
        anySelected={anySelected}
        confirm={confirm}
        label={label}
        selectedProjectSlug={selectedProjectSlug}
      />
      <ArchiveActions
        onUpdate={handleUpdate}
        shouldConfirm={onShouldConfirm(ConfirmAction.ARCHIVE)}
        confirmMessage={() => confirm({action: ConfirmAction.ARCHIVE, canBeUndone: true})}
        confirmLabel={label('archive')}
        disabled={ignoreDisabled}
      />
      <Button
        size="xs"
        onClick={handleMergeClick}
        disabled={mergeDisabled}
        tooltipProps={{title: makeMergeTooltip()}}
      >
        {mergeById
          ? t('Merge with...')
          : mergeByIdEnabled
            ? t('Merge Selected')
            : t('Merge')}
      </Button>
      <DropdownMenu
        triggerLabel={t('Set Priority')}
        size="xs"
        items={makeGroupPriorityDropdownOptions({
          onChange: priority => {
            openConfirmModal({
              bypass: !onShouldConfirm(ConfirmAction.SET_PRIORITY),
              onConfirm: () => handleUpdate({priority}),
              message: confirm({
                action: ConfirmAction.SET_PRIORITY,
                append: ` to ${priority}`,
                canBeUndone: true,
              }),
              confirmText: label('reprioritize'),
            });
          },
        })}
      />
      <CopyActions
        allInQuerySelected={allInQuerySelected}
        anySelected={anySelected}
        selectedIssues={selectedIssues}
      />
      <DropdownMenu
        size="sm"
        items={menuItems}
        trigger={triggerProps => (
          <OverlayTrigger.IconButton
            {...triggerProps}
            aria-label={t('More issue actions')}
            icon={<IconEllipsis />}
            size="xs"
          />
        )}
        isDisabled={!anySelected}
      />
    </Fragment>
  );
}

function isActionSupported(
  selectedIssues: BaseGroup[],
  actionType: keyof IssueTypeConfig['actions']
) {
  for (const issue of selectedIssues) {
    const info = getConfigForIssueType(issue, issue.project).actions[actionType];

    if (!info.enabled) {
      return info;
    }
  }

  return {enabled: true};
}
