import {useCallback, useMemo} from 'react';

import type {FunctionArgument} from 'sentry/components/arithmeticBuilder/types';
import type {GetTagValues} from 'sentry/components/searchQueryBuilder';
import type {TagCollection} from 'sentry/types/group';
import type {TraceItemDataset} from 'sentry/types/traceItem';
import {
  ALLOWED_EXPLORE_EQUATION_AGGREGATES,
  getExploreEquationFieldDefinition,
} from 'sentry/utils/fields';
import type {FieldDefinition} from 'sentry/utils/fields/types';
import {FieldKind} from 'sentry/utils/fields/types';

import {useExploreSuggestedAttribute} from './useExploreSuggestedAttribute';
import {useGetTraceItemAttributeValues} from './useGetTraceItemAttributeValues';

function traceItemTagsToFunctionArguments(
  numberTags: TagCollection,
  stringTags: TagCollection,
  booleanTags: TagCollection
): FunctionArgument[] {
  return [
    ...Object.entries(numberTags).map(([key, tag]) => ({
      kind: FieldKind.MEASUREMENT,
      name: key,
      label: tag.name,
    })),
    ...Object.entries(stringTags).map(([key, tag]) => ({
      kind: FieldKind.TAG,
      name: key,
      label: tag.name,
    })),
    ...Object.entries(booleanTags).map(([key, tag]) => ({
      kind: FieldKind.BOOLEAN,
      name: key,
      label: tag.name,
    })),
  ];
}

interface UseExploreEquationBuilderConfigOptions {
  booleanTags: TagCollection;
  numberTags: TagCollection;
  stringTags: TagCollection;
  traceItemType: TraceItemDataset;
}

interface ExploreEquationBuilderConfig {
  aggregations: string[];
  functionArguments: FunctionArgument[];
  getFieldDefinition: (
    key: string,
    attributeTexts?: readonly string[]
  ) => FieldDefinition | null;
  getFilterTagValues: GetTagValues;
  getSuggestedKey: (key: string) => string | null;
}

export function useExploreEquationBuilderConfig({
  traceItemType,
  numberTags,
  stringTags,
  booleanTags,
}: UseExploreEquationBuilderConfigOptions): ExploreEquationBuilderConfig {
  const functionArguments = useMemo(
    () => traceItemTagsToFunctionArguments(numberTags, stringTags, booleanTags),
    [booleanTags, numberTags, stringTags]
  );

  const getFieldDefinition = useCallback(
    (key: string, attributeTexts?: readonly string[]) => {
      const tag = numberTags[key] ?? stringTags[key] ?? booleanTags[key];
      return getExploreEquationFieldDefinition(key, tag?.kind, attributeTexts);
    },
    [booleanTags, numberTags, stringTags]
  );

  const getSuggestedKey = useExploreSuggestedAttribute({
    numberAttributes: numberTags,
    stringAttributes: stringTags,
    booleanAttributes: booleanTags,
  });

  const getFilterTagValues = useGetTraceItemAttributeValues({
    traceItemType,
    type: 'string',
  });

  return {
    aggregations: ALLOWED_EXPLORE_EQUATION_AGGREGATES,
    functionArguments,
    getFieldDefinition,
    getSuggestedKey,
    getFilterTagValues,
  };
}
