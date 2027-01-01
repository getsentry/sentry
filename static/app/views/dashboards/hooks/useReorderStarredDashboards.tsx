import {useMutation, useQueryClient} from '@tanstack/react-query';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {DashboardListItem} from 'sentry/views/dashboards/types';

import {
  getStarredDashboardsQueryKey,
  replaceStarredDashboards,
} from './useGetStarredDashboards';

export function useReorderStarredDashboards() {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const queryKey = getStarredDashboardsQueryKey(organization);

  const {mutate} = useMutation({
    mutationFn: (dashboards: DashboardListItem[]) =>
      fetchMutation({
        url: getApiUrl('/organizations/$organizationIdOrSlug/dashboards/starred/order/', {
          path: {organizationIdOrSlug: organization.slug},
        }),
        method: 'PUT',
        data: {dashboard_ids: dashboards.map(dashboard => dashboard.id)},
      }),
    onMutate: async dashboards => {
      // A page that is still loading would overwrite the new order.
      await queryClient.cancelQueries({queryKey});
      queryClient.setQueryData(queryKey, prev =>
        prev ? replaceStarredDashboards(prev, dashboards) : prev
      );
    },
    onSettled: () => {
      queryClient.invalidateQueries({queryKey});
    },
  });

  return mutate;
}
