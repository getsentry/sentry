import type {Tag, TagCollection} from 'sentry/types/group';

import {FieldKey} from './fields/fieldKey';
import {FieldKind} from './fields/types';

export function compareTagsByKey(a: Tag, b: Tag) {
  return a.key < b.key ? -1 : a.key > b.key ? 1 : 0;
}

export function compareTagsByTotalValuesDescThenKey(a: Tag, b: Tag) {
  if (a.totalValues !== b.totalValues) {
    if (a.totalValues === undefined) {
      return -1;
    }
    if (b.totalValues === undefined) {
      return 1;
    }
    return b.totalValues - a.totalValues;
  }
  return compareTagsByKey(a, b);
}

export const getHasTag = (tags: TagCollection) => ({
  key: FieldKey.HAS,
  name: 'Has property',
  values: Object.keys(tags).sort((a, b) => {
    return a.toLowerCase().localeCompare(b.toLowerCase());
  }),
  predefined: true,
  kind: FieldKind.FIELD,
});
