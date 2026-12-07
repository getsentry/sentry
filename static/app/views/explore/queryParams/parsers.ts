import {parseAsStringEnum} from 'nuqs';

import {parseAsStringArray} from 'sentry/utils/url/parseAsStringArray';

import {Mode} from './mode';

export const parseAsMode = parseAsStringEnum<Mode>(Object.values(Mode));

export {parseAsStringArray as parseAsFieldList};
