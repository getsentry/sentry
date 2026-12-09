import {mutationOptions, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';
import type {User} from 'sentry/types/user';

import {apiOptions} from './api/apiOptions';
import {getApiUrl} from './api/getApiUrl';
import {fetchMutation} from './queryClient';
import {removeBodyTheme} from './removeBodyTheme';
type UpdateUserOptionsVariables = Partial<User['options']>;

/**
 * Mutation options for saving user options. Pass them to `useMutation`, or to
 * `AutoSaveForm` as `mutationOptions`.
 */
export function useUserOptionsMutationOptions() {
  const queryClient = useQueryClient();
  return mutationOptions({
    mutationFn: (options: UpdateUserOptionsVariables) => {
      return fetchMutation<User>({
        url: getApiUrl('/users/$userId/', {path: {userId: 'me'}}),
        method: 'PUT',
        data: {options},
      });
    },
    onMutate: (options: UpdateUserOptionsVariables) => {
      // Read the store instead of the rendered user so that overlapping saves
      // build on each other's optimistic updates
      const current = ConfigStore.get('user');
      if (
        options.theme &&
        current.options.theme !== options.theme &&
        options.theme !== 'system'
      ) {
        ConfigStore.set('theme', options.theme);
        removeBodyTheme();
      }
      // Keep keys the user didn't have yet so a rollback clears them too
      const previous = Object.fromEntries(
        Object.keys(options).map(key => [
          key,
          current.options[key as keyof User['options']],
        ])
      ) as UpdateUserOptionsVariables;
      ConfigStore.set('user', {
        ...current,
        options: {
          ...current.options,
          // An undefined option leaves the current value alone
          ...Object.fromEntries(
            Object.entries(options).filter(([, value]) => value !== undefined)
          ),
        },
      });
      return {previous};
    },
    onSuccess: () => {
      // Pages that fetch the user, like account settings, would otherwise keep
      // showing the old preferences
      queryClient.invalidateQueries(
        apiOptions.queryFilter('/users/$userId/', {path: {userId: 'me'}})
      );
    },
    onError: (_error, _options, context) => {
      if (context) {
        // Roll back only the failed keys, so other saves made meanwhile survive
        const current = ConfigStore.get('user');
        ConfigStore.set('user', {
          ...current,
          options: {...current.options, ...context.previous},
        });
      }
      toast.error('Failed to save user preference');
    },
  });
}
