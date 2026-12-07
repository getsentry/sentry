import {Fragment} from 'react';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';

import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';

import {getCategoryTitleFromApiName} from 'admin/utils';
import type {ManualPause} from 'getsentry/types';

const MAX_PAUSES = 100;

type ManualPausesNoticeProps = {orgId: string};

export function ManualPausesNotice({orgId}: ManualPausesNoticeProps) {
  const {data} = useQuery({
    ...apiOptions.as<ManualPause[]>()('/_admin/customers/$organizationIdOrSlug/pauses/', {
      path: {organizationIdOrSlug: orgId},
      query: {per_page: MAX_PAUSES},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
  });
  if (!data?.json.length) {
    return null;
  }

  const organizationPause = data.json.find(pause => pause.project === null);
  if (organizationPause) {
    return (
      <Alert variant="danger">
        Ingestion is paused for the whole organization since{' '}
        <DateTime date={organizationPause.dateCreated} /> ({organizationPause.reason}).
      </Alert>
    );
  }

  const projectsByCategory = new Map<string, string[]>();
  for (const pause of data.json) {
    const title = pause.category
      ? getCategoryTitleFromApiName(pause.category)
      : 'All categories';
    projectsByCategory.set(title, [
      ...(projectsByCategory.get(title) ?? []),
      pause.project?.slug ?? '',
    ]);
  }
  const unlisted = Number(data.headers['X-Hits'] ?? data.json.length) - data.json.length;

  return (
    <Alert variant="warning">
      Ingestion is paused in some projects:
      <ul>
        {Array.from(projectsByCategory, ([title, slugs]) => (
          <li key={title}>
            {title}:{' '}
            {slugs.map((slug, index) => (
              <Fragment key={slug}>
                {index > 0 && ', '}
                <Link to={`/_admin/customers/${orgId}/projects/${slug}/`}>{slug}</Link>
              </Fragment>
            ))}
          </li>
        ))}
      </ul>
      {unlisted > 0 && `${unlisted} more pauses are listed under Ingestion Pauses.`}
    </Alert>
  );
}
