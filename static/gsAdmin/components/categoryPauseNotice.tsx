import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {DateTime} from '@sentry/scraps/dateTime';

import {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {DataCategory} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';

import type {ManualPause} from 'getsentry/types';

const MAX_LISTED_PROJECTS = 3;

type CategoryPauseNoticeProps = {
  /**
   * The plural name of the category, as in the subscription's categories.
   */
  category: DataCategory;
  orgId: string;
};

/**
 * Shows that an organization or some of its projects reject new data of a category.
 */
export function CategoryPauseNotice({orgId, category}: CategoryPauseNoticeProps) {
  const apiName = Object.values(DATA_CATEGORY_INFO).find(
    info => info.plural === category
  )?.name;
  const {data} = useQuery({
    ...apiOptions.as<ManualPause[]>()('/_admin/customers/$organizationIdOrSlug/pauses/', {
      path: {organizationIdOrSlug: orgId},
      query: {category: apiName, per_page: MAX_LISTED_PROJECTS},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
    enabled: apiName !== undefined,
  });
  if (!data || apiName === undefined) {
    return null;
  }

  const organizationPause = data.json.find(pause => pause.project === null);
  if (organizationPause) {
    return (
      <Alert variant="danger">
        Paused for the whole organization since{' '}
        <DateTime date={organizationPause.dateCreated} /> ({organizationPause.reason}).
      </Alert>
    );
  }

  const projectCount = Number(data.headers['X-Hits'] ?? data.json.length);
  if (projectCount === 0) {
    return null;
  }

  const listed = data.json.map(pause => pause.project?.slug);
  const more =
    projectCount > listed.length ? ` and ${projectCount - listed.length} more` : '';
  return (
    <Alert variant="warning">
      {`Paused in ${projectCount === 1 ? '1 project' : `${projectCount} projects`}: ${listed.join(', ')}${more}.`}
    </Alert>
  );
}
