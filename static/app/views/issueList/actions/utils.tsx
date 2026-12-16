import {Fragment} from 'react';
import type {QueryClient} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import type {ResponsiveKey} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {toast} from '@sentry/scraps/toast';

import {bulkUpdate} from 'sentry/actionCreators/group';
import type {Client} from 'sentry/api';
import {parseSearch, Token} from 'sentry/components/searchSyntax/parser';
import {getWorkflowEngineResponseErrorMessage} from 'sentry/components/workflowEngine/getWorkflowEngineResponseErrorMessage';
import {t, tct, tn} from 'sentry/locale';
import {GroupStore} from 'sentry/stores/groupStore';
import type {PageFilters} from 'sentry/types/core';
import type {BaseGroup} from 'sentry/types/group';
import {GroupStatus} from 'sentry/types/group';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {
  getConfigForIssueType,
  UNRESOLVABLE_ISSUE_TYPES,
} from 'sentry/utils/issueTypeConfig';
import type {IssueTypeConfig} from 'sentry/utils/issueTypeConfig/types';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {capitalize} from 'sentry/utils/string/capitalize';
import type {IssueUpdateData} from 'sentry/views/issueList/types';
import type {IssueSortOptions} from 'sentry/views/issueList/utils';

import {BULK_LIMIT, BULK_LIMIT_STR} from './constants';
import {ExtraDescription} from './extraDescription';

export enum ConfirmAction {
  RESOLVE = 'resolve',
  UNRESOLVE = 'unresolve',
  ARCHIVE = 'archive',
  BOOKMARK = 'bookmark',
  UNBOOKMARK = 'unbookmark',
  MERGE = 'merge',
  DELETE = 'delete',
  SET_PRIORITY = 'reprioritize',
}

function getBulkConfirmMessage(action: string, queryCount: number) {
  if (queryCount > BULK_LIMIT) {
    return tct(
      'Are you sure you want to [action] the first [bulkNumber] issues that match the search?',
      {action, bulkNumber: BULK_LIMIT_STR}
    );
  }

  return tct(
    'Are you sure you want to [action] all [bulkNumber] issues that match the search?',
    {action, bulkNumber: queryCount}
  );
}

function BulkActionAlert({
  allInQuerySelected,
  children,
}: {
  allInQuerySelected: boolean;
  children: string;
}) {
  if (!allInQuerySelected) {
    return null;
  }

  return (
    <Alert.Container>
      <Alert variant="info">{children}</Alert>
    </Alert.Container>
  );
}

export function getConfirm({
  numIssues,
  allInQuerySelected,
  query,
  queryCount,
}: {
  allInQuerySelected: boolean;
  numIssues: number;
  query: string;
  queryCount: number;
}) {
  return function ({
    action,
    canBeUndone,
    append = '',
  }: {
    action: ConfirmAction;
    canBeUndone: boolean;
    append?: string;
  }) {
    const question = allInQuerySelected
      ? getBulkConfirmMessage(`${action}${append}`, queryCount)
      : tn(
          // Use sprintf argument swapping since the number value must come
          // first. See https://github.com/alexei/sprintf.js#argument-swapping
          'Are you sure you want to %2$s this %s issue%3$s?',
          'Are you sure you want to %2$s these %s issues%3$s?',
          numIssues,
          action,
          append
        );

    let message: React.ReactNode;
    switch (action) {
      case ConfirmAction.DELETE:
        message = (
          <Fragment>
            <p>
              {tct(
                'Bulk deletion is only recommended for junk data. To clear your stream, consider resolving or ignoring. [link:When should I delete events?]',
                {
                  link: (
                    <ExternalLink href="https://www.sentry.help/en/articles/13964890-when-should-i-delete-events" />
                  ),
                }
              )}
            </p>
            <BulkActionAlert allInQuerySelected={allInQuerySelected}>
              {t('Monitor, regression, and configuration issues will be skipped.')}
            </BulkActionAlert>
          </Fragment>
        );
        break;
      case ConfirmAction.MERGE:
        message = (
          <Fragment>
            <p>{t('Note that unmerging is currently an experimental feature.')}</p>
            <BulkActionAlert allInQuerySelected={allInQuerySelected}>
              {t('Merging performance issues is not yet supported and will be skipped.')}
            </BulkActionAlert>
          </Fragment>
        );
        break;
      case ConfirmAction.RESOLVE:
        message = (
          <BulkActionAlert allInQuerySelected={allInQuerySelected}>
            {getBulkResolveSkipMessage()}
          </BulkActionAlert>
        );
        break;
      default:
        message = canBeUndone ? null : <p>{t('This action cannot be undone.')}</p>;
    }

    return (
      <div>
        <p style={{marginBottom: '20px'}}>
          <strong>{question}</strong>
        </p>
        <ExtraDescription
          all={allInQuerySelected}
          query={query}
          queryCount={queryCount}
        />
        {message}
      </div>
    );
  };
}

export function getLabel(numIssues: number, allInQuerySelected: boolean) {
  return function (action: string, append = '') {
    const capitalized = capitalize(action);
    const text = allInQuerySelected
      ? t('Bulk %s issues', action)
      : // Use sprintf argument swapping to put the capitalized string first. See
        // https://github.com/alexei/sprintf.js#argument-swapping
        tn('%2$s %s selected issue', '%2$s %s selected issues', numIssues, capitalized);

    return text + append;
  };
}

// The container breakpoint at which each issue-list column becomes visible.
export const COLUMN_BREAKPOINTS = {
  ISSUE: undefined, // Issue column is always visible
  TREND: 'xl',
  LAST_SEEN: 'sm',
  FIRST_SEEN: '2xl',
  EVENTS: 'lg',
  USERS: '2xl',
  PRIORITY: '4xl',
  ASSIGNEE: 'sm',
} as const satisfies Record<string, ResponsiveKey | undefined>;

function getSelectedProjectIds({
  selectedGroupIds,
  selection,
}: {
  selectedGroupIds: string[] | undefined;
  selection: PageFilters;
}) {
  if (!selectedGroupIds) {
    return selection.projects;
  }

  const groups = selectedGroupIds.map(id => GroupStore.get(id));
  const projectIds = new Set(groups.map(group => group?.project?.id).filter(defined));

  if (projectIds.size === 1) {
    return [...projectIds];
  }

  return selection.projects;
}

export function invalidateIssueQueries({
  itemIds,
  organizationSlug,
  queryClient,
}: {
  itemIds: string[] | undefined;
  organizationSlug: string;
  queryClient: QueryClient;
}) {
  if (itemIds !== undefined) {
    for (const itemId of itemIds) {
      queryClient.invalidateQueries(
        apiOptions.queryFilter('/organizations/$organizationIdOrSlug/issues/$issueId/', {
          path: {organizationIdOrSlug: organizationSlug, issueId: itemId},
        })
      );
    }
    return;
  }

  queryClient.invalidateQueries(
    apiOptions.queryFilter('/organizations/$organizationIdOrSlug/issues/*', {
      path: {organizationIdOrSlug: organizationSlug},
    })
  );
}

function getBulkUpdateErrorMessage(error: unknown): string {
  const fallback = t('Unable to update issues');
  if (!(error instanceof RequestError) || error.status !== 400) {
    return fallback;
  }

  const message = getWorkflowEngineResponseErrorMessage(error.responseJSON);
  return message ? t('Unable to update issues: %s', message) : fallback;
}

export function getBulkResolveSkipMessage() {
  return t(
    'Issues that resolve on their own, like cron and uptime issues, will be skipped.'
  );
}

export function hasIssueTypeFilter(query: string) {
  return parseSearch(query)?.some(
    token =>
      token.type === Token.FILTER &&
      (token.key.text === 'issue.category' || token.key.text === 'issue.type')
  );
}

function getBulkResolveQuery(query: string) {
  // Adding a type filter would otherwise include feedback hidden by default.
  const feedbackFilter = hasIssueTypeFilter(query) ? '' : ' !issue.category:feedback';

  return `${query} !issue.type:[${UNRESOLVABLE_ISSUE_TYPES.join(',')}]${feedbackFilter}`.trim();
}

export async function performBulkUpdate({
  api,
  data,
  itemIds,
  organizationSlug,
  query,
  selection,
  sort,
  onSuccess,
}: {
  api: Client;
  data: IssueUpdateData | Record<string, unknown>;
  itemIds: string[] | undefined;
  organizationSlug: string;
  query: string;
  selection: PageFilters;
  sort: IssueSortOptions;
  onSuccess?: (itemIds: string[] | undefined) => void;
}) {
  const projectConstraints = {
    project: getSelectedProjectIds({selectedGroupIds: itemIds, selection}),
  };

  const isBulkResolve =
    itemIds === undefined && 'status' in data && data.status === GroupStatus.RESOLVED;

  toast.loading(t('Saving changes…'));

  try {
    await bulkUpdate(api, {
      orgId: organizationSlug,
      itemIds,
      data,
      query: isBulkResolve ? getBulkResolveQuery(query) : query,
      sort,
      environment: selection.environments,
      failSilently: true,
      ...projectConstraints,
      ...selection.datetime,
    });
    toast.dismiss();
    onSuccess?.(itemIds);
  } catch (error) {
    toast.dismiss();
    toast.error(getBulkUpdateErrorMessage(error));
  }
}

export function isActionSupported(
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

export function isStatusLocked(issues: BaseGroup[]) {
  const resolvedIssues = issues.filter(issue => issue.status === GroupStatus.RESOLVED);
  return !isActionSupported(resolvedIssues, 'resolve').enabled;
}

export function isResolveSupported(issues: BaseGroup[], allInQuery: boolean) {
  if (allInQuery && issues.length > 0) {
    return issues.some(issue => isActionSupported([issue], 'resolve').enabled);
  }
  return isActionSupported(issues, 'resolve').enabled;
}
