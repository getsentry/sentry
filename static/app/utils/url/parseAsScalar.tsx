import {createParser} from 'nuqs';

/**
 * A string param where a blank value means absent, matching `decodeScalar`.
 */
export const parseAsScalar = createParser({
  parse: value => value || null,
  serialize: String,
});
