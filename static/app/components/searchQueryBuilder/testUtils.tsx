/**
 * Setup and helpers shared by the SearchQueryBuilder spec files (index*.spec.tsx).
 */

import type {ComponentProps} from 'react';
import {destroyAnnouncer} from '@react-aria/live-announcer';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {screen} from 'sentry-test/reactTestingLibrary';

import type {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';
import type {TagCollection} from 'sentry/types/group';
import {FieldKey} from 'sentry/utils/fields/fieldKey';
import {FieldKind} from 'sentry/utils/fields/types';
import {getHasTag} from 'sentry/utils/tag';

import type {FilterKeySection} from './types';

export const FILTER_KEYS: TagCollection = {
  [FieldKey.AGE]: {key: FieldKey.AGE, name: 'Age', kind: FieldKind.FIELD},
  [FieldKey.ASSIGNED]: {
    key: FieldKey.ASSIGNED,
    name: 'Assigned To',
    kind: FieldKind.FIELD,
    predefined: true,
    values: [
      {
        title: 'Suggested',
        type: 'header',
        icon: null,
        children: [{value: 'me'}, {value: 'unassigned'}],
      },
      {
        title: 'All',
        type: 'header',
        icon: null,
        children: [{value: 'person1@sentry.io'}, {value: 'person2@sentry.io'}],
      },
    ],
  },
  [FieldKey.BROWSER_NAME]: {
    key: FieldKey.BROWSER_NAME,
    name: 'Browser Name',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['Chrome', 'Firefox', 'Safari', 'Edge'],
  },
  [FieldKey.IS]: {
    key: FieldKey.IS,
    name: 'is',
    predefined: true,
    values: ['resolved', 'unresolved', 'ignored'],
  },
  [FieldKey.TIMES_SEEN]: {
    key: FieldKey.TIMES_SEEN,
    name: 'timesSeen',
    kind: FieldKind.FIELD,
  },
  [FieldKey.DEVICE]: {
    key: 'device',
    name: 'Device',
    kind: FieldKind.FIELD,
    predefined: false,
  },
  message: {
    key: 'message',
    name: 'Message',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['[Filtered]'],
  },
  custom_tag_name: {key: 'custom_tag_name', name: 'Custom_Tag_Name'},
  uncategorized_tag: {key: 'uncategorized_tag', name: 'uncategorized_tag'},
  'tags[foo,string]': {key: 'tags[foo,string]', name: 'foo', kind: FieldKind.TAG},
  'tags[bar,number]': {key: 'tags[bar,number]', name: 'bar', kind: FieldKind.MEASUREMENT},
  [FieldKey.RELEASE_VERSION]: {
    key: FieldKey.RELEASE_VERSION,
    name: 'Release Version',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['1.0.0', '2.0.0'],
  },
};

const FILTER_KEY_SECTIONS: FilterKeySection[] = [
  {
    value: FieldKind.FIELD,
    label: 'Category 1',
    children: [
      FieldKey.AGE,
      FieldKey.ASSIGNED,
      FieldKey.BROWSER_NAME,
      FieldKey.IS,
      FieldKey.TIMES_SEEN,
    ],
  },
  {value: FieldKind.TAG, label: 'Category 2', children: ['custom_tag_name']},
];

export const numberOperatorConversionOrganization = OrganizationFixture({
  features: ['search-query-builder-number-operator-conversion'],
});

export function getLastInput() {
  const input = screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1);

  expect(input).toBeInTheDocument();

  return input!;
}

export function makeDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(next => {
    resolve = next;
  });

  return {promise, resolve};
}

export const defaultProps: ComponentProps<typeof SearchQueryBuilder> = {
  getTagValues: jest.fn(() => Promise.resolve([])),
  initialQuery: '',
  filterKeySections: FILTER_KEY_SECTIONS,
  filterKeys: {...FILTER_KEYS, has: getHasTag(FILTER_KEYS)},
  label: 'Query Builder',
  searchSource: '',
};

export function prepareSearchQueryBuilderTest() {
  // `useDimensions` is used to hide things when the component is too small, so we need to mock a large width
  Object.defineProperty(Element.prototype, 'clientWidth', {value: 1000});

  // Combobox announcements will pollute the test output if we don't clear them
  destroyAnnouncer();

  MockApiClient.clearMockResponses();

  MockApiClient.addMockResponse({
    url: '/organizations/org-slug/recent-searches/',
    method: 'POST',
  });
}
