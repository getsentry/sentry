import {cloneElement, Fragment, isValidElement} from 'react';

import type {Translation} from '@sentry/scraps/translation';

import {toArray} from './utils/array/toArray';
import {Gettext, type Catalog} from './utils/gettext';
import {localStorageWrapper} from './utils/localStorage';

const markerStyles = {background: '#ff801790', outline: '2px solid #ff801790'};

const LOCALE_DEBUG = localStorageWrapper.getItem('localeDebug') === '1';

export function toggleLocaleDebug() {
  const next = localStorageWrapper.getItem('localeDebug') !== '1';
  localStorageWrapper.setItem('localeDebug', next ? '1' : '0');
  window.location.reload();
}

export const DEFAULT_LOCALE_DATA = {
  '': {lang: 'en', plural_forms: 'nplurals=2; plural=(n != 1);'},
} satisfies Catalog;

/**
 * Global message catalog loaded with translations via setLocale
 */
let i18n = new Gettext(DEFAULT_LOCALE_DATA);
const staticTranslations = new Set<string>();
const localeListeners = new Set<() => void>();
let localeSnapshot = createLocaleSnapshot(i18n, 'en');

export function subscribeLocale(onChange: () => void): () => void {
  localeListeners.add(onChange);
  return () => localeListeners.delete(onChange);
}

export function getLocaleSnapshot() {
  return localeSnapshot;
}

/**
 * Set the current application locale.
 *
 * NOTE: This MUST be called early in the application before calls to any
 * translation functions, as this mutates a singleton translation object used
 * to lookup translations at runtime.
 */
export function setLocale(catalog: Catalog) {
  const client = new Gettext(catalog);
  i18n = client;
  localeSnapshot = createLocaleSnapshot(client, catalog[''].lang.replace('_', '-'));
  localeListeners.forEach(onChange => onChange());
}

function createLocaleSnapshot(
  client: Gettext,
  locale: string
): {locale: string; messages: Translation} {
  return {
    locale,
    messages: {
      t: (message, ...args) => {
        const value: string = client.gettext(message);
        if (args.length === 0) {
          staticTranslations.add(value);
          return mark(value);
        }
        return mark(format(value, args) as string);
      },
      tn: (singular, plural, count) => translatePlural(client, singular, plural, count),
      pgettext: (context, message) => {
        const value: string = client.pgettext(context, message);
        staticTranslations.add(value);
        return mark(value);
      },
    },
  };
}

type FormatArg = ComponentMap | React.ReactNode;

export function isStaticString(formatString: string): boolean {
  if (formatString.trim() === '') {
    return false;
  }

  return staticTranslations.has(formatString);
}

const FORMAT_TOKEN =
  /[^%]+|%%|%(?:([1-9]\d*)\$|\(([^)]+)\))?\+?(?:0|'[^$])?-?\d*(?:\.\d+)?([b-gijosuxX])|%/g;

function mapPlaceholders<T>(
  formatString: string,
  args: FormatArg[],
  render: (arg: FormatArg, conversion: string, idx: number) => T
): Array<string | T> {
  let cursor = 0;

  return Array.from(formatString.matchAll(FORMAT_TOKEN), (token, idx) => {
    const [text, position, name, conversion] = token;
    if (conversion === undefined) {
      return text === '%%' ? '%' : text;
    }

    const source = args[0];
    const arg: FormatArg =
      name === undefined
        ? args[position === undefined ? cursor++ : Number(position) - 1]
        : typeof source === 'object' && source !== null && Object.hasOwn(source, name)
          ? Reflect.get(source, name)
          : undefined;

    return render(arg, conversion, idx);
  });
}

function formatArg(arg: unknown, conversion: string): string {
  const text = String(arg);
  return conversion === 'd' || conversion === 'i' ? String(parseInt(text, 10)) : text;
}

function sprintf(formatString: string, args: FormatArg[]): string {
  return mapPlaceholders(formatString, args, formatArg).join('');
}

/**
 * printf style string formatting which render as react nodes.
 */
function formatForReact(formatString: string, args: FormatArg[]): React.ReactNode[] {
  return mapPlaceholders(formatString, args, (arg, conversion, idx) =>
    isValidElement(arg) ? (
      cloneElement(arg, {key: idx})
    ) : (
      <Fragment key={idx}>{formatArg(arg, conversion)}</Fragment>
    )
  );
}

/**
 * Determine if any arguments include React elements.
 */
function argsInvolveReact(args: FormatArg[]): boolean {
  if (args.some(isValidElement)) {
    return true;
  }

  if (args.length !== 1 || !args[0] || typeof args[0] !== 'object') {
    return false;
  }

  const componentMap = args[0] as ComponentMap;

  return Object.keys(componentMap).some(key => isValidElement(componentMap[key]));
}

/**
 * Parse template strings will be parsed into an array of TemplateSubvalue's,
 * this represents either a portion of the string, or a object with the group
 * key indicating the group to lookup the group value in.
 */
type TemplateSubvalue = string | {group: string; id: string};

/**
 * ParsedTemplate is a mapping of group names to Template Subvalue arrays.
 */
type ParsedTemplate = Record<string, TemplateSubvalue[]>;

/**
 * ComponentMap maps template group keys to react node instances.
 *
 * NOTE: template group keys that include additional sub values (e.g.
 * [groupName:this string is the sub value]) will override the mapped react
 * nodes children prop.
 *
 * In the above example the component map of {groupName: <strong>text</strong>}
 * will be translated to `<strong>this string is the sub value</strong>`.
 */
type ComponentMap = Record<string, React.ReactNode>;

/**
 * Parses a template string into groups.
 *
 * The top level group will be keyed as `root`. All other group names will have
 * been extracted from the template string.
 */
function parseComponentTemplate(template: string): ParsedTemplate {
  const parsed: ParsedTemplate = {};
  let groupId = 1;

  function process(startPos: number, group: string, inGroup: boolean) {
    const regex = /\[(.*?)(:|\])|\]/g;
    const buf: TemplateSubvalue[] = [];

    let satisfied = false;
    let match: ReturnType<typeof regex.exec>;

    let pos = (regex.lastIndex = startPos);

    // eslint-disable-next-line no-cond-assign
    while ((match = regex.exec(template)) !== null) {
      const substr = template.substring(pos, match.index);
      if (substr !== '') {
        buf.push(substr);
      }

      const [fullMatch, groupName, closeBraceOrValueSeparator] = match;

      if (fullMatch === ']') {
        if (inGroup) {
          satisfied = true;
          break;
        } else {
          pos = regex.lastIndex;
          continue;
        }
      }

      const currentGroupId = groupId.toString();
      groupId++;

      if (closeBraceOrValueSeparator === ']') {
        pos = regex.lastIndex;
      } else {
        pos = regex.lastIndex = process(regex.lastIndex, currentGroupId, true);
      }
      buf.push({group: groupName!, id: currentGroupId});
    }

    let endPos = regex.lastIndex;
    if (!satisfied) {
      const rest = template.substring(pos);
      if (rest) {
        buf.push(rest);
      }
      endPos = template.length;
    }

    parsed[group] = buf;
    return endPos;
  }

  process(0, 'root', false);

  return parsed;
}

/**
 * Renders a parsed template into a React tree given a ComponentMap to use for
 * the parsed groups.
 */
function renderTemplate(
  template: ParsedTemplate,
  components: ComponentMap
): React.JSX.Element {
  let idx = 0;

  function renderGroup(name: string, id: string) {
    const children: React.ReactNode[] = [];
    const group = template[id] || [];

    for (const item of group) {
      if (typeof item === 'string') {
        children.push(<Fragment key={idx++}>{item}</Fragment>);
      } else {
        children.push(renderGroup(item.group, item.id));
      }
    }

    // In case we cannot find our component, we call back to an empty
    // span so that stuff shows up at least.
    let reference = components[name] ?? <Fragment key={idx++} />;

    if (!isValidElement(reference)) {
      reference = <Fragment key={idx++}>{reference}</Fragment>;
    }

    const element = reference as React.ReactElement;

    return children.length === 0
      ? cloneElement(element, {key: idx++})
      : cloneElement(element, {key: idx++}, children);
  }

  return <Fragment>{renderGroup('root', 'root')}</Fragment>;
}

/**
 * mark is used to debug translations by visually marking translated strings.
 *
 * NOTE: This is a no-op and will return the node if LOCALE_DEBUG is not
 * currently enabled. See the LOCALE_DEBUG local-storage key.
 */
function mark<T extends React.ReactNode>(node: T): T {
  if (!LOCALE_DEBUG) {
    return node;
  }

  // TODO(epurkhiser): Explain why we manually create a react node and assign
  // the toString function. This could likely also use better typing, but will
  // require some understanding of reacts internal types.
  const proxy = {
    $$typeof: Symbol.for('react.element'),
    type: Symbol.for('react.fragment'),
    key: null,
    ref: null,
    props: {style: markerStyles, children: toArray(node)},
    _owner: null,
    _store: {},
  };

  // eslint-disable-next-line @typescript-eslint/no-base-to-string
  proxy.toString = () => '✅' + node + '✅';
  // TODO(TS): Should proxy be created using `React.createElement`?
  return proxy as any as T;
}

/**
 * printf style string formatting. Does not handle translations.
 *
 * Supports `%s`, `%d`, positional `%1$s` and named `%(name)s` placeholders,
 * and `%%` for a literal percent sign.
 */
function format(formatString: string, args: FormatArg[]): React.ReactNode {
  if (argsInvolveReact(args)) {
    return formatForReact(formatString, args);
  }

  return sprintf(formatString, args);
}

/**
 * Translates a string to the current locale. See `format` for the supported
 * placeholders.
 */
function gettext(string: string, ...args: FormatArg[]): string {
  const val: string = i18n.gettext(string);

  if (args.length === 0) {
    staticTranslations.add(val);
    return mark(val);
  }

  // XXX(ts): It IS possible to use gettext in such a way that it will return a
  // React.ReactNodeArray, however we currently rarely (if at all) use it in
  // this way, and usually just expect strings back.
  return mark(format(val, args) as string);
}

/**
 * Translates a singular and plural string to the current locale. Supports
 * argument parameterization, and will use the first argument as the counter to
 * determine which message to use. See `format` for the supported placeholders.
 */
function ngettext(singular: string, plural: string, ...args: FormatArg[]): string {
  return translatePlural(i18n, singular, plural, ...args);
}

/**
 * Formats `tn` counts in the browser's default locale, as `toLocaleString()`
 * does. Reusing one formatter avoids building a new one on every call.
 */
const countFormat = new Intl.NumberFormat();

function translatePlural(
  client: Gettext,
  singular: string,
  plural: string,
  ...args: FormatArg[]
): string {
  let countArg = 0;

  if (args.length > 0) {
    countArg = Math.abs(args[0] as number) || 0;

    // `countFormat` will render `999` as `"999"` but `9999` as `"9,999"`.
    // This means that any call with `tn` or `ngettext` cannot use `%d` in the
    // codebase but has to use `%s`.
    //
    // This means a string is always being passed in as an argument, but `%d`
    // implicitly coerces strings that can be parsed as integers into an
    // integer.
    //
    // This would break under any locale that used different formatting and
    // other undesirable behaviors.
    if ((singular + plural).includes('%d')) {
      // eslint-disable-next-line no-console
      console.error(new Error('You should not use %d within tn(), use %s instead'));
    } else {
      args = args.with(0, countFormat.format(countArg));
    }
  }

  // XXX(ts): See XXX in gettext.
  return mark(format(client.ngettext(singular, plural, countArg), args) as string);
}

/**
 * special form of gettext where you can render nested react components in
 * template strings.
 *
 * ```jsx
 * gettextComponentTemplate('Welcome. Click [link:here]', {
 *   root: <p/>,
 *   link: <a href="#" />,
 * });
 * ```
 *
 * The root string is always called "root", the rest is prefixed with the name
 * in the brackets
 *
 * You may recursively nest additional groups within the grouped string values.
 */
function gettextComponentTemplate(
  template: string,
  components: ComponentMap
): React.JSX.Element {
  const parsedTemplate = parseComponentTemplate(i18n.gettext(template));
  return mark(renderTemplate(parsedTemplate, {...components}));
}

/**
 * Translates a string without formatting support. Used for translating
 * pre-extracted strings like attribute descriptions from @sentry/conventions/attributes/search.
 * This function is intentionally not included in the gettext extraction script.
 */
function gettextDescription(string: string): string {
  const val: string = i18n.gettext(string);
  staticTranslations.add(val);
  return mark(val);
}

/**
 * Shorthand versions should primarily be used.
 */
export {
  gettext as t,
  gettextComponentTemplate as tct,
  ngettext as tn,
  gettextDescription as td,
};
