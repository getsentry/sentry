import {getAttributeSearchDescription} from './attributeSearchDescriptions';
import type {AttributeSearchMetadata} from './attributeSearchMetadataEncoding';
import {attributeSearchTypeToFieldValueType} from './attributeSearchTypeToFieldValueType';
import {ATTRIBUTE_SEARCH_METADATA} from './getAttributeSearchMetadata';
import {
  getAttributeSearchDeprecationAliases,
  getPreferredAttributeSearchKey,
} from './getAttributeSearchSecondaryAliases';
import {FieldKind, FieldValueType, type FieldDefinition} from './types';

function getFieldDefinitionFromAttributeSearchMetadata(
  key: string,
  metadata: AttributeSearchMetadata
): FieldDefinition {
  const keywords = getAttributeSearchDeprecationAliases(key);
  const preferredKey = getPreferredAttributeSearchKey(key);
  const valueType = attributeSearchTypeToFieldValueType(metadata.type);

  return {
    kind: valueType === FieldValueType.ARRAY ? FieldKind.ARRAY : FieldKind.FIELD,
    // Descriptions load on demand: undefined until the first read has fetched them.
    get desc() {
      return getAttributeSearchDescription(key);
    },
    valueType,
    ...(keywords.length ? {keywords} : {}),
    ...(preferredKey && preferredKey !== key ? {deprecated: true} : {}),
  };
}

/**
 * Field definitions sourced from `@sentry/conventions`. Iterate this instead of
 * hand-writing desc/valueType for attributes that already live in the package.
 */
export const ATTRIBUTE_SEARCH_FIELD_DEFINITIONS: Record<string, FieldDefinition> =
  Object.fromEntries(
    Object.entries(ATTRIBUTE_SEARCH_METADATA).map(([key, metadata]) => [
      key,
      getFieldDefinitionFromAttributeSearchMetadata(key, metadata),
    ])
  );
