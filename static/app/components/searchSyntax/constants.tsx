import {
  FilterType,
  regexOperators,
  TermOperator,
  Token,
  wildcardOperators,
} from './tokens';

/**
 * These are the wildcard operators that can be used in the search query. We use the
 * \uf00d unicode character to isolate the wildcard operator from the rest of the string,
 * as this gives us more flexibility down the road to add more operators.
 *
 * Unicode Character: `\uf00d`
 */
export enum WildcardOperators {
  CONTAINS = '\uF00DContains\uF00D',
  STARTS_WITH = '\uF00DStartsWith\uF00D',
  ENDS_WITH = '\uF00DEndsWith\uF00D',
}

const basicOperators = [TermOperator.DEFAULT, TermOperator.NOT_EQUAL] as const;

export const comparisonOperators = [
  TermOperator.GREATER_THAN_EQUAL,
  TermOperator.LESS_THAN_EQUAL,
  TermOperator.GREATER_THAN,
  TermOperator.LESS_THAN,
  TermOperator.EQUAL,
] as const;

export const negationOperators: readonly TermOperator[] = [
  TermOperator.NOT_EQUAL,
  TermOperator.DOES_NOT_CONTAIN,
  TermOperator.DOES_NOT_START_WITH,
  TermOperator.DOES_NOT_END_WITH,
  TermOperator.DOES_NOT_MATCH,
];

/**
 * Map of certain filter types to other filter types with applicable operators
 * e.g. SpecificDate can use the operators from Date to become a Date filter.
 */
export const interchangeableFilterOperators = {
  [FilterType.SPECIFIC_DATE]: [FilterType.DATE],
  [FilterType.DATE]: [FilterType.SPECIFIC_DATE],
};

type InterchangeableFilterOperators = keyof typeof interchangeableFilterOperators;

export const isInterchangeableFilterOperator = (
  type: FilterType
): type is InterchangeableFilterOperators => {
  return type in interchangeableFilterOperators;
};

const textKeys = [
  Token.KEY_SIMPLE,
  Token.KEY_EXPLICIT_TAG,
  Token.KEY_EXPLICIT_STRING_TAG,
  Token.KEY_EXPLICIT_ARRAY_TAG,
  Token.KEY_EXPLICIT_FLAG,
  Token.KEY_EXPLICIT_STRING_FLAG,
] as const;

const arrayIncludesKeys = [Token.KEY_ARRAY_INCLUDES] as const;

/**
 * This constant-type configuration object declares how each filter type
 * operates. Including what types of keys, operators, and values it may
 * receive.
 *
 * This configuration is used to generate the discriminate Filter type that is
 * returned from the tokenFilter converter.
 */
export const filterTypeConfig = {
  [FilterType.TEXT]: {
    validKeys: textKeys,
    validOps: [...basicOperators, ...wildcardOperators, ...regexOperators],
    validValues: [Token.VALUE_TEXT],
    canNegate: true,
  },
  [FilterType.TEXT_IN]: {
    validKeys: textKeys,
    validOps: [...basicOperators, ...wildcardOperators],
    validValues: [Token.VALUE_TEXT_LIST],
    canNegate: true,
  },
  [FilterType.DATE]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_ISO_8601_DATE],
    canNegate: false,
  },
  [FilterType.SPECIFIC_DATE]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [],
    validValues: [Token.VALUE_ISO_8601_DATE],
    canNegate: false,
  },
  [FilterType.RELATIVE_DATE]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [],
    validValues: [Token.VALUE_RELATIVE_DATE],
    canNegate: false,
  },
  [FilterType.DURATION]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_DURATION],
    canNegate: true,
  },
  [FilterType.SIZE]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_SIZE],
    canNegate: true,
  },
  [FilterType.NUMERIC]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_NUMBER],
    canNegate: true,
  },
  [FilterType.NUMERIC_IN]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: basicOperators,
    validValues: [Token.VALUE_NUMBER_LIST],
    canNegate: true,
  },
  [FilterType.BOOLEAN]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: basicOperators,
    validValues: [Token.VALUE_BOOLEAN],
    canNegate: true,
  },
  [FilterType.AGGREGATE_DURATION]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_DURATION],
    canNegate: true,
  },
  [FilterType.AGGREGATE_SIZE]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_SIZE],
    canNegate: true,
  },
  [FilterType.AGGREGATE_NUMERIC]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_NUMBER],
    canNegate: true,
  },
  [FilterType.AGGREGATE_PERCENTAGE]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_PERCENTAGE],
    canNegate: true,
  },
  [FilterType.AGGREGATE_DATE]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_ISO_8601_DATE],
    canNegate: true,
  },
  [FilterType.AGGREGATE_RELATIVE_DATE]: {
    validKeys: [Token.KEY_AGGREGATE],
    validOps: [...basicOperators, ...comparisonOperators],
    validValues: [Token.VALUE_RELATIVE_DATE],
    canNegate: true,
  },
  [FilterType.HAS]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: basicOperators,
    validValues: [],
    canNegate: true,
  },
  [FilterType.IS]: {
    validKeys: [Token.KEY_SIMPLE],
    validOps: basicOperators,
    validValues: [Token.VALUE_TEXT],
    canNegate: true,
  },
  [FilterType.ARRAY_INCLUDES]: {
    validKeys: arrayIncludesKeys,
    validOps: [...basicOperators, ...regexOperators],
    validValues: [Token.VALUE_TEXT],
    canNegate: true,
  },
} as const;

export type FilterTypeConfig = typeof filterTypeConfig;

/**
 * The invalid reason is used to mark fields invalid fields and can be
 * used to determine why the field was invalid. This is primarily use for the
 * invalidMessages option
 */
export enum InvalidReason {
  FREE_TEXT_NOT_ALLOWED = 'free-text-not-allowed',
  WILDCARD_NOT_ALLOWED = 'wildcard-not-allowed',
  LOGICAL_OR_NOT_ALLOWED = 'logic-or-not-allowed',
  LOGICAL_AND_NOT_ALLOWED = 'logic-and-not-allowed',
  NEGATION_NOT_ALLOWED = 'negation-not-allowed',
  MUST_BE_QUOTED = 'must-be-quoted',
  FILTER_MUST_HAVE_VALUE = 'filter-must-have-value',
  INVALID_BOOLEAN = 'invalid-boolean',
  INVALID_FILE_SIZE = 'invalid-file-size',
  INVALID_NUMBER = 'invalid-number',
  EMPTY_VALUE_IN_LIST_NOT_ALLOWED = 'empty-value-in-list-not-allowed',
  EMPTY_PARAMETER_NOT_ALLOWED = 'empty-parameter-not-allowed',
  INVALID_KEY = 'invalid-key',
  INVALID_DURATION = 'invalid-duration',
  INVALID_DATE_FORMAT = 'invalid-date-format',
  PARENS_NOT_ALLOWED = 'parens-not-allowed',
  REGEX_PATTERN_TOO_LONG = 'regex-pattern-too-long',
  INVALID_REGEX = 'invalid-regex',
}
