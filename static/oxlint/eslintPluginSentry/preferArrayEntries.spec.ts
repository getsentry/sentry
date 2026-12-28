import {RuleTester} from 'oxlint/plugins-dev';

import {preferArrayEntries} from './preferArrayEntries';

const ruleTester = new RuleTester({languageOptions: {parserOptions: {lang: 'ts'}}});

const loop = (body: string) =>
  `function visit(items: string[]) { for (let i = 0; i < items.length; i++) { ${body} } }`;

ruleTester.run('prefer-array-entries', preferArrayEntries, {
  valid: [
    // The existing prefer-for-of rule handles value-only loops.
    loop('use(items[i]!, items[i]);'),
    loop('use(i);'),
    loop('use(other[i], i);'),
    loop('use(items[i], items[i + 1], i);'),
    loop('items[i] = transform(items[i], i);'),
    loop('({item: items[i]} = source); use(i);'),
    loop('[items[i]] = source; use(i);'),
    loop('items.length = 0; use(items[i], i);'),
    loop('delete items[i]; use(i);'),
    loop('items[i]++; use(i);'),
    loop('items[i](i);'),
    loop('items[i]!(i);'),
    loop('items.splice(i, 1); use(items[i], i);'),
    loop('use(items[i], i); i++;'),
    loop('use(items[i], i); i = skipTo;'),
    loop('use(items[i], i); items = [];'),
    loop('defer(() => use(items[i], i));'),
    loop('use(items[i]); { const i = 2; use(i); }'),
    loop('{ const items = other; use(items[i], i); }'),
    'const items = []; for (const [i, item] of items.entries()) use(item, i);',
    'const items = []; for (let i = 1; i < items.length; ++i) use(items[i], i);',
    'const items = []; for (let i = 0; i < items.length; i += 2) use(items[i], i);',
    'const items = []; for (let i = 0; i <= items.length; i++) use(items[i], i);',
    'const items = []; for (let i = 0; i < items.length; j++) use(items[i], i);',
    'const items = []; for (let i = 0; i < items.length; i--) use(items[i], i);',
    'const items = {0: 1, length: 1}; for (let i = 0; i < items.length; i++) use(items[i], i);',
    'const items = "text"; for (let i = 0; i < items.length; i++) use(items[i], i);',
    'function f(s: string) { for (let i = 0; i < s.length; i++) use(s[i]!, i); }',
    'function f(s: ArrayLike<number>) { for (let i = 0; i < s.length; i++) use(s[i], i); }',
    'for (let i = 0; i < getItems().length; i++) use(getItems()[i], i);',
  ],
  invalid: [
    {
      code: loop('const item = items[i]!; use(item, i);'),
      errors: [{messageId: 'preferEntries', data: {index: 'i', array: 'items'}}],
    },
    {
      code: loop('if (items[i]!.length) use(items[i], i);'),
      errors: [{messageId: 'preferEntries'}],
    },
    {
      code: 'const data = [1, 2]; for (let k = 0; k < data.length; ++k) output[k] = data[k];',
      errors: [{messageId: 'preferEntries'}],
    },
    {
      code: 'function f(rows: readonly string[]) { for (let i = 0; i < rows.length; i++) use(rows[i], rows.length - i); }',
      errors: [{messageId: 'preferEntries'}],
    },
    {
      code: 'const frames = input.toSorted(compare); for (let i = 0; i < frames.length; i++) use(frames[i]!, i);',
      errors: [{messageId: 'preferEntries'}],
    },
  ],
});
