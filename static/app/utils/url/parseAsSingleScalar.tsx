import {createMultiParser} from 'nuqs';

/**
 * A string param that's ignored when it's blank or repeated.
 */
export const parseAsSingleScalar = createMultiParser({
  parse: values => (values.length === 1 && values[0] ? values[0] : null),
  serialize: (value: string) => [value],
});
