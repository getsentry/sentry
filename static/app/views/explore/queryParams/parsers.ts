import {parseAsStringEnum} from 'nuqs';

import {parseAsScalar} from 'sentry/utils/url/parseAsScalar';

import {Mode} from './mode';

export {parseAsStringArray as parseAsFieldList} from 'sentry/utils/url/parseAsStringArray';

export const parseAsMode = parseAsStringEnum<Mode>(Object.values(Mode));

export const TAB_QUERY_PARSERS = {mode: parseAsMode, table: parseAsScalar};
