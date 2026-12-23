import {useMemo} from 'react';

import {STATIC_SEMVER_TAGS} from 'sentry/components/events/searchBarFieldConstants';
import type {SearchQueryBuilderProps} from 'sentry/components/searchQueryBuilder';
import type {CaseInsensitive} from 'sentry/components/searchQueryBuilder/hooks';
import type {CallbackSearchState} from 'sentry/components/searchQueryBuilder/types';
import type {PageFilters, PageFilterDatetime} from 'sentry/types/core';
import type {TagCollection} from 'sentry/types/group';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {type AggregationKey} from 'sentry/utils/fields';
import {FieldKind} from 'sentry/utils/fields/types';
import {useOrganization} from 'sentry/utils/useOrganization';
import {prettifyAttributeName} from 'sentry/views/explore/components/traceItemAttributes/utils';
import {
  useTraceItemSearchQueryBuilderProps,
  type TraceItemSearchQueryBuilderProps,
} from 'sentry/views/explore/components/traceItemSearchQueryBuilder';
import {useSpanItemAttributes} from 'sentry/views/explore/hooks/useTraceItemAttributes';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';
import {SpanFields} from 'sentry/views/insights/types';

export interface UseSpanSearchQueryBuilderProps {
  initialQuery: string;
  searchSource: string;
  attributeKeyQuery?: string;
  autoFocus?: boolean;
  caseInsensitive?: CaseInsensitive;
  datetime?: PageFilterDatetime;
  defaultToAskSeerOnFreeTextSearch?: SearchQueryBuilderProps['defaultToAskSeerOnFreeTextSearch'];
  disableLoadingTags?: boolean;
  disableRecentSearches?: boolean;
  disallowNegation?: boolean;
  getFilterTokenWarning?: (key: string) => React.ReactNode;
  onBlur?: (query: string, state: CallbackSearchState) => void;
  onCaseInsensitiveClick?: SearchQueryBuilderProps['onCaseInsensitiveClick'];
  onChange?: (query: string, state: CallbackSearchState) => void;
  onSearch?: (query: string, state: CallbackSearchState) => void;
  placeholder?: string;
  portalTarget?: HTMLElement | null;
  projects?: PageFilters['projects'];
  supportedAggregates?: AggregationKey[];
  useEap?: boolean;
  validatedSearchQueryData?: EventValidationData;
}
export interface SpanSearchQueryBuilderProps extends UseSpanSearchQueryBuilderProps {
  booleanAttributes: TagCollection;
  booleanSecondaryAliases: TagCollection;
  itemType: TraceItemDataset;
  numberAttributes: TagCollection;
  numberSecondaryAliases: TagCollection;
  stringAttributes: TagCollection;
  stringSecondaryAliases: TagCollection;
  arrayAttributes?: TagCollection;
  arraySecondaryAliases?: TagCollection;
}

type UseTraceItemSearchQueryBuilderPropsReturnType = ReturnType<
  typeof useTraceItemSearchQueryBuilderProps
>;

export function useSpanSearchQueryBuilderProps(props: UseSpanSearchQueryBuilderProps): {
  spanSearchQueryBuilderProps: TraceItemSearchQueryBuilderProps;
  spanSearchQueryBuilderProviderProps: UseTraceItemSearchQueryBuilderPropsReturnType;
} {
  const {attributes: spanBooleanAttributes, secondaryAliases: booleanSecondaryAliases} =
    useSpanItemAttributes({query: props.attributeKeyQuery}, 'boolean');
  const {attributes: spanNumberAttributes, secondaryAliases: numberSecondaryAliases} =
    useSpanItemAttributes({query: props.attributeKeyQuery}, 'number');
  const {attributes: spanStringAttributes, secondaryAliases: stringSecondaryAliases} =
    useSpanItemAttributes({query: props.attributeKeyQuery}, 'string');
  const {attributes: spansArrayAttributes, secondaryAliases: arraySecondaryAliases} =
    useSpanItemAttributes({query: props.attributeKeyQuery}, 'array');
  const organization = useOrganization();
  const supportsArrays = organization.features.includes('trace-item-array-query-support');

  const spanStringAttributesWithSemver = useMemo(() => {
    if (SpanFields.RELEASE in spanStringAttributes) {
      return {...spanStringAttributes, ...STATIC_SEMVER_TAGS};
    }
    return spanStringAttributes;
  }, [spanStringAttributes]);

  const {
    booleanAttributes,
    numberAttributes,
    stringAttributes,
    arrayAttributes,
    invalidFilterKeys,
  } = useMemo(() => {
    const localInvalidFilterKeys: string[] = [];
    const localBooleanAttributes = {...spanBooleanAttributes};
    const localNumberAttributes = {...spanNumberAttributes};
    const localStringAttributes = {...spanStringAttributesWithSemver};
    const localArrayAttributes = supportsArrays ? {...spansArrayAttributes} : {};

    if (props.validatedSearchQueryData?.query.fields.length) {
      for (const item of props.validatedSearchQueryData.query.fields) {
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
      booleanAttributes: localBooleanAttributes,
      numberAttributes: localNumberAttributes,
      stringAttributes: localStringAttributes,
      arrayAttributes: localArrayAttributes,
      invalidFilterKeys: localInvalidFilterKeys,
    };
  }, [
    props.validatedSearchQueryData,
    spanBooleanAttributes,
    spanNumberAttributes,
    spanStringAttributesWithSemver,
    spansArrayAttributes,
    supportsArrays,
  ]);

  const spanSearchQueryBuilderProviderProps = useTraceItemSearchQueryBuilderProps({
    ...props,
    itemType: TraceItemDataset.SPANS,
    booleanAttributes,
    booleanSecondaryAliases,
    numberAttributes,
    stringAttributes,
    arrayAttributes,
    numberSecondaryAliases,
    stringSecondaryAliases,
    arraySecondaryAliases,
    caseInsensitive: props.caseInsensitive ? true : undefined,
    onCaseInsensitiveClick: props.onCaseInsensitiveClick,
    invalidFilterKeys,
  });

  const spanSearchQueryBuilderProps: TraceItemSearchQueryBuilderProps = {
    ...props,
    itemType: TraceItemDataset.SPANS,
    booleanAttributes,
    booleanSecondaryAliases,
    numberAttributes,
    stringAttributes,
    arrayAttributes,
    numberSecondaryAliases,
    stringSecondaryAliases,
    arraySecondaryAliases,
    caseInsensitive: props.caseInsensitive ? true : undefined,
    invalidFilterKeys,
  };

  return {spanSearchQueryBuilderProps, spanSearchQueryBuilderProviderProps};
}
