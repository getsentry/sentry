import encodedMetadata from './attributeSearchMetadata.generated.json';
import {
  decodeAttributeSearchMetadata,
  type AttributeSearchMetadata,
  type EncodedAttributeSearchMetadata,
} from './attributeSearchMetadataEncoding';

/**
 * Mirrors `ATTRIBUTE_SEARCH_METADATA` from `@sentry/conventions/attributes/search`
 * minus the descriptions. Importing the package's map pulls ~225 KB into every
 * page, so read it from here instead.
 */
export const ATTRIBUTE_SEARCH_METADATA: Record<string, AttributeSearchMetadata> =
  decodeAttributeSearchMetadata(encodedMetadata as EncodedAttributeSearchMetadata);

export function getAttributeSearchMetadata(
  key: string
): AttributeSearchMetadata | undefined {
  return Object.hasOwn(ATTRIBUTE_SEARCH_METADATA, key)
    ? ATTRIBUTE_SEARCH_METADATA[key]
    : undefined;
}
