import {useQuery} from '@tanstack/react-query';

import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {DiscoverDatasets} from 'sentry/utils/discover/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Referrer} from 'sentry/views/classifiers/constants';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getHasResultQuery} from 'sentry/views/classifiers/utils';

import {useClassifierOutput} from './useClassifierOutput';
import {useClassifierPageFilters} from './useClassifierPageFilters';

export const CONVERSATION_COUNT_FIELD = 'count_unique(gen_ai.conversation.id)';
export const USER_COUNT_FIELD = 'count_unique(user)';

export function useClassifiedCounts(classifier: TelemetryClassifier) {
  const organization = useOrganization();
  const selection = useClassifierPageFilters(classifier);
  const {resultQuery} = useClassifierOutput(classifier);

  const conversationResultField = `count_unique_if(\`${resultQuery}\`,gen_ai.conversation.id)`;
  const userResultField = `count_unique_if(\`${resultQuery}\`,user)`;

  return useQuery({
    ...apiOptions.as<{data: Array<Record<string, number | null | undefined>>}>()(
      '/organizations/$organizationIdOrSlug/events/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          dataset: DiscoverDatasets.ENRICHMENT_ATTRIBUTES,
          field: [
            CONVERSATION_COUNT_FIELD,
            USER_COUNT_FIELD,
            conversationResultField,
            userResultField,
          ],
          query: getHasResultQuery(classifier.resultAttribute),
          project: [Number(classifier.projectId)],
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
          referrer: Referrer.DETAIL_CONVERSATION_COUNT,
        },
        staleTime: 60_000,
      }
    ),
    select: response => {
      const row = response.json.data[0];
      return {
        conversations: {
          count: row?.[conversationResultField] ?? 0,
          total: row?.[CONVERSATION_COUNT_FIELD] ?? 0,
        },
        users: {count: row?.[userResultField] ?? 0, total: row?.[USER_COUNT_FIELD] ?? 0},
      };
    },
  });
}
