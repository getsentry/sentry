import {quoteFilterKey} from 'sentry/components/searchSyntax/utils';
import {WildcardOperators} from 'sentry/components/searchSyntax/wildcardOperators';
import {escapeDoubleQuotes} from 'sentry/utils';

const ALLOWED_WILDCARD_FIELDS = [
  'span.description',
  'span.domain',
  'span.status_code',
  'log.body',
  'sentry.normalized_description',
  'transaction',
];
export const EMPTY_OPTION_VALUE = '(empty)';

export enum TokenType {
  OPERATOR = 0,
  FILTER = 1,
  FREE_TEXT = 2,
  CONTAINS_FILTER = 3,
  STARTS_WITH_FILTER = 4,
  ENDS_WITH_FILTER = 5,
  REGEX_FILTER = 6,
}

const FILTER_TOKENS = [
  TokenType.FILTER,
  TokenType.CONTAINS_FILTER,
  TokenType.STARTS_WITH_FILTER,
  TokenType.ENDS_WITH_FILTER,
  TokenType.REGEX_FILTER,
];

type Token = {type: TokenType; value: string; key?: string};

function isOp(t: Token) {
  return t.type === TokenType.OPERATOR;
}

function isBooleanOp(value: string) {
  return ['OR', 'AND'].includes(value.toUpperCase());
}

function isParen(token: Token, character: '(' | ')') {
  return (
    token !== undefined &&
    isOp(token) &&
    ['(', ')'].includes(token.value) &&
    token.value === character
  );
}

function isCharacterEscaped(value: ArrayLike<string>, index: number): boolean {
  let precedingBackslashCount = 0;
  for (let i = index - 1; i >= 0 && value[i] === '\\'; i--) {
    precedingBackslashCount++;
  }

  return precedingBackslashCount % 2 === 1;
}

function countUnquotedUnmatchedClosingParens(s: string): number {
  let inQuotes = false;
  let openParenCount = 0;
  let unmatchedClosingParenCount = 0;

  for (let i = 0; i < s.length; i++) {
    const char = s[i];
    if (char === '"' && !isCharacterEscaped(s, i)) {
      inQuotes = !inQuotes;
    } else if (char === '(' && !inQuotes) {
      openParenCount++;
    } else if (char === ')' && !inQuotes) {
      if (openParenCount > 0) {
        openParenCount--;
      } else {
        unmatchedClosingParenCount++;
      }
    }
  }

  return unmatchedClosingParenCount;
}

const REGEX_VALUE_RE = /^\/\/((?:(?!\/\/(?:[\t\n )]|$))[^\n])*)\/\/(?=[\t\n )]|$)/;

function parseRegexFilter(token: string) {
  const colonIndex = token.indexOf(':');
  if (colonIndex <= 0) {
    return null;
  }

  const value = token.slice(colonIndex + 1);
  const match = value.match(REGEX_VALUE_RE);
  if (!match) {
    return null;
  }

  const trailingParens = value.slice(match[0].length);
  if (!/^\)*$/.test(trailingParens)) {
    return null;
  }

  return {key: token.slice(0, colonIndex), pattern: match[1]!, trailingParens};
}

function isProperlyBracketed(value: string): boolean {
  return /^\[.*\]$/.test(value);
}

function isProperlyQuoted(value: string): boolean {
  return /^".*"$/.test(value);
}

function requiresQuotes(value: string): boolean {
  return /[\s()\\"]/.test(value);
}

function generateFilterValue(token: Token, operator: string): string {
  const key = token.key ? quoteFilterKey(token.key) : token.key;
  const value =
    token.key === 'has' || token.key === '!has'
      ? quoteFilterKey(token.value)
      : token.value;

  if (value === '' || value === null) {
    return `${key}${operator}""`;
  }

  if (
    // Don't quote if it's already a properly formatted bracket expression
    isProperlyBracketed(value) ||
    // Don't quote if it's already properly quoted
    isProperlyQuoted(value)
  ) {
    return `${key}${operator}${value}`;
  }

  if (requiresQuotes(value) || /^\/\//.test(value)) {
    return `${key}${operator}"${escapeDoubleQuotes(value)}"`;
  }
  return `${key}${operator}${value}`;
}

// TODO(epurkhiser): This is legacy from before the existence of
// searchSyntax/parser. We should absolutely replace the internals of this API
// with `parseSearch`.

export class MutableSearch {
  tokens: Token[];

  /**
   * Creates a `MutableSearch` from a key-value mapping of field:value.
   * This construct doesn't support conditions like `OR` and `AND` or
   * parentheses, so it's only useful for simple queries.
   * @param params
   * @returns {MutableSearch}
   */
  static fromQueryObject(
    params: Record<string, string[] | string | number | undefined>
  ): MutableSearch {
    const query = new MutableSearch('');

    Object.entries(params).forEach(([key, value]) => {
      if (!value) {
        return;
      }

      if (value === EMPTY_OPTION_VALUE) {
        query.addFilterValue('!has', key);
      } else if (Array.isArray(value)) {
        query.addFilterValues(key, value, !ALLOWED_WILDCARD_FIELDS.includes(key));
      } else {
        query.addFilterValue(
          key,
          value.toString(),
          !ALLOWED_WILDCARD_FIELDS.includes(key)
        );
      }
    });

    return query;
  }

  /**
   * Creates a MutableSearch from a string query
   */
  constructor(query: string);
  /**
   * Creates a mutable search query from a list of query parts
   */
  constructor(queries: string[]);
  constructor(tokensOrQuery: string[] | string) {
    const strTokens = Array.isArray(tokensOrQuery)
      ? tokensOrQuery
      : splitSearchIntoTokens(tokensOrQuery);

    this.tokens = [];

    for (let token of strTokens) {
      let tokenState = TokenType.FREE_TEXT;
      let quoted = false;
      let bracketDepth = 0;

      if (isBooleanOp(token)) {
        this.addOp(token.toUpperCase());
        continue;
      }

      if (token.startsWith('(')) {
        const parenMatch = token.match(/^\(+/g);
        if (parenMatch) {
          parenMatch[0].split('').map(paren => this.addOp(paren));
          token = token.replace(/^\(+/g, '');
        }
      }

      const regexFilter = parseRegexFilter(token);
      if (regexFilter) {
        this.addRegexFilterValue(regexFilter.key, regexFilter.pattern);
        regexFilter.trailingParens.split('').map(paren => this.addOp(paren));
        continue;
      }

      // Traverse the token and check if it's a filter condition or free text
      for (let i = 0, len = token.length; i < len; i++) {
        const char = token[i];

        if (char === '"' && !isCharacterEscaped(token, i)) {
          quoted = !quoted;
          continue;
        }

        if (!quoted && char === '[') {
          bracketDepth++;
        } else if (!quoted && char === ']') {
          bracketDepth = Math.max(0, bracketDepth - 1);
        }

        if (i === 0 && char === ':') {
          break;
        }

        // We may have entered a filter condition
        if (char === ':' && !quoted && bracketDepth === 0) {
          const indexOffset = i + 1;
          const nextChar = token[indexOffset] || '';

          if (nextChar === ':' || nextChar === ' ') {
            tokenState = TokenType.FREE_TEXT;
          } else if (
            token.slice(indexOffset, indexOffset + WildcardOperators.CONTAINS.length) ===
            WildcardOperators.CONTAINS
          ) {
            tokenState = TokenType.CONTAINS_FILTER;
          } else if (
            token.slice(
              indexOffset,
              indexOffset + WildcardOperators.STARTS_WITH.length
            ) === WildcardOperators.STARTS_WITH
          ) {
            tokenState = TokenType.STARTS_WITH_FILTER;
          } else if (
            token.slice(indexOffset, indexOffset + WildcardOperators.ENDS_WITH.length) ===
            WildcardOperators.ENDS_WITH
          ) {
            tokenState = TokenType.ENDS_WITH_FILTER;
          } else {
            tokenState = TokenType.FILTER;
          }
          break;
        }
      }

      let trailingParen = '';
      if (token.endsWith(')')) {
        const parenMatch = token.match(/\)+$/g);
        const trailingParenCount = Math.min(
          parenMatch?.[0].length ?? 0,
          countUnquotedUnmatchedClosingParens(token)
        );
        if (trailingParenCount > 0) {
          trailingParen = ')'.repeat(trailingParenCount);
          token = token.slice(0, -trailingParenCount);
        }
      }

      if (tokenState === TokenType.FREE_TEXT && token.length) {
        this.addFreeText(token);
      } else if (tokenState === TokenType.FILTER) {
        this.addStringFilter(token, false);
      } else if (tokenState === TokenType.CONTAINS_FILTER) {
        token = token.replace(WildcardOperators.CONTAINS, '');
        this.addStringContainsFilter(token, false);
      } else if (tokenState === TokenType.STARTS_WITH_FILTER) {
        token = token.replace(WildcardOperators.STARTS_WITH, '');
        this.addStringStartsWithFilter(token, false);
      } else if (tokenState === TokenType.ENDS_WITH_FILTER) {
        token = token.replace(WildcardOperators.ENDS_WITH, '');
        this.addStringEndsWithFilter(token, false);
      }

      if (trailingParen !== '') {
        trailingParen.split('').map(paren => this.addOp(paren));
      }
    }
  }

  formatString() {
    const formattedTokens: string[] = [];
    for (const token of this.tokens) {
      switch (token.type) {
        case TokenType.FILTER:
          formattedTokens.push(generateFilterValue(token, ':'));
          break;
        case TokenType.CONTAINS_FILTER:
          formattedTokens.push(
            generateFilterValue(token, `:${WildcardOperators.CONTAINS}`)
          );
          break;
        case TokenType.STARTS_WITH_FILTER:
          formattedTokens.push(
            generateFilterValue(token, `:${WildcardOperators.STARTS_WITH}`)
          );
          break;
        case TokenType.ENDS_WITH_FILTER:
          formattedTokens.push(
            generateFilterValue(token, `:${WildcardOperators.ENDS_WITH}`)
          );
          break;
        case TokenType.REGEX_FILTER:
          formattedTokens.push(`${quoteFilterKey(token.key!)}://${token.value}//`);
          break;
        case TokenType.FREE_TEXT:
          if (requiresQuotes(token.value)) {
            formattedTokens.push(`"${escapeDoubleQuotes(token.value)}"`);
          } else {
            formattedTokens.push(token.value);
          }
          break;
        default:
          formattedTokens.push(token.value);
      }
    }
    return formattedTokens.join(' ').trim();
  }

  /**
   * Adds a string filter to the current MutableSearch query. The filter should follow
   * the format key:value.
   */
  addStringFilter(filter: string, shouldEscape = true) {
    const [key, value] = parseFilter(filter);
    this.addFilterValues(key!, [value!], shouldEscape);
    return this;
  }

  addStringContainsFilter(filter: string, shouldEscape = true) {
    const [key, value] = parseFilter(filter);
    this.addContainsFilterValues(key!, [value!], shouldEscape);
    return this;
  }

  addStringStartsWithFilter(filter: string, shouldEscape = true) {
    const [key, value] = parseFilter(filter);
    this.addStartsWithFilterValues(key!, [value!], shouldEscape);
    return this;
  }

  addStringEndsWithFilter(filter: string, shouldEscape = true) {
    const [key, value] = parseFilter(filter);
    this.addEndsWithFilterValues(key!, [value!], shouldEscape);
    return this;
  }

  addFilterValues(key: string, values: string[], shouldEscape = true) {
    for (const value of values) {
      this.addFilterValue(key, value, shouldEscape);
    }
    return this;
  }

  addContainsFilterValues(key: string, values: string[], shouldEscape = true) {
    for (const value of values) {
      this.addContainsFilterValue(key, value, shouldEscape);
    }
    return this;
  }

  addStartsWithFilterValues(key: string, values: string[], shouldEscape = true) {
    for (const value of values) {
      this.addStartsWithFilterValue(key, value, shouldEscape);
    }
    return this;
  }

  addEndsWithFilterValues(key: string, values: string[], shouldEscape = true) {
    for (const value of values) {
      this.addEndsWithFilterValue(key, value, shouldEscape);
    }
    return this;
  }

  /**
   * Adds the filter values separated by OR operators. This is in contrast to
   * addFilterValues, which implicitly separates each filter value with an AND operator.
   */
  addDisjunctionFilterValues(key: string, values: string[]) {
    if (values.length === 0) {
      return this;
    }

    this.addOp('(');
    for (let i = 0; i < values.length; i++) {
      if (i > 0) {
        this.addOp('OR');
      }
      this.addFilterValue(key, values[i]!);
    }
    this.addOp(')');
    return this;
  }

  /**
   * Adds one `key:[a,b]` filter. Values that contain spaces or list syntax
   * characters are quoted so they stay a single list entry.
   */
  addFilterValueList(key: string, values: string[]) {
    const listValues = values.map(value => {
      const escaped = escapeFilterValue(value);
      if (escaped === '' || /[\s(),\\"]/.test(escaped)) {
        return `"${escapeDoubleQuotes(escaped)}"`;
      }
      return escaped;
    });
    this.addFilterValue(key, `[${listValues.join(',')}]`, false);
    return this;
  }

  addFilterValue(key: string, value: string, shouldEscape = true) {
    // Filter values that we insert through the UI can contain special characters
    // that need to escaped. User entered filters should not be escaped.
    const escaped = shouldEscape ? escapeFilterValue(value) : value;
    const token: Token = {type: TokenType.FILTER, key, value: escaped};
    this.tokens.push(token);
  }

  setFilterValues(key: string, values: string[], shouldEscape = true) {
    this.removeFilter(key);
    this.addFilterValues(key, values, shouldEscape);
    return this;
  }

  addContainsFilterValue(key: string, value: string, shouldEscape = true) {
    const escaped = shouldEscape ? escapeFilterValue(value) : value;
    const token: Token = {type: TokenType.CONTAINS_FILTER, key, value: escaped};
    this.tokens.push(token);
  }

  addStartsWithFilterValue(key: string, value: string, shouldEscape = true) {
    const escaped = shouldEscape ? escapeFilterValue(value) : value;
    const token: Token = {type: TokenType.STARTS_WITH_FILTER, key, value: escaped};
    this.tokens.push(token);
  }

  addEndsWithFilterValue(key: string, value: string, shouldEscape = true) {
    const escaped = shouldEscape ? escapeFilterValue(value) : value;
    const token: Token = {type: TokenType.ENDS_WITH_FILTER, key, value: escaped};
    this.tokens.push(token);
  }

  addRegexFilterValue(key: string, pattern: string) {
    const token: Token = {type: TokenType.REGEX_FILTER, key, value: pattern};
    this.tokens.push(token);
  }

  get filters() {
    type Filters = Record<string, string[]>;

    const reducer = (acc: Filters, token: Token) => ({
      ...acc,
      [token.key!]: [...(acc[token.key!] ?? []), token.value],
    });

    return this.tokens
      .filter(t => FILTER_TOKENS.includes(t.type))
      .reduce<Filters>(reducer, {});
  }

  getFilterValues(key: string) {
    return this.filters[key] ?? [];
  }

  getFilterKeys() {
    return Object.keys(this.filters);
  }

  getTokenKeys() {
    return this.tokens.map(t => t.key);
  }

  hasFilter(key: string): boolean {
    return this.getFilterValues(key).length > 0;
  }

  /**
   * Renames all filter tokens matching `oldKey` to `newKey` in-place,
   * preserving operators, negation, position, and filter type.
   */
  renameFilter(oldKey: string, newKey: string) {
    for (const token of this.tokens) {
      if (token.key === oldKey) {
        token.key = newKey;
      } else if (token.key === `!${oldKey}`) {
        token.key = `!${newKey}`;
      }
    }
    return this;
  }

  removeFilter(key: string) {
    const removeErroneousAndOrOps = () => {
      let toRemove = -1;
      do {
        if (toRemove >= 0) {
          this.tokens.splice(toRemove, 1);
          toRemove = -1;
        }

        for (let i = 0; i < this.tokens.length; i++) {
          const token = this.tokens[i]!;
          const prev = this.tokens[i - 1];
          const next = this.tokens[i + 1];
          if (isOp(token) && isBooleanOp(token.value)) {
            if (prev === undefined || isOp(prev) || next === undefined || isOp(next)) {
              // Want to avoid removing `(term) OR (term)` and `term OR (term)`
              if (
                prev &&
                next &&
                (isParen(prev, ')') || !isOp(prev)) &&
                (isParen(next, '(') || !isOp(next))
              ) {
                continue;
              }
              toRemove = i;
              break;
            }
          }
        }
      } while (toRemove >= 0);
    };

    this.tokens = this.tokens.filter(token => token.key !== key);

    // Remove any AND/OR operators that have become erroneous due to filtering out tokens
    removeErroneousAndOrOps();

    // Now the really complicated part: removing parens that only have one element in them.
    // Since parens are themselves tokens, this gets tricky. In summary, loop through the
    // tokens until we find the innermost open paren. Then forward search through the rest of the tokens
    // to see if that open paren corresponds to a closed paren with one or fewer items inside.
    // If it does, delete those parens, and loop again until there are no more parens to delete.
    let parensToDelete: number[] = [];
    const cleanParens = (_: any, idx: number) => !parensToDelete.includes(idx);
    do {
      if (parensToDelete.length) {
        this.tokens = this.tokens.filter(cleanParens);
      }
      parensToDelete = [];

      for (let i = 0; i < this.tokens.length; i++) {
        const token = this.tokens[i]!;
        if (!isOp(token) || token.value !== '(') {
          continue;
        }

        let alreadySeen = false;
        for (let j = i + 1; j < this.tokens.length; j++) {
          const nextToken = this.tokens[j]!;
          if (isOp(nextToken) && nextToken.value === '(') {
            // Continue down to the nested parens. We can skip i forward since we know
            // everything between i and j is NOT an open paren.
            i = j - 1;
            break;
          } else if (!isOp(nextToken)) {
            if (alreadySeen) {
              // This has more than one term, no need to delete
              break;
            }
            alreadySeen = true;
          } else if (isOp(nextToken) && nextToken.value === ')') {
            // We found another paren with zero or one terms inside. Delete the pair.
            parensToDelete = [i, j];
            break;
          }
        }

        if (parensToDelete.length > 0) {
          break;
        }
      }
    } while (parensToDelete.length > 0);

    // Now that all erroneous parens are removed we need to remove dangling OR/AND operators.
    // I originally removed all the dangling properties in a single loop, but that meant that
    // cases like `a OR OR b` would remove both operators, when only one should be removed. So
    // instead, we loop until we find an operator to remove, then go back to the start and loop
    // again.
    removeErroneousAndOrOps();

    return this;
  }

  removeFilterValue(key: string, value: string) {
    const values = this.getFilterValues(key);
    if (Array.isArray(values) && values.length) {
      this.setFilterValues(
        key,
        values.filter(item => item !== value)
      );
    }
    return this;
  }

  addFreeText(value: string) {
    const token: Token = {type: TokenType.FREE_TEXT, value: formatQuery(value)};
    this.tokens.push(token);
    return this;
  }

  addOp(value: string) {
    const token: Token = {type: TokenType.OPERATOR, value};
    this.tokens.push(token);
    return this;
  }

  get freeText(): string[] {
    return this.tokens.filter(t => t.type === TokenType.FREE_TEXT).map(t => t.value);
  }

  set freeText(values: string[]) {
    this.tokens = this.tokens.filter(t => t.type !== TokenType.FREE_TEXT);
    for (const v of values) {
      this.addFreeText(v);
    }
  }

  copy() {
    const q = new MutableSearch([]);
    q.tokens = [...this.tokens];
    return q;
  }

  isEmpty() {
    return this.tokens.length === 0;
  }
}

/**
 * The prefixes of the grammar's explicit typed keys, e.g. `tags[foo, string]`.
 */
const TYPED_KEY_PREFIXES = ['tags', 'flags'];

/**
 * Whether the unquoted `[` at `openIdx` opens a span the grammar lets contain
 * whitespace. There are exactly two: a filter's value list, which follows the
 * `:` behind an optional wildcard operator (`text_in_filter` /
 * `numeric_in_filter`), and an explicit typed key such as `tags[foo, string]`,
 * which follows a `tags`/`flags` prefix. A `[` anywhere else is ordinary text.
 */
function opensBracketedSpan(queryChars: string[], openIdx: number): boolean {
  let idx = openIdx;

  for (const op of Object.values(WildcardOperators)) {
    if (idx >= op.length && queryChars.slice(idx - op.length, idx).join('') === op) {
      idx -= op.length;
      break;
    }
  }

  if (queryChars[idx - 1] === ':') {
    return true;
  }

  return TYPED_KEY_PREFIXES.some(prefix => {
    const start = openIdx - prefix.length;
    if (start < 0 || queryChars.slice(start, openIdx).join('') !== prefix) {
      return false;
    }
    // The prefix has to start the key, so `mytags[a, b]` is still plain text.
    const before = queryChars[start - 1];
    return before === undefined || isSpace(before) || before === '!' || before === '(';
  });
}

/**
 * Whether the unquoted `[` at `openIdx` is closed by a matching unquoted `]`
 * later in the query. An unclosed bracket is plain text, not the start of a
 * list, so the splitter must not swallow the rest of the query waiting for its
 * `]`. Nested pairs are matched, so the `]` of a later `tags[foo]` does not
 * pass as the closer of an earlier stray `[`.
 */
function hasClosingBracket(queryChars: string[], openIdx: number): boolean {
  let quoteType = '';
  let quoteEnclosed = false;
  let depth = 1;

  for (let idx = openIdx + 1; idx < queryChars.length; idx++) {
    const char = queryChars[idx]!;

    if (
      ["'", '"'].includes(char) &&
      !isCharacterEscaped(queryChars, idx) &&
      (!quoteEnclosed || quoteType === char)
    ) {
      quoteEnclosed = !quoteEnclosed;
      if (quoteEnclosed) {
        quoteType = char;
      }
      continue;
    }

    if (quoteEnclosed) {
      continue;
    }

    if (char === '[') {
      depth++;
    } else if (char === ']') {
      depth--;
      if (depth === 0) {
        return true;
      }
    }
  }

  return false;
}

/**
 * Splits search strings into tokens for parsing by tokenizeSearch.
 *
 * Should stay in sync with src.sentry.search.utils:split_query_into_tokens
 */
function splitSearchIntoTokens(query: string) {
  const queryChars = Array.from(query);
  const tokens: string[] = [];

  let token = '';
  let endOfPrevWord = '';
  let quoteType = '';
  let quoteEnclosed = false;
  // The search grammar allows whitespace between the items of a bracketed
  // list, e.g. `key:[a, b]`, so a space inside brackets does not end the
  // token, and the same goes for a typed key like `tags[foo, string]`. Only a
  // `[` in one of those positions that is closed later counts; a stray or
  // unclosed bracket is ordinary text and keeps splitting on whitespace.
  let bracketDepth = 0;

  for (let idx = 0; idx < queryChars.length; idx++) {
    const char = queryChars[idx]!;
    const nextChar = queryChars.length - 1 > idx ? queryChars[idx + 1]! : null;
    token += char;

    if (!quoteEnclosed && bracketDepth === 0 && char === ':' && nextChar === '/') {
      const regexValue = queryChars
        .slice(idx + 1)
        .join('')
        .match(REGEX_VALUE_RE)?.[0];
      if (regexValue) {
        token += regexValue;
        idx += Array.from(regexValue).length;
        endOfPrevWord = '/';
        continue;
      }
    }

    if (!quoteEnclosed && char === '[') {
      if (bracketDepth > 0) {
        // Already inside a list, so track nesting to find the matching `]`.
        bracketDepth++;
      } else if (
        opensBracketedSpan(queryChars, idx) &&
        hasClosingBracket(queryChars, idx)
      ) {
        bracketDepth = 1;
      }
    } else if (!quoteEnclosed && char === ']' && bracketDepth > 0) {
      bracketDepth--;
    }

    if (nextChar !== null && !isSpace(char) && isSpace(nextChar)) {
      endOfPrevWord = char;
    }

    if (
      isSpace(char) &&
      !quoteEnclosed &&
      bracketDepth === 0 &&
      endOfPrevWord !== ':' &&
      !isSpace(token)
    ) {
      tokens.push(token.trim());
      token = '';
    }

    if (
      ["'", '"'].includes(char) &&
      !isCharacterEscaped(queryChars, idx) &&
      (!quoteEnclosed || quoteType === char)
    ) {
      quoteEnclosed = !quoteEnclosed;
      if (quoteEnclosed) {
        quoteType = char;
      }
    }
  }

  const trimmedToken = token.trim();
  if (trimmedToken !== '') {
    tokens.push(trimmedToken);
  }

  return tokens;
}

/**
 * Checks if the string is only spaces
 */
function isSpace(s: string) {
  return s.trim() === '';
}

/**
 * Splits a filter on ':' and removes enclosing quotes if present, and returns
 * both sides of the split as strings.
 */
function parseFilter(filter: string) {
  let idx = 0;
  let quoted = false;
  let bracketDepth = 0;

  // look for the first `:` that is not in quotes
  for (; idx < filter.length; idx++) {
    const c = filter[idx];

    if (c === '"' && !isCharacterEscaped(filter, idx)) {
      quoted = !quoted;
      continue;
    }

    if (!quoted && c === '[') {
      bracketDepth++;
    } else if (!quoted && c === ']') {
      bracketDepth = Math.max(0, bracketDepth - 1);
    }

    if (c === ':' && !quoted && bracketDepth === 0) {
      const key = removeSurroundingFilterKeyQuotes(filter.slice(0, idx));
      const foundValue = filter.slice(idx + 1);

      // This snippet here handles the case where we have a single value that uses quotes
      // to escape the brackets e.g. message:"[foo]" whereas before it was removing them.
      const isEscapingBrackets = foundValue.startsWith('"[') && foundValue.endsWith(']"');
      const value = isEscapingBrackets ? foundValue : removeSurroundingQuotes(foundValue);

      return [key, value];
    }
  }

  // something went wrong, fallback to the naive approach of spliting the filter
  idx = filter.indexOf(':');
  const key = removeSurroundingFilterKeyQuotes(filter.slice(0, idx));
  const foundValue = filter.slice(idx + 1);

  // This snippet here handles the case where we have a single value that uses quotes
  // to escape the brackets e.g. message:"[foo]" whereas before it was removing them.
  const isEscapingBrackets = foundValue.startsWith('"[') && foundValue.endsWith(']"');
  const value = isEscapingBrackets ? foundValue : removeSurroundingQuotes(foundValue);

  return [key, value];
}

function removeSurroundingFilterKeyQuotes(key: string) {
  if (key.startsWith('!')) {
    return `!${removeSurroundingQuotes(key.slice(1))}`;
  }

  return removeSurroundingQuotes(key);
}

function removeSurroundingQuotes(text: string) {
  const length = text.length;
  if (length <= 1) {
    return text;
  }

  let left = 0;
  for (; left <= length / 2; left++) {
    if (text.charAt(left) !== '"') {
      break;
    }
  }

  let right = length - 1;
  for (; right >= length / 2; right--) {
    if (text.charAt(right) !== '"' || isCharacterEscaped(text, right)) {
      break;
    }
  }

  return text.slice(left, right + 1);
}

/**
 * Strips enclosing quotes and parens from a query, if present.
 */
function formatQuery(query: string) {
  return query.replace(/^["(]+|[")]+$/g, '');
}

/**
 * Some characters have special meaning in a filter value. So when they are
 * directly added as a value, we have to escape them to mean the literal.
 */
export function escapeFilterValue(value: string) {
  // TODO(txiao): The types here are definitely wrong.
  // Need to dig deeper to see where exactly it's wrong.
  //
  // astericks (*) is used for wildcard searches
  return typeof value === 'string' ? value.replace(/(\*)/g, '\\$1') : value;
}
