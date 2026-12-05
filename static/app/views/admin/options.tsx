import {mutationOptions, type QueryClient} from '@tanstack/react-query';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

export type OptionValue = string | boolean;

/**
 * Field metadata the `/internal/options/` endpoint returns for each option.
 */
type OptionFieldMeta = {
  allowEmpty: boolean;
  disabled: boolean;
  isSet: boolean;
  required: boolean;
  disabledReason?: string | null;
};

/**
 * One option as the `/internal/options/` endpoint returns it.
 */
export type OptionResponse = {
  field: OptionFieldMeta;
  value?: OptionValue | number | null;
};

export const optionsQueryOptions = apiOptions.as<Record<string, OptionResponse>>()(
  '/internal/options/',
  {staleTime: 0}
);

/**
 * Option keys contain dots, which the form treats as nested paths.
 */
export function toFieldName(key: string) {
  return key.replaceAll('.', '_');
}

/**
 * Saves one option from its single-field form, and updates the cached options
 * so the form resets to the saved value.
 */
export function updateOptionMutationOptions(queryClient: QueryClient, key: string) {
  const fieldName = toFieldName(key);

  return mutationOptions({
    mutationFn: (data: Record<string, OptionValue>) =>
      fetchMutation({
        url: getApiUrl('/internal/options/'),
        method: 'PUT',
        data: {[key]: data[fieldName]},
      }),
    onSuccess: (_response, data) => {
      queryClient.setQueryData(optionsQueryOptions.queryKey, previous => {
        const value = data[fieldName];
        const previousOption = previous?.json[key];
        if (!previous || !previousOption || value === undefined) {
          return previous;
        }
        return {...previous, json: {...previous.json, [key]: {...previousOption, value}}};
      });
    },
  });
}
