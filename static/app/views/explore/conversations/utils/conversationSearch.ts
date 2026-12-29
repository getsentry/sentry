import type {useSpanSearchQueryBuilderProps} from 'sentry/components/performance/spanSearchQueryBuilder';
import type {GetTagValues} from 'sentry/components/searchQueryBuilder';
import {t} from 'sentry/locale';
import type {TagCollection} from 'sentry/types/group';
import {FieldKind, FieldValueType, type FieldDefinition} from 'sentry/utils/fields';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {ENRICHMENT_ATTRIBUTE_PREFIX} from 'sentry/views/classifiers/constants';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getResultAttributeKey} from 'sentry/views/classifiers/utils';
import {CONVERSATION_FIELDS} from 'sentry/views/explore/conversations/hooks/useConversations';

type SpanSearchProviderProps = ReturnType<
  typeof useSpanSearchQueryBuilderProps
>['spanSearchQueryBuilderProviderProps'];

const CONVERSATION_FIELD_DEFINITIONS: Record<string, FieldDefinition> =
  Object.fromEntries(
    Object.values(CONVERSATION_FIELDS).map(({key, valueType, description}) => [
      key,
      {kind: FieldKind.FIELD, valueType, desc: description},
    ])
  );

const CONVERSATION_FILTER_KEYS: TagCollection = Object.fromEntries(
  Object.values(CONVERSATION_FIELDS).map(({key}) => [
    key,
    {key, name: key, kind: FieldKind.MEASUREMENT},
  ])
);

// Conversation fields mirror the columns of the conversations table, so they
// are surfaced above raw span attributes that happen to match the input more
// literally (e.g. `toolca` matching `ai.toolCall.args`).
const CONVERSATION_PRIORITIZED_FILTER_KEYS = Object.keys(CONVERSATION_FILTER_KEYS);

export const CONVERSATION_SEARCH_PLACEHOLDER = t(
  'Search by conversation ID, user, model, or message'
);

export const CONVERSATION_SEARCH_QUERY_BUILDER_PROPS = {
  disableRecentSearches: true,
  replaceRawSearchKeys: ['gen_ai.conversation.id', 'gen_ai.input.messages'],
  matchKeySuggestions: [
    {key: 'gen_ai.conversation.id', valuePattern: /^[0-9a-fA-F]{8,32}$/},
    {key: 'gen_ai.conversation.id', valuePattern: /^resp_/},
    {key: 'trace', valuePattern: /^[0-9a-fA-F]{32}$/},
    {key: 'id', valuePattern: /^[0-9a-fA-F]{16}$/},
  ],
};

/**
 * Whether the search uses fields that exist on conversations but not on spans.
 */
export function hasConversationOnlyFilter(query: string) {
  return new MutableSearch(query)
    .getFilterKeys()
    .map(key => key.replace(/^!/, ''))
    .some(
      key =>
        key.startsWith('conversation.') || key.startsWith(ENRICHMENT_ATTRIBUTE_PREFIX)
    );
}

export function withConversationFields(
  providerProps: SpanSearchProviderProps,
  classifiers: TelemetryClassifier[] = []
) {
  // Value counts are span-level and can imply conversation results that the
  // list will not return. Strip them for conversation autocomplete.
  const getTagValuesWithoutCounts: GetTagValues = async params => {
    const values = await providerProps.getTagValues(params);
    return values.map(value =>
      typeof value === 'string' ? value : {value: value.value}
    );
  };

  const classifierFilterKeys: TagCollection = {};
  const fieldDefinitions = {...CONVERSATION_FIELD_DEFINITIONS};
  for (const {name, outputType, resultAttribute} of classifiers) {
    // The API can only filter by true/false results so far.
    if (outputType !== 'binary') {
      continue;
    }
    const key = getResultAttributeKey(resultAttribute);
    classifierFilterKeys[key] = {
      key,
      name: key,
      kind: FieldKind.FIELD,
      // The search bar suggests "True" and "False" by default, but the API only accepts lowercase.
      values: ['true', 'false'],
    };
    fieldDefinitions[key] = {
      kind: FieldKind.FIELD,
      valueType: FieldValueType.BOOLEAN,
      desc: t('Whether the conversation matches the "%s" classifier.', name),
    };
  }
  const classifierKeys = Object.keys(classifierFilterKeys);

  const {fieldDefinitionGetter} = providerProps;
  return {
    ...providerProps,
    filterKeys: {
      ...providerProps.filterKeys,
      ...CONVERSATION_FILTER_KEYS,
      ...classifierFilterKeys,
    },
    filterKeySections: [
      {
        value: 'conversation',
        label: t('Conversation'),
        children: CONVERSATION_PRIORITIZED_FILTER_KEYS,
      },
      ...(classifierKeys.length
        ? [{value: 'classifiers', label: t('Classifiers'), children: classifierKeys}]
        : []),
      ...providerProps.filterKeySections,
    ],
    prioritizedFilterKeys: [...CONVERSATION_PRIORITIZED_FILTER_KEYS, ...classifierKeys],
    fieldDefinitionGetter: (key: string, options?: {kind?: FieldKind}) =>
      fieldDefinitions[key] ?? fieldDefinitionGetter(key, options),
    getTagValues: getTagValuesWithoutCounts,
  };
}
