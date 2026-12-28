import {parseAsNativeArrayOf, parseAsString} from 'nuqs';

/**
 * A repeated-key list that keeps blank values, for params where an empty
 * string is meaningful (e.g. a blank group by).
 */
export const parseAsRawList = parseAsNativeArrayOf(parseAsString);
