// eslint-disable-next-line import/no-nodejs-modules
import fs from 'node:fs';
// eslint-disable-next-line import/no-nodejs-modules
import path from 'node:path';

import {ATTRIBUTE_SEARCH_METADATA as CONVENTIONS_METADATA} from '@sentry/conventions/attributes/search';

import {getFieldDefinition} from 'sentry/utils/fields';

import descriptions from './attributeSearchDescriptions.generated.json';
import eagerDescriptions from './attributeSearchEagerDescriptions.generated.json';
import encoded from './attributeSearchMetadata.generated.json';
import {
  decodeAttributeSearchMetadata,
  encodeAttributeSearchMetadata,
  type EncodedAttributeSearchMetadata,
} from './attributeSearchMetadataEncoding';

const expectedDescriptions = Object.fromEntries(
  Object.entries(CONVENTIONS_METADATA).map(([key, {brief}]) => [key, brief])
);
// Search types that are not trace items read descriptions while rendering (the
// issue details search bar does on mount), so theirs stay in the main bundle.
const EAGER_TYPES = ['event', 'replay', 'replay_click', 'feedback', 'uptime'] as const;
const eagerKeys = new Set(
  Object.keys(CONVENTIONS_METADATA).filter(key =>
    EAGER_TYPES.some(type => {
      const definition = getFieldDefinition(key, type);
      return definition && Object.getOwnPropertyDescriptor(definition, 'desc')?.get;
    })
  )
);
const expectedEagerDescriptions = Object.fromEntries(
  Object.entries(expectedDescriptions).filter(([key]) => eagerKeys.has(key))
);
const expectedMetadata = Object.fromEntries(
  Object.entries(CONVENTIONS_METADATA).map(([key, {brief: _brief, ...metadata}]) => [
    key,
    metadata,
  ])
);

// Regenerate the files after bumping @sentry/conventions:
// UPDATE_ATTRIBUTE_SEARCH_METADATA=1 CI=true pnpm jest static/app/utils/fields/attributeSearchMetadata.generated.spec.tsx
if (process.env.UPDATE_ATTRIBUTE_SEARCH_METADATA) {
  fs.writeFileSync(
    path.join(__dirname, 'attributeSearchMetadata.generated.json'),
    `${JSON.stringify(encodeAttributeSearchMetadata(expectedMetadata))}\n`
  );
  fs.writeFileSync(
    path.join(__dirname, 'attributeSearchDescriptions.generated.json'),
    `${JSON.stringify(expectedDescriptions)}\n`
  );
  fs.writeFileSync(
    path.join(__dirname, 'attributeSearchEagerDescriptions.generated.json'),
    `${JSON.stringify(expectedEagerDescriptions)}\n`
  );
}

describe('generated attribute search metadata', () => {
  it('matches @sentry/conventions without the descriptions', () => {
    expect(
      decodeAttributeSearchMetadata(encoded as EncodedAttributeSearchMetadata)
    ).toEqual(expectedMetadata);
  });

  it('matches the @sentry/conventions descriptions', () => {
    expect(descriptions).toEqual(expectedDescriptions);
  });

  it('keeps the descriptions of event, replay, feedback and uptime fields eager', () => {
    expect(eagerDescriptions).toEqual(expectedEagerDescriptions);
  });

  it('round-trips through the encoding', () => {
    expect(
      decodeAttributeSearchMetadata(encodeAttributeSearchMetadata(expectedMetadata))
    ).toEqual(expectedMetadata);
  });
});
