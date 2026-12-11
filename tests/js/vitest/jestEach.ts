// Follows jest-each 30.5.1's naming rules. App and gsApp specs only use lists.
import util from 'node:util';

import {format} from 'pretty-format';

const PLACEHOLDERS = /%[#Odfijops]/g;
const ESCAPE = '@@__JEST_EACH_PLACEHOLDER_ESCAPE__@@';

const pretty = (value: unknown) => format(value, {maxDepth: 1, min: true});

function isCyclic(value: unknown, ancestors: unknown[] = []): boolean {
  if (value === null || typeof value !== 'object') {
    return false;
  }
  if (ancestors.includes(value)) {
    return true;
  }
  const nested = [...ancestors, value];
  return Object.values(value).some(entry => isCyclic(entry, nested));
}

const json = (value: unknown) =>
  isCyclic(value)
    ? '[Circular]'
    : String(
        JSON.stringify(value, (_key, entry) =>
          typeof entry === 'bigint' ? `${entry}n` : entry
        )
      );

function getPath(template: unknown, [head, ...tail]: string[]): unknown {
  if (template === null) {
    return 'null';
  }
  if (template === undefined) {
    return 'undefined';
  }
  if (!head || typeof template !== 'object' || !Object.hasOwn(template, head)) {
    return template;
  }
  return getPath(Reflect.get(template, head), tail);
}

const interpolate = (title: string, template: Record<string, unknown>, index: number) =>
  title
    .replaceAll(
      new RegExp(`\\$(${Object.keys(template).join('|')})[.\\w]*`, 'g'),
      match => {
        const value = getPath(template, match.slice(1).split('.'));
        return Object(value) === value ? pretty(value) : String(value);
      }
    )
    .replace('$#', `${index}`)
    .replaceAll('%%', '%');

function formatTitle(title: string, row: unknown[], index: number) {
  const start = title
    .replaceAll('%%', ESCAPE)
    .replace('%#', index.toString())
    .replace('%$', (index + 1).toString());
  return row
    .reduce<string>((formatted, raw) => {
      const placeholder = formatted.match(PLACEHOLDERS)?.[0];
      const value = typeof raw === 'string' ? raw.replaceAll('%', ESCAPE) : raw;
      if (!placeholder) {
        return formatted;
      }
      if (placeholder === '%p') {
        return formatted.replace('%p', () => pretty(value));
      }
      if (placeholder === '%j') {
        return formatted.replace('%j', () => json(value));
      }
      return util.format(formatted, value);
    }, start)
    .replaceAll(ESCAPE, '%');
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && value !== undefined && typeof value === 'object';

function buildRows(title: string, table: unknown[]) {
  const isTable = table.every(Array.isArray);
  const hasPlaceholder = title.replaceAll('%%', ESCAPE).match(PLACEHOLDERS) !== null;
  if (!hasPlaceholder && !isTable && table.every(isRecord)) {
    return table.map((row, index) => ({
      args: [row],
      title: interpolate(title, row, index),
    }));
  }
  return table.map((value, index) => {
    const args: unknown[] = isTable && Array.isArray(value) ? value : [value];
    return {args, title: formatTitle(title, args, index)};
  });
}

type Callback = (...args: unknown[]) => unknown;

export function matchJestEach() {
  for (const name of ['describe', 'it', 'test']) {
    const target: (title: string, fn: () => unknown, timeout?: number) => void =
      Reflect.get(globalThis, name);
    const each = (table: unknown, ...rest: unknown[]) => {
      if (!Array.isArray(table) || 'raw' in table || rest.length > 0) {
        throw new Error(`${name}.each only supports lists`);
      }
      return (rawTitle: unknown, callback: Callback, timeout?: number) => {
        const title = typeof rawTitle === 'function' ? rawTitle.name : rawTitle;
        if (typeof title !== 'string') {
          throw new Error(`${name}.each needs a string title`);
        }
        for (const row of buildRows(title, table)) {
          if (name !== 'describe' && callback.length > row.args.length) {
            throw new Error(`${name}.each doesn't support done callbacks`);
          }
          target(row.title, () => callback(...row.args), timeout);
        }
      };
    };
    Object.defineProperty(target, 'each', {
      value: each,
      configurable: true,
      writable: true,
    });
    if (Reflect.get(target, 'each') !== each) {
      throw new Error(`Could not replace ${name}.each`);
    }
  }
}
