import {useCallback, useMemo} from 'react';

import {useCaseInsensitivity} from 'sentry/components/searchQueryBuilder/hooks';
import {CROSS_ATTRIBUTE_KEY} from 'sentry/components/searchSyntax/tokens';
import type {TagCollection} from 'sentry/types/group';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {FieldKind} from 'sentry/utils/fields/types';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useOrganization} from 'sentry/utils/useOrganization';
import {usePrevious} from 'sentry/utils/usePrevious';
import {prettifyAttributeName} from 'sentry/views/explore/components/traceItemAttributes/utils';
import {
  useTraceItemSearchQueryBuilderProps,
  type TraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {
  useQueryParamsFields,
  useQueryParamsSearch,
  useSetQueryParams,
} from 'sentry/views/explore/queryParams/context';
import {findSuggestedColumns} from 'sentry/views/explore/utils';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';

import {HiddenLogSearchFields} from './constants';

export function useLogsSearchQueryBuilderProps({
  attributeKeyQuery,
  attributeQuery,
  arrayAttributes = {},
  arraySecondaryAliases = {},
  booleanAttributes,
  booleanSecondaryAliases,
  numberAttributes,
  stringAttributes,
  numberSecondaryAliases,
  stringSecondaryAliases,
  validatedSearchQueryData,
}: {
  booleanAttributes: TagCollection;
  booleanSecondaryAliases: TagCollection;
  numberAttributes: TagCollection;
  numberSecondaryAliases: TagCollection;
  stringAttributes: TagCollection;
  stringSecondaryAliases: TagCollection;
  arrayAttributes?: TagCollection;
  arraySecondaryAliases?: TagCollection;
  attributeKeyQuery?: string;
  attributeQuery?: string;
  validatedSearchQueryData?: EventValidationData;
}) {
  const organization = useOrganization();
  const supportsArrays = organization.features.includes('trace-item-array-query-support');
  const hasCrossAttributeSearch = organization.features.includes(
    'ourlogs-cross-attribute-searches'
  );
  const logsSearch = useQueryParamsSearch();
  const oldLogsSearch = usePrevious(logsSearch);
  const fields = useQueryParamsFields();
  const setQueryParams = useSetQueryParams();
  const [caseInsensitive, setCaseInsensitive] = useCaseInsensitivity();

  const {
    validatedArrayAttributes,
    validatedBooleanAttributes,
    validatedNumberAttributes,
    validatedStringAttributes,
    invalidFilterKeys,
  } = useMemo(() => {
    const localInvalidFilterKeys: string[] = [];
    const localArrayAttributes = supportsArrays ? {...arrayAttributes} : {};
    const localBooleanAttributes = {...booleanAttributes};
    const localNumberAttributes = {...numberAttributes};
    const localStringAttributes = {...stringAttributes};

    if (validatedSearchQueryData?.query.fields.length) {
      for (const item of validatedSearchQueryData.query.fields) {
        // events/validate reports * as a valid string field, but it isn't an attribute
        if (item.name === CROSS_ATTRIBUTE_KEY) {
          continue;
        }

        if (item.valid) {
          if (item.attrType === 'boolean' && item.name) {
            localBooleanAttributes[item.name] ??= {
              key: item.name,
              name: prettifyAttributeName(item.name),
              kind: FieldKind.BOOLEAN,
            };
          }

          if (item.attrType === 'number' && item.name) {
            localNumberAttributes[item.name] ??= {
              key: item.name,
              name: prettifyAttributeName(item.name),
              kind: FieldKind.MEASUREMENT,
            };
          }

          if (item.attrType === 'string' && item.name) {
            localStringAttributes[item.name] ??= {
              key: item.name,
              name: prettifyAttributeName(item.name),
              kind: FieldKind.TAG,
            };
          }

          if (supportsArrays && item.attrType === 'array' && item.name) {
            localArrayAttributes[item.name] ??= {
              key: item.name,
              name: prettifyAttributeName(item.name),
              kind: FieldKind.ARRAY,
            };
          }

          continue;
        }

        if (item.name) {
          localInvalidFilterKeys.push(item.name);
        }
      }
    }

    return {
      validatedArrayAttributes: localArrayAttributes,
      validatedBooleanAttributes: localBooleanAttributes,
      validatedNumberAttributes: localNumberAttributes,
      validatedStringAttributes: localStringAttributes,
      invalidFilterKeys: localInvalidFilterKeys,
    };
  }, [
    arrayAttributes,
    booleanAttributes,
    numberAttributes,
    stringAttributes,
    supportsArrays,
    validatedSearchQueryData,
  ]);

  const onSearch = useCallback(
    (newQuery: string) => {
      const newSearch = new MutableSearch(newQuery);
      const suggestedColumns = findSuggestedColumns(newSearch, oldLogsSearch, {
        numberAttributes: validatedNumberAttributes,
        stringAttributes: validatedStringAttributes,
        booleanAttributes: validatedBooleanAttributes,
      });

      const existingFields = new Set(fields);
      const newColumns = suggestedColumns.filter(col => !existingFields.has(col));

      setQueryParams({
        query: newSearch.formatString(),
        fields: newColumns.length ? [...fields, ...newColumns] : undefined,
      });
    },
    [
      fields,
      oldLogsSearch,
      setQueryParams,
      validatedBooleanAttributes,
      validatedNumberAttributes,
      validatedStringAttributes,
    ]
  );

  const initialQuery = logsSearch.formatString();
  const tracesItemSearchQueryBuilderProps = useMemo<TraceItemSearchQueryBuilderProps>(
    () => ({
      initialQuery,
      searchSource: 'ourlogs',
      allowCrossAttribute: hasCrossAttributeSearch,
      onSearch,
      arrayAttributes: validatedArrayAttributes,
      booleanAttributes: validatedBooleanAttributes,
      numberAttributes: validatedNumberAttributes,
      stringAttributes: validatedStringAttributes,
      itemType: TraceItemDataset.LOGS,
      arraySecondaryAliases,
      booleanSecondaryAliases,
      numberSecondaryAliases,
      stringSecondaryAliases,
      caseInsensitive,
      onCaseInsensitiveClick: setCaseInsensitive,
      replaceRawSearchKeys: [hasCrossAttributeSearch ? CROSS_ATTRIBUTE_KEY : 'message'],
      matchKeySuggestions: [{key: 'trace', valuePattern: /^[0-9a-fA-F]{32}$/}],
      hiddenAttributeKeys: HiddenLogSearchFields,
      attributeKeyQuery,
      attributeQuery,
      invalidFilterKeys,
    }),
    [
      arraySecondaryAliases,
      attributeKeyQuery,
      attributeQuery,
      booleanSecondaryAliases,
      caseInsensitive,
      hasCrossAttributeSearch,
      initialQuery,
      numberSecondaryAliases,
      onSearch,
      setCaseInsensitive,
      stringSecondaryAliases,
      invalidFilterKeys,
      validatedArrayAttributes,
      validatedBooleanAttributes,
      validatedNumberAttributes,
      validatedStringAttributes,
    ]
  );

  const searchQueryBuilderProviderProps = useTraceItemSearchQueryBuilderProps(
    tracesItemSearchQueryBuilderProps
  );

  return {tracesItemSearchQueryBuilderProps, searchQueryBuilderProviderProps};
}
