import type {TagCollection} from 'sentry/types/group';
import {
  ERROR_ONLY_FIELDS,
  FIELD_TAGS,
  SEMVER_TAGS,
  SPAN_OP_BREAKDOWN_FIELDS,
  TRANSACTION_ONLY_FIELDS,
} from 'sentry/utils/discover/fields';
import {FieldKind} from 'sentry/utils/fields/types';
import {omit} from 'sentry/utils/object/omit';

export const STATIC_FIELD_TAGS_SET = new Set(Object.keys(FIELD_TAGS));

export const STATIC_FIELD_TAGS = Object.entries(FIELD_TAGS).reduce<TagCollection>(
  (tags, [key, tag]) => {
    tags[key] = {...tag, kind: FieldKind.FIELD};
    return tags;
  },
  {}
);

export const STATIC_FIELD_TAGS_WITHOUT_ERROR_FIELDS = omit(
  STATIC_FIELD_TAGS,
  ERROR_ONLY_FIELDS
);
export const STATIC_FIELD_TAGS_WITHOUT_TRANSACTION_FIELDS = omit(
  STATIC_FIELD_TAGS,
  TRANSACTION_ONLY_FIELDS
);

export const STATIC_SPAN_TAGS = SPAN_OP_BREAKDOWN_FIELDS.reduce<TagCollection>(
  (tags, key) => {
    tags[key] = {key, name: key, kind: FieldKind.METRICS};
    return tags;
  },
  {}
);

export const STATIC_SEMVER_TAGS = Object.entries(SEMVER_TAGS).reduce<TagCollection>(
  (tags, [key, tag]) => {
    tags[key] = {...tag, kind: FieldKind.FIELD};
    return tags;
  },
  {}
);
