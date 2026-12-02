/**
 * Gettext catalog lookups, in the spirit of Jed but without its formatter.
 *
 * This module only picks the translated string. Placeholders such as `%s` come
 * back untouched, because interpolation belongs to sprintf.
 *
 * Plural-Forms expressions are compiled once per catalog into plain closures.
 * They never go through `eval` or `new Function`, which keeps them working
 * under a strict Content-Security-Policy.
 */

/** A catalog's `''` entry, compiled from the PO file's headers. */
export interface CatalogHeader {
  readonly lang: string;
  /** The PO `Plural-Forms` header, e.g. `nplurals=2; plural=(n != 1);` */
  readonly plural_forms: string;
}

/** A message's msgstr forms: the singular, then one per remaining plural form. */
export type MessageForms = readonly [string, ...string[]];

/**
 * A compiled gettext catalog: msgstr forms keyed by msgid, or by
 * `msgctxt + '\u0004' + msgid` for messages that have a context.
 */
export interface Catalog {
  readonly [key: string]: MessageForms | CatalogHeader;
  readonly '': CatalogHeader;
}

type Expression = (n: number) => number;

const CONTEXT_SEPARATOR = '\u0004';

/**
 * Translates messages from one compiled catalog.
 *
 * ```ts
 * const i18n = new Gettext(catalog);
 * i18n.gettext('Save');
 * i18n.pgettext('abbreviated minutes', 'm');
 * i18n.ngettext('%s item', '%s items', count);
 * ```
 *
 * A message that is missing or has an empty translation returns its msgid,
 * picking the singular or plural msgid by the English rule.
 */
export class Gettext {
  readonly #catalog: Catalog;
  readonly #plural: Expression;

  constructor(catalog: Catalog) {
    this.#catalog = catalog;
    this.#plural = compilePluralForms(catalog[''].plural_forms);
  }

  gettext(msgid: string): string {
    return this.#forms(msgid)?.[0] || msgid;
  }

  pgettext(context: string, msgid: string): string {
    return this.#forms(context + CONTEXT_SEPARATOR + msgid)?.[0] || msgid;
  }

  ngettext(msgid: string, msgidPlural: string, n: number): string {
    return this.#forms(msgid)?.[this.#plural(n)] || (n === 1 ? msgid : msgidPlural);
  }

  /**
   * Reads the catalog object in place rather than copying it, so swapping
   * locales costs nothing. The array check skips the `''` header.
   *
   * `Object.hasOwn` keeps lookups to the catalog's own entries, and it is
   * much faster than a plain read for small catalogs, including English. V8
   * keeps those objects in fast-properties mode, where reading thousands of
   * different missing keys falls off its inline caches.
   */
  #forms(key: string): MessageForms | undefined {
    if (!Object.hasOwn(this.#catalog, key)) {
      return undefined;
    }
    const forms = this.#catalog[key];
    return isMessageForms(forms) ? forms : undefined;
  }
}

function isMessageForms(value: Catalog[string] | undefined): value is MessageForms {
  return Array.isArray(value);
}

/** Compiles the `plural=` expression of a Plural-Forms header. */
function compilePluralForms(pluralForms: string): Expression {
  const expression = /(?:^|;)\s*plural\s*=([^;]+)/.exec(pluralForms)?.[1];
  if (expression === undefined) {
    throw new SyntaxError(`No plural expression in Plural-Forms "${pluralForms}"`);
  }
  return compileExpression(expression);
}

/**
 * The operators that real Plural-Forms headers use, and the same set Jed
 * supported. Binding powers follow C, which is what GNU gettext evaluates.
 */
const BINARY_OPERATORS = {
  '||': [1, (a, b) => n => (a(n) || b(n) ? 1 : 0)],
  '&&': [2, (a, b) => n => (a(n) && b(n) ? 1 : 0)],
  '==': [3, (a, b) => n => (a(n) === b(n) ? 1 : 0)],
  '!=': [3, (a, b) => n => (a(n) === b(n) ? 0 : 1)],
  '<': [4, (a, b) => n => (a(n) < b(n) ? 1 : 0)],
  '>': [4, (a, b) => n => (a(n) > b(n) ? 1 : 0)],
  '<=': [4, (a, b) => n => (a(n) <= b(n) ? 1 : 0)],
  '>=': [4, (a, b) => n => (a(n) >= b(n) ? 1 : 0)],
  '%': [5, (a, b) => n => a(n) % b(n)],
} satisfies Record<
  string,
  readonly [power: number, combine: (a: Expression, b: Expression) => Expression]
>;

type BinaryOperator = keyof typeof BINARY_OPERATORS;

const PUNCTUATION = ['n', '?', ':', '(', ')'] as const;

type Token = number | BinaryOperator | (typeof PUNCTUATION)[number];

function isBinaryOperator(value: unknown): value is BinaryOperator {
  return typeof value === 'string' && Object.hasOwn(BINARY_OPERATORS, value);
}

function tokenize(source: string): Token[] {
  return (source.match(/\d+|\|\||&&|[=!<>]=|\S/g) ?? []).map(text => {
    if (/^\d/.test(text)) {
      return Number(text);
    }
    const token = isBinaryOperator(text)
      ? text
      : PUNCTUATION.find(symbol => symbol === text);
    if (token === undefined) {
      throw new SyntaxError(`Unexpected "${text}" in plural expression "${source}"`);
    }
    return token;
  });
}

/**
 * Compiles a C plural expression such as `n%10==1 && n%100!=11 ? 0 : 1` into
 * a function of `n` with a small Pratt parser. A ternary binds loosest and
 * groups to the right.
 */
function compileExpression(source: string): Expression {
  const tokens = tokenize(source);
  let position = 0;

  const fail = (problem: string) =>
    new SyntaxError(`${problem} in plural expression "${source}"`);

  const expect = (token: Token) => {
    if (tokens[position++] !== token) {
      throw fail(`Expected "${token}"`);
    }
  };

  const parseOperand = (): Expression => {
    const token = tokens[position++];
    if (typeof token === 'number') {
      return () => token;
    }
    if (token === 'n') {
      return n => n;
    }
    if (token === '(') {
      const inner = parse(0);
      expect(')');
      return inner;
    }
    throw fail(`Unexpected ${token === undefined ? 'end' : `"${token}"`}`);
  };

  const parse = (minPower: number): Expression => {
    let left = parseOperand();
    for (let token = tokens[position]; token !== undefined; token = tokens[position]) {
      if (token === '?' && minPower === 0) {
        position++;
        const test = left;
        const whenTrue = parse(0);
        expect(':');
        const whenFalse = parse(0);
        left = n => (test(n) ? whenTrue(n) : whenFalse(n));
        continue;
      }
      if (!isBinaryOperator(token)) {
        break;
      }
      const [power, combine] = BINARY_OPERATORS[token];
      if (power <= minPower) {
        break;
      }
      position++;
      left = combine(left, parse(power));
    }
    return left;
  };

  const rule = parse(0);
  if (position !== tokens.length) {
    throw fail(`Unexpected "${tokens[position]}"`);
  }
  return rule;
}
