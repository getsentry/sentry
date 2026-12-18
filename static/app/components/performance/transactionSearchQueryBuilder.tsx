import {useCallback, useEffect, useMemo} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {
  MAX_ORGANIZATION_TAGS,
  organizationTagValuesApiOptions,
} from 'sentry/actionCreators/tags';
import {
  STATIC_FIELD_TAGS_WITHOUT_ERROR_FIELDS,
  STATIC_SEMVER_TAGS,
  STATIC_SPAN_TAGS,
} from 'sentry/components/events/searchBarFieldConstants';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';
import type {GetTagValues} from 'sentry/components/searchQueryBuilder';
import type {CallbackSearchState} from 'sentry/components/searchQueryBuilder/types';
import {t} from 'sentry/locale';
import type {PageFilters} from 'sentry/types/core';
import {SavedSearchType, type Tag, type TagCollection} from 'sentry/types/group';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {
  ALL_INSIGHTS_FILTER_KEY_SECTIONS,
  isAggregateField,
  isMeasurement,
} from 'sentry/utils/discover/fields';
import {DEVICE_CLASS_TAG_VALUES, isDeviceClass} from 'sentry/utils/fields';
import {FieldKind} from 'sentry/utils/fields/types';
import {getMeasurements} from 'sentry/utils/measurements/measurements';
import {getHasTag} from 'sentry/utils/tag';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useGlobalAlerts} from 'sentry/views/app/globalAlerts';

interface TransactionSearchQueryBuilderProps {
  initialQuery: string;
  searchSource: string;
  disallowFreeText?: boolean;
  onSearch?: (query: string, state: CallbackSearchState) => void;
  projects?: PageFilters['projects'] | readonly number[];
}

export function TransactionSearchQueryBuilder({
  initialQuery,
  searchSource,
  onSearch,
  projects,
  disallowFreeText = true,
}: TransactionSearchQueryBuilderProps) {
  const {slug: orgSlug} = useOrganization();
  const {selection} = usePageFilters();
  const queryClient = useQueryClient();
  const {addAlert} = useGlobalAlerts();

  const {data: organizationTags, isError} = useQuery({
    ...apiOptions.as<Tag[]>()('/organizations/$organizationIdOrSlug/tags/', {
      path: {organizationIdOrSlug: orgSlug},
      query: {
        ...normalizeDateTimeParams(selection.datetime),
        project: selection.projects.map(String),
        use_cache: '1',
      },
      staleTime: 5 * 60_000,
    }),
    retry: false,
  });

  const tagCount = organizationTags?.length ?? 0;
  useEffect(() => {
    if (isError) {
      toast.error(t('Unable to load tags'));
    } else if (tagCount > MAX_ORGANIZATION_TAGS) {
      addAlert({
        message: t('You have too many unique tags and some have been truncated'),
        variant: 'warning',
      });
    }
  }, [addAlert, isError, tagCount]);

  const tags = useMemo<TagCollection>(
    () =>
      Object.fromEntries(
        (organizationTags ?? [])
          .slice(0, MAX_ORGANIZATION_TAGS)
          .map(tag => [tag.key, {values: [], ...tag}])
      ),
    [organizationTags]
  );

  const filterTags = useMemo(() => {
    const measurements = getMeasurements();

    const combinedTags: TagCollection = {
      ...STATIC_SPAN_TAGS,
      ...STATIC_FIELD_TAGS_WITHOUT_ERROR_FIELDS,
      ...STATIC_SEMVER_TAGS,
      ...measurements,
      ...tags,
    };

    combinedTags['request.method'] = {
      key: 'request.method',
      name: 'request.method',
      kind: FieldKind.FIELD,
    };

    combinedTags.has = getHasTag(combinedTags);
    return combinedTags;
  }, [tags]);

  const filterKeySections = useMemo(
    () => [
      ...ALL_INSIGHTS_FILTER_KEY_SECTIONS,
      {value: 'custom_fields', label: 'Custom Tags', children: Object.keys(tags)},
    ],
    [tags]
  );

  // This is adapted from the `getEventFieldValues` function in `events/searchBar.tsx`
  const getTransactionFilterTagValues = useCallback<GetTagValues>(
    async ({tag, searchQuery}) => {
      if (isAggregateField(tag.key) || isMeasurement(tag.key)) {
        // We can't really auto suggest values for aggregate fields
        // or measurements, so we simply don't
        return Promise.resolve([]);
      }
      //
      // device.class is stored as "numbers" in snuba, but we want to suggest high, medium,
      // and low search filter values because discover maps device.class to these values.
      if (isDeviceClass(tag.key)) {
        return Promise.resolve(DEVICE_CLASS_TAG_VALUES);
      }

      try {
        const {json: results} = await queryClient.fetchQuery({
          ...organizationTagValuesApiOptions({
            orgSlug,
            tagKey: tag.key,
            search: searchQuery,
            projectIds: (projects ?? selection.projects).map(String),
            includeTransactions: true,
            sort: '-count',
            endpointParams: normalizeDateTimeParams(selection.datetime),
          }),
          retry: false,
        });

        return results.filter(({name}) => defined(name)).map(({name}) => name);
      } catch (e) {
        throw new Error(`Unable to fetch event field values: ${e}`);
      }
    },
    [orgSlug, projects, queryClient, selection.datetime, selection.projects]
  );

  return (
    <SearchQueryBuilder
      placeholder={t('Search for events, users, tags, and more')}
      filterKeys={filterTags}
      initialQuery={initialQuery}
      onSearch={onSearch}
      searchSource={searchSource}
      filterKeySections={filterKeySections}
      getTagValues={getTransactionFilterTagValues}
      disallowFreeText={disallowFreeText}
      disallowUnsupportedFilters
      recentSearches={SavedSearchType.EVENT}
    />
  );
}
