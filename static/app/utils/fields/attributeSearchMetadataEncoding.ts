import type {
  AttributeSearchMetadata as ConventionsAttributeSearchMetadata,
  AttributeSearchType,
} from '@sentry/conventions/attributes/search';

/**
 * `@sentry/conventions` search metadata without the descriptions, which load on
 * demand through `attributeSearchDescriptions`.
 */
export type AttributeSearchMetadata = Omit<ConventionsAttributeSearchMetadata, 'brief'>;

/**
 * `type`, or `[type, chain, flags, canonicalName]` with trailing defaults dropped.
 * `type` indexes ATTRIBUTE_SEARCH_TYPES, `chain` indexes `chains` (-1 is `[key]`),
 * and `canonicalName` defaults to the key.
 */
type EncodedAttribute = number | Array<number | string>;

export interface EncodedAttributeSearchMetadata {
  attributes: Record<string, EncodedAttribute>;
  chains: string[][];
}

const ATTRIBUTE_SEARCH_TYPES: AttributeSearchType[] = [
  'string',
  'integer',
  'double',
  'boolean',
  'string[]',
  'integer[]',
  'double[]',
  'boolean[]',
  'any',
  'byte',
  'currency',
  'millisecond',
  'second',
  'percentage',
];

const INTERNAL_FLAG = 1;
const DEPRECATED_FLAG = 2;

export function encodeAttributeSearchMetadata(
  metadata: Record<string, AttributeSearchMetadata>
): EncodedAttributeSearchMetadata {
  const chains: string[][] = [];
  const chainIndexes = new Map<string, number>();
  const attributes: Record<string, EncodedAttribute> = {};

  for (const [
    key,
    {canonicalName, deprecated, deprecationChain, internal, type},
  ] of Object.entries(metadata)) {
    const typeIndex = ATTRIBUTE_SEARCH_TYPES.indexOf(type);
    if (typeIndex === -1) {
      throw new Error(`Unknown attribute search type: ${type}`);
    }

    let chainIndex = -1;
    if (deprecationChain.length !== 1 || deprecationChain[0] !== key) {
      const chainKey = deprecationChain.join('\n');
      chainIndex = chainIndexes.get(chainKey) ?? chains.push([...deprecationChain]) - 1;
      chainIndexes.set(chainKey, chainIndex);
    }

    const flags = (internal ? INTERNAL_FLAG : 0) | (deprecated ? DEPRECATED_FLAG : 0);
    if (canonicalName !== key) {
      attributes[key] = [typeIndex, chainIndex, flags, canonicalName];
    } else if (flags) {
      attributes[key] = [typeIndex, chainIndex, flags];
    } else if (chainIndex >= 0) {
      attributes[key] = [typeIndex, chainIndex];
    } else {
      attributes[key] = typeIndex;
    }
  }

  return {attributes, chains};
}

export function decodeAttributeSearchMetadata({
  attributes,
  chains,
}: EncodedAttributeSearchMetadata): Record<string, AttributeSearchMetadata> {
  const metadata: Record<string, AttributeSearchMetadata> = {};

  for (const [key, encoded] of Object.entries(attributes)) {
    const [typeIndex, chainIndex = -1, flags = 0, canonicalName = key] = (
      typeof encoded === 'number' ? [encoded] : encoded
    ) as [type: number, chain?: number, flags?: number, canonicalName?: string];

    metadata[key] = {
      canonicalName: canonicalName as AttributeSearchMetadata['canonicalName'],
      type: ATTRIBUTE_SEARCH_TYPES[typeIndex]!,
      ...(flags & INTERNAL_FLAG ? {internal: true} : {}),
      ...(flags & DEPRECATED_FLAG ? {deprecated: true} : {}),
      deprecationChain: chainIndex === -1 ? [key] : chains[chainIndex]!,
    };
  }

  return metadata;
}
