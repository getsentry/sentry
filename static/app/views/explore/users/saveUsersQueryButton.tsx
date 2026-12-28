import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';

import {openSaveQueryModal} from 'sentry/actionCreators/modal';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import {useInvalidateSavedQueries} from 'sentry/views/explore/hooks/useGetSavedQueries';

import type {UserSort} from './usersApi';

/**
 * Saves the Users search, its sort and the page filters as an Explore saved
 * query, listed with the others and opened back on this page.
 */
export function SaveUsersQueryButton({query, sort}: {query: string; sort: UserSort}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const invalidateSavedQueries = useInvalidateSavedQueries();

  const {mutateAsync: saveQuery} = useMutation({
    mutationFn: ({name, starred}: {name: string; starred?: boolean}) => {
      const {datetime, projects, environments} = selection;
      return fetchMutation<{id: string}>({
        url: getApiUrl('/organizations/$organizationIdOrSlug/explore/saved/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'POST',
        data: {
          name,
          dataset: 'users',
          projects,
          environment: environments,
          statsPeriod: datetime.period ?? undefined,
          start: datetime.start ?? undefined,
          end: datetime.end ?? undefined,
          starred: starred ?? true,
          query: [{fields: [], mode: Mode.SAMPLES, query, orderby: sort}],
        },
      });
    },
  });

  return (
    <Button
      onClick={() =>
        openSaveQueryModal({
          organization,
          traceItemDataset: TraceItemDataset.SESSIONS,
          saveQuery: async variables => {
            const response = await saveQuery(variables);
            invalidateSavedQueries();
            return response;
          },
        })
      }
    >
      {t('Save as')}
    </Button>
  );
}
